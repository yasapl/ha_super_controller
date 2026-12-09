"""Map Home Assistant entity updates to controller gestures."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import State, split_entity_id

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
    "long_press": "hold_brightness_toggle",
    "long_release": "release",
    "switch_latched": "toggle",
}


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

    def profile(self) -> ControllerProfile:
        """Expose entity gestures to the same editor and runtime as MQTT."""
        defaults = _MATTER_ACTIONS if self.kind == INPUT_MATTER else _DEFAULT_ACTIONS
        mappings: dict[str, str | None] = {}
        for entity_id, gestures in self.entities.items():
            tap = (
                "short_release"
                if {"short_release", "long_press"}.issubset(gestures)
                else "initial_press"
            )
            for gesture in gestures:
                mappings[self.gesture_key(entity_id, gesture)] = (
                    "toggle"
                    if self.kind == INPUT_MATTER and gesture == tap
                    else defaults.get(gesture)
                )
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
    entity_id: str, state: State | None, attribute: str | None
) -> list[str]:
    """Read advertised event types, enum options, or binary states."""
    domain, _ = split_entity_id(entity_id)
    if domain == "binary_sensor" and not attribute:
        return ["on", "off"]
    if state is None:
        return []
    if domain == "event":
        values = state.attributes.get("event_types")
    elif not attribute:
        values = state.attributes.get("options")
    else:
        return []
    if not isinstance(values, (list, tuple)):
        return []
    return list(
        dict.fromkeys(gesture for value in values if (gesture := _gesture_value(value)))
    )
