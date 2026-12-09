"""Publish native Zigbee2MQTT brightness commands."""

from __future__ import annotations

import asyncio
import json
from types import ModuleType

import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.importlib import async_import_module

from .const import DEFAULT_RATE, DOMAIN

SERVICE_ZIGBEE_MOVE = "zigbee_move"
SERVICE_ZIGBEE_STOP = "zigbee_stop"


def command_topic(value: str) -> str | None:
    """Normalize a Zigbee2MQTT device, group or command topic."""
    base = value.strip().removesuffix("/set")
    if (
        "/" not in base.strip("/")
        or base.endswith("/")
        or any(marker in base for marker in ("#", "+", "\x00"))
    ):
        return None

    topic = f"{base}/set"
    try:
        if len(topic.encode()) > 65535:
            return None
    except UnicodeEncodeError:
        return None
    return topic


async def async_configured_mqtt(hass: HomeAssistant) -> ModuleType | None:
    """Load MQTT only when Home Assistant has an enabled MQTT entry."""
    if not any(
        entry.disabled_by is None for entry in hass.config_entries.async_entries("mqtt")
    ):
        return None
    return await async_import_module(hass, "homeassistant.components.mqtt")


async def async_publish_light(
    hass: HomeAssistant, topic: str, payload: dict[str, str | int]
) -> None:
    """Publish a non-retained native light command."""
    if (mqtt := await async_configured_mqtt(hass)) is None:
        raise HomeAssistantError(
            "Configure Home Assistant MQTT to control Zigbee2MQTT lights"
        )
    await mqtt.async_publish(hass, topic, json.dumps(payload), qos=0, retain=False)


def _normalize_topics(topics: list[str]) -> list[str]:
    result = {}
    for value in topics:
        if (topic := command_topic(value)) is None:
            raise vol.Invalid("Enter a full Zigbee2MQTT light or group topic")
        result[topic] = None
    return list(result)


async def _async_publish_brightness(
    hass: HomeAssistant, topics: list[str], movement: int | str
) -> None:
    # Let all publishes settle before a following Stop sequence can run.
    results = await asyncio.gather(
        *(
            async_publish_light(hass, topic, {"brightness_move": movement})
            for topic in topics
        ),
        return_exceptions=True,
    )
    for result in results:
        if isinstance(result, BaseException):
            raise result


@callback
def async_register_zigbee_actions(hass: HomeAssistant) -> None:
    """Expose native brightness actions in Home Assistant's action editor."""
    topics = vol.All([str], vol.Length(min=1), _normalize_topics)

    async def move(call: ServiceCall) -> None:
        rate = call.data["rate"]
        if call.data["direction"] == "down":
            rate = -rate
        await _async_publish_brightness(hass, call.data["topics"], rate)

    async def stop(call: ServiceCall) -> None:
        await _async_publish_brightness(hass, call.data["topics"], "stop")

    hass.services.async_register(
        DOMAIN,
        SERVICE_ZIGBEE_MOVE,
        move,
        schema=vol.Schema(
            {
                vol.Required("topics"): topics,
                vol.Required("direction"): vol.In(("up", "down")),
                vol.Optional("rate", default=DEFAULT_RATE): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=254)
                ),
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_ZIGBEE_STOP,
        stop,
        schema=vol.Schema({vol.Required("topics"): topics}),
    )
