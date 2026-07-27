"""
fsm.py - Washing Machine Controller "brain"
-----------------------------------------------
Zero graphics code, on purpose - same philosophy as the traffic light
project: the control logic is the "firmware," fully independent of any
display, and fully testable without ever opening a window.

Embedded concepts modeled here, explained simply:

    - SENSOR-DRIVEN vs TIMER-DRIVEN STATES: WASHING, RINSING, SPINNING etc.
      are timer-driven (real hardware timer ticks count down a fixed
      duration). But FILLING is different: a real washing machine doesn't
      know in advance how long filling takes - it waits for a water-level
      SENSOR to report "full," however long that takes. We model that
      honestly: FILLING has no fixed duration in the FSM at all. Something
      external (the "hardware" layer) must call
      `sensor_water_level_reached()` when the sensor fires. This is a
      genuinely different and important embedded pattern from a pure timer
      loop.

    - SAFETY INTERLOCK: the door locks the instant a cycle starts and
      cannot be started at all unless the door is closed first. If the
      door interlock ever reports the door opening WHILE a cycle is
      running (simulating an interlock failure - a real safety fault
      appliances are certified against), the controller immediately halts
      into a FAULT state rather than continuing to spin/wash.

    - PAUSE / RESUME as SUSPENDED TASK STATE: pressing pause doesn't reset
      progress. The controller remembers exactly where it was (which state,
      how many ticks elapsed) and resumes from that exact point - similar
      to how an RTOS suspends and resumes a task without losing its
      progress.

    - WATCHDOG TIMER: same safety pattern as the traffic light project -
      if any timed state (or even the sensor-driven FILLING state) runs
      absurdly long, something is wrong (stuck valve, dead sensor, frozen
      firmware) and the controller forces a safe FAULT state rather than
      running forever.

For kids: "Put your clothes in, close the door, and press start. It fills
with water, washes, drains, rinses, drains again, spins the water out, and
beeps when it's done. The door stays locked the whole time so you can't
get hurt - and if that lock ever failed while it was spinning, it stops
immediately."
"""

import json
import os
from enum import Enum, auto


TICK_HZ = 10  # 10 ticks/sec, same fixed-rate scheduler pattern as the traffic light project

CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")

DEFAULT_CONFIG = {
    "default_preset": "normal",
    "watchdog_limit_sec": 30.0,
    "presets": {
        "quick": {
            "fill_sim_sec": 3.0, "washing_sec": 5.0, "draining_wash_sec": 2.0,
            "rinsing_sec": 4.0, "draining_rinse_sec": 2.0, "spinning_sec": 4.0,
            "done_hold_sec": 3.0,
        },
        "normal": {
            "fill_sim_sec": 5.0, "washing_sec": 10.0, "draining_wash_sec": 3.0,
            "rinsing_sec": 8.0, "draining_rinse_sec": 3.0, "spinning_sec": 8.0,
            "done_hold_sec": 3.0,
        },
        "heavy": {
            "fill_sim_sec": 7.0, "washing_sec": 16.0, "draining_wash_sec": 3.0,
            "rinsing_sec": 12.0, "draining_rinse_sec": 3.0, "spinning_sec": 12.0,
            "done_hold_sec": 3.0,
        },
    },
}


def load_config(path=CONFIG_PATH):
    config = json.loads(json.dumps(DEFAULT_CONFIG))  # deep copy
    if os.path.exists(path):
        try:
            with open(path, "r") as f:
                user_config = json.load(f)
            if "presets" in user_config:
                for name, values in user_config["presets"].items():
                    config["presets"].setdefault(name, {}).update(values)
            for key in ("default_preset", "watchdog_limit_sec"):
                if key in user_config:
                    config[key] = user_config[key]
        except (json.JSONDecodeError, OSError) as e:
            print(f"[WARN] Could not read {path} ({e}); using default settings.")
    return config


def sec_to_ticks(seconds):
    return int(round(seconds * TICK_HZ))


class State(Enum):
    IDLE = auto()
    FILLING = auto()          # sensor-driven, not timer-driven
    WASHING = auto()
    DRAINING_WASH = auto()
    RINSING = auto()
    DRAINING_RINSE = auto()
    SPINNING = auto()
    DONE = auto()
    PAUSED = auto()
    FAULT = auto()


