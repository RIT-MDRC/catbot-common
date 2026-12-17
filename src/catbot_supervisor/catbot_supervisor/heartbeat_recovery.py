"""Stable recovery eligibility for communication-only emergencies."""

import math


class HeartbeatRecovery:
    def __init__(self, stable_seconds: float = 1.0) -> None:
        if not math.isfinite(stable_seconds) or stable_seconds <= 0:
            msg = "heartbeat_recovery_seconds must be positive and finite"
            raise ValueError(msg)
        self.stable_seconds = stable_seconds
        self.kind = None
        self.healthy_since = None

    def start(self, reason: str) -> None:
        self.kind = (
            "motor"
            if reason.startswith("Foundation actuator heartbeat unavailable:")
            else "orin"
            if reason
            in (
                "Orin heartbeat lost",
                "Link or Foundation lost during script: Orin heartbeat lost",
            )
            else None
        )
        self.healthy_since = None

    def ready(self, now: float, healthy: bool, faulted: bool = False) -> bool:
        if faulted:
            self.kind = None
        if self.kind is None or not healthy:
            self.healthy_since = None
            return False
        if self.healthy_since is None:
            self.healthy_since = now
        if now - self.healthy_since < self.stable_seconds:
            return False
        self.kind = None
        self.healthy_since = None
        return True
