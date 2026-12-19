"""Original deterministic illustrations; no calibrated propulsion mechanism is implied."""

from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Circle, Wedge, FancyBboxPatch

FIGURES = Path(__file__).resolve().parents[1] / "package/figures"
BLUE, ORANGE = "#176b92", "#ca6630"


def canvas(title):
    fig, ax = plt.subplots(figsize=(9, 4), constrained_layout=True)
    ax.set(xlim=(0, 10), ylim=(0, 4))
    ax.axis("off")
    ax.set_title(title, loc="left", fontsize=14)
    fig.text(.5, .02, "SYNTHETIC ILLUSTRATION • not to scale • no experimental validation",
             ha="center", fontsize=9, color="#555555")
    return fig, ax


def arrow(ax, start, end, label=None):
    ax.annotate("", xy=end, xytext=start,
                arrowprops={"arrowstyle": "->", "color": BLUE, "lw": 2})
    if label:
        ax.text((start[0]+end[0])/2, (start[1]+end[1])/2+.2, label,
                ha="center", fontsize=10)


def build_schematics():
    FIGURES.mkdir(parents=True, exist_ok=True)
    fig, ax = canvas("Idealized Janus motor and the assigned speed model")
    ax.set_aspect("equal")
    ax.add_patch(Wedge((3, 2), .85, 90, 270, facecolor=ORANGE, edgecolor="white"))
    ax.add_patch(Wedge((3, 2), .85, 270, 450, facecolor=BLUE, edgecolor="white"))
    ax.add_patch(Circle((3, 2), .85, fill=False, edgecolor="#333333", linewidth=1))
    ax.text(3, .7, "Two different faces", ha="center")
    ax.text(.9, 3.25, "Assigned fuel coordinate c", ha="left")
    arrow(ax, (1.2, 2), (2.05, 2))
    arrow(ax, (4, 2), (6.3, 2), "heading / assigned motion")
    ax.text(6.5, 2.5, "v(c) = 14c / (2 + c)", fontsize=12)
    ax.text(6.5, 1.8, "c: wt%    v: μm/s", fontsize=11)
    ax.text(6.5, 1.1, "Phenomenological assumption;\nnot a chemical reaction model.", fontsize=10)
    fig.savefig(FIGURES / "fig9_motor_schematic.png", dpi=180)
    plt.close(fig)

    fig, ax = canvas("Delayed-feedback controller and matched replay comparator")
    for x, label in [(0.3, "Simulated\nstate"), (2.8, "Delayed / noisy\nmeasurement"),
                     (5.4, "Bounded heading\ncontroller"), (8, "Updated\nmotion")]:
        ax.add_patch(FancyBboxPatch((x, 1.7), 1.65, 1.1, boxstyle="round,pad=0.08",
                                  facecolor="#e9f1f5", edgecolor=BLUE))
        ax.text(x+.825, 2.25, label, ha="center", va="center", fontsize=10)
    for left, right in [(1.95, 2.8), (4.45, 5.4), (7.05, 8)]:
        arrow(ax, (left, 2.25), (right, 2.25))
    ax.plot([8.8, 8.8, 1.1], [1.65, 1.15, 1.15], color=BLUE, lw=1.5)
    arrow(ax, (1.1, 1.15), (1.1, 1.65))
    ax.text(5, .55, "Replay uses the same command history with independent initial heading and noise.",
            ha="center", fontsize=10)
    fig.savefig(FIGURES / "fig10_control_loop.png", dpi=180)
    plt.close(fig)


if __name__ == "__main__":
    build_schematics()