# States with a fixed timer duration (everything except IDLE/FILLING/PAUSED/FAULT)
TIMED_STATES = (
    State.WASHING, State.DRAINING_WASH, State.RINSING,
    State.DRAINING_RINSE, State.SPINNING, State.DONE,
)

# States during which the door must stay locked (cycle actively running)
DOOR_LOCKED_STATES = (
    State.FILLING, State.WASHING, State.DRAINING_WASH, State.RINSING,
    State.DRAINING_RINSE, State.SPINNING,
)

_NORMAL_SEQUENCE = [
    State.FILLING, State.WASHING, State.DRAINING_WASH, State.RINSING,
    State.DRAINING_RINSE, State.SPINNING, State.DONE,
]


class WashingMachineController:
    def __init__(self, logger=None, config=None, preset=None):
        """logger: optional callable(event_type: str, detail: str).
        config: optional pre-loaded config dict (mainly for tests).
        preset: optional preset name override ('quick'/'normal'/'heavy')."""
        self.config = config if config is not None else load_config()
        self.preset_name = preset or self.config["default_preset"]
        if self.preset_name not in self.config["presets"]:
            self.preset_name = "normal"
        self.durations = dict(self.config["presets"][self.preset_name])
        self.watchdog_ticks_limit = sec_to_ticks(self.config["watchdog_limit_sec"])

        self.state = State.IDLE
        self.ticks_in_state = 0
        self.tick_count = 0

        self.door_closed = True
        self._pre_pause_state = None
        self._pre_pause_ticks = None

        self.watchdog_triggered_count = 0
        self.door_faults_count = 0

        # --- Statistics ---
        self.cycles_completed = 0
        self.pauses_count = 0
        self._cycle_start_tick = None
        self._cycle_durations_sec = []

        self.logger = logger or (lambda event, detail: None)
        self._log("BOOT", f"Controller started in {self.state.name}, preset={self.preset_name}")

    # ------------------------------------------------------------------
    # Public "hardware" entry points
    # ------------------------------------------------------------------
    def set_preset(self, name):
        if self.state != State.IDLE:
            return False
        if name not in self.config["presets"]:
            return False
        self.preset_name = name
        self.durations = dict(self.config["presets"][name])
        self._log("EVENT", f"Preset changed to {name}")
        return True

    def door_open_event(self):
        """The door sensor reports the door is now open."""
        if self.door_closed:
            self.door_closed = False
            if self.state in DOOR_LOCKED_STATES:
                # Interlock failure: door opened while it should be locked.
                self._trigger_fault(f"Door opened while locked in {self.state.name} - interlock failure")
            else:
                self._log("EVENT", "Door opened")

    def door_close_event(self):
        if not self.door_closed:
            self.door_closed = True
            self._log("EVENT", "Door closed")

    def start_pressed(self):
        if self.state == State.IDLE and self.door_closed:
            self._cycle_start_tick = self.tick_count
            self._transition(State.FILLING)
            return True
        return False

    def pause_pressed(self):
        """Toggle pause/resume. Only meaningful while a cycle is actively running."""
        if self.state == State.PAUSED:
            self._resume()
            return True
        if self.state in DOOR_LOCKED_STATES:
            self._pre_pause_state = self.state
            self._pre_pause_ticks = self.ticks_in_state
            self.pauses_count += 1
            self._transition(State.PAUSED)
            return True
        return False

    def _resume(self):
        restored_state = self._pre_pause_state
        restored_ticks = self._pre_pause_ticks
        self._pre_pause_state = None
        self._pre_pause_ticks = None
        self.state = restored_state
        self.ticks_in_state = restored_ticks
        self._log("TRANSITION", f"PAUSED -> {restored_state.name} (resumed)")

    def sensor_water_level_reached(self):
        """Called by the 'hardware' layer when the water-level sensor fires.
        This is what actually ends the FILLING state - not a timer."""
        if self.state == State.FILLING:
            self._transition(State.WASHING)

    def reset_from_fault(self):
        """Simulates a technician/user resetting the machine after a fault."""
        if self.state == State.FAULT:
            self.door_closed = False  # door unlocks so laundry can be retrieved
            self._transition(State.IDLE)

    # ------------------------------------------------------------------
    # Scheduler tick
    # ------------------------------------------------------------------
    def tick(self):
        self.tick_count += 1
        self.ticks_in_state += 1

        if self.state in (State.PAUSED, State.FAULT, State.IDLE):
            return  # no timers run in these states

        # --- Watchdog: stuck too long in any active state? ---
        if self.ticks_in_state > self.watchdog_ticks_limit:
            self._trigger_watchdog()
            return

        # --- FILLING is sensor-driven, not timer-driven: do nothing here. ---
        if self.state == State.FILLING:
            return

        # --- Timed states advance automatically ---
        if self.state in TIMED_STATES:
            duration_ticks = sec_to_ticks(self.durations.get(self._duration_key(self.state), 0))
            if self.ticks_in_state >= duration_ticks:
                self._advance_normal_cycle()

    # ------------------------------------------------------------------
    # Internal transition logic
    # ------------------------------------------------------------------
    @staticmethod
    def _duration_key(state):
        return {
            State.WASHING: "washing_sec",
            State.DRAINING_WASH: "draining_wash_sec",
            State.RINSING: "rinsing_sec",
            State.DRAINING_RINSE: "draining_rinse_sec",
            State.SPINNING: "spinning_sec",
            State.DONE: "done_hold_sec",
        }.get(state)

    def _advance_normal_cycle(self):
        s = self.state
        idx = _NORMAL_SEQUENCE.index(s)
        if s == State.DONE:
            self.cycles_completed += 1
            if self._cycle_start_tick is not None:
                self._cycle_durations_sec.append((self.tick_count - self._cycle_start_tick) / TICK_HZ)
                self._cycle_start_tick = None
            self.door_closed = False  # door unlocks automatically once done
            self._transition(State.IDLE)
        else:
            self._transition(_NORMAL_SEQUENCE[idx + 1])

    def _trigger_fault(self, reason):
        self.door_faults_count += 1
        self._log("FAULT", reason)
        self._transition(State.FAULT)

    def _trigger_watchdog(self):
        self.watchdog_triggered_count += 1
        self._log("WATCHDOG",
                   f"Stuck in {self.state.name} for {self.ticks_in_state} ticks - forcing fault stop")
        self._transition(State.FAULT)

    def _transition(self, new_state):
        old_state = self.state
        self.state = new_state
        self.ticks_in_state = 0
        if old_state != new_state:
            self._log("TRANSITION", f"{old_state.name} -> {new_state.name}")

    def _log(self, event_type, detail):
        self.logger(event_type, detail)

    # ------------------------------------------------------------------
    # Read-only helpers for the display layer
    # ------------------------------------------------------------------
    def seconds_remaining(self):
        key = self._duration_key(self.state)
        if key is None:
            return None
        duration = self.durations.get(key)
        if duration is None:
            return None
        remaining_ticks = max(0, sec_to_ticks(duration) - self.ticks_in_state)
        return remaining_ticks / TICK_HZ

    def state_progress(self):
        key = self._duration_key(self.state)
        if key is None:
            return None
        duration = self.durations.get(key)
        if not duration:
            return None
        total_ticks = sec_to_ticks(duration)
        remaining_ticks = max(0, total_ticks - self.ticks_in_state)
        return remaining_ticks / total_ticks

    def status_flags(self):
        return {
            "Door": "CLOSED" if self.door_closed else "OPEN",
            "Door Lock": "LOCKED" if self.state in DOOR_LOCKED_STATES else "unlocked",
            "Paused": self.state == State.PAUSED,
        }

    def stats(self):
        avg_cycle = (
            sum(self._cycle_durations_sec) / len(self._cycle_durations_sec)
            if self._cycle_durations_sec else 0.0
        )
        return {
            "cycles_completed": self.cycles_completed,
            "pauses_count": self.pauses_count,
            "door_faults_count": self.door_faults_count,
            "watchdog_triggered_count": self.watchdog_triggered_count,
            "avg_cycle_duration_sec": avg_cycle,
        }
