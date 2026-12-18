"""Map Home Assistant entity updates to controller gestures."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, State, split_entity_id
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .const import (
    CONF_INPUT_ATTRIBUTE,
    CONF_INPUT_ENTITIES,
    CONF_INPUT_TYPE,
    INPUT_ENTITY,
    INPUT_MATTER,
)
from .profiles import ControllerProfile

_UNAVAILABLE = {STATE_UNKNOWN, STATE_UNAVAILABLE}
_DEFAULT_ACTIONS = {
    "on": "on",
    "off": "off",
    "toggle": "toggle",
    "brightness_move_up": "hold_brightness_up",
    "brightness_move_down": "hold_brightness_down",
    "brightness_stop": "release",
}
_MATTER_ACTIONS = {
    "multi_press_1": "toggle",
    "single_press": "toggle",
    "long_press_end": "release",
    "long_release": "release",
    "switch_latched": "toggle",
}


MATTER_HOLD_GESTURES = {"long_press", "long_press_start"}
MATTER_DIRECTIONS = {"up": "Brighten", "down": "Dim", "toggle": "Alternate direction"}
_BILRESA_DUAL_BUTTON_HOLDS = {"1": "up", "2": "down"}


def _bilresa_button_direction(hass: HomeAssistant, entity_id: str) -> str | None:
    """Get the direction associated with a BILRESA dual button endpoint."""
    entity = er.async_get(hass).async_get(entity_id)
    if entity is None or entity.platform != INPUT_MATTER or not entity.device_id:
        return None
    device = dr.async_get(hass).async_get(entity.device_id)
    if device is None or not (device.model or "").casefold().startswith(
        "bilresa dual button"
    ):
        return None

    # HA's Matter event unique ID ends in endpoint, discovery key, cluster, attribute.
    parts = entity.unique_id.rsplit("-", 4)
    if len(parts) == 5 and parts[2] == "GenericSwitch":
        return _BILRESA_DUAL_BUTTON_HOLDS.get(parts[1])
    return None


def matter_gesture_name(gesture: str) -> str:
    """Describe Matter event types without changing their stored IDs."""
    names = {
        "multi_press_1": "Single press",
        "multi_press_2": "Double press",
        "multi_press_3": "Triple press",
        "single_press": "Single press",
        "initial_press": "Press",
        "short_release": "Short press release",
        "long_press": "Hold",
        "long_release": "Release after hold",
        "long_press_start": "Hold",
        "long_press_end": "Release after hold",
        "switch_latched": "Switch position changed",
    }
    if (name := names.get(gesture)) is not None:
        return name
    if (count := gesture.removeprefix("multi_press_")) != gesture and count.isdecimal():
        return f"{count} presses"
    return gesture.replace("_", " ").capitalize()


def _gesture_value(value: object) -> str | None:
    if isinstance(value, (str, bool, int, float)):
        name = str(value).strip()
        if name and name not in _UNAVAILABLE:
            return name
    return None


@dataclass(frozen=True)
class EntityInput:
    """Source entities and their selectable gestures."""

    kind: str
    entities: dict[str, list[str]]
    attribute: str | None

    @classmethod
    def from_data(cls, data: Mapping[str, Any]) -> EntityInput | None:
        """Read an entity input, or return None for an MQTT entry."""
        kind = data.get(CONF_INPUT_TYPE)
        if kind in (INPUT_ENTITY, INPUT_MATTER):
            return cls(kind, data[CONF_INPUT_ENTITIES], data.get(CONF_INPUT_ATTRIBUTE))
        return None

    def gesture_key(self, entity_id: str, gesture: str) -> str:
        """Prefix gestures with the button entity when several are configured."""
        return f"{entity_id}:{gesture}" if len(self.entities) > 1 else gesture

    def legacy_hold_actions(self, directions: Mapping[str, str]) -> dict[str, str]:
        """Expand saved per-button directions into editable gesture actions."""
        return {
            self.gesture_key(entity_id, gesture): f"hold_brightness_{direction}"
            for entity_id, direction in directions.items()
            if direction in MATTER_DIRECTIONS
            for gesture in self.entities.get(entity_id, ())
            if gesture in MATTER_HOLD_GESTURES
        }

    def profile(
        self, hass: HomeAssistant, hold_directions: Mapping[str, str] | None = None
    ) -> ControllerProfile:
        """Expose entity gestures to the same editor and runtime as MQTT."""
        defaults = _MATTER_ACTIONS if self.kind == INPUT_MATTER else _DEFAULT_ACTIONS
        mappings: dict[str, str | None] = {}
        for entity_id, gestures in self.entities.items():
            tap = (
                "short_release"
                if {"short_release", "long_press"}.issubset(gestures)
                else "initial_press"
            )
            button_direction = (
                _bilresa_button_direction(hass, entity_id)
                if self.kind == INPUT_MATTER
                else None
            )
            for gesture in gestures:
                action = defaults.get(gesture)
                if self.kind == INPUT_MATTER:
                    if gesture == tap:
                        action = "toggle"
                    elif gesture in MATTER_HOLD_GESTURES:
                        direction = (hold_directions or {}).get(entity_id)
                        if direction not in MATTER_DIRECTIONS:
                            direction = button_direction or "toggle"
                        action = f"hold_brightness_{direction}"
                    elif gesture == "multi_press_2" and button_direction is not None:
                        action = (
                            "next_light_preset"
                            if button_direction == "up"
                            else "previous_light_preset"
                        )
                mappings[self.gesture_key(entity_id, gesture)] = action
        return ControllerProfile(self.kind, {"Light": mappings})

    def changed_gesture(self, old: State, new: State) -> str | None:
        """Read a changed state, attribute, or timestamped event occurrence."""
        if new.state in _UNAVAILABLE or old.state == STATE_UNAVAILABLE:
            return None
        if new.domain == "event":
            if new.state == old.state:
                return None
            return _gesture_value(new.attributes.get("event_type"))
        if self.attribute:
            value = _gesture_value(new.attributes.get(self.attribute))
            return (
                value
                if old.state != STATE_UNKNOWN
                and value != _gesture_value(old.attributes.get(self.attribute))
                else None
            )
        if new.state != old.state and old.state != STATE_UNKNOWN:
            return _gesture_value(new.state)
        return None


def entity_gestures(
    entity_id: str,
    state: State | None,
    attribute: str | None,
    *,
    capabilities: Mapping[str, Any] | None = None,
) -> list[str]:
    """Read advertised event types, enum options, or binary states."""
    domain, _ = split_entity_id(entity_id)
    if domain == "binary_sensor" and not attribute:
        return ["on", "off"]
    attributes = state.attributes if state is not None else {}
    if domain == "event":
        values = attributes.get("event_types") or (capabilities or {}).get(
            "event_types"
        )
    elif not attribute:
        values = attributes.get("options")
    else:
        return []
    if not isinstance(values, (list, tuple)):
        return []
    return list(
        dict.fromkeys(gesture for value in values if (gesture := _gesture_value(value)))
    )
