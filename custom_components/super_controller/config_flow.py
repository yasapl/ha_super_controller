"""Set up a Zigbee2MQTT RODRET in Home Assistant."""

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
    CONF_RATE,
    CONF_TOPIC,
    DEFAULT_MAX_HOLD,
    DEFAULT_RATE,
    DOMAIN,
)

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
        errors: dict[str, str] = {}
        if user_input is not None:
            topic = user_input[CONF_TOPIC].strip()
            if (
                topic
                and topic != "zigbee2mqtt/"
                and not any(marker in topic for marker in ("#", "+", "\x00"))
                and len(topic.encode("utf-8")) <= 65535
            ):
                await self.async_set_unique_id(topic)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=f"RODRET · {topic}",
                    data={CONF_TOPIC: topic, CONF_LIGHT: user_input[CONF_LIGHT]},
                )
            errors[CONF_TOPIC] = "invalid_topic"

        schema = _forms.Schema(
            {
                _forms.Required(
                    CONF_TOPIC, description={"suggested_value": "zigbee2mqtt/"}
                ): selector.TextSelector(),
                _forms.Required(CONF_LIGHT): _matter_light,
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
            return self.async_create_entry(title="", data=user_input)

        schema = _forms.Schema(
            {
                _forms.Required(CONF_LIGHT): _matter_light,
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
