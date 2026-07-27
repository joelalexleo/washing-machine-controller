"""
tests/test_fsm.py - pytest suite for the washing machine controller logic.

Run with:
    pytest -v

These tests exercise fsm.py directly with zero graphics/display dependency,
exactly like testing real embedded firmware on a desktop before it's ever
flashed onto hardware.
"""

import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from fsm import WashingMachineController, State, DEFAULT_CONFIG, load_config


def make_controller(**kwargs):
    """Helper: fast test config so cycles complete in a handful of ticks."""
    config = {
        "default_preset": "test",
        "watchdog_limit_sec": 2.0,
        "presets": {
            "test": {
                "fill_sim_sec": 0,  # irrelevant to fsm.py; fill ends via sensor event
                "washing_sec": 0.5,
                "draining_wash_sec": 0.2,
                "rinsing_sec": 0.5,
                "draining_rinse_sec": 0.2,
                "spinning_sec": 0.5,
                "done_hold_sec": 0.2,
            }
        },
    }
    config.update(kwargs.pop("config_overrides", {}))
    return WashingMachineController(config=config, **kwargs)


def run_ticks(tc, n):
    for _ in range(n):
        tc.tick()


class TestConfig:
    def test_default_config_used_when_file_missing(self):
        cfg = load_config("this_file_does_not_exist.json")
        assert cfg == DEFAULT_CONFIG

    def test_custom_preset_respected(self):
        tc = make_controller()
        assert tc.preset_name == "test"
        assert tc.durations["washing_sec"] == 0.5


class TestNormalCycle:
    def test_cannot_start_with_door_open(self):
        tc = make_controller()
        tc.door_open_event()
        started = tc.start_pressed()
        assert started is False
        assert tc.state == State.IDLE

    def test_full_cycle_order(self):
        tc = make_controller()
        assert tc.door_closed is True
        assert tc.start_pressed() is True
        assert tc.state == State.FILLING

        # FILLING must NOT end on its own via ticking - it's sensor-driven.
        # (Kept well under the watchdog limit here; the watchdog-vs-FILLING
        # interaction has its own dedicated test below.)
        run_ticks(tc, 10)
        assert tc.state == State.FILLING, "FILLING advanced without a sensor event!"

        tc.sensor_water_level_reached()
        assert tc.state == State.WASHING

        seen = [tc.state]
        for _ in range(300):
            tc.tick()
            if tc.state != seen[-1]:
                seen.append(tc.state)

        expected_order = [
            State.WASHING, State.DRAINING_WASH, State.RINSING,
            State.DRAINING_RINSE, State.SPINNING, State.DONE, State.IDLE,
        ]
        assert seen == expected_order

    def test_cycle_completion_updates_stats(self):
        tc = make_controller()
        tc.start_pressed()
        tc.sensor_water_level_reached()
        run_ticks(tc, 300)
        assert tc.state == State.IDLE
        stats = tc.stats()
        assert stats["cycles_completed"] == 1
        assert stats["avg_cycle_duration_sec"] > 0

    def test_door_unlocks_automatically_after_done(self):
        tc = make_controller()
        tc.start_pressed()
        tc.sensor_water_level_reached()
        run_ticks(tc, 300)
        assert tc.door_closed is False


class TestSafetyInterlock:
    def test_door_is_locked_during_active_cycle(self):
        tc = make_controller()
        tc.start_pressed()
        flags = tc.status_flags()
        assert flags["Door Lock"] == "LOCKED"

    def test_door_open_during_cycle_triggers_fault(self):
        tc = make_controller()
        tc.start_pressed()
        tc.sensor_water_level_reached()  # now WASHING
        assert tc.state == State.WASHING
        tc.door_open_event()
        assert tc.state == State.FAULT
        assert tc.stats()["door_faults_count"] == 1

    def test_door_open_during_spinning_triggers_fault_immediately(self):
        # The most safety-critical case: door "opening" while the drum spins.
        tc = make_controller()
        tc.start_pressed()
        tc.sensor_water_level_reached()
        # Fast-forward tick-by-tick until SPINNING (well within one cycle's length)
        while tc.state != State.SPINNING and tc.tick_count < 100:
            tc.tick()
        assert tc.state == State.SPINNING
        tc.door_open_event()
        assert tc.state == State.FAULT, "Door opening mid-spin must immediately fault, no exceptions!"

    def test_fault_requires_manual_reset(self):
        tc = make_controller()
        tc.start_pressed()
        tc.sensor_water_level_reached()
        tc.door_open_event()
        assert tc.state == State.FAULT
        run_ticks(tc, 100)
        assert tc.state == State.FAULT, "Fault state should not clear on its own"
        tc.reset_from_fault()
        assert tc.state == State.IDLE
        assert tc.door_closed is False  # unlocked so laundry can be retrieved


