"""
Generates state_diagram.png - a visual diagram of the washing machine's
finite state machine, matching the actual states/transitions in fsm.py.

Run once (or whenever the FSM changes):
    python generate_state_diagram.py
"""

import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch

NODES = {
    "IDLE":            (0, 4, "#37474f"),
    "FILLING":         (2.6, 4, "#1565c0"),
    "WASHING":         (5.2, 4, "#2e7d32"),
    "DRAINING_WASH":   (7.8, 4, "#6d4c41"),
    "RINSING":         (7.8, 1.5, "#1565c0"),
    "DRAINING_RINSE":  (5.2, 1.5, "#6d4c41"),
    "SPINNING":        (2.6, 1.5, "#f9a825"),
    "DONE":            (0, 1.5, "#2e7d32"),
    "PAUSED":          (2.6, -1.2, "#8e24aa"),
    "FAULT":           (5.2, -1.2, "#c62828"),
}

NODE_W, NODE_H = 2.2, 0.8


def draw_node(ax, name, x, y, color):
    box = FancyBboxPatch(
        (x - NODE_W / 2, y - NODE_H / 2), NODE_W, NODE_H,
        boxstyle="round,pad=0.08,rounding_size=0.12",
        linewidth=1.5, edgecolor="white", facecolor=color, zorder=3,
    )
    ax.add_patch(box)
    ax.text(x, y, name, ha="center", va="center", color="white",
            fontsize=9, fontweight="bold", zorder=4)


def draw_edge(ax, start, end, label, color="#bbbbbb", curve=0.0, label_offset=(0, 0), fontsize=7):
    x1, y1, _ = NODES[start]
    x2, y2, _ = NODES[end]
    arrow = FancyArrowPatch(
        (x1, y1), (x2, y2),
        connectionstyle=f"arc3,rad={curve}",
        arrowstyle="-|>", mutation_scale=14,
        linewidth=1.3, color=color, zorder=2, shrinkA=24, shrinkB=24,
    )
    ax.add_patch(arrow)
    mx, my = (x1 + x2) / 2 + label_offset[0], (y1 + y2) / 2 + label_offset[1]
    ax.text(mx, my, label, ha="center", va="center", fontsize=fontsize,
            color=color, style="italic",
            bbox=dict(facecolor="#1e1e1e", edgecolor="none", alpha=0.8, pad=1))


def generate_diagram(path="state_diagram.png"):
    fig, ax = plt.subplots(figsize=(13, 9))
    fig.patch.set_facecolor("#121212")
    ax.set_facecolor("#121212")

    for name, (x, y, color) in NODES.items():
        draw_node(ax, name, x, y, color)

    # Main sequence
    draw_edge(ax, "IDLE", "FILLING", "start pressed\n(door closed)", color="#90caf9")
    draw_edge(ax, "FILLING", "WASHING", "sensor: water\nlevel reached", color="#90caf9")
    draw_edge(ax, "WASHING", "DRAINING_WASH", "timer expires")
    draw_edge(ax, "DRAINING_WASH", "RINSING", "timer expires", curve=-0.3, label_offset=(1.6, -0.3))
    draw_edge(ax, "RINSING", "DRAINING_RINSE", "timer expires")
    draw_edge(ax, "DRAINING_RINSE", "SPINNING", "timer expires")
    draw_edge(ax, "SPINNING", "DONE", "timer expires", curve=-0.3, label_offset=(-1.6, -0.3))
    draw_edge(ax, "DONE", "IDLE", "timer expires,\ndoor unlocks", curve=0.3, label_offset=(0, 0.8))

    # Pause / resume (from any active state - shown once, representatively)
    draw_edge(ax, "WASHING", "PAUSED", "pause pressed", color="#ce93d8",
              curve=0.3, label_offset=(-0.8, -1.0))
    draw_edge(ax, "PAUSED", "WASHING", "resume\n(exact progress restored)", color="#ce93d8",
              curve=0.15, label_offset=(1.9, -0.6), fontsize=6.5)

    # Fault paths (representative - applies to any locked state)
    draw_edge(ax, "SPINNING", "FAULT", "door opened\n(interlock failure)", color="#ef5350",
              curve=-0.2, label_offset=(0.5, -1.3))
    draw_edge(ax, "FILLING", "FAULT", "watchdog: sensor\nnever fired", color="#ff8a65",
              curve=0.35, label_offset=(2.2, 1.6), fontsize=6.5)
    draw_edge(ax, "FAULT", "IDLE", "manual reset\n(door unlocks)", color="#ef5350",
              curve=0.3, label_offset=(-0.3, 2.7), fontsize=6.5)

    ax.set_xlim(-1.5, 9.5)
    ax.set_ylim(-2.3, 5.2)
    ax.axis("off")
    ax.set_title(
        "Washing Machine Controller — State Diagram",
        color="white", fontsize=15, fontweight="bold", pad=20,
    )

    legend_items = [
        ("#37474f", "Idle"),
        ("#1565c0", "Water fill/rinse (sensor)"),
        ("#2e7d32", "Wash / done"),
        ("#6d4c41", "Draining"),
        ("#f9a825", "Spinning"),
        ("#8e24aa", "Paused"),
        ("#c62828", "Fault"),
    ]
    for i, (color, label) in enumerate(legend_items):
        ly = -2.0
        lx = -1.3 + i * 1.6
        ax.add_patch(FancyBboxPatch((lx, ly - 0.12), 0.25, 0.25,
                                      boxstyle="round,pad=0.02", facecolor=color,
                                      edgecolor="white", linewidth=0.8))
        ax.text(lx + 0.35, ly, label, color="white", fontsize=7, va="center")

    plt.tight_layout()
    plt.savefig(path, dpi=150, facecolor=fig.get_facecolor())
    print(f"State diagram written to {path}")


if __name__ == "__main__":
    generate_diagram()
