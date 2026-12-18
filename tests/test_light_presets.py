"""Test BILRESA double-press defaults and reusable light preset lists."""

from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from custom_components.super_controller import config_flow
from custom_components.super_controller.controller import LightTarget
from custom_components.super_controller.entity_input import EntityInput
from custom_components.super_controller.saved_profiles import SavedProfiles, translate


class LightPresetsTest(IsolatedAsyncioTestCase):
    async def test_matter_double_press_moves_through_whites_and_rgb(self):
        presets = [
            {"name": "Warm white", "kelvin": 2000},
            {"name": "Cool white", "kelvin": 6500},
            {"name": "Red", "rgb": [255, 0, 0]},
        ]
        attrs = {
            "supported_color_modes": ["color_temp", "xy"],
            "color_mode": "color_temp",
            "color_temp_kelvin": 2200,
            "min_color_temp_kelvin": 2200,
            "max_color_temp_kelvin": 6000,
        }
        services = SimpleNamespace(async_call=AsyncMock())
        hass = SimpleNamespace(
            states=Mock(get=Mock(return_value=SimpleNamespace(attributes=attrs))),
            services=services,
        )
        target = LightTarget(hass, entity_id="light.matter", command_topic=None)
        remote = SimpleNamespace(closed=False, light_presets=presets)

        for action, expected in (
            ("next_light_preset", {"color_temp_kelvin": 6000}),
            ("next_light_preset", {"rgb_color": (255, 0, 0)}),
            ("next_light_preset", {"color_temp_kelvin": 2200}),
            ("previous_light_preset", {"rgb_color": (255, 0, 0)}),
        ):
            await target.async_handle(remote, action, {})
            services.async_call.assert_awaited_with(
                "light",
                "turn_on",
                {"entity_id": "light.matter", **expected},
                blocking=True,
            )
        self.assertEqual(services.async_call.await_count, 4)

        attrs["supported_color_modes"] = ["color_temp"]
        await target.async_handle(remote, "next_light_preset", {})
        await target.async_handle(remote, "next_light_preset", {})
        services.async_call.assert_awaited_with(
            "light",
            "turn_on",
            {"entity_id": "light.matter", "color_temp_kelvin": 6000},
            blocking=True,
        )

    def test_bilresa_maps_double_press_by_endpoint(self):
        remote = EntityInput(
            "matter",
            {"event.up": ["multi_press_2"], "event.down": ["multi_press_2"]},
            None,
        )
        entries = {
            f"event.{button}": SimpleNamespace(
                device_id="bilresa",
                platform="matter",
                unique_id=f"matter-device-{index}-GenericSwitch-59-0",
            )
            for index, button in enumerate(("up", "down"), start=1)
        }
        devices = Mock()
        devices.async_get.return_value = SimpleNamespace(model="BILRESA dual button")
        with (
            patch(
                "custom_components.super_controller.entity_input.er.async_get"
            ) as entities,
            patch(
                "custom_components.super_controller.entity_input.dr.async_get",
                return_value=devices,
            ),
        ):
            entities.return_value.async_get.side_effect = entries.get
            profile = remote.profile(Mock())
        self.assertEqual(
            profile.actions_for("event.up:multi_press_2"),
            {"Light": "next_light_preset"},
        )
        self.assertEqual(
            profile.actions_for("event.down:multi_press_2"),
            {"Light": "previous_light_preset"},
        )

    async def test_edit_save_and_apply_named_presets(self):
        flow = config_flow.SuperControllerOptions()
        flow.flow_id, flow.handler, flow.hass = "test", "controller", object()
        presets = [
            {"name": "Warm", "kelvin": 2700},
            {"name": "Purple", "rgb": [165, 40, 255]},
        ]
        store = SimpleNamespace(
            async_save_preset_list=AsyncMock(),
            async_preset_lists=AsyncMock(return_value={"Evening": presets}),
        )
        entry = SimpleNamespace(options={"light_presets": presets})
        with (
            patch.object(type(flow), "config_entry", entry),
            patch.object(SavedProfiles, "for_hass", return_value=store),
        ):
            form = await flow.async_step_edit_light_presets()
            submission = form["data_schema"]({"presets": presets})
            edited = await flow.async_step_edit_light_presets(submission)
            await flow.async_step_save_light_presets({"name": "Evening"})
            applied = await flow.async_step_apply_light_presets({"name": "Evening"})
            invalid = await flow.async_step_edit_light_presets(
                {
                    "presets": [
                        {"name": "Both", "kelvin": 2700, "rgb": [165, 40, 255]}
                    ],
                }
            )
        self.assertEqual(edited["data"]["light_presets"], presets)
        store.async_save_preset_list.assert_awaited_once_with("Evening", presets)
        self.assertEqual(applied["data"]["light_presets"], presets)
        self.assertIn("presets", invalid["errors"])
        self.assertEqual(
            translate({"light_presets": presets}, {}, {})["light_presets"], presets
        )
