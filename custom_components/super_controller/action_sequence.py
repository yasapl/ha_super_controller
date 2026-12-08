"""Validation and execution of Home Assistant gesture action sequences."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.script import async_validate_actions_config


async def async_validate_sequence(
    hass: HomeAssistant, sequence: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Validate a copy so config entry data stays JSON-serializable."""
    return await async_validate_actions_config(
        hass, cv.SCRIPT_SCHEMA(deepcopy(sequence))
    )
