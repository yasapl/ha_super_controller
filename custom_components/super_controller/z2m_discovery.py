"""Read the Zigbee2MQTT device and group catalogs from MQTT."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from types import ModuleType
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError

from .profiles import ControllerProfile
from .zigbee_light import async_configured_mqtt

if TYPE_CHECKING:
    from homeassistant.components.mqtt import ReceiveMessage

DEFAULT_BASE_TOPIC = "zigbee2mqtt"
_CATALOG_TIMEOUT = 2


@dataclass
class DiscoveredRemote:
    """A device advertising controller actions or matching a known profile."""

    name: str
    model: str
    profile: str | None


@dataclass
class DiscoveryCatalog:
    """Candidates keyed by their complete MQTT topics."""

    remotes: dict[str, DiscoveredRemote]
    targets: dict[str, str]


def _fits_mqtt_topic(topic: str) -> bool:
    try:
        return len(topic.encode()) <= 65535
    except UnicodeEncodeError:
        return False


def valid_base_topic(topic: str) -> bool:
    """Validate a prefix before subscribing to either catalog topic."""
    return (
        bool(topic)
        and not topic.endswith("/")
        and not any(marker in topic for marker in ("#", "+", "\x00"))
        and _fits_mqtt_topic(f"{topic}/bridge/devices")
    )


def _normalize_model(name: str) -> str:
    return "".join(char for char in name.casefold() if char.isalnum())


def _friendly_topic(base: str, item: dict[str, Any], suffix: str = "") -> str | None:
    name = item.get("friendly_name")
    if (
        isinstance(name, str)
        and name.strip()
        and not name.endswith("/")
        and not any(marker in name for marker in ("#", "+", "\x00"))
    ):
        topic = f"{base}/{name}{suffix}"
        if _fits_mqtt_topic(topic):
            return topic
    return None


def build_catalog(
    base: str,
    devices: list[dict[str, Any]] | None,
    groups: list[dict[str, Any]] | None,
    profiles: dict[str, ControllerProfile],
) -> DiscoveryCatalog:
    """Find action-capable remotes, lights, and groups with light members."""
    remotes: dict[str, DiscoveredRemote] = {}
    targets: dict[str, str] = {}
    light_addresses: set[str] = set()
    model_ids = {_normalize_model(key): key for key in profiles}
    names = {_normalize_model(profile.name): key for key, profile in profiles.items()}

    for device in devices or []:
        definition = device.get("definition")
        if (
            device.get("disabled")
            or device.get("type") == "Coordinator"
            or not isinstance(definition, dict)
        ):
            continue
        model = str(definition.get("model") or "")
        vendor = str(definition.get("vendor") or "")
        profile = model_ids.get(_normalize_model(model)) or names.get(
            _normalize_model(f"{vendor} {model}")
        )
        exposes = definition.get("exposes")
        features = (
            [item for item in exposes if isinstance(item, dict)]
            if isinstance(exposes, list)
            else []
        )
        if (
            profile
            or any(
                "action" in (item.get("name"), item.get("property"))
                for item in features
            )
        ) and (topic := _friendly_topic(base, device)):
            remotes[topic] = DiscoveredRemote(device["friendly_name"], model, profile)

        if any(item.get("type") == "light" for item in features) and (
            topic := _friendly_topic(base, device, "/set")
        ):
            targets[topic] = device["friendly_name"]
            if isinstance(address := device.get("ieee_address"), str):
                light_addresses.add(address)

    for group in groups or []:
        members = group.get("members")
        if devices is not None and not (
            isinstance(members, list)
            and any(
                isinstance(member, dict)
                and isinstance(address := member.get("ieee_address"), str)
                and address in light_addresses
                for member in members
            )
        ):
            continue
        if topic := _friendly_topic(base, group, "/set"):
            targets.setdefault(topic, f"{group['friendly_name']} (group)")

    return DiscoveryCatalog(remotes, targets)


async def _async_read_list(
    hass: HomeAssistant, mqtt: ModuleType, topic: str
) -> list[dict[str, Any]] | None:
    """Read one catalog, returning None when it is unavailable."""
    result = hass.loop.create_future()

    @callback
    def receive(message: ReceiveMessage) -> None:
        if result.done():
            return
        try:
            payload = json.loads(message.payload)
        except (ValueError, TypeError):
            return
        if isinstance(payload, list):
            result.set_result([item for item in payload if isinstance(item, dict)])

    unsubscribe = None
    try:
        async with asyncio.timeout(_CATALOG_TIMEOUT):
            unsubscribe = await mqtt.async_subscribe(hass, topic, receive)
            return await result
    except (TimeoutError, HomeAssistantError):
        return None
    finally:
        if unsubscribe is not None:
            unsubscribe()


async def async_discover(
    hass: HomeAssistant, base: str, profiles: dict[str, ControllerProfile]
) -> DiscoveryCatalog:
    """Subscribe only to the requested bridge catalog topics."""
    if (mqtt := await async_configured_mqtt(hass)) is None or not mqtt.is_connected(
        hass
    ):
        return DiscoveryCatalog({}, {})
    devices, groups = await asyncio.gather(
        _async_read_list(hass, mqtt, f"{base}/bridge/devices"),
        _async_read_list(hass, mqtt, f"{base}/bridge/groups"),
    )
    return build_catalog(base, devices, groups, profiles)
