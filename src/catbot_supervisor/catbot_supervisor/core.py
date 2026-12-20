"""Deterministic Pi decisions. All deadlines use the Pi monotonic clock."""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from typing import Protocol, runtime_checkable


@runtime_checkable
class _SupportsInt(Protocol):
    def __int__(self) -> int: ...


@runtime_checkable
class _SupportsFloat(Protocol):
    def __float__(self) -> float: ...


@runtime_checkable
class _SupportsIndex(Protocol):
    def __index__(self) -> int: ...


@runtime_checkable
class _SupportsTrunc(Protocol):
    def __trunc__(self) -> int: ...


# Bounded boot grace: a peer that has not been seen yet is "waiting",
# not lost, for this long after the gate first observes time. Motion
# stays blocked either way; only the classification differs, so a cold
# start is not reported as a heartbeat loss while DDS discovery and the
# peer supervisor are still coming up. In BOOT/IDLE the wait does not
# expire at all: the grace clock starts with the Pi supervisor, but the
# Orin chain (chrony waitsync, ping, ROS bring-up) can take far longer,
# and reclassifying never-seen as "lost" made the first enable of a
# cold boot fail while the warm retry succeeded. The enable path
# imposes its own bounded link wait; outside BOOT/IDLE the grace still
# bounds the wait so an established mode reports a genuine absence.
BOOT_GRACE_SECONDS = 15.0

# The gate has no estimate of the Orin's wall-clock offset (the clock
# exchange is measured Orin-side), so an action's ROS stamp is only a
# coarse clock-sanity check. Freshness is decided by the monotonic
# receipt age in check() and the strict sequence rule in action(); a
# tight wall-clock bound false-trips on the known Pi<->Orin offset.
STAMP_SANITY_SECONDS = 0.5


class Mode(str, Enum):
    BOOT = "boot"
    IDLE = "idle"
    READY = "ready"
    HOLDING = "holding"
    RUNNING = "running"
    DEGRADED = "degraded"
    EMERGENCY = "emergency"
    SHUTDOWN = "shutdown"


@dataclass(frozen=True)
class Limits:
    action_age: float = 0.5
    heartbeat_age: float = 1.0
    max_rtt: float = 0.15
    max_jitter: float = 0.05
    future_tolerance: float = 0.05

    def __post_init__(self) -> None:
        if any(not math.isfinite(v) or v <= 0 for v in vars(self).values()):
            raise ValueError("Link limits must be positive and finite")


def status_sequence(value: object) -> int:
    return status_uint64(value)


def status_uint32(value: object) -> int:
    if not isinstance(
        value, (str, bytes, bytearray, _SupportsInt, _SupportsIndex, _SupportsTrunc)
    ):
        return 0
    try:
        integer = int(value)
        if integer < 0:
            return 0
        return min(integer, 4294967295)
    except (TypeError, ValueError, OverflowError):
        return 0


def status_uint64(value: object) -> int:
    if not isinstance(
        value, (str, bytes, bytearray, _SupportsInt, _SupportsIndex, _SupportsTrunc)
    ):
        return 0
    try:
        integer = int(value)
        if integer < 0:
            return 0
        return min(integer, 18446744073709551615)
    except (TypeError, ValueError, OverflowError):
        return 0


def status_float(value: object) -> float:
    if not isinstance(value, (str, bytes, bytearray, _SupportsFloat, _SupportsIndex)):
        return 0.0
    try:
        number = float(value)
        return number if math.isfinite(number) else 0.0
    except (TypeError, ValueError, OverflowError):
        return 0.0


def status_string(value: object) -> str:
    return "" if value is None else str(value)


def status_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    return bool(value)


