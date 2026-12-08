"""Set up a Zigbee2MQTT controller in Home Assistant."""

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
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import selector

from .action_sequence import async_validate_sequence
from .const import (
    CONF_GESTURE_ACTIONS,
    CONF_HOLD_MATTER_LIGHTS,
    CONF_HOLD_Z2M_TOPICS,
    CONF_LIGHT,
    CONF_MAX_HOLD,
    CONF_OFF_OVERRIDE,
    CONF_PROFILE,
    CONF_RATE,
    CONF_TOPIC,
    CONF_Z2M_BASE_TOPIC,
    CONF_Z2M_LIGHT_TOPIC,
    DEFAULT_MAX_HOLD,
    DEFAULT_RATE,
    DOMAIN,
    RODRET_DOUBLE_ACTIONS,
)
from .profiles import DEFAULT_PROFILE, ControllerProfile, load_profiles
from .z2m_discovery import (
    DEFAULT_BASE_TOPIC,
    DiscoveryCatalog,
    async_discover,
    valid_base_topic,
)
from .zigbee_light import command_topic

# Home Assistant uses either Voluptuous or Probatio depending on its version.
_forms = getattr(data_entry_flow, "probatio", vol)
_matter_light = selector.EntitySelector(
    selector.EntitySelectorConfig(domain="light", integration="matter")
)


def _target_errors(user_input: dict[str, Any], remote_topic: str) -> dict[str, str]:
    topic = (user_input.get(CONF_Z2M_LIGHT_TOPIC) or "").strip()
    if not topic:
        return {}
    if user_input.get(CONF_LIGHT):
        return {CONF_Z2M_LIGHT_TOPIC: "multiple_targets"}
    if (normalized := command_topic(topic)) is None or normalized == remote_topic:
        return {CONF_Z2M_LIGHT_TOPIC: "invalid_target_topic"}
    return {}


def _z2m_command_topic(user_input: dict[str, Any]) -> str | None:
    return command_topic(user_input.get(CONF_Z2M_LIGHT_TOPIC) or "")


def _topic_picker(
    choices: dict[str, str], *, multiple: bool = False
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
            custom_value=multiple,
            mode=selector.SelectSelectorMode.DROPDOWN,
        )
    )


def _base_topic_schema(default: str) -> Any:
    return _forms.Schema(
        {_forms.Required(CONF_Z2M_BASE_TOPIC, default=default): selector.TextSelector()}
    )


