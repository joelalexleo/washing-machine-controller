"""
main.py - Visual simulator for the Washing Machine Controller (fsm.py).

Thin display layer only: all control logic lives in fsm.py and is fully
unit-tested (see tests/test_fsm.py) independent of this file.

Controls:
    D     - toggle door open/closed
    SPACE - press start (requires door closed, machine IDLE)
    P     - pause / resume
    W     - manually trigger the water-level sensor (normally auto-fires
            after a simulated fill time - this lets you test it directly)
    F     - simulate a controller freeze (to see the watchdog react)
    O     - simulate an interlock failure: force the door open mid-cycle
    R     - reset after a fault
    1/2/3 - select cycle preset (quick / normal / heavy) while IDLE
    Q     - quit

Run:
    python main.py
"""

import os
import csv
import time
from datetime import datetime

import pygame

from fsm import WashingMachineController, State, TICK_HZ, load_config
from logging_setup import setup_logging, log_event

LOG_FILE = "washing_machine_log.csv"
DONE_SOUND_PATH = "done_chime.wav"
FAULT_SOUND_PATH = "fault_alarm.wav"

WIDTH, HEIGHT = 1000, 680
BG_COLOR = (30, 30, 35)
PANEL_COLOR = (20, 20, 24)
TEXT_COLOR = (230, 230, 230)
DIM_TEXT = (150, 150, 150)

STATE_COLORS = {
    State.IDLE: (90, 90, 100),
    State.FILLING: (40, 130, 220),
    State.WASHING: (40, 200, 90),
    State.DRAINING_WASH: (140, 100, 60),
    State.RINSING: (40, 130, 220),
    State.DRAINING_RINSE: (140, 100, 60),
    State.SPINNING: (230, 190, 40),
    State.DONE: (40, 200, 90),
    State.PAUSED: (170, 70, 200),
    State.FAULT: (220, 40, 40),
}

PRESET_KEYS = {pygame.K_1: "quick", pygame.K_2: "normal", pygame.K_3: "heavy"}


