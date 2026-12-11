"""Regression tests for timed, reusable gesture sequences."""

from unittest import TestCase

from custom_components.super_controller.const import (
    CONF_BUTTON_ALIASES,
    CONF_GESTURE_SEQUENCES,
    CONF_LIGHT_ACTION_MAP,
    CONF_MATTER_HOLD_DIRECTIONS,
)
from custom_components.super_controller.gesture_sequence import (
    GestureSequence,
    GestureSequenceMatcher,
    sequences_conflict,
)
from custom_components.super_controller.saved_profiles import translate


def sequence(
    name: str, *gestures: tuple[str, int, int], action: str = "off"
) -> GestureSequence:
    return {
        "name": name,
        "action": action,
        "steps": [
            {"gesture": gesture, "wait_ms": wait, "within_ms": within}
            for gesture, wait, within in gestures
        ],
    }


class GestureSequenceTest(TestCase):
    def test_same_gestures_match_disjoint_timing_windows(self):
        first = ("button1:press", 0, 350)
        fast = sequence("fast", first, first, action="on")
        slow = sequence("slow", first, ("button1:press", 350, 350))
        self.assertFalse(sequences_conflict(fast, slow))

        for elapsed, expected in ((349, fast), (350, slow), (699, slow), (700, None)):
            with self.subTest(elapsed=elapsed):
                matcher = GestureSequenceMatcher([fast, slow])
                self.assertEqual(matcher.advance("button1:press", 0), (True, None))
                self.assertEqual(
                    matcher.advance("button1:press", elapsed), (True, expected)
                )

    def test_wait_and_window_are_relative_to_previous_step(self):
        first = ("button1:press", 0, 350)
        mixed = sequence("mixed", first, first, ("button2:hold", 350, 350))
        matcher = GestureSequenceMatcher([mixed])
        self.assertEqual(matcher.advance("button1:press", 100), (True, None))
        self.assertEqual(matcher.advance("button1:press", 400), (True, None))
        self.assertEqual(matcher.advance("button2:press", 500), (False, None))
        self.assertEqual(matcher.advance("button2:hold", 750), (True, mixed))
        self.assertEqual(matcher.advance("button2:hold", 850), (False, None))

    def test_early_or_expired_event_has_no_match(self):
        mixed = sequence("mixed", ("press", 0, 350), ("hold", 350, 350))

        for elapsed in (349, 700):
            with self.subTest(elapsed=elapsed):
                matcher = GestureSequenceMatcher([mixed])
                matcher.advance("press", 0)
                self.assertEqual(matcher.advance("hold", elapsed), (False, None))
                self.assertEqual(matcher.advance("hold", 500 + elapsed), (False, None))

    def test_conflicts_include_a_shorter_sequence_with_the_same_prefix(self):
        press = ("press", 0, 350)
        double = sequence("double", press, press)
        triple = sequence("triple", press, ("press", 300, 150), press)
        other = sequence("other", press, ("hold", 0, 350))
        self.assertTrue(sequences_conflict(double, triple))
        self.assertFalse(sequences_conflict(double, other))

    def test_profile_rebinds_buttons_and_gestures_without_the_light_target(self):
        settings = {
            CONF_LIGHT_ACTION_MAP: {"old:press": "on"},
            CONF_GESTURE_SEQUENCES: [
                sequence("mixed", ("old:press", 0, 350), ("other:hold", 0, 500))
            ],
            CONF_BUTTON_ALIASES: {"old": "Big red button"},
            CONF_MATTER_HOLD_DIRECTIONS: {"other": "down"},
            "ha_light": "light.old_target",
        }
        portable = translate(
            settings,
            {"old:press": "1:press", "other:hold": "2:hold"},
            {"old": "1", "other": "2"},
        )
        rebound = translate(
            portable,
            {"1:press": "new:press", "2:hold": "another:hold"},
            {"1": "new", "2": "another"},
        )
        self.assertEqual(rebound[CONF_BUTTON_ALIASES], {"new": "Big red button"})
        self.assertEqual(rebound[CONF_MATTER_HOLD_DIRECTIONS], {"another": "down"})
        self.assertEqual(rebound[CONF_LIGHT_ACTION_MAP], {"new:press": "on"})
        self.assertEqual(
            [step["gesture"] for step in rebound[CONF_GESTURE_SEQUENCES][0]["steps"]],
            ["new:press", "another:hold"],
        )
        self.assertNotIn("ha_light", rebound)
        self.assertIsNone(translate(portable, {"1:press": "new:press"}, {"1": "new"}))