class ActionGate:
    def __init__(
        self,
        limits: Limits | None = None,
        blend_steps: int = 0,
        freshness_window: float = 1.0,
    ) -> None:
        self._initialize(limits, blend_steps, freshness_window)

    def _initialize(
        self, limits: Limits | None, blend_steps: int, freshness_window: float
    ) -> None:
        if (
            isinstance(blend_steps, bool)
            or not isinstance(blend_steps, int)
            or blend_steps < 0
        ):
            raise ValueError("Blend steps must be a non-negative integer")
        self.limits = limits or Limits()
        self.blend_steps = blend_steps
        self.freshness_window = freshness_window
        self.freshness_latch = FreshnessLatch(freshness_window)
        self.blend_origin = None
        self.blend_step = 0
        self.mode = Mode.BOOT
        self.reason = "boot"
        self.last_rejection = ""
        self.session = ""
        self.heartbeat_sequence = -1
        self.action_sequence = None
        self.heartbeat_at = None
        self.action_at = None
        self.action_stamp = None
        self.orin_degraded = True
        self.orin_degraded_reason = ""
        self.rtt = None
        self.jitter = 0.0
        self.probe_at = None
        self.probes = {}
        self.probe_sequence = 0
        self.boot_at = None
        self.heartbeat_seen = False
        self.probe_seen = False

    def _in_boot_grace(self, now: float) -> bool:
        return self.boot_at is not None and now - self.boot_at <= BOOT_GRACE_SECONDS

    def _never_seen_waits(self, now: float) -> bool:
        """Whether a never-seen peer stream is still "waiting", not lost.

        BOOT/IDLE wait indefinitely (see BOOT_GRACE_SECONDS); other
        modes keep the bounded grace. Motion is blocked either way.
        """
        return self.mode in (Mode.BOOT, Mode.IDLE) or self._in_boot_grace(now)

    def _wait(self, reason: str) -> bool:
        """Block without declaring a loss: the peer has not been seen yet.

        Mirrors trip()'s reason bookkeeping, but a wait never degrades
        the mode and never clears a blend: nothing has failed, the
        stream has simply not begun.
        """
        self.last_rejection = reason
        if self.mode not in (Mode.EMERGENCY, Mode.SHUTDOWN, Mode.HOLDING):
            self.reason = reason
        return False

    def probe(self, now: float) -> int:
        if self.boot_at is None:
            self.boot_at = now
        self.probe_sequence += 1
        self.probes = {
            k: v for k, v in self.probes.items() if now - v <= self.limits.heartbeat_age
        }
        self.probes[self.probe_sequence] = now
        return self.probe_sequence

    def trip(self, reason: str, now: float | None = None) -> bool:
        self.last_rejection = reason
        self.blend_origin = None
        if self.mode not in (Mode.EMERGENCY, Mode.SHUTDOWN, Mode.HOLDING):
            self.reason = reason
        if self.mode in (Mode.READY, Mode.RUNNING):
            if now is not None and not self.freshness_latch.due(reason, now):
                # Freshness-class failure inside its debounce window:
                # forwarding already stops (check/action fail on the
                # trip), but the degraded latch waits for persistence,
                # so a transient gap never strands the gate.
                return False
            self.mode = Mode.DEGRADED
        return False

    def heartbeat(
        self,
        session: str,
        sequence: int,
        degraded: bool,
        probe_id: int,
        now: float,
        reason: str = "",
    ) -> bool:
        if self.boot_at is None:
            self.boot_at = now
        if not session or sequence <= 0:
            return self.trip("missing Orin session", now)
        if self.session and session != self.session:
            if self.mode in (Mode.READY, Mode.RUNNING, Mode.DEGRADED, Mode.EMERGENCY):
                return self.trip(
                    "Orin session changed; explicit recovery required", now
                )
            self.heartbeat_sequence = -1
            self.action_sequence = self.action_at = self.action_stamp = None
            self.rtt = self.probe_at = None
            self.jitter = 0.0
        if sequence <= self.heartbeat_sequence:
            return self.trip("replayed Orin heartbeat", now)
        self.session = session
        self.heartbeat_sequence = sequence
        self.heartbeat_at = now
        self.heartbeat_seen = True
        self.orin_degraded = degraded
        self.orin_degraded_reason = reason.strip() if degraded else ""
        sent = self.probes.pop(probe_id, None)
        if sent is not None:
            self.probe_seen = True
            sample = now - sent
            if self.rtt is not None:
                self.jitter = 0.8 * self.jitter + 0.2 * abs(sample - self.rtt)
            self.rtt, self.probe_at = sample, now
        return self.check(now, require_action=False)

    def _check_heartbeat(self, now: float) -> bool:
        if self.heartbeat_at is None:
            if not self.heartbeat_seen and self._never_seen_waits(now):
                return self._wait("waiting for first Orin heartbeat")
            return self.trip("Orin heartbeat lost", now)
        if not 0 <= now - self.heartbeat_at <= self.limits.heartbeat_age:
            return self.trip("Orin heartbeat lost", now)
        if self.orin_degraded:
            detail = self.orin_degraded_reason
            return self.trip(
                f"Orin reported degraded: {detail}"
                if detail
                else "Orin reported degraded",
                now,
            )
        return True

    def _check_probe(self, now: float) -> bool:
        if (
            self.probe_at is None
            or not 0 <= now - self.probe_at <= self.limits.heartbeat_age
        ):
            if (
                self.probe_at is None
                and not self.probe_seen
                and self._never_seen_waits(now)
            ):
                return self._wait("waiting for first Orin probe echo")
            return self.trip("Orin probe echo lost", now)
        if (
            self.rtt is None
            or self.rtt > self.limits.max_rtt
            or self.jitter > self.limits.max_jitter
        ):
            if self.rtt is None and not self.probe_seen and self._never_seen_waits(now):
                return self._wait("waiting for first Orin probe echo")
            return self.trip("Orin RTT or jitter exceeds limit", now)
        return True

    def check(self, now: float, require_action: bool = True) -> bool:
        if self.boot_at is None:
            self.boot_at = now
        if not self._check_heartbeat(now):
            return False
        if not self._check_probe(now):
            return False
        # Heartbeat, probe echo, RTT and the degraded report have all
        # recovered by this point: a latch armed by a link-class trip
        # (for example during cold-start convergence) must not survive
        # to turn the next brief gap into an instant emergency. A
        # latch armed by the action stream itself still requires a
        # fresh action below; recovery must cover the stream that
        # tripped.
        self.freshness_latch.clear_link()
        action_fresh = self.action_at is not None and (
            0 <= now - self.action_at <= self.limits.action_age
        )
        if require_action and not action_fresh:
            return self.trip("Orin action stream stale", now)
        if action_fresh:
            self.freshness_latch.clear()
        if self.mode not in (Mode.EMERGENCY, Mode.SHUTDOWN):
            if self.mode in (Mode.READY, Mode.RUNNING) and not action_fresh:
                self.reason = "Orin action stream stale"
            elif self.freshness_latch.tripped_at is None:
                self.reason = "healthy"
        return True

    def action(
        self,
        session: str,
        sequence: int,
        stamp: float,
        wall_now: float,
        now: float,
        names: Sequence[str],
        positions: Sequence[float],
    ) -> bool:
        if self.mode in (Mode.EMERGENCY, Mode.SHUTDOWN, Mode.DEGRADED):
            return False
        if not self.check(now, require_action=False):
            return False
        age = wall_now - stamp
        if session != self.session:
            rejection = "action session mismatch"
        elif sequence <= 0:
            rejection = "invalid action sequence"
        elif self.action_sequence is not None and (
            # Resynchronize gaps only while booting or idle; always
            # reject replay.
            sequence <= self.action_sequence
            or (
                self.mode not in (Mode.BOOT, Mode.IDLE)
                and sequence != self.action_sequence + 1
            )
        ):
            if self.mode == Mode.HOLDING:
                self.action_at = None
            rejection = "action out of sequence"
        elif (
            not math.isfinite(age)
            or not -STAMP_SANITY_SECONDS <= age <= STAMP_SANITY_SECONDS
        ):
            rejection = "stale action or unsynchronized ROS clocks"
        elif self.action_stamp is not None and stamp < self.action_stamp:
            rejection = "action timestamp regressed"
        elif (
            not names
            or len(names) != len(positions)
            or len(set(names)) != len(names)
            or any(not math.isfinite(v) for v in positions)
        ):
            rejection = "malformed policy action"
        else:
            rejection = None
        if rejection is not None:
            return self.trip(rejection, now)
        self.action_sequence, self.action_at, self.action_stamp = sequence, now, stamp
        self.freshness_latch.clear()
        self.reason = "healthy"
        return self.mode == Mode.RUNNING

    def start(self, now: float) -> None:
        if self.mode not in (Mode.READY, Mode.HOLDING):
            raise ValueError("Robot must be ready or holding before running")
        if not self.check(now):
            if self.mode == Mode.HOLDING:
                raise ValueError("Cannot start policy motion: " + self.last_rejection)
            raise ValueError(self.reason)
        self.mode = Mode.RUNNING
        # Every enable edge arms a fresh blend; the node captures the origin
        # with begin_blend before the first action is forwarded.
        self.blend_origin = None
        self.blend_step = 0

    def begin_blend(self, origin: Mapping[str, float]) -> None:
        """Capture the measured pose the next forwarded actions ramp from."""
        if not origin or any(
            not isinstance(value, (int, float))
            or isinstance(value, bool)
            or not math.isfinite(value)
            for value in origin.values()
        ):
            raise ValueError("Blend origin requires finite measured positions")
        self.blend_origin = dict(origin)
        self.blend_step = 0

    def blend_positions(
        self, names: Sequence[str], positions: list[float]
    ) -> list[float]:
        """Cosine-ramp an accepted action from the captured origin.

        Mirrors PolicyRuntime's startup blend: the k-th forwarded action
        uses weight 0.5 - 0.5*cos(pi*k/blend_steps), so the first forwarded
        action reproduces the measured pose exactly and the ramp completes
        at k == blend_steps. The caller must only blend actions the gate
        accepted; the ramp advances once per call.
        """
        if self.blend_origin is None or self.blend_step >= self.blend_steps:
            return positions
        weight = 0.5 - 0.5 * math.cos(math.pi * self.blend_step / self.blend_steps)
        blended = [
            self.blend_origin[name] + weight * (value - self.blend_origin[name])
            if name in self.blend_origin
            else value
            for name, value in zip(names, positions, strict=True)
        ]
        self.blend_step += 1
        if self.blend_step >= self.blend_steps:
            self.blend_origin = None
        return blended

    def emergency(self, reason: str) -> None:
        self.blend_origin = None
        self.mode, self.reason = Mode.EMERGENCY, reason

    def recover(self) -> None:
        if self.mode != Mode.EMERGENCY:
            raise ValueError("Recovery requires emergency mode")
        probe_sequence = self.probe_sequence
        self._initialize(self.limits, self.blend_steps, self.freshness_window)
        self.probe_sequence = probe_sequence
        self.mode = Mode.IDLE
        self.reason = "recovered; explicit startup required"


