"""Route controller gestures to Home Assistant and native light commands."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from types import ModuleType
from typing import TYPE_CHECKING, Any

from homeassistant.components.light import (
    ATTR_COLOR_TEMP_KELVIN,
    ATTR_MAX_COLOR_TEMP_KELVIN,
    ATTR_MIN_COLOR_TEMP_KELVIN,
)
from homeassistant.core import (
    Context,
    Event,
    EventStateChangedData,
    HomeAssistant,
    callback,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.script import SCRIPT_MODE_RESTART, Script

from .const import DOMAIN, EVENT_ACTION, INPUT_ZHA, MATTER_LEVEL, RODRET_DOUBLE_ACTIONS
from .entity_input import EntityInput
from .gesture_sequence import GestureSequence, GestureSequenceMatcher
from .light_presets import (
    DEFAULT_LIGHT_PRESETS,
    PRESET_DIRECTIONS,
    LightPreset,
    PresetValue,
    current_preset,
    nearest_preset,
    target_presets,
)
from .profiles import DEFAULT_PROFILE, ControllerProfile
from .zha_input import ZHA_EVENT, zha_gesture
from .zigbee_light import SERVICE_ZIGBEE_MOVE, SERVICE_ZIGBEE_STOP, async_publish_light

if TYPE_CHECKING:
    from homeassistant.components.mqtt import ReceiveMessage

_LOGGER = logging.getLogger(__name__)

_LIGHT_COMMANDS: dict[str, tuple[str, dict[str, str | int]]] = {
    "on": ("turn_on", {}),
    "off": ("turn_off", {}),
    "toggle": ("toggle", {}),
    "click_brightness_up": ("turn_on", {"brightness_step_pct": 10}),
    "click_brightness_down": ("turn_on", {"brightness_step_pct": -10}),
    "on_full_brightness": ("turn_on", {"brightness": 255}),
    "on_min_brightness": ("turn_on", {"brightness": 1}),
    "set_half_brightness": ("turn_on", {"brightness_pct": 50}),
}
_HOLDS = {"hold_brightness_up": "up", "hold_brightness_down": "down"}
_BRIGHTNESS_HOLD_ACTIONS = {*_HOLDS, "hold_brightness_toggle"}
_COLOR_HOLDS = {"hold_colortemp_up": "up", "hold_colortemp_down": "down"}
_COLOR_STEPS = {"click_colortemp_up": 25, "click_colortemp_down": -25}
_COLOR_PRESETS = {"on_full_color_temp": "warmest", "on_min_color_temp": "coolest"}
_MQTT_POWER = {"turn_on": "ON", "turn_off": "OFF", "toggle": "TOGGLE"}
_STOP_RETRY_DELAY = 1
_HA_STEP_INTERVAL = 0.25


_NATIVE_ACTIONS = {
    f"{DOMAIN}.{SERVICE_ZIGBEE_MOVE}",
    f"{DOMAIN}.{SERVICE_ZIGBEE_STOP}",
    f"{MATTER_LEVEL}.move",
    f"{MATTER_LEVEL}.stop",
}


def _is_native_sequence(actions: list[dict[str, Any]]) -> bool:
    """Identify native transport sequences that must stay in gesture order."""
    for action in actions:
        if "parallel" in action:
            if not all(
                _is_native_sequence(branch["sequence"]) for branch in action["parallel"]
            ):
                return False
        elif (service := action.get("action", action.get("service"))) is not None:
            if not isinstance(service, str) or service not in _NATIVE_ACTIONS:
                return False
        else:
            return False
    return True


@dataclass
class ActiveHold:
    """Identify a hold even if a newer one starts before its timer runs."""

    remote_id: str
    direction: str
    attribute: str
    timer: asyncio.TimerHandle | None = None
    step_timer: asyncio.TimerHandle | None = None


class LightTarget:
    """Coordinate multiple remotes addressing the same light."""

    def __init__(
        self,
        hass: HomeAssistant,
        *,
        entity_id: str | None,
        command_topic: str | None,
        use_ha_steps: bool = False,
    ) -> None:
        self.hass = hass
        self.entity_id = entity_id
        self.command_topic = command_topic
        self.use_ha_steps = use_ha_steps
        self.address = command_topic or entity_id
        self.lock = asyncio.Lock()
        self._hold: ActiveHold | None = None
        self._preset_cursor: (
            tuple[list[PresetValue], PresetValue | None, int] | None
        ) = None

    async def async_handle(
        self, remote: RemoteController, action: str, payload: dict[str, Any]
    ) -> None:
        """Serialize gestures and timeout callbacks for this light."""
        async with self.lock:
            if remote.closed:
                return

            if action == "release":
                await self._async_release(remote.entry_id)
            elif action in PRESET_DIRECTIONS:
                await self._async_cycle_light_presets(remote, PRESET_DIRECTIONS[action])
            elif action in _HOLDS:
                await self._async_move(remote, _HOLDS[action])
            elif self.command_topic and action in _COLOR_HOLDS:
                await self._async_move(remote, _COLOR_HOLDS[action], "color_temp")
            elif action == "brightness_from_controller_angle":
                angle = payload.get("action_rotation_angle")
                if type(angle) in (int, float) and angle:
                    await self._async_move(remote, "up" if angle > 0 else "down")
            elif action == "hold_brightness_toggle":
                await self._async_alternating_move(remote, "brightness")
            elif self.command_topic and action == "hold_colortemp_toggle":
                await self._async_alternating_move(remote, "color_temp")
            elif (
                command := self._light_command(action, payload)
            ) is not None and await self._async_stop():
                service, data = command
                self._preset_cursor = None
                await self._async_light_command(service, data)

    async def _async_cycle_light_presets(
        self, remote: RemoteController, direction: int
    ) -> None:
        """Apply one preset while preserving progress between state updates."""
        if (
            self.entity_id is None
            or (state := self.hass.states.get(self.entity_id)) is None
        ):
            return
        values, wrap = target_presets(remote.light_presets, state.attributes)
        if not values:
            return

        current = current_preset(state.attributes)
        cursor = self._preset_cursor
        if cursor is not None and (values, current) == cursor[:2]:
            index = cursor[2]
        else:
            index = nearest_preset(values, current) if current is not None else None
        if index is None:
            index = 0 if direction > 0 else len(values) - 1
        else:
            index += direction
            index = index % len(values) if wrap else min(len(values) - 1, max(0, index))

        value = values[index]
        key = ATTR_COLOR_TEMP_KELVIN if isinstance(value, int) else "rgb_color"
        if await self._async_stop() and await self._async_light_command(
            "turn_on", {key: value}
        ):
            self._preset_cursor = (values, current, index)

    def _light_command(
        self, action: str, payload: dict[str, Any]
    ) -> tuple[str, dict[str, str | int]] | None:
        if action in _COLOR_STEPS or action in _COLOR_PRESETS:
            return self._color_temperature_command(action)
        if self.command_topic and action == "colortemp_from_controller":
            value = payload.get("action_color_temperature")
            if type(value) is int and 1 <= value <= 65279:
                return "turn_on", {"color_temp": value}
            return None
        if action == "brightness_from_controller_level":
            level = payload.get("action_level")
            if type(level) is int and 0 <= level <= 254:
                return "turn_on", {"brightness": round(level * 255 / 254)}
            return None
        return _LIGHT_COMMANDS.get(action)

    def _color_temperature_command(
        self, action: str
    ) -> tuple[str, dict[str, str | int]] | None:
        preset = _COLOR_PRESETS.get(action)
        if self.command_topic:
            if preset:
                return "turn_on", {"color_temp": preset}
            return "turn_on", {"color_temp_step": _COLOR_STEPS[action]}

        assert self.entity_id is not None
        state = self.hass.states.get(self.entity_id)
        if state is None:
            return None
        attrs = state.attributes
        warmest = attrs.get(ATTR_MIN_COLOR_TEMP_KELVIN)
        coolest = attrs.get(ATTR_MAX_COLOR_TEMP_KELVIN)
        if not (
            type(warmest) is int and type(coolest) is int and 0 < warmest <= coolest
        ):
            return None
        if preset:
            kelvin = warmest if preset == "warmest" else coolest
        else:
            current = attrs.get(ATTR_COLOR_TEMP_KELVIN)
            if type(current) is not int or current <= 0:
                current = (warmest + coolest) / 2
            current = min(coolest, max(warmest, current))
            # Zigbee2MQTT steps in mireds. Preserve the same direction in Kelvin.
            mireds = 1_000_000 / current + _COLOR_STEPS[action]
            mireds = min(1_000_000 / warmest, max(1_000_000 / coolest, mireds))
            kelvin = round(1_000_000 / mireds)
        return "turn_on", {ATTR_COLOR_TEMP_KELVIN: kelvin}

    async def async_disconnect(self, remote_id: str) -> None:
        """Stop a hold owned by a remote being unloaded."""
        async with self.lock:
            await self._async_release(remote_id)

    async def _async_release(self, remote_id: str) -> None:
        if self._hold is not None and self._hold.remote_id == remote_id:
            await self._async_stop()

    async def _async_alternating_move(
        self, remote: RemoteController, attribute: str
    ) -> None:
        hold = self._hold
        if (
            hold is not None
            and hold.remote_id == remote.entry_id
            and hold.attribute == attribute
        ):
            return

        key = (self, attribute)
        direction = remote.next_direction.get(key, "up")
        if await self._async_move(remote, direction, attribute):
            remote.next_direction[key] = "down" if direction == "up" else "up"

    async def _async_move(
        self, remote: RemoteController, direction: str, attribute: str = "brightness"
    ) -> bool:
        hold = self._hold
        if (
            hold is not None
            and hold.remote_id == remote.entry_id
            and hold.direction == direction
            and hold.attribute == attribute
            and hold.timer is not None
        ):
            return True
        if not await self._async_stop():
            return False

        hold = self._hold = ActiveHold(remote.entry_id, direction, attribute)
        self._schedule_stop(hold, remote.max_hold)
        try:
            if self.command_topic:
                await self._async_publish(
                    {
                        f"{attribute}_move": remote.rate
                        if direction == "up"
                        else -remote.rate
                    }
                )
            elif self.use_ha_steps:
                step = max(1, round(remote.rate * _HA_STEP_INTERVAL))
                if direction == "down":
                    step = -step
                await self._async_send_hold_step(hold, step)
            else:
                await self.hass.services.async_call(
                    MATTER_LEVEL,
                    "move",
                    {
                        "entity_id": self.entity_id,
                        "direction": direction,
                        "rate": remote.rate,
                    },
                    blocking=True,
                )
        except (HomeAssistantError, TimeoutError) as err:
            _LOGGER.error("Move failed for %s: %s", self.address, err)
            # A device may have received Move even when its reply is lost.
            await self._async_stop()
            return False
        return True

    async def _async_stop(self) -> bool:
        hold = self._hold
        if hold is None:
            return True

        try:
            if self.command_topic:
                await self._async_publish({f"{hold.attribute}_move": "stop"})
            elif not self.use_ha_steps:
                await self.hass.services.async_call(
                    MATTER_LEVEL, "stop", {"entity_id": self.entity_id}, blocking=True
                )
        except (HomeAssistantError, TimeoutError) as err:
            _LOGGER.warning("Stop failed for %s: %s", self.address, err)
            return False

        if hold.timer is not None:
            hold.timer.cancel()
        if hold.step_timer is not None:
            hold.step_timer.cancel()
        self._hold = None
        return True

    async def _async_send_hold_step(self, hold: ActiveHold, step: int) -> None:
        await self.hass.services.async_call(
            "light",
            "turn_on",
            {"entity_id": self.entity_id, "brightness_step": step},
            blocking=True,
        )

        @callback
        def elapsed() -> None:
            self.hass.async_create_task(
                self._async_continue_hold(hold, step),
                f"Super Controller brightness step for {self.address}",
            )

        hold.step_timer = self.hass.loop.call_later(_HA_STEP_INTERVAL, elapsed)

    async def _async_continue_hold(self, hold: ActiveHold, step: int) -> None:
        async with self.lock:
            if self._hold is not hold:
                return
            try:
                await self._async_send_hold_step(hold, step)
            except (HomeAssistantError, TimeoutError) as err:
                _LOGGER.warning("Brightness step failed for %s: %s", self.address, err)
                await self._async_stop()

    @callback
    def _schedule_stop(
        self, hold: ActiveHold, delay: int, *, retry: bool = True
    ) -> None:
        @callback
        def elapsed() -> None:
            self.hass.async_create_task(
                self._async_stop_if_current(hold, retry),
                f"Super Controller hold timeout for {self.address}",
            )

        hold.timer = self.hass.loop.call_later(delay, elapsed)

    async def _async_stop_if_current(self, hold: ActiveHold, retry: bool) -> None:
        async with self.lock:
            if self._hold is not hold:
                return

            hold.timer = None
            if not await self._async_stop() and retry:
                self._schedule_stop(hold, _STOP_RETRY_DELAY, retry=False)

    async def _async_light_command(self, service: str, data: dict[str, Any]) -> bool:
        try:
            if self.command_topic:
                await self._async_publish(self._z2m_light_command(service, data))
            else:
                await self.hass.services.async_call(
                    "light",
                    service,
                    {"entity_id": self.entity_id, **data},
                    blocking=True,
                )
        except (HomeAssistantError, TimeoutError) as err:
            _LOGGER.warning("light.%s failed for %s: %s", service, self.address, err)
            return False
        return True

    @staticmethod
    def _z2m_light_command(
        service: str, data: dict[str, str | int]
    ) -> dict[str, str | int]:
        if isinstance(step_pct := data.get("brightness_step_pct"), int):
            return {"brightness_step": round(step_pct * 254 / 100)}
        if isinstance(brightness_pct := data.get("brightness_pct"), int):
            return {
                "state": "ON",
                "brightness": round(brightness_pct * 254 / 100),
            }
        if isinstance(brightness := data.get("brightness"), int):
            return {"state": "ON", "brightness": round(brightness * 254 / 255)}
        if "color_temp_step" in data:
            return {"color_temp_step": data["color_temp_step"]}
        return {"state": _MQTT_POWER[service], **data}

    async def _async_publish(self, payload: dict[str, str | int]) -> None:
        assert self.command_topic is not None
        await async_publish_light(self.hass, self.command_topic, payload)


@dataclass
class ClickBurst:
    """Pending clicks and counts whose timing constraints still match."""

    windows: dict[int, float]
    last_click: float
    timeout: float
    count: int = 0
    payload: dict[str, Any] | None = None
    match: tuple[int, dict[str, Any]] | None = None
    timer: asyncio.TimerHandle | None = None


def multi_click_gesture(gesture: str, count: int, legacy: bool) -> str:
    """Keep the original double-click IDs for existing button mappings."""
    if legacy and count == 2 and gesture in RODRET_DOUBLE_ACTIONS:
        return RODRET_DOUBLE_ACTIONS[gesture]
    return f"{gesture}${count}"


class RemoteController:
    """A controller input subscription and its configured mappings."""

    def __init__(
        self,
        *,
        hass: HomeAssistant,
        entry_id: str,
        topic: str | None,
        model: str,
        profile: ControllerProfile,
        target: LightTarget | None,
        hold_targets: tuple[LightTarget, ...],
        rate: int,
        max_hold: int,
        multi_click_window: int,
        gesture_actions: dict[str, list[dict[str, Any]] | None],
        source: EntityInput | None = None,
        zha_device_id: str | None = None,
        multi_click_actions: dict[str, dict[str, int | None]] | None = None,
        light_action_map: dict[str, str | None] | None = None,
        gesture_sequences: list[GestureSequence] | None = None,
        light_presets: list[LightPreset] | None = None,
    ) -> None:
        self.hass = hass
        self.entry_id = entry_id
        self.topic = topic
        self.source = source
        self.zha_device_id = zha_device_id
        self.model = model
        self.profile = profile
        self._light_action_map = light_action_map or {}
        self.light_presets = (
            tuple(light_presets) if light_presets is not None else DEFAULT_LIGHT_PRESETS
        )
        self._sequence_matcher = (
            GestureSequenceMatcher(gesture_sequences) if gesture_sequences else None
        )
        self.target = target
        self.hold_targets = hold_targets
        self._stop_targets = tuple(
            dict.fromkeys(
                (target, *hold_targets) if target is not None else hold_targets
            )
        )
        self.rate = rate
        self.max_hold = max_hold
        self.double_press_seconds = multi_click_window / 1000
        self.closed = False
        self.next_direction: dict[tuple[LightTarget, str], str] = {}
        self._last_tap: tuple[str, float] | None = None
        self._gesture_scripts = {
            gesture: (
                Script(
                    hass,
                    sequence,
                    f"Super Controller {topic or entry_id}: {gesture}",
                    DOMAIN,
                    script_mode=SCRIPT_MODE_RESTART,
                )
                if sequence is not None
                else None
            )
            for gesture, sequence in gesture_actions.items()
        }
        self._legacy_double_press = topic is not None and model == DEFAULT_PROFILE
        self._multi_click_windows: dict[str, dict[int, float]] = {}
        self._click_bursts: dict[str, ClickBurst] = {}
        for gesture, counts in (multi_click_actions or {}).items():
            windows = {
                int(count): (window or multi_click_window) / 1000
                for count, window in counts.items()
                if self._gesture_scripts.get(
                    multi_click_gesture(gesture, int(count), self._legacy_double_press)
                )
                is not None
            }
            if windows:
                self._multi_click_windows[gesture] = windows
        if self._legacy_double_press:
            for gesture, action in RODRET_DOUBLE_ACTIONS.items():
                if self._gesture_scripts.get(action) is not None:
                    self._multi_click_windows.setdefault(gesture, {}).setdefault(
                        2, self.double_press_seconds
                    )
        self._native_gestures = {
            gesture
            for gesture, sequence in gesture_actions.items()
            if sequence and _is_native_sequence(sequence)
        }
        self._native_action_lock = asyncio.Lock()
        self._unsubscribe: Callable[[], None] | None = None

    async def async_subscribe(self, mqtt: ModuleType | None) -> None:
        """Subscribe to the configured controller input."""
        if self.source is not None:
            self._unsubscribe = async_track_state_change_event(
                self.hass, self.source.entities, self.async_entity_update
            )
        elif self.zha_device_id is not None:
            self._unsubscribe = self.hass.bus.async_listen(
                ZHA_EVENT, self.async_zha_event, event_filter=self._is_zha_device_event
            )
        elif self.topic is not None and mqtt is not None:
            self._unsubscribe = await mqtt.async_subscribe(
                self.hass, self.topic, self.async_message
            )

    @callback
    def _is_zha_device_event(self, data: dict[str, Any]) -> bool:
        return data.get("device_id") == self.zha_device_id

    async def async_zha_event(self, event: Event) -> None:
        """Dispatch a ZHA gesture for the selected device."""
        if not self.closed and (gesture := zha_gesture(self.model, event.data)):
            await self._async_handle_gesture(gesture, event.data)

    async def async_entity_update(self, event: Event[EventStateChangedData]) -> None:
        """Dispatch a gesture from a state change on a selected entity."""
        source = self.source
        old, new = event.data["old_state"], event.data["new_state"]
        if self.closed or source is None or old is None or new is None:
            return
        if (gesture := source.changed_gesture(old, new)) is None:
            return
        entity_id = event.data["entity_id"]
        await self._async_handle_gesture(
            source.gesture_key(entity_id, gesture),
            {
                "entity_id": entity_id,
                "action": gesture,
                "state": new.state,
                "previous_state": old.state,
                "attributes": dict(new.attributes),
            },
        )

    async def async_message(self, message: ReceiveMessage) -> None:
        """Ignore retained state and route actions from the selected profile."""
        if self.closed or message.retain:
            return
        try:
            payload = json.loads(message.payload)
        except (ValueError, TypeError):
            return
        if not isinstance(payload, dict):
            return

        if isinstance(gesture := payload.get("action"), str):
            await self._async_handle_gesture(gesture, payload)

    async def _async_handle_gesture(
        self, gesture: str, payload: dict[str, Any]
    ) -> None:
        if gesture not in self.profile.gestures:
            return

        actions = self._actions_for(gesture)
        if gesture not in self._multi_click_windows:
            self._fire_action(gesture, actions, payload)
        if self._sequence_matcher is not None:
            consumed, matched = self._sequence_matcher.advance(
                gesture, int(self.hass.loop.time() * 1000)
            )
            if consumed:
                if gesture in self._multi_click_windows:
                    self._fire_action(gesture, actions, payload)
                # A sequence must never swallow the stop for an active hold.
                if self._is_release(gesture, actions):
                    await self._async_stop_owned_holds()
                if matched is not None and not self.closed:
                    self._fire_action(
                        f"sequence:{matched['name']}",
                        {"Light": matched["action"]},
                        payload,
                    )
                    if self.target is not None:
                        await self.target.async_handle(self, matched["action"], payload)
                return
        if gesture in self._multi_click_windows:
            dispatch = self._collect_click(gesture, payload)
        elif self._legacy_double_press:
            dispatch = self._rodret_gestures(gesture, payload)
        else:
            dispatch = [(gesture, payload)]
        for action, action_payload in dispatch:
            await self._async_execute(action, action_payload)

    async def _async_execute(self, gesture: str, payload: dict[str, Any]) -> None:
        if self.closed:
            return

        actions = self._actions_for(gesture)
        action = self._light_action(gesture, actions, self.target)
        is_release = self._is_release(gesture, actions)
        if is_release:
            # Release must stop movement even if the gesture is overridden.
            await self._async_stop_owned_holds()

        if gesture in self._gesture_scripts:
            if (
                script := self._gesture_scripts[gesture]
            ) is not None and not self.closed:
                self.hass.async_create_background_task(
                    self._async_run_script(script, gesture, actions, payload),
                    script.name,
                )
            return

        if is_release and (
            gesture not in self._light_action_map or action in (None, "release")
        ):
            return

        holds = [
            target.async_handle(self, hold, payload)
            for target in self.hold_targets
            if (hold := self._light_action(gesture, actions, target)) is not None
            and hold in _BRIGHTNESS_HOLD_ACTIONS
        ]
        if holds:
            await asyncio.gather(*holds)
        elif self.target is not None and action is not None:
            await self.target.async_handle(self, action, payload)

    def _actions_for(self, gesture: str) -> dict[str, str]:
        actions = self.profile.actions_for(gesture)
        if gesture in self._light_action_map:
            actions.pop("Light", None)
            actions.pop("Zigbee2MQTT Light", None)
            if (action := self._light_action_map[gesture]) is not None:
                actions["Light"] = action
        return actions

    def _is_release(self, gesture: str, actions: dict[str, str]) -> bool:
        action = self._light_action(gesture, actions, self.target)
        if gesture not in self._light_action_map:
            return action == "release" or (
                bool(self.hold_targets)
                and "release"
                in (actions.get("Light"), actions.get("Zigbee2MQTT Light"))
            )
        original = self.profile.actions_for(gesture)
        return "release" in (
            action,
            original.get("Light"),
            original.get("Zigbee2MQTT Light"),
        )

    def _light_action(
        self, gesture: str, actions: dict[str, str], target: LightTarget | None
    ) -> str | None:
        # This remote publishes discrete step events on short presses.
        if gesture in self._light_action_map:
            return actions.get("Light")
        if self.model == "AdeoHRC99CZC045" and gesture in (
            "brightness_step_up",
            "brightness_step_down",
        ):
            return f"click_brightness_{gesture.rsplit('_', 1)[1]}"
        if target is not None and target.command_topic:
            return actions.get("Zigbee2MQTT Light") or actions.get("Light")
        return actions.get("Light") or actions.get("Zigbee2MQTT Light")

    async def _async_stop_owned_holds(self) -> None:
        await asyncio.gather(
            *(target.async_disconnect(self.entry_id) for target in self._stop_targets)
        )

    async def _async_run_script(
        self,
        script: Script,
        gesture: str,
        actions: dict[str, str],
        payload: dict[str, Any],
    ) -> None:
        variables = {
            "controller": self._action_data(gesture, actions, payload),
            "target_entity_id": self.target.entity_id if self.target else None,
            "target_command_topic": self.target.command_topic if self.target else None,
        }
        try:
            if gesture in self._native_gestures:
                # A quick release must follow every Move in the preceding sequence.
                async with self._native_action_lock:
                    if not self.closed:
                        await script.async_run(variables, context=Context())
            elif not self.closed:
                await script.async_run(variables, context=Context())
        except (HomeAssistantError, TimeoutError) as err:
            _LOGGER.warning(
                "Custom action %s failed for %s: %s",
                gesture,
                self.topic or payload.get("entity_id"),
                err,
            )

    def _action_data(
        self, gesture: str, actions: dict[str, str], payload: dict[str, Any]
    ) -> dict[str, Any]:
        data = {
            "entry_id": self.entry_id,
            "topic": self.topic,
            "model": self.model,
            "action": gesture,
            "mappings": actions,
            "payload": payload,
        }
        if self.source is not None:
            data.update(input_type=self.source.kind, entity_id=payload["entity_id"])
        elif self.zha_device_id is not None:
            data.update(input_type=INPUT_ZHA, device_id=self.zha_device_id)
        return data

    @callback
    def _fire_action(
        self, gesture: str, actions: dict[str, str], payload: dict[str, Any]
    ) -> None:
        self.hass.bus.async_fire(
            EVENT_ACTION, self._action_data(gesture, actions, payload)
        )

    @callback
    def _collect_click(
        self, gesture: str, payload: dict[str, Any]
    ) -> list[tuple[str, dict[str, Any]]]:
        now = self.hass.loop.time()
        burst = self._click_bursts.get(gesture)
        dispatch = []
        if burst is not None and now - burst.last_click >= burst.timeout:
            dispatch.append(self._finish_clicks(gesture))
            burst = None

        if burst is None:
            windows = self._multi_click_windows[gesture].copy()
            burst = self._click_bursts[gesture] = ClickBurst(
                windows, now, max(windows.values())
            )

        elapsed = now - burst.last_click
        burst.count += 1
        burst.payload = payload
        burst.last_click = now
        burst.windows = {
            count: window
            for count, window in burst.windows.items()
            if count >= burst.count and elapsed < window
        }
        if burst.count in burst.windows:
            burst.match = (burst.count, payload)
        if burst.windows:
            burst.timeout = max(burst.windows.values())

        if burst.timer is not None:
            burst.timer.cancel()
        burst.timer = self.hass.loop.call_later(
            burst.timeout, self._multi_click_elapsed, gesture
        )
        return dispatch

    @callback
    def _finish_clicks(self, gesture: str) -> tuple[str, dict[str, Any]]:
        burst = self._click_bursts.pop(gesture)
        if burst.timer is not None:
            burst.timer.cancel()
        if burst.match is not None:
            count, payload = burst.match
            action = multi_click_gesture(gesture, count, self._legacy_double_press)
            payload = {**payload, "click_count": count}
            self._fire_action(action, {}, payload)
            return action, payload

        assert burst.payload is not None
        self._fire_action(gesture, self._actions_for(gesture), burst.payload)
        return gesture, burst.payload

    @callback
    def _multi_click_elapsed(self, gesture: str) -> None:
        action, payload = self._finish_clicks(gesture)
        self.hass.async_create_task(
            self._async_execute(action, payload), f"Resolve multi-click for {gesture}"
        )

    @callback
    def _rodret_gestures(
        self, gesture: str, payload: dict[str, Any]
    ) -> list[tuple[str, dict[str, Any]]]:
        """Emit the legacy double-press event when no multi-click action is set."""
        now = self.hass.loop.time()
        previous = self._last_tap
        double_gesture = RODRET_DOUBLE_ACTIONS.get(gesture)
        if (
            double_gesture is not None
            and previous is not None
            and previous[0] == gesture
            and now - previous[1] <= self.double_press_seconds
        ):
            self._last_tap = None
            self._fire_action(double_gesture, {}, payload)
            return [(double_gesture, payload), (gesture, payload)]
        self._last_tap = (gesture, now) if double_gesture is not None else None
        return [(gesture, payload)]

    async def async_close(self, _event: Event | None = None) -> None:
        """Remove the subscription and stop movement started by this remote."""
        if self.closed:
            return
        self.closed = True
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        for burst in self._click_bursts.values():
            if burst.timer is not None:
                burst.timer.cancel()
        self._click_bursts.clear()
        try:
            await self._async_stop_owned_holds()
        finally:
            await asyncio.gather(
                *(
                    script.async_unload()
                    for script in self._gesture_scripts.values()
                    if script is not None
                )
            )