def init_csv_log():
    if not os.path.exists(LOG_FILE):
        with open(LOG_FILE, "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["Date", "Time", "Event Type", "Detail"])


def csv_log_event(event_type, detail):
    now = datetime.now()
    with open(LOG_FILE, "a", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([now.strftime("%Y-%m-%d"), now.strftime("%H:%M:%S"), event_type, detail])


def draw_drum(surface, x, y, radius, state, progress, spin_angle):
    color = STATE_COLORS.get(state, (100, 100, 100))
    pygame.draw.circle(surface, (15, 15, 18), (x, y), radius + 18)
    pygame.draw.circle(surface, (45, 45, 50), (x, y), radius + 10)
    pygame.draw.circle(surface, color, (x, y), radius, width=0 if state == State.SPINNING else 6)

    # Water level fill for FILLING/WASHING/RINSING (simple visual: a rising water arc)
    if state in (State.FILLING, State.WASHING, State.RINSING):
        water_frac = 0.6 if state != State.FILLING else max(0.05, 1.0 - (progress if progress else 1.0))
        water_h = int(radius * 2 * water_frac)
        clip_rect = pygame.Rect(x - radius, y + radius - water_h, radius * 2, water_h)
        prev_clip = surface.get_clip()
        surface.set_clip(clip_rect)
        pygame.draw.circle(surface, (30, 100, 200), (x, y), radius)
        surface.set_clip(prev_clip)

    # Spinning drum: a rotating line to show motion
    if state == State.SPINNING:
        import math
        ex = x + int(radius * 0.8 * math.cos(spin_angle))
        ey = y + int(radius * 0.8 * math.sin(spin_angle))
        pygame.draw.line(surface, (255, 255, 255), (x, y), (ex, ey), 3)


def draw_door(surface, x, y, w, h, door_closed, locked):
    color = (60, 200, 100) if door_closed else (220, 150, 40)
    pygame.draw.rect(surface, (15, 15, 18), (x - 10, y - 10, w + 20, h + 20), border_radius=10)
    if door_closed:
        pygame.draw.circle(surface, color, (x + w // 2, y + h // 2), min(w, h) // 2, width=4)
        if locked:
            pygame.draw.circle(surface, (255, 255, 255), (x + w // 2, y + h - 15), 6)
    else:
        pygame.draw.arc(surface, color, (x, y, w, h), 0.3, 2.8, 4)


def draw_countdown_bar(surface, x, y, w, h, progress):
    pygame.draw.rect(surface, (60, 60, 65), (x, y, w, h), border_radius=4)
    if progress is not None:
        fill_w = int(w * progress)
        color = (60, 200, 100) if progress > 0.5 else (230, 200, 40) if progress > 0.2 else (220, 60, 60)
        pygame.draw.rect(surface, color, (x, y, fill_w, h), border_radius=4)
    pygame.draw.rect(surface, (200, 200, 200), (x, y, w, h), width=1, border_radius=4)


def draw_panel(surface, font, small_font, tc, fps):
    panel_x = 620
    pygame.draw.rect(surface, PANEL_COLOR, (panel_x, 0, WIDTH - panel_x, HEIGHT))
    y = 20
    stats = tc.stats()
    flags = tc.status_flags()
    remaining = tc.seconds_remaining()
    remaining_str = f"{remaining:.1f}s" if remaining is not None else "—"

    def line(text, color=TEXT_COLOR, big=False, gap=None):
        nonlocal y
        f = font if big else small_font
        surf = f.render(text, True, color)
        surface.blit(surf, (panel_x + 15, y))
        y += gap if gap is not None else (30 if big else 23)

    line("WASHING MACHINE CONTROLLER", TEXT_COLOR, True)
    line(f"State: {tc.state.name}")
    line(f"Preset: {tc.preset_name}")
    line(f"Time left in state: {remaining_str}")
    draw_countdown_bar(surface, panel_x + 15, y, WIDTH - panel_x - 30, 16, tc.state_progress())
    y += 26

    line(f"Tick count: {tc.tick_count}  ({TICK_HZ} Hz)", DIM_TEXT)
    y += 6

    line("Status", TEXT_COLOR, True)
    line(f"Door: {flags['Door']}   Lock: {flags['Door Lock']}")
    y += 6

    line("Statistics", TEXT_COLOR, True)
    line(f"Cycles completed: {stats['cycles_completed']}")
    line(f"Pauses: {stats['pauses_count']}")
    line(f"Door faults: {stats['door_faults_count']}")
    line(f"Watchdog triggers: {stats['watchdog_triggered_count']}")
    line(f"Avg cycle time: {stats['avg_cycle_duration_sec']:.1f}s")
    y += 6

    line("Controls:", DIM_TEXT)
    for ctrl in [
        "D      toggle door",
        "SPACE  start cycle",
        "P      pause / resume",
        "W      trigger water sensor",
        "F      simulate freeze (watchdog)",
        "O      force door open (fault)",
        "R      reset after fault",
        "1/2/3  quick / normal / heavy",
        "Q      quit",
    ]:
        line(ctrl, DIM_TEXT)
    y += 6
    line(f"FPS: {fps:.1f}", DIM_TEXT)


def main():
    pygame.init()
    screen = pygame.display.set_mode((WIDTH, HEIGHT))
    pygame.display.set_caption("Washing Machine Controller")
    clock = pygame.time.Clock()
    font = pygame.font.SysFont("consolas", 20)
    small_font = pygame.font.SysFont("consolas", 15)

    pygame.mixer.init()
    done_sound = pygame.mixer.Sound(DONE_SOUND_PATH) if os.path.exists(DONE_SOUND_PATH) else None
    fault_sound = pygame.mixer.Sound(FAULT_SOUND_PATH) if os.path.exists(FAULT_SOUND_PATH) else None
    if done_sound is None or fault_sound is None:
        print("[WARN] Sound files missing - run generate_sounds.py first for audio.")

    init_csv_log()
    logger = setup_logging()

    def combined_logger(event_type, detail):
        log_event(logger, event_type, detail)
        csv_log_event(event_type, detail)

    tc = WashingMachineController(logger=combined_logger)

    tick_accumulator = 0.0
    tick_interval = 1.0 / TICK_HZ
    fill_sim_elapsed = 0.0
    prev_state_for_sound = tc.state
    spin_angle = 0.0

    running = True
    prev_time = time.time()

    while running:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                running = False
            elif event.type == pygame.KEYDOWN:
                if event.key == pygame.K_q:
                    running = False
                elif event.key == pygame.K_d:
                    if tc.door_closed:
                        tc.door_open_event()
                    else:
                        tc.door_close_event()
                elif event.key == pygame.K_SPACE:
                    tc.start_pressed()
                    fill_sim_elapsed = 0.0
                elif event.key == pygame.K_p:
                    tc.pause_pressed()
                elif event.key == pygame.K_w:
                    tc.sensor_water_level_reached()
                elif event.key == pygame.K_f:
                    tc._advance_normal_cycle = lambda: None
                    combined_logger("SIMULATED_FAULT", "Injected a freeze to test the watchdog")
                elif event.key == pygame.K_o:
                    tc.door_open_event()  # simulated interlock failure if door was "closed"
                elif event.key == pygame.K_r:
                    tc._advance_normal_cycle = WashingMachineController._advance_normal_cycle.__get__(tc)
                    tc.reset_from_fault()
                elif event.key in PRESET_KEYS:
                    tc.set_preset(PRESET_KEYS[event.key])

        curr_time = time.time()
        dt = curr_time - prev_time
        prev_time = curr_time

        # Simulate the water-level sensor "hardware": auto-fires after the
        # preset's configured fill time, exactly like a real sensor would
        # report "full" after however long it physically takes.
        if tc.state == State.FILLING:
            fill_sim_elapsed += dt
            if fill_sim_elapsed >= tc.durations.get("fill_sim_sec", 5.0):
                tc.sensor_water_level_reached()
        else:
            fill_sim_elapsed = 0.0

        tick_accumulator += dt
        while tick_accumulator >= tick_interval:
            tc.tick()
            tick_accumulator -= tick_interval

        # --- Sound cues on state entry ---
        if tc.state != prev_state_for_sound:
            if tc.state == State.DONE and done_sound is not None:
                done_sound.play()
            if tc.state == State.FAULT and fault_sound is not None:
                fault_sound.play()
            prev_state_for_sound = tc.state

        fps = clock.get_fps()
        spin_angle += 0.3 if tc.state == State.SPINNING else 0.0

        # --- Draw ---
        screen.fill(BG_COLOR)
        flags = tc.status_flags()
        draw_drum(screen, 200, 260, 130, tc.state, tc.state_progress(), spin_angle)
        draw_door(screen, 380, 200, 120, 120, tc.door_closed, flags["Door Lock"] == "LOCKED")

        draw_panel(screen, font, small_font, tc, fps)

        pygame.display.flip()
        clock.tick(60)

    pygame.quit()
    print(f"\nSession ended. {tc.stats()}\nFull event log in {LOG_FILE} and washing_machine.log")


if __name__ == "__main__":
    main()
