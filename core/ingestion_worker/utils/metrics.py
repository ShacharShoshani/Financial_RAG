"""Run metrics for sizing hardware: time per step, peak memory and machine details."""

import os
import platform
import resource
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from time import perf_counter


class StepTimer:
    """Adds up the wall-clock seconds spent in each named step across many calls."""

    def __init__(self) -> None:
        self.seconds: dict[str, float] = {}

    @contextmanager
    def step(self, name: str) -> Iterator[None]:
        start = perf_counter()
        try:
            yield
        finally:
            self.add(name, perf_counter() - start)

    def add(self, name: str, seconds: float) -> None:
        """Record time measured elsewhere under a step name."""
        self.seconds[name] = self.seconds.get(name, 0.0) + seconds

    @property
    def total(self) -> float:
        return sum(self.seconds.values())


def format_duration(seconds: float) -> str:
    """Format seconds for people, e.g. '4.2s', '3m 05s' or '1h 02m 03s'."""
    if seconds < 60:
        return f"{seconds:.1f}s"
    minutes, secs = divmod(round(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes:02d}m {secs:02d}s" if hours else f"{minutes}m {secs:02d}s"


def peak_memory_bytes() -> int:
    """Peak resident memory of this process so far, in bytes."""
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    # macOS reports ru_maxrss in bytes, Linux in kilobytes.
    return peak if sys.platform == "darwin" else peak * 1024


def total_memory_bytes() -> int:
    """Physical memory of the machine, in bytes."""
    return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")


def machine_summary() -> str:
    """One line describing the OS, CPU architecture and core count, e.g. 'macOS arm64, 8 cores'."""
    system = "macOS" if sys.platform == "darwin" else platform.system()
    return f"{system} {platform.machine()}, {os.cpu_count()} cores"
