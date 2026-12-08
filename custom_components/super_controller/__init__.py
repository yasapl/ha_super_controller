"""Super Controller config entry lifecycle."""

from __future__ import annotations

from asyncio import CancelledError
from weakref import WeakValueDictionary

from homeassistant.components import mqtt
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady

from .action_sequence import async_validate_sequence
from .const import (
    CONF_GESTURE_ACTIONS,
    CONF_LIGHT,
    CONF_MAX_HOLD,
    CONF_OFF_OVERRIDE,
    CONF_PROFILE,
    CONF_RATE,
    CONF_TOPIC,
    CONF_Z2M_LIGHT_TOPIC,
    DEFAULT_MAX_HOLD,
    DEFAULT_RATE,
    DOMAIN,
    MATTER_LEVEL,
)
from .controller import LightTarget, ZigbeeController
from .profiles import DEFAULT_PROFILE, load_profiles

type SuperControllerEntry = ConfigEntry[ZigbeeController]


async def async_setup_entry(hass: HomeAssistant, entry: SuperControllerEntry) -> bool:
    """Connect the configured remote to its target light."""
    if not await mqtt.async_wait_for_mqtt_client(hass):
        raise ConfigEntryNotReady("Waiting for the Home Assistant MQTT connection")
    settings = entry.data | entry.options
    light = settings.get(CONF_LIGHT)
    command_topic = settings.get(CONF_Z2M_LIGHT_TOPIC)
    if (
        light
        and not command_topic
        and not (
            hass.services.has_service(MATTER_LEVEL, "move")
            and hass.services.has_service(MATTER_LEVEL, "stop")
        )
    ):
        raise ConfigEntryNotReady("Waiting for Matter Level Control actions")

    profiles = await hass.async_add_executor_job(load_profiles)
    model = entry.data.get(CONF_PROFILE, DEFAULT_PROFILE)
    target = None
    if address := command_topic or light:
        transport = "z2m" if command_topic else "matter"
        lights = hass.data.setdefault(
            DOMAIN, WeakValueDictionary[tuple[str, str], LightTarget]()
        )
        key = (transport, address)
        target = lights.get(key)
        if target is None:
            target = lights[key] = LightTarget(
                hass,
                entity_id=None if command_topic else light,
                command_topic=command_topic,
            )

    gesture_actions = {
        gesture: await async_validate_sequence(hass, sequence)
        if sequence is not None
        else None
        for gesture, sequence in entry.options.get(CONF_GESTURE_ACTIONS, {}).items()
    }

    remote = ZigbeeController(
        hass=hass,
        entry_id=entry.entry_id,
        topic=entry.data[CONF_TOPIC],
        model=model,
        profile=profiles[model],
        target=target,
        rate=int(settings.get(CONF_RATE, DEFAULT_RATE)),
        max_hold=int(settings.get(CONF_MAX_HOLD, DEFAULT_MAX_HOLD)),
        off_override=settings.get(CONF_OFF_OVERRIDE),
        gesture_actions=gesture_actions,
    )
    try:
        await remote.async_subscribe()
    except (Exception, CancelledError):
        await remote.async_close()
        raise
    entry.runtime_data = remote
    entry.async_on_unload(
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, remote.async_close)
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SuperControllerEntry) -> bool:
    """Disconnect a remote when it is removed, disabled or reloaded."""
    await entry.runtime_data.async_close()
    return True
