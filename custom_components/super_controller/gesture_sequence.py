"""Match timed sequences against one controller's incoming gestures."""

from dataclasses import dataclass
from typing import TypedDict


class GestureStep(TypedDict):
    gesture: str
    wait_ms: int
    within_ms: int


class GestureSequence(TypedDict):
    name: str
    steps: list[GestureStep]
    action: str


@dataclass
class PendingSequence:
    sequence: GestureSequence
    next_step: int
    previous_ms: int


def sequences_conflict(first: GestureSequence, second: GestureSequence) -> bool:
    """Reject overlapping sequences if either can finish at the same prefix."""
    for index, (left, right) in enumerate(zip(first["steps"], second["steps"])):
        if left["gesture"] != right["gesture"]:
            return False
        if index and (
            left["wait_ms"] >= right["wait_ms"] + right["within_ms"]
            or right["wait_ms"] >= left["wait_ms"] + left["within_ms"]
        ):
            return False
    return True


class GestureSequenceMatcher:
    """Track parallel timing branches without scheduling timeout actions."""

    def __init__(self, sequences: list[GestureSequence]) -> None:
        self._starts: dict[str, list[GestureSequence]] = {}
        for sequence in sequences:
            self._starts.setdefault(sequence["steps"][0]["gesture"], []).append(
                sequence
            )
        self._pending: list[PendingSequence] = []

    def advance(self, gesture: str, now_ms: int) -> tuple[bool, GestureSequence | None]:
        """Return whether the gesture was consumed and any completed sequence."""
        pending = []
        advanced = []
        for candidate in self._pending:
            step = candidate.sequence["steps"][candidate.next_step]
            elapsed = now_ms - candidate.previous_ms
            if elapsed >= step["wait_ms"] + step["within_ms"]:
                continue
            if gesture != step["gesture"]:
                pending.append(candidate)
                continue
            if elapsed < step["wait_ms"]:
                continue
            next_step = candidate.next_step + 1
            if next_step == len(candidate.sequence["steps"]):
                self._pending = []
                return True, candidate.sequence
            advanced.append(PendingSequence(candidate.sequence, next_step, now_ms))

        if advanced:
            self._pending = advanced
            return True, None
        if starts := self._starts.get(gesture):
            self._pending = [
                PendingSequence(sequence, 1, now_ms) for sequence in starts
            ]
            return True, None
        self._pending = pending
        return False, None
