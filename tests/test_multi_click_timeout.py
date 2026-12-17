"""Regression coverage for dispatching one action after the last click."""

from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock

from custom_components.super_controller.controller import RemoteController
from custom_components.super_controller.profiles import ControllerProfile


class MultiClickTimeoutTest(IsolatedAsyncioTestCase):
    def make_remote(self, windows):
        self.clock = 0.0
        self.loop = Mock()
        self.loop.time.side_effect = lambda: self.clock
        self.loop.call_later.side_effect = lambda *args: Mock()
        self.events = Mock()
        hass = SimpleNamespace(
            loop=self.loop, bus=SimpleNamespace(async_fire=self.events)
        )
        remote = RemoteController(
            hass=hass,
            entry_id="test",
            topic=None,
            model="test",
            profile=ControllerProfile("test", {"Light": {"press": "on"}}),
            target=None,
            hold_targets=(),
            rate=20,
            max_hold=10,
            multi_click_window=350,
            gesture_actions={},
        )
        remote._multi_click_windows["press"] = windows
        remote._async_execute = AsyncMock()
        return remote

    async def press(self, remote, at):
        self.clock = at
        await remote._async_handle_gesture("press", {"timestamp": at})

    async def test_highest_count_still_waits_after_last_click(self):
        remote = self.make_remote({2: 0.35, 3: 0.35})
        await self.press(remote, 0)
        first_timer = remote._click_bursts["press"].timer
        await self.press(remote, 0.3)
        await self.press(remote, 0.6)
        first_timer.cancel.assert_called_once()
        self.loop.call_later.assert_called_with(
            0.35, remote._multi_click_elapsed, "press"
        )
        self.events.assert_not_called()
        remote._async_execute.assert_not_awaited()

        action, payload = remote._finish_clicks("press")
        self.assertEqual(
            (action, payload), ("press$3", {"timestamp": 0.6, "click_count": 3})
        )
        self.assertEqual(self.events.call_count, 1)
        self.assertEqual(self.events.call_args.args[1]["action"], action)

    async def test_extra_clicks_dispatch_the_highest_completed_count_once(self):
        remote = self.make_remote({2: 0.35, 4: 0.35})
        for at in (0, 0.2, 0.4):
            await self.press(remote, at)
        self.events.assert_not_called()
        action, payload = remote._finish_clicks("press")
        self.assertEqual(
            (action, payload), ("press$2", {"timestamp": 0.2, "click_count": 2})
        )
        self.assertEqual(self.events.call_count, 1)

    async def test_unmatched_burst_falls_back_to_one_single_click(self):
        remote = self.make_remote({3: 0.35})
        await self.press(remote, 0)
        await self.press(remote, 0.2)
        self.events.assert_not_called()
        self.assertEqual(remote._finish_clicks("press"), ("press", {"timestamp": 0.2}))
        self.assertEqual(self.events.call_count, 1)

    async def test_click_after_deadline_starts_a_new_burst(self):
        remote = self.make_remote({2: 0.35})
        await self.press(remote, 0)
        await self.press(remote, 0.36)
        remote._async_execute.assert_awaited_once_with("press", {"timestamp": 0})
        self.assertEqual(self.events.call_count, 1)
        self.assertEqual(remote._click_bursts["press"].count, 1)
