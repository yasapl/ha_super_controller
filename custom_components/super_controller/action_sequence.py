"""Validation and execution of Home Assistant gesture action sequences."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.script import async_validate_actions_config


def normalize_matter_targets(sequence: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Use the visual action editor's target format for older Matter actions."""
    result = deepcopy(sequence)

    def visit(step: Any) -> None:
        if isinstance(step, list):
            for item in step:
                visit(item)
        elif isinstance(step, dict):
            action = step.get("action", step.get("service"))
            data = step.get("data")
            if (
                action in ("matter_level.move", "matter_level.stop")
                and not step.get("target")
                and isinstance(data, dict)
                and isinstance(entity_ids := data.get("entity_id"), (str, list))
                and entity_ids
            ):
                step["target"] = {"entity_id": data.pop("entity_id")}
                if not data:
                    step.pop("data")
            for key in (
                "parallel",
                "sequence",
                "then",
                "else",
                "default",
                "choose",
                "repeat",
            ):
                if key in step:
                    visit(step[key])

    visit(result)
    return result


async def async_validate_sequence(
    hass: HomeAssistant, sequence: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Validate a copy so config entry data stays JSON-serializable."""
    return await async_validate_actions_config(
        hass, cv.SCRIPT_SCHEMA(deepcopy(sequence))
    )
