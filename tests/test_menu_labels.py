"""Ensure config-flow menus can render without frontend translations."""

from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from homeassistant.config_entries import OptionsFlowManager

from custom_components.super_controller import config_flow
from custom_components.super_controller.profiles import ControllerProfile


class MenuLabelsTest(IsolatedAsyncioTestCase):
    def setUp(self):
        self.flow = config_flow.SuperControllerOptions()
        self.flow.flow_id = "test"
        self.flow.handler = "controller"
        self.flow.hass = object()

    async def test_main_menu_labels_are_returned_with_steps(self):
        result = await self.flow.async_step_init()
        menu = result["menu_options"]
        self.assertEqual(
            list(menu), ["light_settings", "button_actions", "controller_profile"]
        )
        self.assertEqual(menu["controller_profile"], "Controller profiles")
        entry = SimpleNamespace(options={})
        with patch.object(type(self.flow), "config_entry", entry):
            actions = await self.flow.async_step_button_actions()
        self.assertEqual(
            list(actions["menu_options"]),
            ["edit_gesture", "gesture_sequences", "multi_click_menu"],
        )
        multi = await self.flow.async_step_multi_click_menu()
        self.assertIn("multi_click", multi["menu_options"])

    async def test_button_actions_opens_through_home_assistant_flow_manager(self):
        manager = OptionsFlowManager(self.flow.hass)
        entry = SimpleNamespace(data={"input_type": "entity"}, options={})
        profile = ControllerProfile("test", {"Light": {"press": "on"}})
        with (
            patch.object(manager, "async_create_flow", return_value=self.flow),
            patch.object(type(self.flow), "config_entry", entry),
            patch.object(self.flow, "_async_input_profile", return_value=profile),
        ):
            root = await manager.async_init("controller")
            flow_id = root["flow_id"]
            menu = await manager.async_configure(
                flow_id, {"next_step_id": "button_actions"}
            )
            self.assertIn("edit_gesture", menu["menu_options"])
            await manager.async_configure(flow_id, {"next_step_id": "edit_gesture"})
            action = await manager.async_configure(flow_id, {"gesture": "press"})
            self.assertEqual(action["step_id"], "action_mode")

    async def test_profile_and_sequence_menus_return_labels_for_conditional_steps(self):
        entry = SimpleNamespace(data={"input_type": "matter"})
        store = SimpleNamespace(
            async_read=AsyncMock(return_value={"profiles": {"Default": {}}})
        )
        with (
            patch.object(type(self.flow), "config_entry", entry),
            patch.object(config_flow, "model_key", return_value="matter:test"),
            patch.object(config_flow.SavedProfiles, "for_hass", return_value=store),
        ):
            profile_menu = await self.flow.async_step_controller_profile()
        self.assertEqual(profile_menu["menu_options"]["button_alias"], "Name a button")
        self.assertEqual(
            profile_menu["menu_options"]["apply_controller_profile"],
            "Apply saved profile",
        )

        self.flow._original_sequence = "Two presses"
        self.flow._sequence_draft = {
            "name": "Two presses",
            "action": "off",
            "steps": [{"gesture": "press", "wait_ms": 0, "within_ms": 350}] * 2,
        }
        profile = ControllerProfile("test", {"Light": {"press": "on"}})
        with (
            patch.object(self.flow, "_async_input_profile", return_value=profile),
            patch.object(
                self.flow, "_gesture_choices", return_value={"press": "Press"}
            ),
        ):
            sequence_menu = await self.flow.async_step_sequence_blocks()
        buttons = sequence_menu["menu_options"]
        self.assertEqual(
            buttons["choose_sequence_block"], "Edit, move or remove a block"
        )
        self.assertEqual(buttons["save_gesture_sequence"], "Save sequence")
        self.assertEqual(buttons["remove_gesture_sequence"], "Remove sequence")

    async def test_gesture_editor_shows_and_can_reset_legacy_hold_setting(self):
        entry = SimpleNamespace(
            data={
                "input_type": "matter",
                "input_entities": {
                    "event.test": ["long_press", "long_press_start", "multi_press_1"]
                },
            },
            options={
                "matter_hold_directions": {"event.test": "down"},
                "light_action_map": {"multi_press_1": "on"},
            },
        )
        self.flow._gesture = "long_press"
        with patch.object(type(self.flow), "config_entry", entry):
            form = await self.flow.async_step_action_mode()
            saved = await self.flow.async_step_action_mode({"mode": "default"})
        schema = form["data_schema"]
        marker, action_selector = next(iter(schema.schema.items()))
        options = {item["value"] for item in action_selector.config["options"]}
        self.assertIn("set_half_brightness", options)
        self.assertIn("on_full_color_temp", options)
        self.assertEqual(schema({})[marker.schema], "hold_brightness_down")
        self.assertNotIn("matter_hold_directions", saved["data"])
        self.assertEqual(
            saved["data"]["light_action_map"],
            {"multi_press_1": "on", "long_press_start": "hold_brightness_down"},
        )

    async def test_light_settings_refreshes_discovery_in_place(self):
        entry = SimpleNamespace(
            data={"topic": "zigbee2mqtt/remote"},
            options={"ha_light": "light.current", "rate": 50, "max_hold": 10},
        )
        with (
            patch.object(type(self.flow), "config_entry", entry),
            patch.object(config_flow, "async_discover") as discover,
        ):
            discover.side_effect = [
                SimpleNamespace(targets={"zigbee2mqtt/First": "First"}),
                SimpleNamespace(targets={"second_bridge/Second": "Second"}),
            ]
            form = await self.flow.async_step_light_settings()
            self.assertEqual(form["step_id"], "light_settings")
            refreshed = await self.flow.async_step_light_settings(
                {
                    "ha_light": "light.current",
                    "rate": 40,
                    "max_hold": 10,
                    "z2m_target_base_topic": "second_bridge",
                }
            )
            self.assertEqual(refreshed["step_id"], "light_settings")
            self.assertEqual(discover.await_args.args[1], "second_bridge")
            fields = {
                marker.schema: (marker, selector)
                for marker, selector in refreshed["data_schema"].schema.items()
            }
            self.assertEqual(
                fields["ha_light"][0].description["suggested_value"], "light.current"
            )
            self.assertIn(
                {"value": "second_bridge/Second", "label": "Second"},
                fields["z2m_light_topic"][1].config["options"],
            )
            saved = await self.flow.async_step_light_settings(
                {
                    "z2m_light_topic": "second_bridge/Second",
                    "rate": 40,
                    "max_hold": 10,
                    "z2m_target_base_topic": "second_bridge",
                }
            )
        self.assertIsNone(saved["data"]["ha_light"])
        self.assertEqual(saved["data"]["z2m_light_topic"], "second_bridge/Second/set")
        self.assertEqual(saved["data"]["z2m_target_base_topic"], "second_bridge")
        self.assertEqual(saved["data"]["rate"], 40)
