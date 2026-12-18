"""Set up controller inputs and target mappings in Home Assistant."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant import data_entry_flow
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_DEVICE_ID
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import selector

from .action_sequence import async_validate_sequence, normalize_matter_targets
from .const import (
    CONF_BUTTON_ALIASES,
    CONF_GESTURE_ACTIONS,
    CONF_GESTURE_SEQUENCES,
    CONF_HA_LIGHT,
    CONF_HOLD_MATTER_LIGHTS,
    CONF_HOLD_Z2M_TOPICS,
    CONF_INPUT_ATTRIBUTE,
    CONF_INPUT_ENTITIES,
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
    CONF_Z2M_BASE_TOPIC,
    CONF_Z2M_LIGHT_TOPIC,
    CONF_Z2M_TARGET_BASE_TOPIC,
    DEFAULT_MAX_HOLD,
    DEFAULT_MULTI_CLICK_WINDOW,
    DEFAULT_RATE,
    DOMAIN,
    INPUT_ENTITY,
    INPUT_MATTER,
    INPUT_ZHA,
    MATTER_LEVEL,
    RODRET_DOUBLE_ACTIONS,
    STANDARD_LIGHT_ACTIONS,
)
from .controller import multi_click_gesture
from .entity_input import (
    EntityInput,
    entity_gestures,
    matter_gesture_name,
)
from .gesture_sequence import GestureSequence, sequences_conflict
from .light_presets import DEFAULT_LIGHT_PRESETS, PRESET_DIRECTIONS, LightPreset
from .profiles import DEFAULT_PROFILE, ControllerProfile, load_profiles
from .saved_profiles import (
    SavedProfiles,
    async_default_options,
    bind_profile,
    button_keys,
    gesture_keys,
    model_key,
    translate,
)
from .z2m_discovery import (
    DEFAULT_BASE_TOPIC,
    DiscoveryCatalog,
    async_discover,
    valid_base_topic,
)
from .zigbee_light import SERVICE_ZIGBEE_MOVE, SERVICE_ZIGBEE_STOP, command_topic

# Home Assistant uses either Voluptuous or Probatio depending on its version.
_forms = getattr(data_entry_flow, "probatio", vol)
_ha_light = selector.EntitySelector(selector.EntitySelectorConfig(domain="light"))
_matter_light = selector.EntitySelector(
    selector.EntitySelectorConfig(domain="light", integration="matter")
)
_matter_lights = selector.EntitySelector(
    selector.EntitySelectorConfig(domain="light", integration="matter", multiple=True)
)
_native_operations = selector.SelectSelector(
    selector.SelectSelectorConfig(
        options=[
            selector.SelectOptionDict(value="up", label="Brighten"),
            selector.SelectOptionDict(value="down", label="Dim"),
            selector.SelectOptionDict(value="stop", label="Stop"),
        ],
        mode=selector.SelectSelectorMode.LIST,
    )
)
_native_defaults = {
    "hold_brightness_up": "up",
    "hold_brightness_down": "down",
    "release": "stop",
}


def _target_errors(
    user_input: dict[str, Any], remote_topic: str | None
) -> dict[str, str]:
    topic = (user_input.get(CONF_Z2M_LIGHT_TOPIC) or "").strip()
    targets = [
        key
        for key in (CONF_LIGHT, CONF_HA_LIGHT, CONF_Z2M_LIGHT_TOPIC)
        if (user_input.get(key) or "").strip()
    ]
    if len(targets) > 1:
        return {targets[-1]: "multiple_targets"}
    if topic and (
        (normalized := command_topic(topic)) is None or normalized == remote_topic
    ):
        return {CONF_Z2M_LIGHT_TOPIC: "invalid_target_topic"}
    return {}


def _z2m_command_topic(user_input: dict[str, Any]) -> str | None:
    return command_topic(user_input.get(CONF_Z2M_LIGHT_TOPIC) or "")


def _topic_picker(
    choices: dict[str, str], *, multiple: bool = False, custom_value: bool = False
) -> selector.SelectSelector:
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=[
                selector.SelectOptionDict(value=topic, label=label)
                for topic, label in sorted(
                    choices.items(), key=lambda item: item[1].casefold()
                )
            ],
            multiple=multiple,
            custom_value=multiple or custom_value,
            mode=selector.SelectSelectorMode.DROPDOWN,
        )
    )


def _z2m_target_picker(choices: dict[str, str]) -> selector.Selector:
    if choices:
        return _topic_picker(choices, custom_value=True)
    return selector.TextSelector()


_Z2M_TARGET_LABEL = "zigbee2mqtt_target_label"


def _z2m_target_input(user_input: dict[str, Any]) -> dict[str, Any]:
    """Keep the display label out of saved target settings."""
    return {key: value for key, value in user_input.items() if key != _Z2M_TARGET_LABEL}


def _show_z2m_target_form(
    flow: ConfigFlow | OptionsFlowWithReload,
    *,
    step_id: str,
    data_schema: Any,
    errors: dict[str, str],
) -> ConfigFlowResult:
    """Place a standalone label above the flat Zigbee2MQTT picker."""
    fields = {}
    for key, field in data_schema.schema.items():
        if key.schema == CONF_Z2M_LIGHT_TOPIC:
            fields[_forms.Optional(_Z2M_TARGET_LABEL)] = selector.ConstantSelector(
                selector.ConstantSelectorConfig(
                    value=True,
                    label="Zigbee2MQTT light or group",
                    translation_key=_Z2M_TARGET_LABEL,
                )
            )
        fields[key] = field
    return flow.async_show_form(
        step_id=step_id, data_schema=_forms.Schema(fields), errors=errors
    )


def _base_topic_schema(default: str) -> Any:
    return _forms.Schema(
        {_forms.Required(CONF_Z2M_BASE_TOPIC, default=default): selector.TextSelector()}
    )


def _detect_zha_profile(
    device: dr.DeviceEntry, profiles: dict[str, ControllerProfile]
) -> str | None:
    labels = {label.casefold() for label in (device.model_id, device.model) if label}
    if "rodret dimmer" in labels:
        return "E2201"
    if "tradfri on/off switch" in labels:
        return "E1743"
    return next(
        (
            model
            for model, profile in profiles.items()
            if labels & {model.casefold(), profile.name.casefold()}
        ),
        None,
    )


class SuperControllerConfigFlow(ConfigFlow, domain=DOMAIN):
    """Create a controller from MQTT or Home Assistant entities."""

    _base_topic: str
    _discovery: DiscoveryCatalog

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose the remote's input source."""
        return self.async_show_menu(
            step_id="user",
            menu_options={
                "discover": "Find Zigbee2MQTT devices",
                "manual": "Enter Zigbee2MQTT topics manually",
                "zha": "ZHA controller",
                "matter": "Matter controller",
                "entity": "Home Assistant entity",
            },
        )

    async def async_step_zha(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose a ZHA device and a ControllerX profile."""
        profiles = await self.hass.async_add_executor_job(load_profiles, INPUT_ZHA)
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input = _z2m_target_input(user_input)
            device_id = user_input[CONF_DEVICE_ID]
            device = dr.async_get(self.hass).async_get(device_id)
            errors = _target_errors(user_input, None)
            if device is None or not any(
                domain == INPUT_ZHA for domain, _ in device.identifiers
            ):
                errors[CONF_DEVICE_ID] = "invalid_zha_device"
            else:
                model = user_input.get(CONF_PROFILE) or _detect_zha_profile(
                    device, profiles
                )
                if model not in profiles:
                    errors[CONF_PROFILE] = "select_zha_profile"
                if not errors:
                    await self.async_set_unique_id(f"zha:{device_id}")
                    self._abort_if_unique_id_configured()
                    data = {
                        CONF_INPUT_TYPE: INPUT_ZHA,
                        CONF_DEVICE_ID: device_id,
                        CONF_PROFILE: model,
                        CONF_LIGHT: user_input.get(CONF_LIGHT),
                        CONF_HA_LIGHT: user_input.get(CONF_HA_LIGHT),
                        CONF_Z2M_LIGHT_TOPIC: _z2m_command_topic(user_input),
                    }
                    return self.async_create_entry(
                        title=device.name_by_user
                        or device.name
                        or profiles[model].name,
                        data=data,
                        options=await async_default_options(
                            self.hass, data, profiles[model]
                        ),
                    )

        schema = _forms.Schema(
            {
                _forms.Required(CONF_DEVICE_ID): selector.DeviceSelector(
                    selector.DeviceSelectorConfig(filter={"integration": INPUT_ZHA})
                ),
                _forms.Optional(CONF_PROFILE): _topic_picker(
                    {model: profile.name for model, profile in profiles.items()}
                ),
                _forms.Optional(CONF_LIGHT): _matter_light,
                _forms.Optional(CONF_HA_LIGHT): _ha_light,
                _forms.Optional(CONF_Z2M_LIGHT_TOPIC): selector.TextSelector(),
            }
        )
        return _show_z2m_target_form(
            self,
            step_id="zha",
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
        )

    async def async_step_matter(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Select a Matter device and collect its enabled event entities."""
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input = _z2m_target_input(user_input)
            device_id = user_input[CONF_DEVICE_ID]
            device = dr.async_get(self.hass).async_get(device_id)
            errors = _target_errors(user_input, None)
            registry = er.async_get(self.hass)
            entities = {
                entry.entity_id: gestures
                for entry in er.async_entries_for_device(registry, device_id)
                if entry.platform == INPUT_MATTER
                and entry.domain == "event"
                and (
                    gestures := entity_gestures(
                        entry.entity_id,
                        self.hass.states.get(entry.entity_id),
                        None,
                        capabilities=entry.capabilities,
                    )
                )
            }
            if device is None or not entities:
                errors[CONF_DEVICE_ID] = "invalid_matter_source"
            elif not errors:
                return await self._async_save_entity_controller(
                    f"matter:{device_id}",
                    device.name_by_user or device.name or "Matter controller",
                    {
                        CONF_INPUT_TYPE: INPUT_MATTER,
                        CONF_DEVICE_ID: device_id,
                        CONF_INPUT_ENTITIES: dict(sorted(entities.items())),
                    },
                    user_input,
                )

        fields = {
            _forms.Required(CONF_DEVICE_ID): selector.DeviceSelector(
                selector.DeviceSelectorConfig(
                    filter={"integration": INPUT_MATTER},
                    entity={"domain": "event", "integration": INPUT_MATTER},
                )
            ),
            _forms.Optional(CONF_LIGHT): _matter_light,
            _forms.Optional(CONF_HA_LIGHT): _ha_light,
            _forms.Optional(CONF_Z2M_LIGHT_TOPIC): selector.TextSelector(),
        }
        return _show_z2m_target_form(
            self,
            step_id="matter",
            data_schema=self.add_suggested_values_to_schema(
                _forms.Schema(fields), user_input
            ),
            errors=errors,
        )

    async def async_step_entity(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Select an entity and the states, attribute values, or events to map."""
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input = _z2m_target_input(user_input)
            entity_id = user_input["source_entity"]
            attribute = (user_input.get(CONF_INPUT_ATTRIBUTE) or "").strip() or None
            state = self.hass.states.get(entity_id)
            is_event = entity_id.startswith("event.")
            gestures = entity_gestures(entity_id, state, attribute)
            if not is_event:
                custom = (user_input.get("input_gestures") or "").splitlines()
                gestures = list(
                    dict.fromkeys(
                        gestures
                        + [
                            name
                            for line in custom
                            if (name := line.strip())
                            and name not in ("unknown", "unavailable")
                        ]
                    )
                )
            errors = _target_errors(user_input, None)
            if state is None and er.async_get(self.hass).async_get(entity_id) is None:
                errors["source_entity"] = "invalid_source"
            if attribute and is_event:
                errors[CONF_INPUT_ATTRIBUTE] = "event_attribute"
            if not errors and not gestures:
                errors["source_entity" if is_event else "input_gestures"] = (
                    "no_gestures"
                )
            if not errors:
                return await self._async_save_entity_controller(
                    f"entity:{entity_id}:{attribute or ''}",
                    state.name if state is not None else entity_id,
                    {
                        CONF_INPUT_TYPE: INPUT_ENTITY,
                        CONF_INPUT_ENTITIES: {entity_id: gestures},
                        CONF_INPUT_ATTRIBUTE: attribute,
                    },
                    user_input,
                )

        fields = {
            _forms.Required("source_entity"): selector.EntitySelector(),
            _forms.Optional(CONF_LIGHT): _matter_light,
            _forms.Optional(CONF_HA_LIGHT): _ha_light,
            _forms.Optional(CONF_Z2M_LIGHT_TOPIC): selector.TextSelector(),
            _forms.Optional(CONF_INPUT_ATTRIBUTE): selector.TextSelector(),
            _forms.Optional("input_gestures"): selector.TextSelector(
                selector.TextSelectorConfig(multiline=True)
            ),
        }
        return _show_z2m_target_form(
            self,
            step_id="entity",
            data_schema=self.add_suggested_values_to_schema(
                _forms.Schema(fields), user_input
            ),
            errors=errors,
        )

    async def _async_save_entity_controller(
        self,
        unique_id: str,
        title: str,
        data: dict[str, Any],
        user_input: dict[str, Any],
    ) -> ConfigFlowResult:
        await self.async_set_unique_id(unique_id)
        self._abort_if_unique_id_configured()
        for entry in self._async_current_entries():
            if (
                (source := EntityInput.from_data(entry.data)) is not None
                and source.attribute == data.get(CONF_INPUT_ATTRIBUTE)
                and source.entities.keys() & data[CONF_INPUT_ENTITIES].keys()
            ):
                return self.async_abort(reason="already_configured")
        options = None
        source = EntityInput.from_data(data)
        if source is not None and source.kind == INPUT_MATTER:
            options = await async_default_options(
                self.hass, data, source.profile(self.hass)
            )
        return self.async_create_entry(
            title=title,
            options=options,
            data={
                **data,
                CONF_LIGHT: user_input.get(CONF_LIGHT),
                CONF_HA_LIGHT: user_input.get(CONF_HA_LIGHT),
                CONF_Z2M_LIGHT_TOPIC: _z2m_command_topic(user_input),
            },
        )

    async def async_step_discover(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Read the selected Zigbee2MQTT bridge's inventory."""
        errors: dict[str, str] = {}
        base = DEFAULT_BASE_TOPIC
        if user_input is not None:
            base = user_input[CONF_Z2M_BASE_TOPIC].strip().rstrip("/")
            if valid_base_topic(base):
                self._base_topic = base
                profiles = await self.hass.async_add_executor_job(load_profiles)
                self._discovery = await async_discover(self.hass, base, profiles)
                if self._discovery.remotes:
                    return await self.async_step_discovered_controller()
                return self.async_show_menu(
                    step_id="discovery_unavailable",
                    menu_options={
                        "discover": "Try another base topic",
                        "manual": "Enter topics manually",
                    },
                )
            errors[CONF_Z2M_BASE_TOPIC] = "invalid_base_topic"

        return self.async_show_form(
            step_id="discover", data_schema=_base_topic_schema(base), errors=errors
        )

    async def async_step_discovered_controller(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose a remote and an optional target by friendly name."""
        profiles = await self.hass.async_add_executor_job(load_profiles)
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input = _z2m_target_input(user_input)
            topic = user_input[CONF_TOPIC]
            remote = self._discovery.remotes[topic]
            model = user_input.get(CONF_PROFILE) or remote.profile
            if model is None:
                errors[CONF_PROFILE] = "select_profile"
            else:
                errors = _target_errors(user_input, topic)
                if not errors:
                    return await self._async_save_controller(
                        {
                            **user_input,
                            CONF_Z2M_BASE_TOPIC: self._base_topic,
                        },
                        topic,
                        model,
                        profiles[model],
                    )

        fields = {
            _forms.Required(CONF_TOPIC): _topic_picker(
                {
                    topic: f"{remote.name} ({remote.model})"
                    if remote.model
                    else remote.name
                    for topic, remote in self._discovery.remotes.items()
                }
            ),
            _forms.Optional(CONF_PROFILE): _topic_picker(
                {model: profile.name for model, profile in profiles.items()}
            ),
            _forms.Optional(CONF_LIGHT): _matter_light,
            _forms.Optional(CONF_HA_LIGHT): _ha_light,
            _forms.Optional(CONF_Z2M_LIGHT_TOPIC): _z2m_target_picker(
                self._discovery.targets
            ),
        }

        return _show_z2m_target_form(
            self,
            step_id="discovered_controller",
            data_schema=self.add_suggested_values_to_schema(
                _forms.Schema(fields), user_input
            ),
            errors=errors,
        )

    async def async_step_manual(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Validate the device topic and store the selected target."""
        profiles = await self.hass.async_add_executor_job(load_profiles)
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input = _z2m_target_input(user_input)
            topic = user_input[CONF_TOPIC].strip()
            model = user_input.get(CONF_PROFILE, DEFAULT_PROFILE)
            if model not in profiles:
                errors[CONF_PROFILE] = "invalid_profile"
            elif (
                topic
                and topic != "zigbee2mqtt/"
                and not any(marker in topic for marker in ("#", "+", "\x00"))
                and len(topic.encode("utf-8")) <= 65535
            ):
                errors = _target_errors(user_input, topic)
                if not errors:
                    return await self._async_save_controller(
                        user_input, topic, model, profiles[model]
                    )
            else:
                errors[CONF_TOPIC] = "invalid_topic"

        schema = _forms.Schema(
            {
                _forms.Required(
                    CONF_TOPIC, description={"suggested_value": "zigbee2mqtt/"}
                ): selector.TextSelector(),
                _forms.Required(CONF_PROFILE, default=DEFAULT_PROFILE): _topic_picker(
                    {model: profile.name for model, profile in profiles.items()}
                ),
                _forms.Optional(CONF_LIGHT): _matter_light,
                _forms.Optional(CONF_HA_LIGHT): _ha_light,
                _forms.Optional(CONF_Z2M_LIGHT_TOPIC): selector.TextSelector(),
            }
        )
        return _show_z2m_target_form(
            self,
            step_id="manual",
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
        )

    async def _async_save_controller(
        self,
        user_input: dict[str, Any],
        topic: str,
        model: str,
        profile: ControllerProfile,
    ) -> ConfigFlowResult:
        await self.async_set_unique_id(topic)
        self._abort_if_unique_id_configured()
        data = {
            **user_input,
            CONF_TOPIC: topic,
            CONF_PROFILE: model,
            CONF_Z2M_LIGHT_TOPIC: _z2m_command_topic(user_input),
        }
        return self.async_create_entry(
            title=f"{profile.name} · {topic}",
            data=data,
            options=await async_default_options(self.hass, data, profile),
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> SuperControllerOptions:
        """Reload the controller after its mappings change."""
        return SuperControllerOptions()


class SuperControllerOptions(OptionsFlowWithReload):
    """Edit the target settings or one gesture override."""

    _gesture: str
    _mapped_button: str
    _draft_actions: list[dict[str, Any]]
    _light_discovery_base: str | None = None
    _multi_click_binding: tuple[str, int, int | None] | None = None
    _original_multi_click: tuple[str, int] | None = None
    _sequence_draft: GestureSequence
    _original_sequence: str | None = None
    _sequence_position: int | None = None

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the options menu."""
        # A frontend with cached translations can still display these labels.
        menu_options = {
            "light_settings": "Light settings",
            "button_actions": "Button actions",
            "controller_profile": "Controller profiles",
        }
        return self.async_show_menu(step_id="init", menu_options=menu_options)

    async def async_step_controller_profile(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Edit a controller's reusable action map."""
        menu = {"light_presets": "Light presets"}
        data = self.config_entry.data
        if data.get(CONF_INPUT_TYPE) == INPUT_MATTER:
            menu["button_alias"] = "Name a button"
        if (model := model_key(self.hass, data)) is not None:
            menu["save_controller_profile"] = "Save as profile"
            if (await SavedProfiles.for_hass(self.hass).async_read(model)).get(
                "profiles"
            ):
                menu["apply_controller_profile"] = "Apply saved profile"
        return self.async_show_menu(step_id="controller_profile", menu_options=menu)

    def _current_light_presets(self) -> list[LightPreset]:
        return list(
            self.config_entry.options.get(CONF_LIGHT_PRESETS, DEFAULT_LIGHT_PRESETS)
        )

    async def async_step_light_presets(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage the ordered preset list and its reusable copies."""
        menu = {
            "edit_light_presets": "Edit preset list",
            "save_light_presets": "Save list for reuse",
        }
        if await SavedProfiles.for_hass(self.hass).async_preset_lists():
            menu["apply_light_presets"] = "Use a saved list"
        if CONF_LIGHT_PRESETS in self.config_entry.options:
            menu["reset_light_presets"] = "Restore default list"
        return self.async_show_menu(step_id="light_presets", menu_options=menu)

    async def async_step_edit_light_presets(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Edit white and RGB steps in the order they should run."""
        presets = self._current_light_presets()
        errors = {}
        if user_input is not None:
            presets = user_input["presets"]
            if not presets or any(
                not preset["name"].strip() or ("kelvin" in preset) == ("rgb" in preset)
                for preset in presets
            ):
                errors["presets"] = "invalid_light_preset"
            else:
                presets = [
                    {"name": preset["name"].strip(), "kelvin": int(preset["kelvin"])}
                    if "kelvin" in preset
                    else {
                        "name": preset["name"].strip(),
                        "rgb": list(map(int, preset["rgb"])),
                    }
                    for preset in presets
                ]
                return self.async_create_entry(
                    title="",
                    data={**self.config_entry.options, CONF_LIGHT_PRESETS: presets},
                )

        fields = {
            "name": {
                "selector": selector.TextSelector(),
                "required": True,
                "label": "Name",
            },
            "kelvin": {
                "selector": selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=1000, max=10000, step=1, mode="box", unit_of_measurement="K"
                    )
                ),
                "label": "White temperature",
            },
            "rgb": {"selector": selector.ColorRGBSelector(), "label": "Colour"},
        }
        return self.async_show_form(
            step_id="edit_light_presets",
            data_schema=self.add_suggested_values_to_schema(
                _forms.Schema(
                    {
                        _forms.Required("presets"): selector.ObjectSelector(
                            selector.ObjectSelectorConfig(
                                fields=fields, multiple=True, label_field="name"
                            )
                        ),
                    }
                ),
                {"presets": presets},
            ),
            errors=errors,
        )

    async def async_step_save_light_presets(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Save the current list under a reusable name."""
        errors = {}
        if user_input is not None:
            name = user_input["name"].strip()
            if name:
                await SavedProfiles.for_hass(self.hass).async_save_preset_list(
                    name, self._current_light_presets()
                )
                return self.async_create_entry(
                    title="", data=dict(self.config_entry.options)
                )
            errors["name"] = "empty_profile_name"
        return self.async_show_form(
            step_id="save_light_presets",
            data_schema=_forms.Schema(
                {_forms.Required("name"): selector.TextSelector()}
            ),
            errors=errors,
        )

    async def async_step_apply_light_presets(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Copy a named list to the current controller."""
        lists = await SavedProfiles.for_hass(self.hass).async_preset_lists()
        if user_input is not None:
            return self.async_create_entry(
                title="",
                data={
                    **self.config_entry.options,
                    CONF_LIGHT_PRESETS: lists[user_input["name"]],
                },
            )
        return self.async_show_form(
            step_id="apply_light_presets",
            data_schema=_forms.Schema(
                {_forms.Required("name"): _topic_picker({name: name for name in lists})}
            ),
        )

    async def async_step_reset_light_presets(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Restore the built-in list for this controller."""
        options = dict(self.config_entry.options)
        options.pop(CONF_LIGHT_PRESETS, None)
        return self.async_create_entry(title="", data=options)

    def _standard_light_actions(self, current: str | None = None) -> dict[str, str]:
        settings = self.config_entry.data | self.config_entry.options
        if not settings.get(CONF_Z2M_LIGHT_TOPIC):
            return STANDARD_LIGHT_ACTIONS
        return {
            action: label
            for action, label in STANDARD_LIGHT_ACTIONS.items()
            if action not in PRESET_DIRECTIONS or action == current
        }

    def _profile_action_options(self) -> dict[str, Any]:
        """Make existing Matter hold directions editable as gesture mappings."""
        options = dict(self.config_entry.options)
        legacy_directions = options.pop(CONF_MATTER_HOLD_DIRECTIONS, {})
        if legacy_directions and (
            source := EntityInput.from_data(self.config_entry.data)
        ):
            options[CONF_LIGHT_ACTION_MAP] = source.legacy_hold_actions(
                legacy_directions
            ) | options.get(CONF_LIGHT_ACTION_MAP, {})
        return options

    def _save_light_action(self, action: str) -> ConfigFlowResult:
        """Save the standard action and replace any custom action for the gesture."""
        options = self._profile_action_options()
        actions = dict(options.get(CONF_LIGHT_ACTION_MAP, {}))
        overrides = dict(options.get(CONF_GESTURE_ACTIONS, {}))
        overrides.pop(self._gesture, None)
        if action == "default":
            actions.pop(self._gesture, None)
        else:
            actions[self._gesture] = action
        for key, mapping in (
            (CONF_LIGHT_ACTION_MAP, actions),
            (CONF_GESTURE_ACTIONS, overrides),
        ):
            if mapping:
                options[key] = mapping
            else:
                options.pop(key, None)
        return self.async_create_entry(title="", data=options)

    async def async_step_button_alias(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose a Matter button to label."""
        source = EntityInput.from_data(self.config_entry.data)
        if source is None or source.kind != INPUT_MATTER:
            return await self.async_step_controller_profile()
        if user_input is not None:
            self._mapped_button = user_input["button"]
            return await self.async_step_edit_button_alias()
        return self.async_show_form(
            step_id="button_alias",
            data_schema=_forms.Schema(
                {
                    _forms.Required("button"): _topic_picker(
                        {
                            button: self._matter_button_name(button)
                            for button in source.entities
                        }
                    ),
                }
            ),
        )

    async def async_step_edit_button_alias(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Save a display alias without changing the button's gesture IDs."""
        options = dict(self.config_entry.options)
        aliases = dict(options.get(CONF_BUTTON_ALIASES, {}))
        if user_input is not None:
            if alias := user_input.get("alias", "").strip():
                aliases[self._mapped_button] = alias
            else:
                aliases.pop(self._mapped_button, None)
            return self.async_create_entry(
                title="", data={**options, CONF_BUTTON_ALIASES: aliases}
            )
        return self.async_show_form(
            step_id="edit_button_alias",
            data_schema=self.add_suggested_values_to_schema(
                _forms.Schema({_forms.Optional("alias"): selector.TextSelector()}),
                {"alias": aliases.get(self._mapped_button, "")},
            ),
        )

    async def async_step_save_controller_profile(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Save this remote's map as a named profile for this model."""
        data = self.config_entry.data
        model = model_key(self.hass, data)
        if model is None:
            return await self.async_step_controller_profile()
        errors = {}
        if user_input is not None:
            profile = await self._async_input_profile()
            portable = translate(
                {
                    **self.config_entry.options,
                    CONF_LIGHT_PRESETS: self._current_light_presets(),
                },
                gesture_keys(self.hass, data, profile),
                button_keys(self.hass, data),
            )
            if portable is None:
                errors["base"] = "missing_profile_input"
            elif not (name := user_input["name"].strip()):
                errors["name"] = "empty_profile_name"
            else:
                await SavedProfiles.for_hass(self.hass).async_save(
                    model, name, portable, default=user_input["model_default"]
                )
                return self.async_create_entry(
                    title="", data=dict(self.config_entry.options)
                )
        return self.async_show_form(
            step_id="save_controller_profile",
            data_schema=self.add_suggested_values_to_schema(
                _forms.Schema(
                    {
                        _forms.Required("name"): selector.TextSelector(),
                        _forms.Required(
                            "model_default", default=True
                        ): selector.BooleanSelector(),
                    }
                ),
                user_input,
            ),
            errors=errors,
        )

    async def async_step_apply_controller_profile(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Copy a saved map to this controller with its own light target."""
        data = self.config_entry.data
        model = model_key(self.hass, data)
        if model is None:
            return await self.async_step_controller_profile()
        profile = await self._async_input_profile()
        saved = await SavedProfiles.for_hass(self.hass).async_read(model)
        available = {
            name: options
            for name, preset in saved.get("profiles", {}).items()
            if (options := bind_profile(self.hass, data, profile, preset)) is not None
        }
        if (
            user_input is not None
            and (options := available.get(user_input["name"])) is not None
        ):
            return self.async_create_entry(
                title="", data={**self.config_entry.options, **options}
            )
        return self.async_show_form(
            step_id="apply_controller_profile",
            data_schema=_forms.Schema(
                {
                    _forms.Required("name"): _topic_picker(
                        {name: name for name in available}
                    ),
                }
            )
            if available
            else None,
            errors={} if available else {"base": "missing_profile_input"},
        )

    async def async_step_gesture_sequences(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose a timed sequence to add or edit."""
        saved = self.config_entry.options.get(CONF_GESTURE_SEQUENCES, [])
        if user_input is not None:
            self._original_sequence = None
            self._sequence_draft = {"name": "", "action": "off", "steps": []}
            if user_input["sequence"] != "new":
                sequence = saved[int(user_input["sequence"])]
                self._original_sequence = sequence["name"]
                self._sequence_draft = {**sequence, "steps": list(sequence["steps"])}
                return await self.async_step_sequence_blocks()
            return await self.async_step_sequence_details()
        return self.async_show_form(
            step_id="gesture_sequences",
            data_schema=_forms.Schema(
                {
                    _forms.Required("sequence", default="new"): _topic_picker(
                        {
                            "new": "Add a sequence",
                            **{
                                str(index): item["name"]
                                for index, item in enumerate(saved)
                            },
                        }
                    ),
                }
            ),
        )

    async def async_step_sequence_details(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Name a sequence and choose the action for a complete match."""
        if user_input is not None and (name := user_input["name"].strip()):
            self._sequence_draft.update(name=name, action=user_input["action"])
            return await self.async_step_sequence_blocks()
        return self._show_sequence_details(
            {"name": "empty_profile_name"} if user_input is not None else {}
        )

    def _show_sequence_details(self, errors: dict[str, str]) -> ConfigFlowResult:
        return self.async_show_form(
            step_id="sequence_details",
            data_schema=self.add_suggested_values_to_schema(
                _forms.Schema(
                    {
                        _forms.Required("name"): selector.TextSelector(),
                        _forms.Required("action"): _topic_picker(
                            self._standard_light_actions(self._sequence_draft["action"])
                        ),
                    }
                ),
                self._sequence_draft,
            ),
            errors=errors,
        )

    async def async_step_sequence_blocks(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the ordered draft and its available editing operations."""
        steps = self._sequence_draft["steps"]
        gestures = self._gesture_choices((await self._async_input_profile()).gestures)
        lines = []
        for index, step in enumerate(steps, start=1):
            label = gestures.get(step["gesture"], step["gesture"])
            timing = f" · wait {step['wait_ms']} ms, then within {step['within_ms']} ms"
            lines.append(f"{index}. {label}{timing if index > 1 else ''}")
        menu = {
            "add_sequence_block": "Add a gesture block",
            "sequence_details": "Edit name or action",
        }
        if steps:
            menu["choose_sequence_block"] = "Edit, move or remove a block"
        if len(steps) >= 2:
            menu["save_gesture_sequence"] = "Save sequence"
        if self._original_sequence is not None:
            menu["remove_gesture_sequence"] = "Remove sequence"
        return self.async_show_menu(
            step_id="sequence_blocks",
            description_placeholders={
                "name": self._sequence_draft["name"],
                "blocks": "\n".join(lines) or "Add at least two gesture blocks.",
            },
            menu_options=menu,
        )

    async def async_step_add_sequence_block(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Append a block to the sequence draft."""
        self._sequence_position = None
        return await self.async_step_edit_sequence_block()

    async def async_step_choose_sequence_block(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose a block to edit, move or remove."""
        if user_input is not None:
            self._sequence_position = int(user_input["position"])
            return await self.async_step_edit_sequence_block()
        gestures = self._gesture_choices((await self._async_input_profile()).gestures)
        return self.async_show_form(
            step_id="choose_sequence_block",
            data_schema=_forms.Schema(
                {
                    _forms.Required("position"): _topic_picker(
                        {
                            str(
                                index
                            ): f"{index + 1}. {gestures.get(step['gesture'], step['gesture'])}"
                            for index, step in enumerate(self._sequence_draft["steps"])
                        }
                    ),
                }
            ),
        )

    async def async_step_edit_sequence_block(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Edit one gesture and its timing relative to the preceding block."""
        steps = self._sequence_draft["steps"]
        index = self._sequence_position
        if user_input is not None:
            if index is not None:
                steps.pop(index)
            if not user_input.get("remove"):
                position = int(user_input.get("position", len(steps)))
                steps.insert(
                    position,
                    {
                        "gesture": user_input["gesture"],
                        "wait_ms": int(user_input.get("wait_ms", 0)),
                        "within_ms": int(
                            user_input.get("within_ms", DEFAULT_MULTI_CLICK_WINDOW)
                        ),
                    },
                )
            return await self.async_step_sequence_blocks()

        fields = {
            _forms.Required("gesture"): _topic_picker(
                self._gesture_choices((await self._async_input_profile()).gestures)
            ),
        }
        if steps:
            fields.update(
                {
                    _forms.Required("wait_ms", default=0): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=0,
                            max=60000,
                            step=1,
                            mode="box",
                            unit_of_measurement="ms",
                        )
                    ),
                    _forms.Required(
                        "within_ms", default=DEFAULT_MULTI_CLICK_WINDOW
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=1,
                            max=60000,
                            step=1,
                            mode="box",
                            unit_of_measurement="ms",
                        )
                    ),
                }
            )
        suggested = dict(steps[index]) if index is not None else {}
        if index is not None:
            fields.update(
                {
                    _forms.Required("position", default=str(index)): _topic_picker(
                        {
                            str(position): str(position + 1)
                            for position in range(len(steps))
                        }
                    ),
                    _forms.Required(
                        "remove", default=False
                    ): selector.BooleanSelector(),
                }
            )
        return self.async_show_form(
            step_id="edit_sequence_block",
            data_schema=self.add_suggested_values_to_schema(
                _forms.Schema(fields), suggested
            ),
        )

    async def async_step_save_gesture_sequence(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Reject ambiguous prefixes and save a complete sequence."""
        options = self.config_entry.options
        saved = [
            item
            for item in options.get(CONF_GESTURE_SEQUENCES, [])
            if item["name"] != self._original_sequence
        ]
        draft = self._sequence_draft
        if len(draft["steps"]) < 2:
            return await self.async_step_sequence_blocks()
        if any(item["name"] == draft["name"] for item in saved):
            return self._show_sequence_details({"name": "duplicate_sequence_name"})
        if any(sequences_conflict(draft, item) for item in saved):
            return self._show_sequence_details({"base": "overlapping_sequence"})
        return self.async_create_entry(
            title="", data={**options, CONF_GESTURE_SEQUENCES: [*saved, draft]}
        )

    async def async_step_remove_gesture_sequence(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Remove the selected sequence."""
        options = self.config_entry.options
        saved = [
            item
            for item in options.get(CONF_GESTURE_SEQUENCES, [])
            if item["name"] != self._original_sequence
        ]
        return self.async_create_entry(
            title="", data={**options, CONF_GESTURE_SEQUENCES: saved}
        )

    def _has_legacy_double_press(self) -> bool:
        data = self.config_entry.data
        return (
            CONF_INPUT_TYPE not in data
            and data.get(CONF_PROFILE, DEFAULT_PROFILE) == DEFAULT_PROFILE
        )

    async def async_step_multi_click_menu(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Group multi-click bindings and their default timeout."""
        return self.async_show_menu(
            step_id="multi_click_menu",
            menu_options={
                "multi_click_actions": "Add or edit multi-click actions",
                "multi_click": "Default time between clicks",
            },
        )

    async def async_step_multi_click(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Save a custom interval or reset to the built-in default."""
        errors: dict[str, str] = {}
        options = dict(self.config_entry.options)
        if user_input is not None:
            window = user_input.get(CONF_MULTI_CLICK_WINDOW)
            if window is None:
                options.pop(CONF_MULTI_CLICK_WINDOW, None)
                return self.async_create_entry(title="", data=options)
            if float(window).is_integer() and window >= 1:
                options[CONF_MULTI_CLICK_WINDOW] = int(window)
                return self.async_create_entry(title="", data=options)
            errors[CONF_MULTI_CLICK_WINDOW] = "invalid_multi_click_window"

        schema = _forms.Schema(
            {
                _forms.Optional(CONF_MULTI_CLICK_WINDOW): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=1, step=1, mode="box", unit_of_measurement="ms"
                    )
                )
            }
        )
        return self.async_show_form(
            step_id="multi_click",
            data_schema=self.add_suggested_values_to_schema(
                schema, options if user_input is None else user_input
            ),
            description_placeholders={"default": str(DEFAULT_MULTI_CLICK_WINDOW)},
            errors=errors,
        )

    async def async_step_multi_click_actions(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose an existing binding or set up a new click count."""
        if user_input is None:
            self._original_multi_click = None
            self._multi_click_binding = None
        bindings = {
            multi_click_gesture(gesture, int(count), self._has_legacy_double_press()): (
                gesture,
                int(count),
            )
            for gesture, counts in self.config_entry.options.get(
                CONF_MULTI_CLICK_ACTIONS, {}
            ).items()
            for count in counts
        }
        if not bindings:
            return await self.async_step_edit_multi_click()
        if user_input is not None:
            self._original_multi_click = bindings.get(user_input["binding"])
            return await self.async_step_edit_multi_click()

        choices = {"new": "Add multi-click action"}
        choices.update(
            {key: f"{gesture} × {count}" for key, (gesture, count) in bindings.items()}
        )
        return self.async_show_form(
            step_id="multi_click_actions",
            data_schema=_forms.Schema(
                {_forms.Required("binding"): _topic_picker(choices)}
            ),
        )

    async def async_step_edit_multi_click(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Set the number of taps and maximum interval for one action."""
        profile = await self._async_input_profile()
        gestures = {
            gesture: label
            for gesture, label in self._gesture_choices(profile.gestures).items()
            if not any(
                action == "release" or action.startswith("hold_")
                for action in profile.actions_for(gesture).values()
            )
        }
        existing = self.config_entry.options.get(CONF_MULTI_CLICK_ACTIONS, {})
        errors: dict[str, str] = {}
        if user_input is not None:
            gesture = user_input["gesture"]
            count = user_input["click_count"]
            window = user_input.get(CONF_MULTI_CLICK_WINDOW)
            if gesture not in gestures:
                errors["gesture"] = "invalid_click_gesture"
            if not float(count).is_integer() or count < 2:
                errors["click_count"] = "invalid_click_count"
            if window is not None and (not float(window).is_integer() or window < 1):
                errors[CONF_MULTI_CLICK_WINDOW] = "invalid_multi_click_window"
            if not errors:
                count = int(count)
                if (gesture, count) != self._original_multi_click and (
                    str(count) in existing.get(gesture, {})
                ):
                    errors["click_count"] = "duplicate_click_count"
                else:
                    self._multi_click_binding = (
                        gesture,
                        count,
                        int(window) if window is not None else None,
                    )
                    legacy = self._has_legacy_double_press()
                    self._gesture = multi_click_gesture(gesture, count, legacy)
                    previous = (
                        multi_click_gesture(*self._original_multi_click, legacy)
                        if self._original_multi_click is not None
                        else self._gesture
                    )
                    overrides = self.config_entry.options.get(CONF_GESTURE_ACTIONS, {})
                    self._draft_actions = normalize_matter_targets(
                        overrides.get(previous) or []
                    )
                    return await self.async_step_compose_actions()

        if user_input is None and self._original_multi_click is not None:
            gesture, count = self._original_multi_click
            user_input = {"gesture": gesture, "click_count": count}
            if (window := existing[gesture][str(count)]) is not None:
                user_input[CONF_MULTI_CLICK_WINDOW] = window

        return self.async_show_form(
            step_id="edit_multi_click",
            data_schema=self.add_suggested_values_to_schema(
                _forms.Schema(
                    {
                        _forms.Required("gesture"): _topic_picker(gestures),
                        _forms.Required(
                            "click_count", default=3
                        ): selector.NumberSelector(
                            selector.NumberSelectorConfig(min=2, step=1, mode="box")
                        ),
                        _forms.Optional(
                            CONF_MULTI_CLICK_WINDOW
                        ): selector.NumberSelector(
                            selector.NumberSelectorConfig(
                                min=1, step=1, mode="box", unit_of_measurement="ms"
                            )
                        ),
                    }
                ),
                user_input,
            ),
            description_placeholders={
                "default": str(
                    self.config_entry.options.get(
                        CONF_MULTI_CLICK_WINDOW, DEFAULT_MULTI_CLICK_WINDOW
                    )
                )
            },
            errors=errors,
        )

    async def async_step_remove_multi_click(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Remove the selected multi-click binding."""
        if user_input is not None:
            return self._save_action(None, use_default=True)
        return self.async_show_form(
            step_id="remove_multi_click", data_schema=_forms.Schema({})
        )

    def _controller_base_topic(self) -> str:
        data = self.config_entry.data
        return (
            data.get(CONF_Z2M_BASE_TOPIC)
            or data.get(CONF_TOPIC, "").rpartition("/")[0]
            or DEFAULT_BASE_TOPIC
        )

    async def async_step_hold_targets(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose the lights that respond to brightness holds."""
        entry = self.config_entry
        errors: dict[str, str] = {}
        if user_input is not None:
            topics = user_input.get(CONF_HOLD_Z2M_TOPICS, [])
            command_topics = []
            for topic in topics:
                settings = {CONF_Z2M_LIGHT_TOPIC: topic}
                if _target_errors(settings, entry.data.get(CONF_TOPIC)):
                    errors[CONF_HOLD_Z2M_TOPICS] = "invalid_target_topic"
                    break
                if command_topic := _z2m_command_topic(settings):
                    command_topics.append(command_topic)

            if not errors:
                return self.async_create_entry(
                    title="",
                    data={
                        **entry.options,
                        CONF_HOLD_MATTER_LIGHTS: list(
                            dict.fromkeys(user_input.get(CONF_HOLD_MATTER_LIGHTS, []))
                        ),
                        CONF_HOLD_Z2M_TOPICS: list(dict.fromkeys(command_topics)),
                    },
                )

        selected = entry.options if user_input is None else user_input
        choices = await self._async_target_choices(
            selected.get(CONF_HOLD_Z2M_TOPICS, [])
        )
        schema = _forms.Schema(
            {
                _forms.Optional(CONF_HOLD_MATTER_LIGHTS): _matter_lights,
                _forms.Optional(CONF_HOLD_Z2M_TOPICS): _topic_picker(
                    choices, multiple=True
                ),
            }
        )
        return self.async_show_form(
            step_id="hold_targets",
            data_schema=self.add_suggested_values_to_schema(schema, selected),
            errors=errors,
        )

    async def async_step_light_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Discover and save light targets on the same form."""
        entry = self.config_entry
        default_base = self._controller_base_topic()
        saved_base = entry.options.get(CONF_Z2M_TARGET_BASE_TOPIC) or default_base
        base = self._light_discovery_base or saved_base
        errors: dict[str, str] = {}
        values = entry.data | entry.options

        if user_input is not None:
            values = _z2m_target_input(user_input)
            requested_base = (
                (values.get(CONF_Z2M_TARGET_BASE_TOPIC) or "").strip().rstrip("/")
            )
            requested_base = requested_base or default_base
            if not valid_base_topic(requested_base):
                errors[CONF_Z2M_TARGET_BASE_TOPIC] = "invalid_base_topic"
            elif requested_base != base:
                # A changed base refreshes the picker before saving the form.
                base = requested_base
            else:
                errors = _target_errors(values, entry.data.get(CONF_TOPIC))
                if not errors:
                    options = {
                        **entry.options,
                        CONF_LIGHT: None,
                        CONF_HA_LIGHT: None,
                        **values,
                        CONF_Z2M_LIGHT_TOPIC: _z2m_command_topic(values),
                    }
                    if base == default_base:
                        options.pop(CONF_Z2M_TARGET_BASE_TOPIC, None)
                    else:
                        options[CONF_Z2M_TARGET_BASE_TOPIC] = base
                    return self.async_create_entry(title="", data=options)

        self._light_discovery_base = base
        if CONF_Z2M_TARGET_BASE_TOPIC not in errors:
            values[CONF_Z2M_TARGET_BASE_TOPIC] = base
        current_topic = values.get(CONF_Z2M_LIGHT_TOPIC)
        choices = await self._async_target_choices(
            [current_topic] if current_topic else [], base=base
        )
        schema = _forms.Schema(
            {
                _forms.Optional(CONF_LIGHT): _matter_light,
                _forms.Optional(CONF_HA_LIGHT): _ha_light,
                _forms.Optional(CONF_Z2M_LIGHT_TOPIC): _z2m_target_picker(choices),
                _forms.Optional(CONF_Z2M_TARGET_BASE_TOPIC): selector.TextSelector(),
                _forms.Required(
                    CONF_RATE, default=DEFAULT_RATE
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=1, max=254, step=1, mode="box")
                ),
                _forms.Required(
                    CONF_MAX_HOLD, default=DEFAULT_MAX_HOLD
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=1, max=60, step=1, mode="box")
                ),
            }
        )
        return _show_z2m_target_form(
            self,
            step_id="light_settings",
            data_schema=self.add_suggested_values_to_schema(
                schema,
                {key: value for key, value in values.items() if value is not None},
            ),
            errors=errors,
        )

    async def async_step_button_actions(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Group individual gestures, sequences and multi-click actions."""
        menu = {
            "edit_gesture": "Map a gesture",
            "gesture_sequences": "Gesture sequences",
            "multi_click_menu": "Multi-click actions",
        }
        options = self.config_entry.options
        if options.get(CONF_HOLD_MATTER_LIGHTS) or options.get(CONF_HOLD_Z2M_TOPICS):
            menu["hold_targets"] = "Existing hold targets"
        return self.async_show_menu(step_id="button_actions_menu", menu_options=menu)

    async def async_step_edit_gesture(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose the gesture to customize."""
        gestures = self._gesture_choices((await self._async_input_profile()).gestures)
        if self._has_legacy_double_press():
            gestures.update(
                {gesture: gesture for gesture in RODRET_DOUBLE_ACTIONS.values()}
            )
        if user_input is not None:
            self._gesture = user_input["gesture"]
            return await self.async_step_action_mode()

        options = self._profile_action_options()
        overrides = options.get(CONF_LIGHT_ACTION_MAP, {}) | options.get(
            CONF_GESTURE_ACTIONS, {}
        )
        return self.async_show_form(
            step_id="edit_gesture",
            data_schema=_forms.Schema(
                {
                    _forms.Required("gesture"): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=[
                                selector.SelectOptionDict(
                                    value=gesture,
                                    label=(
                                        f"{gestures[gesture]} *"
                                        if gesture in overrides
                                        else gestures[gesture]
                                    ),
                                )
                                for gesture in sorted(gestures)
                            ],
                            mode=selector.SelectSelectorMode.DROPDOWN,
                        )
                    )
                }
            ),
        )

    def _matter_button_name(self, entity_id: str) -> str:
        if alias := self.config_entry.options.get(CONF_BUTTON_ALIASES, {}).get(
            entity_id
        ):
            return alias
        entry = er.async_get(self.hass).async_get(entity_id)
        state = self.hass.states.get(entity_id)
        name = (entry.name or entry.original_name if entry else None) or (
            state.name if state is not None else entity_id
        )
        device_id = self.config_entry.data.get(CONF_DEVICE_ID)
        device = dr.async_get(self.hass).async_get(device_id) if device_id else None
        device_name = (device.name_by_user or device.name) if device else None
        return name.removeprefix(f"{device_name} ") if device_name else name

    def _gesture_choices(self, gestures: frozenset[str]) -> dict[str, str]:
        if self.config_entry.data.get(CONF_INPUT_TYPE) != INPUT_MATTER:
            return {gesture: gesture for gesture in gestures}

        choices = {}
        entities = self.config_entry.data.get(CONF_INPUT_ENTITIES, {})
        aliases = self.config_entry.options.get(CONF_BUTTON_ALIASES, {})
        single_alias = aliases.get(next(iter(entities))) if len(entities) == 1 else None
        for gesture in gestures:
            entity_id, separator, event_type = gesture.partition(":")
            choices[gesture] = (
                f"{self._matter_button_name(entity_id)} · {matter_gesture_name(event_type)}"
                if separator
                else (
                    f"{single_alias} · {matter_gesture_name(gesture)}"
                    if single_alias
                    else matter_gesture_name(gesture)
                )
            )
        return choices

    async def _async_input_profile(self) -> ControllerProfile:
        data = self.config_entry.data
        if (source := EntityInput.from_data(data)) is not None:
            return source.profile(
                self.hass, self.config_entry.options.get(CONF_MATTER_HOLD_DIRECTIONS)
            )
        integration = INPUT_ZHA if data.get(CONF_INPUT_TYPE) == INPUT_ZHA else "z2m"
        profiles = await self.hass.async_add_executor_job(load_profiles, integration)
        return profiles[data.get(CONF_PROFILE, DEFAULT_PROFILE)]

    async def async_step_action_mode(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose one action for the selected gesture."""
        options = self._profile_action_options()
        overrides = options.get(CONF_GESTURE_ACTIONS, {})
        legacy_double = (
            self._has_legacy_double_press()
            and self._gesture in RODRET_DOUBLE_ACTIONS.values()
        )
        if user_input is not None:
            mode = user_input["mode"]
            if mode == "custom":
                self._draft_actions = normalize_matter_targets(
                    overrides.get(self._gesture) or []
                )
                return await self.async_step_compose_actions()
            if mode == "disabled":
                return self._save_action(None)
            if legacy_double:
                return self._save_action(None, use_default=True)
            return self._save_light_action(mode)

        current = options.get(CONF_LIGHT_ACTION_MAP, {}).get(self._gesture, "default")
        if self._gesture in overrides:
            current = "disabled" if overrides[self._gesture] is None else "custom"
        choices = {
            "default": "Use built-in action",
            "custom": "Custom Home Assistant actions",
        }
        if not legacy_double:
            choices.update(self._standard_light_actions(current))
        choices["disabled"] = "Do nothing"
        return self.async_show_form(
            step_id="action_mode",
            description_placeholders={
                "gesture": self._gesture_choices(frozenset({self._gesture}))[
                    self._gesture
                ],
            },
            data_schema=_forms.Schema(
                {
                    _forms.Required(
                        "mode", default=current or "disabled"
                    ): _topic_picker(choices)
                }
            ),
        )

    async def async_step_compose_actions(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose the next action or save the sequence."""
        options = {"add_zigbee_action": "Add native Zigbee2MQTT action"}
        if all(
            self.hass.services.has_service(MATTER_LEVEL, service)
            for service in ("move", "stop")
        ):
            options["add_matter_action"] = "Add native Matter action"
        options["action_sequence"] = (
            "Edit all actions" if self._draft_actions else "Add Home Assistant actions"
        )
        if self._draft_actions:
            options["save_action_sequence"] = "Save actions"
        if self._original_multi_click is not None:
            options["remove_multi_click"] = "Remove multi-click action"
        return self.async_show_menu(
            step_id="compose_actions",
            menu_options=options,
            description_placeholders={
                "gesture": self._gesture,
                "count": str(len(self._draft_actions)),
            },
        )

    async def _async_target_choices(
        self, selected: list[str], *, base: str | None = None
    ) -> dict[str, str]:
        base = (
            base
            or self.config_entry.options.get(CONF_Z2M_TARGET_BASE_TOPIC)
            or self._controller_base_topic()
        )
        choices = (
            (await async_discover(self.hass, base, {})).targets
            if valid_base_topic(base)
            else {}
        )
        for topic in selected:
            choices.setdefault(topic, topic)
        return choices

    async def async_step_add_zigbee_action(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Add a native Zigbee2MQTT action with one or more target topics."""
        errors: dict[str, str] = {}
        if user_input is not None:
            topics = {}
            for value in user_input["targets"]:
                topic = command_topic(value)
                if topic is None or topic == self.config_entry.data.get(CONF_TOPIC):
                    errors["targets"] = "invalid_target_topic"
                    break
                topics[topic] = None
            if not errors and topics:
                operation = user_input["operation"]
                data: dict[str, Any] = {"topics": list(topics)}
                service = SERVICE_ZIGBEE_STOP
                if operation != "stop":
                    service = SERVICE_ZIGBEE_MOVE
                    data.update(direction=operation, rate=self._move_rate(user_input))
                self._draft_actions.append(
                    {"action": f"{DOMAIN}.{service}", "data": data}
                )
                return await self.async_step_compose_actions()
            errors.setdefault("targets", "empty_targets")

        choices = await self._async_target_choices(
            user_input["targets"] if user_input is not None else []
        )
        return await self._async_native_form(
            "add_zigbee_action",
            _topic_picker(choices, multiple=True),
            user_input,
            errors,
        )

    async def async_step_add_matter_action(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Add a native Matter action for one or more light entities."""
        errors: dict[str, str] = {}
        if user_input is not None:
            operation = user_input["operation"]
            service = "stop" if operation == "stop" else "move"
            actions = []
            for entity_id in dict.fromkeys(user_input["targets"]):
                action: dict[str, Any] = {
                    "action": f"{MATTER_LEVEL}.{service}",
                    "target": {"entity_id": entity_id},
                }
                if operation != "stop":
                    action["data"] = {
                        "direction": operation,
                        "rate": self._move_rate(user_input),
                    }
                actions.append(action)
            if actions:
                self._draft_actions.append(
                    actions[0] if len(actions) == 1 else {"parallel": actions}
                )
                return await self.async_step_compose_actions()
            errors["targets"] = "empty_targets"

        return await self._async_native_form(
            "add_matter_action", _matter_lights, user_input, errors
        )

    def _move_rate(self, user_input: dict[str, Any]) -> int:
        return int(
            user_input.get(
                CONF_RATE, self.config_entry.options.get(CONF_RATE, DEFAULT_RATE)
            )
        )

    async def _async_native_form(
        self,
        step: str,
        target_picker: selector.Selector,
        user_input: dict[str, Any] | None,
        errors: dict[str, str],
    ) -> ConfigFlowResult:
        if user_input is None:
            actions = (await self._async_input_profile()).actions_for(self._gesture)
            preferred = "Zigbee2MQTT Light" if step == "add_zigbee_action" else "Light"
            fallback = (
                "Light" if preferred == "Zigbee2MQTT Light" else "Zigbee2MQTT Light"
            )
            operation = _native_defaults.get(
                actions.get(preferred) or actions.get(fallback)
            )
            if operation is not None:
                user_input = {"operation": operation}

        schema = _forms.Schema(
            {
                _forms.Required("operation"): _native_operations,
                _forms.Required("targets"): target_picker,
                _forms.Optional(
                    CONF_RATE, default=self._move_rate({})
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=1, max=254, step=1, mode="box")
                ),
            }
        )
        return self.async_show_form(
            step_id=step,
            description_placeholders={"gesture": self._gesture},
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
        )

    async def async_step_action_sequence(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Add any Home Assistant actions or revise the complete draft."""
        errors: dict[str, str] = {}
        sequence = self._draft_actions
        if user_input is not None:
            sequence = user_input["sequence"]
            if not isinstance(sequence, list) or not all(
                isinstance(action, dict) for action in sequence
            ):
                errors["sequence"] = "invalid_sequence"
            else:
                try:
                    await async_validate_sequence(self.hass, sequence)
                except (vol.Invalid, _forms.Invalid, HomeAssistantError):
                    errors["sequence"] = "invalid_sequence"
                else:
                    self._draft_actions = normalize_matter_targets(sequence)
                    return await self.async_step_compose_actions()

        schema = _forms.Schema({_forms.Required("sequence"): selector.ActionSelector()})
        return self.async_show_form(
            step_id="action_sequence",
            description_placeholders={"gesture": self._gesture},
            data_schema=self.add_suggested_values_to_schema(
                schema, {"sequence": sequence} if isinstance(sequence, list) else None
            ),
            errors=errors,
        )

    async def async_step_save_action_sequence(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Validate all draft actions before saving the gesture override."""
        if not self._draft_actions:
            return await self.async_step_compose_actions()
        try:
            await async_validate_sequence(self.hass, self._draft_actions)
        except (vol.Invalid, _forms.Invalid, HomeAssistantError):
            return self.async_show_menu(
                step_id="invalid_draft",
                menu_options={"action_sequence": "Edit all actions"},
            )
        return self._save_action(self._draft_actions)

    def _save_action(
        self, sequence: list[dict[str, Any]] | None, *, use_default: bool = False
    ) -> ConfigFlowResult:
        options = dict(self.config_entry.options)
        overrides = dict(options.get(CONF_GESTURE_ACTIONS, {}))
        if self._multi_click_binding is not None:
            counts = {
                gesture: dict(windows)
                for gesture, windows in options.get(
                    CONF_MULTI_CLICK_ACTIONS, {}
                ).items()
            }
            if self._original_multi_click is not None:
                gesture, count = self._original_multi_click
                counts[gesture].pop(str(count))
                if not counts[gesture]:
                    counts.pop(gesture)
                overrides.pop(
                    multi_click_gesture(
                        gesture, count, self._has_legacy_double_press()
                    ),
                    None,
                )
            if not use_default:
                gesture, count, window = self._multi_click_binding
                counts.setdefault(gesture, {})[str(count)] = window
            if counts:
                options[CONF_MULTI_CLICK_ACTIONS] = counts
            else:
                options.pop(CONF_MULTI_CLICK_ACTIONS, None)
        if use_default:
            if self._multi_click_binding is None:
                overrides.pop(self._gesture, None)
        else:
            overrides[self._gesture] = sequence
        if (
            self._multi_click_binding is None
            and sequence is None
            and self._has_legacy_double_press()
        ):
            counts = dict(options.get(CONF_MULTI_CLICK_ACTIONS, {}))
            for gesture, action in RODRET_DOUBLE_ACTIONS.items():
                if action == self._gesture and "2" in counts.get(gesture, {}):
                    windows = dict(counts[gesture])
                    windows.pop("2")
                    if windows:
                        counts[gesture] = windows
                    else:
                        counts.pop(gesture)
                    if counts:
                        options[CONF_MULTI_CLICK_ACTIONS] = counts
                    else:
                        options.pop(CONF_MULTI_CLICK_ACTIONS, None)
                    break
        if overrides:
            options[CONF_GESTURE_ACTIONS] = overrides
        else:
            options.pop(CONF_GESTURE_ACTIONS, None)
        return self.async_create_entry(title="", data=options)
