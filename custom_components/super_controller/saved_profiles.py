"""Store portable controller mappings and bind them to a particular remote."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import Any

from homeassistant.const import CONF_DEVICE_ID
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store

from .const import (
    CONF_BUTTON_ALIASES,
    CONF_GESTURE_SEQUENCES,
    CONF_INPUT_TYPE,
    CONF_LIGHT_ACTION_MAP,
    CONF_LIGHT_PRESETS,
    CONF_MATTER_HOLD_DIRECTIONS,
    CONF_PROFILE,
    DOMAIN,
    INPUT_ENTITY,
    INPUT_MATTER,
)
from .entity_input import EntityInput
from .light_presets import LightPreset
from .profiles import DEFAULT_PROFILE, ControllerProfile

_PRESET_LISTS = "light_preset_lists"
_STORAGE_KEY = f"{DOMAIN}.controller_profiles"
type ProfileData = dict[str, Any]


def model_key(hass: HomeAssistant, data: Mapping[str, Any]) -> str | None:
    """Identify a model without tying a profile to an individual device."""
    kind = data.get(CONF_INPUT_TYPE, "z2m")
    if kind == INPUT_ENTITY:
        return None
    if kind != INPUT_MATTER:
        return f"{kind}:{data.get(CONF_PROFILE, DEFAULT_PROFILE)}"

    source = EntityInput.from_data(data)
    if source is None or not source.entities:
        return None
    registry = er.async_get(hass)
    device_ids = {
        entry.device_id
        for entity in source.entities
        if (entry := registry.async_get(entity)) is not None
    }
    device_id = data.get(CONF_DEVICE_ID) or next(iter(device_ids), None)
    if not device_id or device_ids != {device_id}:
        return None
    device = dr.async_get(hass).async_get(device_id)
    if device is None or not (model := device.model_id or device.model):
        return None
    return f"{kind}:{(device.manufacturer or '').casefold()}:{model.casefold()}"


def button_keys(hass: HomeAssistant, data: Mapping[str, Any]) -> dict[str, str]:
    """Get Matter button keys without the device-specific unique ID prefix."""
    source = EntityInput.from_data(data)
    if source is None or source.kind != INPUT_MATTER:
        return {}
    registry = er.async_get(hass)
    keys = {}
    for entity_id in source.entities:
        entry = registry.async_get(entity_id)
        if entry is not None:
            parts = entry.unique_id.rsplit("-", 4)
            if len(parts) == 5 and parts[1].isdecimal():
                keys[entity_id] = "-".join(parts[1:])
    return keys


def gesture_keys(
    hass: HomeAssistant, data: Mapping[str, Any], profile: ControllerProfile
) -> dict[str, str]:
    """Map gestures to keys that mean the same thing on a second remote."""
    source = EntityInput.from_data(data)
    if source is None or source.kind != INPUT_MATTER:
        return {gesture: gesture for gesture in profile.gestures}
    return {
        source.gesture_key(entity_id, gesture): f"{key}:{gesture}"
        for entity_id, key in button_keys(hass, data).items()
        for gesture in source.entities[entity_id]
    }


def translate(
    settings: Mapping[str, Any], gestures: Mapping[str, str], buttons: Mapping[str, str]
) -> ProfileData | None:
    """Translate a whole profile, or reject it if a mapped input is missing."""
    try:
        return {
            **(
                {CONF_LIGHT_PRESETS: settings[CONF_LIGHT_PRESETS]}
                if CONF_LIGHT_PRESETS in settings
                else {}
            ),
            CONF_LIGHT_ACTION_MAP: {
                gestures[gesture]: action
                for gesture, action in settings.get(CONF_LIGHT_ACTION_MAP, {}).items()
            },
            CONF_GESTURE_SEQUENCES: [
                {
                    **sequence,
                    "steps": [
                        {**step, "gesture": gestures[step["gesture"]]}
                        for step in sequence["steps"]
                    ],
                }
                for sequence in settings.get(CONF_GESTURE_SEQUENCES, [])
            ],
            CONF_BUTTON_ALIASES: {
                buttons[button]: alias
                for button, alias in settings.get(CONF_BUTTON_ALIASES, {}).items()
            },
            CONF_MATTER_HOLD_DIRECTIONS: {
                buttons[button]: direction
                for button, direction in settings.get(
                    CONF_MATTER_HOLD_DIRECTIONS, {}
                ).items()
            },
        }
    except KeyError:
        return None


class SavedProfiles:
    """Share saved profiles across config flows and serialize writes."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._store: Store[dict[str, Any]] = Store(hass, 1, _STORAGE_KEY)
        self._lock = asyncio.Lock()

    @classmethod
    def for_hass(cls, hass: HomeAssistant) -> SavedProfiles:
        if (profiles := hass.data.get(_STORAGE_KEY)) is None:
            profiles = hass.data[_STORAGE_KEY] = cls(hass)
        return profiles

    async def async_read(self, model: str) -> ProfileData:
        return (await self._store.async_load() or {}).get(model, {})

    async def async_preset_lists(self) -> dict[str, list[LightPreset]]:
        """Load named preset lists shared across controller models."""
        return (await self._store.async_load() or {}).get(_PRESET_LISTS, {})

    async def async_save_preset_list(
        self, name: str, presets: list[LightPreset]
    ) -> None:
        """Save a reusable snapshot without editing other controllers."""
        async with self._lock:
            data = await self._store.async_load() or {}
            lists = {**data.get(_PRESET_LISTS, {}), name: presets}
            await self._store.async_save({**data, _PRESET_LISTS: lists})

    async def async_save(
        self, model: str, name: str, profile: ProfileData, *, default: bool
    ) -> None:
        async with self._lock:
            data = await self._store.async_load() or {}
            saved = dict(data.get(model, {}))
            saved["profiles"] = {**saved.get("profiles", {}), name: profile}
            if default:
                saved["default"] = name
            elif saved.get("default") == name:
                saved.pop("default")
            await self._store.async_save({**data, model: saved})


async def async_default_options(
    hass: HomeAssistant, data: Mapping[str, Any], profile: ControllerProfile
) -> ProfileData | None:
    """Use a compatible model default when creating a remote."""
    if (model := model_key(hass, data)) is None:
        return None
    saved = await SavedProfiles.for_hass(hass).async_read(model)
    if (preset := saved.get("profiles", {}).get(saved.get("default"))) is None:
        return None
    return bind_profile(hass, data, profile, preset)


def bind_profile(
    hass: HomeAssistant,
    data: Mapping[str, Any],
    profile: ControllerProfile,
    settings: Mapping[str, Any],
) -> ProfileData | None:
    """Bind the saved profile to the selected remote's inputs."""
    return translate(
        settings,
        {key: gesture for gesture, key in gesture_keys(hass, data, profile).items()},
        {key: button for button, key in button_keys(hass, data).items()},
    )