class SuperControllerConfigFlow(ConfigFlow, domain=DOMAIN):
    """Create one controller for each MQTT device topic."""

    _base_topic: str
    _discovery: DiscoveryCatalog

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose discovery or manual setup."""
        return self.async_show_menu(step_id="user", menu_options=["discover", "manual"])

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
                    step_id="discovery_unavailable", menu_options=["discover", "manual"]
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
        }
        if self._discovery.targets:
            fields[_forms.Optional(CONF_Z2M_LIGHT_TOPIC)] = _topic_picker(
                self._discovery.targets
            )
        else:
            fields[_forms.Optional(CONF_Z2M_LIGHT_TOPIC)] = selector.TextSelector()

        return self.async_show_form(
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
                _forms.Optional(CONF_Z2M_LIGHT_TOPIC): selector.TextSelector(),
            }
        )
        return self.async_show_form(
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
        return self.async_create_entry(
            title=f"{profile.name} · {topic}",
            data={
                **user_input,
                CONF_TOPIC: topic,
                CONF_PROFILE: model,
                CONF_Z2M_LIGHT_TOPIC: _z2m_command_topic(user_input),
            },
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> SuperControllerOptions:
        """Reload the controller after its mappings change."""
        return SuperControllerOptions()


class SuperControllerOptions(OptionsFlowWithReload):
    """Edit the target settings or one gesture override."""

    _gesture: str
    _discovered_targets: dict[str, str]

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the options menu."""
        return self.async_show_menu(
            step_id="init",
            menu_options=[
                "light_settings",
                "discover_light",
                "button_actions",
            ],
        )

    def _controller_base_topic(self) -> str:
        data = self.config_entry.data
        return (
            data.get(CONF_Z2M_BASE_TOPIC)
            or data[CONF_TOPIC].rpartition("/")[0]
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
                if _target_errors(settings, entry.data[CONF_TOPIC]):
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

        base = self._controller_base_topic()
        choices: dict[str, str] = {}
        if valid_base_topic(base):
            choices = (await async_discover(self.hass, base, {})).targets

        selected = entry.options if user_input is None else user_input
        for topic in selected.get(CONF_HOLD_Z2M_TOPICS, []):
            choices.setdefault(topic, topic)
        schema = _forms.Schema(
            {
                _forms.Optional(CONF_HOLD_MATTER_LIGHTS): selector.EntitySelector(
                    selector.EntitySelectorConfig(
                        domain="light", integration="matter", multiple=True
                    )
                ),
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

    async def async_step_discover_light(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Read a bridge catalog for a new native light target."""
        base = self._controller_base_topic()
        errors: dict[str, str] = {}
        if user_input is not None:
            base = user_input[CONF_Z2M_BASE_TOPIC].strip().rstrip("/")
            if valid_base_topic(base):
                catalog = await async_discover(self.hass, base, {})
                if catalog.targets:
                    self._discovered_targets = catalog.targets
                    return await self.async_step_discovered_light()
                return self.async_show_menu(
                    step_id="discovery_unavailable",
                    menu_options=["discover_light", "light_settings"],
                )
            errors[CONF_Z2M_BASE_TOPIC] = "invalid_base_topic"

        return self.async_show_form(
            step_id="discover_light",
            data_schema=_base_topic_schema(base),
            errors=errors,
        )

    async def async_step_discovered_light(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Save the discovered target while keeping the other controller options."""
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = _target_errors(user_input, self.config_entry.data[CONF_TOPIC])
            if not errors:
                return self.async_create_entry(
                    title="",
                    data={
                        **self.config_entry.options,
                        CONF_LIGHT: None,
                        CONF_Z2M_LIGHT_TOPIC: user_input[CONF_Z2M_LIGHT_TOPIC],
                    },
                )

        current = (self.config_entry.data | self.config_entry.options).get(
            CONF_Z2M_LIGHT_TOPIC
        )
        schema = _forms.Schema(
            {
                _forms.Required(CONF_Z2M_LIGHT_TOPIC): _topic_picker(
                    self._discovered_targets
                )
            }
        )
        return self.async_show_form(
            step_id="discovered_light",
            data_schema=self.add_suggested_values_to_schema(
                schema,
                {CONF_Z2M_LIGHT_TOPIC: current}
                if current in self._discovered_targets
                else None,
            ),
            errors=errors,
        )

    async def async_step_light_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Update light settings while preserving gesture mappings."""
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = _target_errors(user_input, self.config_entry.data[CONF_TOPIC])
            if not errors:
                options = {
                    **self.config_entry.options,
                    CONF_LIGHT: None,
                    **user_input,
                    CONF_Z2M_LIGHT_TOPIC: _z2m_command_topic(user_input),
                }
                if CONF_OFF_OVERRIDE not in user_input:
                    options.pop(CONF_OFF_OVERRIDE, None)
                return self.async_create_entry(title="", data=options)

        schema = _forms.Schema(
            {
                _forms.Optional(CONF_LIGHT): _matter_light,
                _forms.Optional(CONF_Z2M_LIGHT_TOPIC): selector.TextSelector(),
                _forms.Optional(CONF_OFF_OVERRIDE): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain=["scene", "script"])
                ),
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
        return self.async_show_form(
            step_id="light_settings",
            data_schema=self.add_suggested_values_to_schema(
                schema,
                {
                    key: value
                    for key, value in (
                        user_input
                        if user_input is not None
                        else self.config_entry.data | self.config_entry.options
                    ).items()
                    if value is not None
                },
            ),
            errors=errors,
        )

    async def async_step_button_actions(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the menu for individual gestures and shared hold targets."""
        options = self.config_entry.options
        if options.get(CONF_HOLD_MATTER_LIGHTS) or options.get(CONF_HOLD_Z2M_TOPICS):
            return self.async_show_menu(
                step_id="button_actions_menu",
                menu_options={
                    "edit_gesture": "Edit a gesture",
                    "hold_targets": "Existing hold targets",
                },
            )
        return await self.async_step_edit_gesture()

    async def async_step_edit_gesture(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose the gesture to customize."""
        model = self.config_entry.data.get(CONF_PROFILE, DEFAULT_PROFILE)
        profiles = await self.hass.async_add_executor_job(load_profiles)
        gestures = set(profiles[model].gestures)
        if model == DEFAULT_PROFILE:
            gestures.update(RODRET_DOUBLE_ACTIONS.values())
        if user_input is not None:
            self._gesture = user_input["gesture"]
            return await self.async_step_action_mode()

        overrides = self.config_entry.options.get(CONF_GESTURE_ACTIONS, {})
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
                                        f"{gesture} *"
                                        if gesture in overrides
                                        else gesture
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

    async def async_step_action_mode(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose the profile default, a custom sequence, or disabled."""
        overrides = self.config_entry.options.get(CONF_GESTURE_ACTIONS, {})
        if user_input is not None:
            mode = user_input["mode"]
            if mode == "custom":
                return await self.async_step_action_sequence()
            if mode == "disabled":
                return self._save_action(None)
            return self._save_action(None, use_default=True)

        current = "default"
        if self._gesture in overrides:
            current = "disabled" if overrides[self._gesture] is None else "custom"
        return self.async_show_form(
            step_id="action_mode",
            description_placeholders={"gesture": self._gesture},
            data_schema=_forms.Schema(
                {
                    _forms.Required("mode", default=current): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=["default", "custom", "disabled"],
                            translation_key="gesture_mode",
                            mode=selector.SelectSelectorMode.LIST,
                        )
                    )
                }
            ),
        )

    async def async_step_action_sequence(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Validate a sequence and store the editor's original configuration."""
        errors: dict[str, str] = {}
        existing = self.config_entry.options.get(CONF_GESTURE_ACTIONS, {}).get(
            self._gesture
        )
        sequence = existing
        if user_input is not None:
            sequence = user_input["sequence"]
            if not isinstance(sequence, list) or not sequence:
                errors["sequence"] = "empty_sequence"
            elif not all(isinstance(action, dict) for action in sequence):
                errors["sequence"] = "invalid_sequence"
            else:
                try:
                    await async_validate_sequence(self.hass, sequence)
                except (vol.Invalid, _forms.Invalid, HomeAssistantError):
                    errors["sequence"] = "invalid_sequence"
                else:
                    return self._save_action(sequence)

        schema = _forms.Schema({_forms.Required("sequence"): selector.ActionSelector()})
        return self.async_show_form(
            step_id="action_sequence",
            description_placeholders={"gesture": self._gesture},
            data_schema=self.add_suggested_values_to_schema(
                schema, {"sequence": sequence} if isinstance(sequence, list) else None
            ),
            errors=errors,
        )

    def _save_action(
        self, sequence: list[dict[str, Any]] | None, *, use_default: bool = False
    ) -> ConfigFlowResult:
        options = dict(self.config_entry.options)
        overrides = dict(options.get(CONF_GESTURE_ACTIONS, {}))
        if use_default:
            overrides.pop(self._gesture, None)
        else:
            overrides[self._gesture] = sequence
        if overrides:
            options[CONF_GESTURE_ACTIONS] = overrides
        else:
            options.pop(CONF_GESTURE_ACTIONS, None)
        return self.async_create_entry(title="", data=options)
