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
from homeassistant.helpers import selector

from .const import (
    CONF_LIGHT,
    CONF_MAX_HOLD,
    CONF_OFF_OVERRIDE,
    CONF_PROFILE,
    CONF_RATE,
    CONF_TOPIC,
    DEFAULT_MAX_HOLD,
    DEFAULT_RATE,
    DOMAIN,
)
from .profiles import DEFAULT_PROFILE, load_profiles

# Home Assistant uses either Voluptuous or Probatio depending on its version.
_forms = getattr(data_entry_flow, "probatio", vol)
_matter_light = selector.EntitySelector(
    selector.EntitySelectorConfig(domain="light", integration="matter")
)


class SuperControllerConfigFlow(ConfigFlow, domain=DOMAIN):
    """Create one controller for each MQTT device topic."""

    async def async_step_user(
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
                await self.async_set_unique_id(topic)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=f"{profiles[model].name} · {topic}",
                    data={**user_input, CONF_TOPIC: topic, CONF_PROFILE: model},
                )
            else:
                errors[CONF_TOPIC] = "invalid_topic"

        schema = _forms.Schema(
            {
                _forms.Required(
                    CONF_TOPIC, description={"suggested_value": "zigbee2mqtt/"}
                ): selector.TextSelector(),
                _forms.Required(
                    CONF_PROFILE, default=DEFAULT_PROFILE
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[
                            selector.SelectOptionDict(value=model, label=profile.name)
                            for model, profile in sorted(
                                profiles.items(),
                                key=lambda item: item[1].name.casefold(),
                            )
                        ],
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
                _forms.Optional(CONF_LIGHT): _matter_light,
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> SuperControllerOptions:
        """Reload the controller after its mappings change."""
        return SuperControllerOptions()


class SuperControllerOptions(OptionsFlowWithReload):
    """Configure the light, optional OFF action, and native hold behaviour."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Save the complete options so an omitted override clears it."""
        if user_input is not None:
            return self.async_create_entry(
                title="", data={CONF_LIGHT: None, **user_input}
            )

        schema = _forms.Schema(
            {
                _forms.Optional(CONF_LIGHT): _matter_light,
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
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                schema, self.config_entry.data | self.config_entry.options
            ),
        )
