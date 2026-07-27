"""
Generates done_chime.wav - a pleasant 3-note "cycle finished" chime,
synthesized locally so the project has zero external audio dependencies.

Run once before main.py:
    python generate_sounds.py
"""

import wave
import numpy as np

SAMPLE_RATE = 44100


def _tone(freq, duration, sample_rate=SAMPLE_RATE, amplitude=0.4):
    t = np.linspace(0, duration, int(sample_rate * duration), endpoint=False)
    wave_data = amplitude * np.sin(2 * np.pi * freq * t)
    fade_len = int(sample_rate * 0.01)
    wave_data[:fade_len] *= np.linspace(0, 1, fade_len)
    wave_data[-fade_len:] *= np.linspace(1, 0, fade_len)
    return wave_data


def generate_done_chime(path="done_chime.wav"):
    # A simple ascending three-note chime: C5, E5, G5
    notes = [523.25, 659.25, 783.99]
    parts = []
    for f in notes:
        parts.append(_tone(f, 0.18))
        parts.append(np.zeros(int(SAMPLE_RATE * 0.03)))
    wave_data = np.concatenate(parts)
    wave_data = (wave_data * 32767).astype(np.int16)

    with wave.open(path, "w") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(SAMPLE_RATE)
        f.writeframes(wave_data.tobytes())
    print(f"Cycle-done chime written to {path}")


def generate_fault_alarm(path="fault_alarm.wav"):
    # A short, urgent two-tone alarm for FAULT state
    tone_a = _tone(1000, 0.15, amplitude=0.5)
    tone_b = _tone(700, 0.15, amplitude=0.5)
    gap = np.zeros(int(SAMPLE_RATE * 0.05))
    wave_data = np.concatenate([tone_a, gap, tone_b, gap])
    wave_data = (wave_data * 32767).astype(np.int16)

    with wave.open(path, "w") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(SAMPLE_RATE)
        f.writeframes(wave_data.tobytes())
    print(f"Fault alarm written to {path}")


if __name__ == "__main__":
    generate_done_chime()
    generate_fault_alarm()
