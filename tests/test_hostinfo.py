"""Host power and memory probe.

The point of these tests is not that the numbers are right — they vary by machine
— but that a *failed* probe is reported as failed. The earlier PowerShell-based
probe returned "unknown" on failure, which let the benchmark's battery guard pass
silently. That is the bug worth pinning.
"""

from __future__ import annotations

import platform

import pytest

from earth_agent.hostinfo import HostState, host_state


def test_probe_returns_a_state_without_raising():
    assert isinstance(host_state(), HostState)


@pytest.mark.skipif(platform.system() != "Windows", reason="probe is Windows-only so far")
class TestOnWindows:
    def test_probe_succeeds(self):
        assert host_state().probe_failed is False

    def test_memory_values_are_plausible(self):
        state = host_state()
        assert state.total_ram_gb and state.total_ram_gb > 0.5
        assert state.free_ram_gb is not None
        assert 0 <= state.free_ram_gb <= state.total_ram_gb

    def test_ac_status_is_a_definite_answer(self):
        """True, False or None-meaning-no-battery. Never a silent unknown."""
        assert host_state().on_ac in (True, False, None)


class TestFailureIsVisible:
    def test_a_failed_probe_says_so(self):
        failed = HostState(None, None, None, None, probe_failed=True)
        assert failed.probe_failed is True
        assert "unreadable" in failed.describe()

    def test_battery_state_is_described_loudly(self):
        """The benchmark refuses on this string's underlying flag; it should also
        be obvious to a human reading the log."""
        on_battery = HostState(on_ac=False, battery_percent=15, free_ram_gb=2.0, total_ram_gb=16.0)
        assert "BATTERY" in on_battery.describe()
        assert "15%" in on_battery.describe()

    def test_ac_state_is_described(self):
        on_mains = HostState(on_ac=True, battery_percent=78, free_ram_gb=1.9, total_ram_gb=16.9)
        described = on_mains.describe()
        assert "on AC" in described
        assert "1.90 GB free" in described
