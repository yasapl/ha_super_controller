"""Portable light presets and their representation for a target entity."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, NotRequired, TypedDict

from homeassistant.components.light import (
    ATTR_COLOR_MODE,
    ATTR_COLOR_TEMP_KELVIN,
    ATTR_MAX_COLOR_TEMP_KELVIN,
    ATTR_MIN_COLOR_TEMP_KELVIN,
    ATTR_RGB_COLOR,
    ATTR_SUPPORTED_COLOR_MODES,
    COLOR_MODES_COLOR,
    ColorMode,
)
from homeassistant.util.color import color_temperature_to_rgb


class LightPreset(TypedDict):
    """One named white or colour preset."""

    name: str
    kelvin: NotRequired[int]
    rgb: NotRequired[list[int]]


DEFAULT_LIGHT_PRESETS: tuple[LightPreset, ...] = (
    {"name": "Warm white", "kelvin": 2200},
    {"name": "Neutral white", "kelvin": 3500},
    {"name": "Cool white", "kelvin": 6500},
    {"name": "Red", "rgb": [255, 0, 0]},
    {"name": "Amber", "rgb": [255, 145, 0]},
    {"name": "Green", "rgb": [0, 255, 0]},
    {"name": "Cyan", "rgb": [0, 255, 255]},
    {"name": "Blue", "rgb": [0, 0, 255]},
    {"name": "Violet", "rgb": [153, 0, 255]},
)
PRESET_DIRECTIONS = {"next_light_preset": 1, "previous_light_preset": -1}

type PresetValue = int | tuple[int, int, int]


def target_presets(
    presets: Sequence[LightPreset], attrs: Mapping[str, Any]
) -> tuple[list[PresetValue], bool]:
    """Filter the ordered list to values that the target can render."""
    modes = set(attrs.get(ATTR_SUPPORTED_COLOR_MODES) or ())
    supports_color = bool(modes & COLOR_MODES_COLOR)
    minimum, maximum = (
        attrs.get(ATTR_MIN_COLOR_TEMP_KELVIN),
        attrs.get(ATTR_MAX_COLOR_TEMP_KELVIN),
    )
    has_temperature = (
        ColorMode.COLOR_TEMP in modes
        and type(minimum) is int
        and type(maximum) is int
        and 0 < minimum <= maximum
    )
    values: list[PresetValue] = []
    for preset in presets:
        if "kelvin" in preset:
            if has_temperature:
                values.append(max(minimum, min(maximum, preset["kelvin"])))
            elif supports_color:
                red, green, blue = color_temperature_to_rgb(preset["kelvin"])
                values.append((round(red), round(green), round(blue)))
        elif supports_color and "rgb" in preset:
            red, green, blue = preset["rgb"]
            values.append((red, green, blue))
    return list(dict.fromkeys(values)), supports_color


def current_preset(attrs: Mapping[str, Any]) -> PresetValue | None:
    """Read the white temperature or the current colour, as reported by HA."""
    kelvin = attrs.get(ATTR_COLOR_TEMP_KELVIN)
    if attrs.get(ATTR_COLOR_MODE) == ColorMode.COLOR_TEMP and type(kelvin) is int:
        return kelvin
    rgb = attrs.get(ATTR_RGB_COLOR)
    if isinstance(rgb, (list, tuple)) and len(rgb) == 3:
        return tuple(rgb)
    return kelvin if type(kelvin) is int else None


def nearest_preset(values: list[PresetValue], current: PresetValue) -> int | None:
    """Find the closest preset of the active colour mode."""
    if isinstance(current, int):
        return min(
            (
                (abs(value - current), index)
                for index, value in enumerate(values)
                if isinstance(value, int)
            ),
            default=(0, None),
        )[1]
    return min(
        (
            (
                sum(
                    (component - actual) ** 2
                    for component, actual in zip(value, current)
                ),
                index,
            )
            for index, value in enumerate(values)
            if isinstance(value, tuple)
        ),
        default=(0, None),
    )[1]
