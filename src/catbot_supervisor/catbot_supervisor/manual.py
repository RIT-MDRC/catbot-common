"""Pure bookkeeping for supervised manual targets; no hardware I/O."""

import math
from collections.abc import Mapping
from dataclasses import dataclass

MAX_CLIENT_LENGTH = 128


@dataclass
class ManualTarget:
    position: float
    accepted_at: float
    last_update: float
    streaming: bool


class ManualControl:
    """Track accepted targets and session-local ordering using monotonic time."""

    def __init__(
        self,
        drag_timeout: float = 0.5,
        move_timeout: float = 15.0,
        position_tolerance: float = 1.0,
        velocity_tolerance: float = 1.0,
    ) -> None:
        if not all(
            math.isfinite(x) and x > 0
            for x in (
                drag_timeout,
                move_timeout,
                position_tolerance,
                velocity_tolerance,
            )
        ):
            msg = "manual timeouts must be finite and positive"
            raise ValueError(msg)
        self.position_tolerance = position_tolerance
        self.velocity_tolerance = velocity_tolerance
        self.drag_timeout = drag_timeout
        self.move_timeout = move_timeout
        self.targets = {}
        self.sequences = {}

    def accept(
        self,
        *,
        client: str,
        sequence: int,
        axis: str,
        position: float,
        minimum: float,
        maximum: float,
        now: float,
        streaming: bool,
    ) -> None:
        if not client or len(client) > MAX_CLIENT_LENGTH or not axis:
            msg = "manual client and axis are required"
            raise ValueError(msg)
        if not isinstance(sequence, int) or isinstance(sequence, bool) or sequence < 1:
            msg = "invalid manual command sequence"
            raise ValueError(msg)
        if not all(math.isfinite(x) for x in (position, minimum, maximum, now)):
            msg = "manual values must be finite"
            raise ValueError(msg)
        if minimum >= maximum or not minimum <= position <= maximum:
            msg = "manual target outside configured limits"
            raise ValueError(msg)
        key = (client, axis)
        if sequence <= self.sequences.get(key, 0):
            msg = "manual command out of order"
            raise ValueError(msg)
        self.sequences[key] = sequence
        self.targets[axis] = ManualTarget(position, now, now, streaming)

    def tick(
        self, now: float, feedback: Mapping[str, tuple[bool, float, float]]
    ) -> list[str]:
        """Retire timed-out or settled non-streaming targets; return timed-out axes."""
        timed_out = []
        for axis, target in list(self.targets.items()):
            dragging = (
                target.streaming and 0 <= now - target.last_update <= self.drag_timeout
            )
            if now - target.accepted_at >= self.move_timeout:
                timed_out.append(axis)
                del self.targets[axis]
                continue
            sample = feedback.get(axis)
            if not dragging and sample is not None:
                valid, position, velocity = sample
                if (
                    valid
                    and math.isfinite(position)
                    and math.isfinite(velocity)
                    and abs(position - target.position) <= self.position_tolerance
                    and abs(velocity) <= self.velocity_tolerance
                ):
                    del self.targets[axis]
        return timed_out

    def active(self) -> bool:
        return bool(self.targets)
