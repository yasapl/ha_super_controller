"""ControllerX profile definitions and lookup."""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import cache, cached_property
from pathlib import Path

DEFAULT_PROFILE = "E2201"


@dataclass(frozen=True)
class ControllerProfile:
    """The actions published by one model and their ControllerX mappings."""

    name: str
    mappings: dict[str, dict[str, str | None]]

    @cached_property
    def gestures(self) -> frozenset[str]:
        """Get the union of recognized gestures across target types."""
        return frozenset(
            gesture for actions in self.mappings.values() for gesture in actions
        )

    def actions_for(self, gesture: str) -> dict[str, str]:
        """Get the upstream actions for each target type."""
        return {
            target: mapped
            for target, actions in self.mappings.items()
            if (mapped := actions.get(gesture)) is not None
        }


@cache
def load_profiles(integration: str = "z2m") -> dict[str, ControllerProfile]:
    """Load and cache the bundled catalog from a worker thread."""
    filename = (
        "controllerx_zha_profiles.json"
        if integration == "zha"
        else "controllerx_profiles.json"
    )
    path = Path(__file__).with_name(filename)
    catalog = json.loads(path.read_text(encoding="utf-8"))
    return {
        model: ControllerProfile(**profile)
        for model, profile in catalog["profiles"].items()
    }
