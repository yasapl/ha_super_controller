"""Handle Zigbee2MQTT gestures and native Matter light commands."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components import mqtt
from homeassistant.core import Context, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.script import SCRIPT_MODE_RESTART, Script

from .const import DOMAIN, EVENT_ACTION, MATTER_LEVEL, RODRET_DOUBLE_ACTIONS
from .profiles import DEFAULT_PROFILE, ControllerProfile

_LOGGER = logging.getLogger(__name__)

_LIGHT_COMMANDS = {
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
_DOUBLE_PRESS_SECONDS = 0.35
_STOP_RETRY_DELAY = 1


@dataclass
class ActiveHold:
    """Identify a hold even if a newer one starts before its timer runs."""

    remote_id: str
    direction: str
    timer: asyncio.TimerHandle | None = None


class MatterLight:
    """Coordinate multiple remotes addressing the same light."""

    def __init__(self, hass: HomeAssistant, entity_id: str) -> None:
        self.hass = hass
        self.entity_id = entity_id
        self.lock = asyncio.Lock()
        self._hold: ActiveHold | None = None

    async def async_handle(
        self, remote: ZigbeeController, action: str, payload: dict[str, Any]
    ) -> None:
        """Serialize MQTT gestures and timeout callbacks for this light."""
        async with self.lock:
            if remote.closed:
                return

            if action == "release":
                await self._async_release(remote.entry_id)
            elif action in _HOLDS:
                await self._async_move(remote, _HOLDS[action])
            elif action == "brightness_from_controller_angle":
                angle = payload.get("action_rotation_angle")
                if type(angle) in (int, float) and angle:
                    await self._async_move(remote, "up" if angle > 0 else "down")
            elif action == "hold_brightness_toggle":
                hold = self._hold
                if hold is None or hold.remote_id != remote.entry_id:
                    direction = remote.next_direction
                    await self._async_move(remote, direction)
                    if (
                        self._hold is not None
                        and self._hold.remote_id == remote.entry_id
                    ):
                        remote.next_direction = "down" if direction == "up" else "up"
            elif (
                command := self._light_command(action, payload)
            ) is not None and await self._async_stop():
                service, data = command
                await self._async_light_command(service, data, remote.off_override)

    @staticmethod
    def _light_command(
        action: str, payload: dict[str, Any]
    ) -> tuple[str, dict[str, int]] | None:
        if action == "brightness_from_controller_level":
            level = payload.get("action_level")
            if type(level) is int and 0 <= level <= 254:
                return "turn_on", {"brightness": round(level * 255 / 254)}
            return None
        return _LIGHT_COMMANDS.get(action)

    async def async_disconnect(self, remote_id: str) -> None:
        """Stop a hold owned by a remote being unloaded."""
        async with self.lock:
            await self._async_release(remote_id)

    async def _async_release(self, remote_id: str) -> None:
        if self._hold is not None and self._hold.remote_id == remote_id:
            await self._async_stop()

    async def _async_move(self, remote: ZigbeeController, direction: str) -> None:
        hold = self._hold
        if (
            hold is not None
            and hold.remote_id == remote.entry_id
            and hold.direction == direction
            and hold.timer is not None
        ):
            return
        if not await self._async_stop():
            return

        hold = self._hold = ActiveHold(remote.entry_id, direction)
        self._schedule_stop(hold, remote.max_hold)
        try:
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
            _LOGGER.error("Move failed for %s: %s", self.entity_id, err)
            # A device may have received Move even when its reply is lost.
            await self._async_stop()

    async def _async_stop(self) -> bool:
        hold = self._hold
        if hold is None:
            return True

        try:
            await self.hass.services.async_call(
                MATTER_LEVEL, "stop", {"entity_id": self.entity_id}, blocking=True
            )
        except (HomeAssistantError, TimeoutError) as err:
            _LOGGER.warning("Stop failed for %s: %s", self.entity_id, err)
            return False

        if hold.timer is not None:
            hold.timer.cancel()
        self._hold = None
        return True

    @callback
    def _schedule_stop(
        self, hold: ActiveHold, delay: int, *, retry: bool = True
    ) -> None:
        @callback
        def elapsed() -> None:
            self.hass.async_create_task(
                self._async_stop_if_current(hold, retry),
                f"Super Controller hold timeout for {self.entity_id}",
            )

        hold.timer = self.hass.loop.call_later(delay, elapsed)

    async def _async_stop_if_current(self, hold: ActiveHold, retry: bool) -> None:
        async with self.lock:
            if self._hold is not hold:
                return

            hold.timer = None
            if not await self._async_stop() and retry:
                self._schedule_stop(hold, _STOP_RETRY_DELAY, retry=False)

    async def _async_light_command(
        self, service: str, data: dict[str, int], off_override: str | None
    ) -> None:
        domain = "light"
        target = self.entity_id
        blocking = True
        if service == "turn_off" and off_override:
            target = off_override
            domain = target.partition(".")[0]
            service = "turn_on"
            blocking = False

        try:
            await self.hass.services.async_call(
                domain, service, {"entity_id": target, **data}, blocking=blocking
            )
        except (HomeAssistantError, TimeoutError) as err:
            _LOGGER.warning("%s.%s failed for %s: %s", domain, service, target, err)


class ZigbeeController:
    """A single MQTT device subscription and its configured mappings."""

    def __init__(
        self,
        *,
        hass: HomeAssistant,
        entry_id: str,
        topic: str,
        model: str,
        profile: ControllerProfile,
        target: MatterLight | None,
        rate: int,
        max_hold: int,
        off_override: str | None,
        gesture_actions: dict[str, list[dict[str, Any]] | None],
    ) -> None:
        self.hass = hass
        self.entry_id = entry_id
        self.topic = topic
        self.model = model
        self.profile = profile
        self.target = target
        self.rate = rate
        self.max_hold = max_hold
        self.off_override = off_override
        self.closed = False
        self.next_direction = "up"
        self._last_tap: tuple[str, float] | None = None
        self._pending_tap: tuple[str, dict[str, Any], asyncio.TimerHandle] | None = None
        self._gesture_scripts = {
            gesture: (
                Script(
                    hass,
                    sequence,
                    f"Super Controller {topic}: {gesture}",
                    DOMAIN,
                    script_mode=SCRIPT_MODE_RESTART,
                )
                if sequence is not None
                else None
            )
            for gesture, sequence in gesture_actions.items()
        }
        self._unsubscribe: Callable[[], None] | None = None

    async def async_subscribe(self) -> None:
        """Subscribe to the configured Zigbee2MQTT device topic."""
        self._unsubscribe = await mqtt.async_subscribe(
            self.hass, self.topic, self.async_message
        )

    async def async_message(self, message: mqtt.ReceiveMessage) -> None:
        """Ignore retained state and route actions from the selected profile."""
        if self.closed or message.retain:
            return
        try:
            payload = json.loads(message.payload)
        except (ValueError, TypeError):
            return
        if not isinstance(payload, dict):
            return

        gesture = payload.get("action")
        if not isinstance(gesture, str) or gesture not in self.profile.gestures:
            return

        self._fire_action(gesture, self.profile.actions_for(gesture), payload)
        dispatch = (
            self._rodret_gestures(gesture, payload)
            if self.model == DEFAULT_PROFILE
            else [(gesture, payload)]
        )
        for action, action_payload in dispatch:
            await self._async_execute(action, action_payload)

    async def _async_execute(self, gesture: str, payload: dict[str, Any]) -> None:
        if self.closed:
            return

        actions = self.profile.actions_for(gesture)
        action = actions.get("Light") or actions.get("Zigbee2MQTT Light")
        if gesture in self._gesture_scripts:
            # Engage the native stop even if release has an override or is disabled.
            if action == "release" and self.target is not None:
                await self.target.async_disconnect(self.entry_id)
            if (
                script := self._gesture_scripts[gesture]
            ) is not None and not self.closed:
                self.hass.async_create_background_task(
                    self._async_run_script(script, gesture, actions, payload),
                    script.name,
                )
            return

        if self.target is None:
            return
        # This remote publishes discrete step events on short presses.
        if self.model == "AdeoHRC99CZC045" and gesture in (
            "brightness_step_up",
            "brightness_step_down",
        ):
            action = f"click_brightness_{gesture.rsplit('_', 1)[1]}"
        if action is not None:
            await self.target.async_handle(self, action, payload)

    async def _async_run_script(
        self,
        script: Script,
        gesture: str,
        actions: dict[str, str],
        payload: dict[str, Any],
    ) -> None:
        if self.closed:
            return
        try:
            await script.async_run(
                {
                    "controller": self._action_data(gesture, actions, payload),
                    "target_entity_id": self.target.entity_id if self.target else None,
                },
                context=Context(),
            )
        except (HomeAssistantError, TimeoutError) as err:
            _LOGGER.warning(
                "Custom action %s failed for %s: %s", gesture, self.topic, err
            )

    def _action_data(
        self, gesture: str, actions: dict[str, str], payload: dict[str, Any]
    ) -> dict[str, Any]:
        return {
            "entry_id": self.entry_id,
            "topic": self.topic,
            "model": self.model,
            "action": gesture,
            "mappings": actions,
            "payload": payload,
        }

    @callback
    def _fire_action(
        self, gesture: str, actions: dict[str, str], payload: dict[str, Any]
    ) -> None:
        self.hass.bus.async_fire(
            EVENT_ACTION, self._action_data(gesture, actions, payload)
        )

    @callback
    def _rodret_gestures(
        self, gesture: str, payload: dict[str, Any]
    ) -> list[tuple[str, dict[str, Any]]]:
        """Resolve double presses, delaying singles only for a custom double action."""
        now = self.hass.loop.time()
        previous = self._last_tap
        double_gesture = RODRET_DOUBLE_ACTIONS.get(gesture)
        is_double = (
            double_gesture is not None
            and previous is not None
            and previous[0] == gesture
            and now - previous[1] <= _DOUBLE_PRESS_SECONDS
        )
        self._last_tap = (
            (gesture, now) if double_gesture is not None and not is_double else None
        )
        dispatch: list[tuple[str, dict[str, Any]]] = []
        if self._pending_tap is not None:
            pending_gesture, pending_payload, timer = self._pending_tap
            timer.cancel()
            self._pending_tap = None
            if not (is_double and pending_gesture == gesture):
                dispatch.append((pending_gesture, pending_payload))

        if is_double and double_gesture is not None:
            self._fire_action(double_gesture, {}, payload)
            dispatch.append((double_gesture, payload))
            if self._gesture_scripts.get(double_gesture) is not None:
                return dispatch

        if (
            double_gesture is not None
            and self._gesture_scripts.get(double_gesture) is not None
        ):
            timer = self.hass.loop.call_later(_DOUBLE_PRESS_SECONDS, self._tap_elapsed)
            self._pending_tap = (gesture, payload, timer)
        else:
            dispatch.append((gesture, payload))
        return dispatch

    @callback
    def _tap_elapsed(self) -> None:
        if self._pending_tap is None:
            return
        gesture, payload, _ = self._pending_tap
        self._pending_tap = None
        self._last_tap = None
        self.hass.async_create_task(
            self._async_execute(gesture, payload),
            f"Resolve single tap for {self.topic}",
        )

    async def async_close(self, _event: Event | None = None) -> None:
        """Remove the subscription and stop movement started by this remote."""
        if self.closed:
            return
        self.closed = True
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        if self._pending_tap is not None:
            self._pending_tap[2].cancel()
            self._pending_tap = None
        try:
            if self.target is not None:
                await self.target.async_disconnect(self.entry_id)
        finally:
            await asyncio.gather(
                *(
                    script.async_unload()
                    for script in self._gesture_scripts.values()
                    if script is not None
                )
            )
