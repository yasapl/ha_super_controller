"""Verify transport calls for the expanded light action catalog."""

from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock

from custom_components.super_controller.controller import LightTarget


class LightActionsTest(IsolatedAsyncioTestCase):
    def setUp(self):
        self.attributes = {
            "min_color_temp_kelvin": 2200,
            "max_color_temp_kelvin": 6500,
            "color_temp_kelvin": 4000,
        }
        self.hass = SimpleNamespace(
            states=Mock(
                get=Mock(return_value=SimpleNamespace(attributes=self.attributes))
            ),
            services=SimpleNamespace(async_call=AsyncMock()),
        )
        self.remote = SimpleNamespace(closed=False)

    async def test_temperature_presets_and_steps_on_entity_targets(self):
        for ha_steps in (False, True):
            target = LightTarget(
                self.hass,
                entity_id="light.test",
                command_topic=None,
                use_ha_steps=ha_steps,
            )
            for action, expected in (
                ("on_full_color_temp", 2200),
                ("on_min_color_temp", 6500),
                ("click_colortemp_up", 3636),
                ("click_colortemp_down", 4444),
            ):
                with self.subTest(ha_steps=ha_steps, action=action):
                    await target.async_handle(self.remote, action, {})
                    self.hass.services.async_call.assert_awaited_with(
                        "light",
                        "turn_on",
                        {"entity_id": "light.test", "color_temp_kelvin": expected},
                        blocking=True,
                    )

    async def test_temperature_steps_clamp_and_skip_lights_without_bounds(self):
        target = LightTarget(self.hass, entity_id="light.test", command_topic=None)
        self.attributes["color_temp_kelvin"] = 2200
        await target.async_handle(self.remote, "click_colortemp_up", {})
        self.hass.services.async_call.assert_awaited_once_with(
            "light",
            "turn_on",
            {"entity_id": "light.test", "color_temp_kelvin": 2200},
            blocking=True,
        )
        self.hass.services.async_call.reset_mock()
        self.attributes.clear()
        await target.async_handle(self.remote, "click_colortemp_up", {})
        self.hass.services.async_call.assert_not_called()

    async def test_native_mqtt_commands_use_transport_values(self):
        target = LightTarget(
            self.hass, entity_id=None, command_topic="zigbee2mqtt/test/set"
        )
        target._async_publish = AsyncMock()
        for action, expected in (
            ("on_full_color_temp", {"state": "ON", "color_temp": "warmest"}),
            ("on_min_color_temp", {"state": "ON", "color_temp": "coolest"}),
            ("click_colortemp_up", {"color_temp_step": 25}),
            ("click_colortemp_down", {"color_temp_step": -25}),
            ("on_min_brightness", {"state": "ON", "brightness": 1}),
            ("set_half_brightness", {"state": "ON", "brightness": 127}),
            ("on_full_brightness", {"state": "ON", "brightness": 254}),
        ):
            with self.subTest(action=action):
                await target.async_handle(self.remote, action, {})
                target._async_publish.assert_awaited_with(expected)