# Failure reasons that describe link freshness rather than a hard
# fault: the gate's own stream trips, the script-path composite built
# from one, and the Orin-reported degraded details that are themselves
# freshness or action-stream staleness. Anything else (actuator
# faults, malformed or replayed actions, Orin resource/load errors)
# is a hard fault and latches immediately.
_FRESHNESS_REASONS = (
    "Orin heartbeat lost",
    "Orin probe echo lost",
    "Orin RTT or jitter exceeds limit",
    "Orin action stream stale",
)
_FRESHNESS_DEGRADED_DETAILS = (
    "policy action stream unavailable",
    "Pi unavailable",
    "Pi hardware readiness",
    "clock exchange",
    "Pi clock skew",
    "invalid clock exchange",
)
_SCRIPT_LINK_PREFIX = "Link or Foundation lost during script: "


def is_freshness_reason(reason: str) -> bool:
    """Whether a gate failure reason belongs to the freshness class."""
    if reason.startswith(_SCRIPT_LINK_PREFIX):
        reason = reason.removeprefix(_SCRIPT_LINK_PREFIX)
    if reason in _FRESHNESS_REASONS:
        return True
    if reason.startswith("Orin reported degraded: "):
        detail = reason.removeprefix("Orin reported degraded: ")
        return detail.startswith(_FRESHNESS_DEGRADED_DETAILS)
    return False


