"""Which network interface a run used and how much traffic went through it."""

import subprocess
import sys
from pathlib import Path

import psutil
from pydantic import BaseModel

# Interfaces that never carry internet traffic: loopback (the local Chroma
# server's traffic), and Docker's bridges and per-container links on Linux.
VIRTUAL_INTERFACE_PREFIXES = ("lo", "docker", "veth", "br-")


class InterfaceTraffic(BaseModel):
    """Traffic through one network interface between two counter readings."""

    name: str
    bytes_received: int
    bytes_sent: int


def read_counters() -> dict[str, tuple[int, int]]:
    """Bytes (received, sent) so far per physical interface, for all programs on the machine."""
    return {
        name: (counters.bytes_recv, counters.bytes_sent)
        for name, counters in psutil.net_io_counters(pernic=True).items()
        if not name.startswith(VIRTUAL_INTERFACE_PREFIXES)
    }


def busiest_interface(
    before: dict[str, tuple[int, int]], after: dict[str, tuple[int, int]]
) -> InterfaceTraffic | None:
    """The interface that received the most bytes between two readings, or None if none did."""
    traffic = [
        InterfaceTraffic(
            name=name,
            # Counters reset when an interface restarts, so a drop counts as no traffic.
            bytes_received=max(received - before.get(name, (0, 0))[0], 0),
            bytes_sent=max(sent - before.get(name, (0, 0))[1], 0),
        )
        for name, (received, sent) in after.items()
    ]
    busiest = max(traffic, key=lambda t: t.bytes_received, default=None)
    return busiest if busiest and busiest.bytes_received else None


def link_speed_mbps(name: str) -> int | None:
    """The interface's link speed in Mbit/s, or None if the OS doesn't report it (macOS Wi-Fi)."""
    stats = psutil.net_if_stats().get(name)
    return stats.speed if stats and stats.speed else None


def interface_kind(name: str) -> str | None:
    """'Wi-Fi', 'Ethernet' or another hardware type for the interface, or None if unknown."""
    if sys.platform == "darwin":
        try:
            output = subprocess.run(
                ["networksetup", "-listallhardwareports"],
                capture_output=True,
                text=True,
                timeout=5,
                check=True,
            ).stdout
        except OSError, subprocess.SubprocessError:
            return None
        return parse_hardware_ports(output).get(name)
    if sys.platform.startswith("linux"):
        device = Path("/sys/class/net") / name
        if not device.exists():
            return None
        return "Wi-Fi" if (device / "wireless").exists() else "Ethernet"
    return None


def parse_hardware_ports(output: str) -> dict[str, str]:
    """Map device names to hardware port names in `networksetup -listallhardwareports` output."""
    ports: dict[str, str] = {}
    port: str | None = None
    for line in output.splitlines():
        if line.startswith("Hardware Port: "):
            port = line.removeprefix("Hardware Port: ").strip()
        elif line.startswith("Device: ") and port:
            ports[line.removeprefix("Device: ").strip()] = port
            port = None
    return ports
