"""Ensure config-flow menus can render without frontend translations."""

from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from custom_components.super_controller import config_flow
from custom_components.super_controller.profiles import ControllerProfile


class MenuLabelsTest(IsolatedAsyncioTestCase):
    def setUp(self):
        self.flow = config_flow.SuperControllerOptions()
        self.flow.flow_id = "test"
        self.flow.handler = "controller"
        self.flow.hass = object()

    async def test_main_menu_labels_are_returned_with_steps(self):
        with patch.object(self.flow, "_matter_hold_buttons", return_value=["button"]):
            result = await self.flow.async_step_init()
        menu = result["menu_options"]
        self.assertEqual(menu["button_mapper"], "Button mapper")
        self.assertEqual(menu["controller_profile"], "Controller profile")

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