def is_link_freshness_reason(reason: str) -> bool:
    """Freshness reasons owned by the heartbeat/probe link itself.

    Everything in the freshness class except the action stream: when
    heartbeat and probe echo are fresh again and the Orin no longer
    reports degraded, the failure that armed the latch has recovered
    even if no fresh action has arrived yet.
    """
    if reason.startswith(_SCRIPT_LINK_PREFIX):
        reason = reason.removeprefix(_SCRIPT_LINK_PREFIX)
    return is_freshness_reason(reason) and reason != "Orin action stream stale"


class FreshnessLatch:
    """Delays the emergency latch for freshness-class gate failures.

    Action forwarding already stops on the gate trip itself; this only
    decides when a continuing failure becomes a latched emergency, so a
    transient gap shorter than the window never latches. The window
    mirrors HeartbeatRecovery's stability interval in reverse. Hard
    faults never pass through here: callers latch those immediately.
    """

    def __init__(self, window: float = 1.0) -> None:
        if not math.isfinite(window) or window <= 0:
            raise ValueError("Freshness latch window must be positive and finite")
        self.window = window
        self.tripped_at = None
        self.tripped_reason = None

    def due(self, reason: str, now: float) -> bool:
        """Whether this failure should latch an emergency now.

        Freshness-class failures latch only once the failure has
        persisted for the full window; any other reason latches at
        once and resets the persistence clock. Persistence accumulates
        across freshness reasons, but the latest reason is remembered
        so recovery can clear only the stream that actually tripped.
        """
        if not is_freshness_reason(reason):
            self.clear()
            return True
        if self.tripped_at is None:
            self.tripped_at = now
        self.tripped_reason = reason
        return now - self.tripped_at >= self.window

    def clear(self) -> None:
        self.tripped_at = None
        self.tripped_reason = None

    def clear_link(self) -> None:
        """Clear persistence armed by a link-class trip on link recovery."""
        if self.tripped_reason is not None and is_link_freshness_reason(
            self.tripped_reason
        ):
            self.clear()
