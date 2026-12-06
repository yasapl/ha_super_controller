"""Super Controller config entry lifecycle."""

from __future__ import annotations

from weakref import WeakValueDictionary

from homeassistant.components import mqtt
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady

from .const import (
    CONF_LIGHT,
    CONF_MAX_HOLD,
    CONF_OFF_OVERRIDE,
    CONF_RATE,
    CONF_TOPIC,
    DEFAULT_MAX_HOLD,
    DEFAULT_RATE,
    DOMAIN,
    MATTER_LEVEL,
)
from .controller import MatterLight, RodretController

type SuperControllerEntry = ConfigEntry[RodretController]


async def async_setup_entry(hass: HomeAssistant, entry: SuperControllerEntry) -> bool:
    """Connect the configured remote to its target light."""
    if not await mqtt.async_wait_for_mqtt_client(hass):
        raise ConfigEntryNotReady("Waiting for the Home Assistant MQTT connection")
    if not (
        hass.services.has_service(MATTER_LEVEL, "move")
        and hass.services.has_service(MATTER_LEVEL, "stop")
    ):
        raise ConfigEntryNotReady("Waiting for Matter Level Control actions")

    settings = entry.data | entry.options
    light = settings[CONF_LIGHT]
    lights = hass.data.get(DOMAIN)
    if lights is None:
        lights = hass.data[DOMAIN] = WeakValueDictionary[str, MatterLight]()
    target = lights.get(light)
    if target is None:
        target = lights[light] = MatterLight(hass, light)

    remote = RodretController(
        entry_id=entry.entry_id,
        target=target,
        rate=int(settings.get(CONF_RATE, DEFAULT_RATE)),
        max_hold=int(settings.get(CONF_MAX_HOLD, DEFAULT_MAX_HOLD)),
        off_override=settings.get(CONF_OFF_OVERRIDE),
    )
    await remote.async_subscribe(entry.data[CONF_TOPIC])
    entry.runtime_data = remote
    entry.async_on_unload(
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, remote.async_close)
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SuperControllerEntry) -> bool:
    """Disconnect a remote when it is removed, disabled or reloaded."""
    await entry.runtime_data.async_close()
    return True
