"""Read Linux counters without importing Foundation or policy on the Pi."""

import math
import os
from pathlib import Path
from typing import TypedDict


class _HealthSampleOptional(TypedDict, total=False):
    foundation_pid: int


class HealthSample(_HealthSampleOptional):
    """One PiHealth.sample() result; foundation_pid appears once known."""

    sample_monotonic_seconds: float
    cpu_count: int | None
    interface: str
    interface_state: str
    temperature_c: float | None
    system_cpu_headroom_percent: float | None
    foundation_cpu_percent_one_core: float | None
    policy_only_baseline_percent_one_core: float
    baseline_source: str
    errors: list[str]


class PiHealth:
    def __init__(
        self,
        interface: str = "eth0",
        foundation_pid: int = 0,
        proc: Path = Path("/proc"),
        sys: Path = Path("/sys"),
    ) -> None:
        if not interface or Path(interface).name != interface:
            raise ValueError("Expected a network interface name")
        self.interface, self.pid = interface, foundation_pid
        self.proc, self.sys = proc, sys
        self.previous = None
        self.process_previous = None
        self.ticks_per_second = os.sysconf("SC_CLK_TCK")

    def _cpu_counters(self) -> list[int]:
        return [
            int(v)
            for v in (self.proc / "stat").read_text().splitlines()[0].split()[1:9]
        ]

    def _update_cpu(self, result: HealthSample) -> None:
        counters = self._cpu_counters()
        total, idle = sum(counters), counters[3] + counters[4]
        if self.previous is not None:
            dt, di = total - self.previous[0], idle - self.previous[1]
            if dt > 0 and di >= 0:
                result["system_cpu_headroom_percent"] = 100.0 * di / dt
        self.previous = total, idle

    def sample(self, now: float) -> HealthSample:
        result: HealthSample = {
            "sample_monotonic_seconds": now,
            "cpu_count": os.cpu_count(),
            "interface": self.interface,
            "interface_state": "unknown",
            "temperature_c": None,
            "system_cpu_headroom_percent": None,
            "foundation_cpu_percent_one_core": None,
            "policy_only_baseline_percent_one_core": 50.0,
            "baseline_source": (
                "reported last-weekend policy-only measurement; approximate"
            ),
            "errors": [],
        }
        try:
            self._update_cpu(result)
        except (OSError, ValueError, IndexError) as error:
            result["errors"].append(f"cpu: {error}")
        try:
            self._sample_foundation(result, now)
        except (OSError, ValueError, IndexError) as error:
            result["errors"].append(f"foundation: {error}")
            self.pid = 0
            self.process_previous = None
        try:
            result["interface_state"] = (
                (self.sys / "class/net" / self.interface / "operstate")
                .read_text()
                .strip()
            )
        except OSError as error:
            result["errors"].append(f"network: {error}")
        try:
            result["temperature_c"] = self._temperature_c()
        except (OSError, ValueError) as error:
            result["errors"].append(f"temperature: {error}")
        return result

    def _sample_foundation(self, result: HealthSample, now: float) -> None:
        if not self.pid:
            matches = []
            for entry in self.proc.iterdir():
                if not entry.name.isdecimal():
                    continue
                try:
                    args = (entry / "cmdline").read_bytes().split(b"\0")
                except OSError:
                    continue
                if b"foundation.main" in args or any(
                    arg.endswith(
                        (b"/foundation/main", b"/foundation/foundation/main.py")
                    )
                    for arg in args
                ):
                    matches.append(int(entry.name))
            if len(matches) != 1:
                raise ValueError("Set foundation_pid: expected one Foundation process")
            self.pid = matches[0]
        # comm may contain spaces/parentheses; fields after its final ')'
        # start at stat field 3.
        fields = (
            (self.proc / str(self.pid) / "stat").read_text().rsplit(")", 1)[1].split()
        )
        ticks, started = int(fields[11]) + int(fields[12]), int(fields[19])
        if self.process_previous is not None:
            previous_ticks, previous_now, previous_started = self.process_previous
            if (
                started == previous_started
                and now > previous_now
                and ticks >= previous_ticks
            ):
                result["foundation_cpu_percent_one_core"] = (
                    100
                    * (ticks - previous_ticks)
                    / self.ticks_per_second
                    / (now - previous_now)
                )
        self.process_previous = ticks, now, started
        result["foundation_pid"] = self.pid

    def _temperature_c(self) -> float:
        temperature = (
            float((self.sys / "class/thermal/thermal_zone0/temp").read_text()) / 1000
        )
        if not math.isfinite(temperature):
            raise ValueError("non-finite temperature")
        return temperature


def compute_warning(sample: HealthSample, min_headroom: float = 10.0) -> str:
    """Report CPU telemetry and capacity without gating motion."""
    issues = [
        error for error in sample["errors"] if error.startswith(("cpu:", "foundation:"))
    ]
    headroom = sample["system_cpu_headroom_percent"]
    if headroom is None:
        issues.append("Pi CPU headroom unavailable")
    elif headroom < min_headroom:
        issues.append(f"Pi CPU headroom low: {headroom:.1f}%")
    if sample["foundation_cpu_percent_one_core"] is None:
        issues.append("Foundation CPU measurement unavailable")
    return "; ".join(issues)


def health_reason(
    sample: HealthSample, min_headroom: float = 10.0, max_temperature: float = 80.0
) -> str:
    """Require network and temperature health; CPU conditions are advisory."""
    errors = [
        error
        for error in sample["errors"]
        if not error.startswith(("cpu:", "foundation:"))
    ]
    if errors:
        return "Pi health unavailable: " + "; ".join(errors)
    if sample["interface_state"] != "up":
        return "Pi network interface is not up"
    if sample["temperature_c"] is None or sample["temperature_c"] >= max_temperature:
        return "Pi temperature exceeds limit or is unknown"
    return ""
