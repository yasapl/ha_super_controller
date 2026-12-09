"""Extract ControllerX gesture IDs from Home Assistant ZHA events."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

ZHA_EVENT = "zha_event"

_COMMAND_ONLY = {
    "E1812",
    "HueDimmer",
    "Philips929002398602",
    "Philips929003017102",
    "SNZB01",
    "TerncyPP01",
    "TerncySD01",
    "WXCJKG12LM",
    "WXCJKG13LM",
    "WXKG02LM",
    "WXKG07LM",
    "WXKG11LMRemote",
}
_DIRECTIONS = {0: "up", 1: "down"}


def zha_gesture(model: str, data: Mapping[str, Any]) -> str | None:
    """Match ControllerX's standard decoder and its model-specific variants."""
    command = data.get("command")
    if not isinstance(command, str) or not command:
        return None

    raw_args = data.get("args")
    args = raw_args.get("args") if isinstance(raw_args, dict) else raw_args
    positional = args if isinstance(args, (list, tuple)) else ()
    first = positional[0] if positional else None
    direction = (
        _DIRECTIONS.get(first)
        if isinstance(first, int) and not isinstance(first, bool)
        else None
    )
    endpoint = data.get("endpoint_id", 1)

    if model in _COMMAND_ONLY:
        return command
    if model == "WXKG01LM":
        click = raw_args.get("click_type") if isinstance(raw_args, dict) else None
        return click if isinstance(click, str) else command
    if model == "WXKG11LMSensorSwitch":
        if not isinstance(raw_args, dict) or raw_args.get("attribute_id") != 0x8000:
            return None
        clicks = raw_args.get("value")
        if (
            isinstance(clicks, int)
            and not isinstance(clicks, bool)
            and 1 <= clicks <= 4
        ):
            return ("single", "double", "triple", "quadruple")[clicks - 1]
        return None
    if model == "MFKZQ01LM" and command == "flip":
        degrees = raw_args.get("flip_degrees") if isinstance(raw_args, dict) else None
        return (
            f"flip{degrees}"
            if isinstance(degrees, int) and not isinstance(degrees, bool)
            else None
        )
    if model == "MFKZQ01LM":
        return command
    if model == "TuYaERS10TZBVKAA":
        return "step_brightness" if command == "step" else command
    if model == "ZB5122":
        if command == "move_with_on_off":
            return f"hold_brightness_{direction}" if direction else None
        if command == "move_hue" and tuple(positional) == (0, 0):
            return "stop_move_hue"
        return command

    if model in {"Legrand600083", "Legrand600088", "AUA1ZBR2GW", "MLI404002"}:
        if model == "AUA1ZBR2GW":
            if command in {"on", "off"}:
                command = "toggle"
            if command in {"step", "step_color_temp"} and first == 3:
                direction = "up"
        directional = {
            "AUA1ZBR2GW": {"step", "step_color_temp"},
            "MLI404002": {"move", "step"},
        }.get(model, {"move"})
        if command in directional:
            if direction is None:
                return None
            command = f"{command}_{direction}"
        return command if model == "MLI404002" else f"{endpoint}_{command}"

    if model == "OsramAC025XX00NJ":
        return f"{endpoint}_{command}"
    if model in {"E1743", "E2201"}:
        # The dimming command's rate can vary with the remote firmware.
        if command == "move_with_on_off" and direction == "up":
            return "move_with_on_off_0_83"
        if command == "move" and direction == "down":
            return "move_1_83_0_0"
    if model in {"TS0042", "TS0043"}:
        command = f"{endpoint}_{command}"
        if isinstance(raw_args, dict):
            return command + (str(raw_args) if raw_args else "")
    elif command in {"stop", "release"}:
        positional = ()
    if positional:
        command = "_".join([command, *map(str, positional)])
    if model == "E2123" and endpoint != 1:
        return f"{endpoint}_{command}"
    return command
