"""Handle IKEA RODRET gestures and native Matter light commands."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components import mqtt
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError

from .const import MATTER_LEVEL

_LOGGER = logging.getLogger(__name__)

_TAPS = {"on": "turn_on", "off": "turn_off"}
_HOLDS = {"brightness_move_up": "up", "brightness_move_down": "down"}
_RELEASE = "brightness_stop"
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

    async def async_handle(self, remote: RodretController, gesture: str) -> None:
        """Serialize MQTT gestures and timeout callbacks for this light."""
        async with self.lock:
            if remote.closed:
                return

            if gesture == _RELEASE:
                await self._async_release(remote.entry_id)
            elif gesture in _HOLDS:
                await self._async_move(remote, _HOLDS[gesture])
            elif await self._async_stop():
                await self._async_tap(_TAPS[gesture], remote.off_override)

    async def async_disconnect(self, remote_id: str) -> None:
        """Stop a hold owned by a remote being unloaded."""
        async with self.lock:
            await self._async_release(remote_id)

    async def _async_release(self, remote_id: str) -> None:
        if self._hold is not None and self._hold.remote_id == remote_id:
            await self._async_stop()

    async def _async_move(self, remote: RodretController, direction: str) -> None:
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

    async def _async_tap(self, service: str, off_override: str | None) -> None:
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
                domain, service, {"entity_id": target}, blocking=blocking
            )
        except (HomeAssistantError, TimeoutError) as err:
            _LOGGER.warning("%s.%s failed for %s: %s", domain, service, target, err)


class RodretController:
    """A single MQTT device subscription and its configured mappings."""

    def __init__(
        self,
        *,
        entry_id: str,
        target: MatterLight,
        rate: int,
        max_hold: int,
        off_override: str | None,
    ) -> None:
        self.entry_id = entry_id
        self.target = target
        self.rate = rate
        self.max_hold = max_hold
        self.off_override = off_override
        self.closed = False
        self._unsubscribe: Callable[[], None] | None = None

    async def async_subscribe(self, topic: str) -> None:
        """Subscribe to the configured Zigbee2MQTT device topic."""
        self._unsubscribe = await mqtt.async_subscribe(
            self.target.hass, topic, self.async_message
        )

    async def async_message(self, message: mqtt.ReceiveMessage) -> None:
        """Ignore retained state and process documented RODRET actions."""
        if self.closed or message.retain:
            return
        try:
            payload = json.loads(message.payload)
        except (ValueError, TypeError):
            return
        if not isinstance(payload, dict):
            return

        gesture = payload.get("action")
        if isinstance(gesture, str) and (
            gesture in _TAPS or gesture in _HOLDS or gesture == _RELEASE
        ):
            await self.target.async_handle(self, gesture)

    async def async_close(self, _event: Event | None = None) -> None:
        """Remove the subscription and stop movement started by this remote."""
        if self.closed:
            return
        self.closed = True
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        await self.target.async_disconnect(self.entry_id)
