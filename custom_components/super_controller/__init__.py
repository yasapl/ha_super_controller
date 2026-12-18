"""Super Controller config entry lifecycle."""

from __future__ import annotations

from asyncio import CancelledError
from weakref import WeakValueDictionary

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_DEVICE_ID, EVENT_HOMEASSISTANT_STOP
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.typing import ConfigType

from .action_sequence import async_validate_sequence
from .const import (
    CONF_GESTURE_ACTIONS,
    CONF_GESTURE_SEQUENCES,
    CONF_HA_LIGHT,
    CONF_HOLD_MATTER_LIGHTS,
    CONF_HOLD_Z2M_TOPICS,
    CONF_INPUT_TYPE,
    CONF_LIGHT,
    CONF_LIGHT_ACTION_MAP,
    CONF_LIGHT_PRESETS,
    CONF_MATTER_HOLD_DIRECTIONS,
    CONF_MAX_HOLD,
    CONF_MULTI_CLICK_ACTIONS,
    CONF_MULTI_CLICK_WINDOW,
    CONF_PROFILE,
    CONF_RATE,
    CONF_TOPIC,
    CONF_Z2M_LIGHT_TOPIC,
    DEFAULT_MAX_HOLD,
    DEFAULT_MULTI_CLICK_WINDOW,
    DEFAULT_RATE,
    DOMAIN,
    INPUT_ZHA,
    MATTER_LEVEL,
)
from .controller import LightTarget, RemoteController
from .entity_input import EntityInput
from .profiles import DEFAULT_PROFILE, load_profiles
from .zigbee_light import async_configured_mqtt, async_register_zigbee_actions

type SuperControllerEntry = ConfigEntry[RemoteController]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register actions independently of any one controller entry."""
    async_register_zigbee_actions(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: SuperControllerEntry) -> bool:
    """Connect the configured remote to its target light."""
    settings = entry.data | entry.options
    light = settings.get(CONF_LIGHT)
    ha_light = settings.get(CONF_HA_LIGHT)
    command_topic = settings.get(CONF_Z2M_LIGHT_TOPIC)
    hold_matter = settings.get(CONF_HOLD_MATTER_LIGHTS, [])
    hold_z2m = settings.get(CONF_HOLD_Z2M_TOPICS, [])
    source = EntityInput.from_data(entry.data)
    zha_device_id = (
        entry.data.get(CONF_DEVICE_ID)
        if entry.data.get(CONF_INPUT_TYPE) == INPUT_ZHA
        else None
    )
    mqtt = None
    if (source is None and zha_device_id is None) or command_topic or hold_z2m:
        mqtt = await async_configured_mqtt(hass)
        if mqtt is None or not await mqtt.async_wait_for_mqtt_client(hass):
            raise ConfigEntryNotReady("Waiting for the Home Assistant MQTT connection")
    if (hold_matter or (light and not command_topic)) and not (
        hass.services.has_service(MATTER_LEVEL, "move")
        and hass.services.has_service(MATTER_LEVEL, "stop")
    ):
        raise ConfigEntryNotReady("Waiting for Matter Level Control actions")

    if source is not None:
        model = source.kind
        profile = source.profile(hass, entry.options.get(CONF_MATTER_HOLD_DIRECTIONS))
    else:
        model = entry.data.get(CONF_PROFILE, DEFAULT_PROFILE)
        profiles = await hass.async_add_executor_job(
            load_profiles, INPUT_ZHA if zha_device_id else "z2m"
        )
        profile = profiles[model]
    lights = hass.data.setdefault(
        DOMAIN, WeakValueDictionary[tuple[str, str], LightTarget]()
    )

    def get_target(transport: str, address: str) -> LightTarget:
        key = (transport, address)
        if (target := lights.get(key)) is None:
            target = lights[key] = LightTarget(
                hass,
                entity_id=address if transport != "z2m" else None,
                command_topic=address if transport == "z2m" else None,
                use_ha_steps=transport == "ha",
            )
        return target

    target = None
    if command_topic:
        target = get_target("z2m", command_topic)
    elif light:
        target = get_target("matter", light)
    elif ha_light:
        target = get_target("ha", ha_light)
    hold_targets = tuple(
        dict.fromkeys(
            [
                *(get_target("matter", entity_id) for entity_id in hold_matter),
                *(get_target("z2m", topic) for topic in hold_z2m),
            ]
        )
    )

    gesture_actions = {
        gesture: await async_validate_sequence(hass, sequence)
        if sequence is not None
        else None
        for gesture, sequence in entry.options.get(CONF_GESTURE_ACTIONS, {}).items()
    }

    remote = RemoteController(
        hass=hass,
        entry_id=entry.entry_id,
        topic=entry.data.get(CONF_TOPIC),
        model=model,
        profile=profile,
        target=target,
        hold_targets=hold_targets,
        rate=int(settings.get(CONF_RATE, DEFAULT_RATE)),
        max_hold=int(settings.get(CONF_MAX_HOLD, DEFAULT_MAX_HOLD)),
        multi_click_window=int(
            settings.get(CONF_MULTI_CLICK_WINDOW, DEFAULT_MULTI_CLICK_WINDOW)
        ),
        gesture_actions=gesture_actions,
        source=source,
        zha_device_id=zha_device_id,
        multi_click_actions=entry.options.get(CONF_MULTI_CLICK_ACTIONS),
        light_action_map=entry.options.get(CONF_LIGHT_ACTION_MAP),
        gesture_sequences=entry.options.get(CONF_GESTURE_SEQUENCES),
        light_presets=entry.options.get(CONF_LIGHT_PRESETS),
    )
    try:
        await remote.async_subscribe(mqtt)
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