class TestPauseResume:
    def test_pause_and_resume_preserves_progress(self):
        tc = make_controller()
        tc.start_pressed()
        tc.sensor_water_level_reached()  # WASHING
        run_ticks(tc, 3)
        ticks_before_pause = tc.ticks_in_state

        tc.pause_pressed()
        assert tc.state == State.PAUSED

        # Time passing while paused must NOT advance the washing progress.
        run_ticks(tc, 20)
        assert tc.state == State.PAUSED

        tc.pause_pressed()  # resume
        assert tc.state == State.WASHING
        assert tc.ticks_in_state == ticks_before_pause, "Resume must restore exact progress!"

    def test_pause_only_works_during_active_cycle(self):
        tc = make_controller()
        result = tc.pause_pressed()  # in IDLE, nothing to pause
        assert result is False
        assert tc.state == State.IDLE


class TestWatchdog:
    def test_watchdog_does_not_misfire_during_normal_operation(self):
        tc = make_controller()
        tc.start_pressed()
        tc.sensor_water_level_reached()
        run_ticks(tc, 300)  # full normal cycle, well within watchdog limits
        assert tc.stats()["watchdog_triggered_count"] == 0

    def test_watchdog_catches_stuck_filling(self):
        # FILLING has no timer of its own - if the sensor NEVER fires
        # (a broken valve/sensor in real life), the watchdog must still
        # eventually catch it.
        tc = make_controller()
        tc.start_pressed()
        assert tc.state == State.FILLING
        run_ticks(tc, 100)  # watchdog_limit_sec=2.0 -> 20 ticks; well past that
        assert tc.state == State.FAULT
        assert tc.stats()["watchdog_triggered_count"] == 1

    def test_watchdog_catches_frozen_advance(self):
        tc = make_controller()
        tc.start_pressed()
        tc.sensor_water_level_reached()
        tc._advance_normal_cycle = lambda: None  # simulate a frozen controller
        run_ticks(tc, 100)
        assert tc.state == State.FAULT
        assert tc.stats()["watchdog_triggered_count"] >= 1

    def test_watchdog_does_not_misfire_while_paused(self):
        tc = make_controller()
        tc.start_pressed()
        tc.sensor_water_level_reached()
        tc.pause_pressed()
        run_ticks(tc, 500)  # far longer than the watchdog limit
        assert tc.state == State.PAUSED, "Watchdog must not fire while legitimately paused!"


class TestPresetSwitching:
    def test_cannot_change_preset_mid_cycle(self):
        tc = make_controller()
        tc.start_pressed()
        changed = tc.set_preset("normal")
        assert changed is False

    def test_can_change_preset_when_idle(self):
        cfg = {
            "default_preset": "test",
            "watchdog_limit_sec": 2.0,
            "presets": {
                "test": {"fill_sim_sec": 0, "washing_sec": 0.5, "draining_wash_sec": 0.2,
                          "rinsing_sec": 0.5, "draining_rinse_sec": 0.2, "spinning_sec": 0.5,
                          "done_hold_sec": 0.2},
                "alt": {"fill_sim_sec": 0, "washing_sec": 99.0, "draining_wash_sec": 0.2,
                        "rinsing_sec": 0.5, "draining_rinse_sec": 0.2, "spinning_sec": 0.5,
                        "done_hold_sec": 0.2},
            },
        }
        tc = WashingMachineController(config=cfg)
        assert tc.set_preset("alt") is True
        assert tc.durations["washing_sec"] == 99.0


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))
