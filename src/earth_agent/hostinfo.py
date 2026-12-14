"""Power and memory state of the machine, read from the OS directly.

Latency measurements on a laptop are meaningless without this. A CPU-only model
benchmarked on battery runs several times slower than the same model on mains,
and one benchmarked under memory pressure pages to disk — Phase 0 produced a
model recommendation built on exactly those conditions, and every figure in it
moved by 3-4x when the test was repeated.

An earlier version of this probe shelled out to PowerShell and returned "unknown"
whenever that failed, which let a battery check silently pass. It now reads the
Win32 API through ``ctypes``: no subprocess, no parsing, no PATH dependency, and
a failure is reported as a failure.
"""

from __future__ import annotations

import ctypes
import platform
from ctypes import wintypes
from dataclasses import dataclass

# GetSystemPowerStatus -> ACLineStatus
AC_OFFLINE, AC_ONLINE, AC_UNKNOWN = 0, 1, 255


class _SystemPowerStatus(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", ctypes.c_byte),
        ("BatteryFlag", ctypes.c_byte),
        ("BatteryLifePercent", ctypes.c_byte),
        ("SystemStatusFlag", ctypes.c_byte),
        ("BatteryLifeTime", wintypes.DWORD),
        ("BatteryFullLifeTime", wintypes.DWORD),
    ]


class _MemoryStatusEx(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


@dataclass(frozen=True)
class HostState:
    """What the machine was doing when a measurement was taken."""

    on_ac: bool | None
    battery_percent: int | None
    free_ram_gb: float | None
    total_ram_gb: float | None
    probe_failed: bool = False

    def describe(self) -> str:
        if self.probe_failed:
            return "power state unreadable"
        power = {True: "on AC", False: "on BATTERY", None: "no battery"}[self.on_ac]
        if self.battery_percent is not None and self.on_ac is not None:
            power += f" ({self.battery_percent}%)"
        ram = (
            f"{self.free_ram_gb:.2f} GB free of {self.total_ram_gb:.2f}"
            if self.free_ram_gb is not None
            else "memory unknown"
        )
        return f"{power}, {ram}"


def host_state() -> HostState:
    """Read power and memory state. Never raises."""
    if platform.system() != "Windows":
        # Not implemented elsewhere yet; report honestly rather than guess.
        return HostState(None, None, None, None, probe_failed=True)

    try:
        kernel32 = ctypes.windll.kernel32

        status = _SystemPowerStatus()
        if not kernel32.GetSystemPowerStatus(ctypes.byref(status)):
            return HostState(None, None, None, None, probe_failed=True)

        line = status.ACLineStatus & 0xFF
        on_ac: bool | None = {AC_OFFLINE: False, AC_ONLINE: True}.get(line)
        if line == AC_UNKNOWN:
            on_ac = None

        percent = status.BatteryLifePercent & 0xFF
        battery_percent = percent if 0 <= percent <= 100 else None

        memory = _MemoryStatusEx()
        memory.dwLength = ctypes.sizeof(_MemoryStatusEx)
        if not kernel32.GlobalMemoryStatusEx(ctypes.byref(memory)):
            return HostState(on_ac, battery_percent, None, None, probe_failed=True)

        return HostState(
            on_ac=on_ac,
            battery_percent=battery_percent,
            free_ram_gb=memory.ullAvailPhys / 1e9,
            total_ram_gb=memory.ullTotalPhys / 1e9,
        )
    except (OSError, AttributeError, ValueError):
        return HostState(None, None, None, None, probe_failed=True)
