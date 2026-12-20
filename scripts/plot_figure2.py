"""Draw Figure 2 (scenario heatmaps) from src/results/figure2_gate_off.csv.

Run src/containment.py and src/analyze.py first. Full policy reevaluation
produced values identical to SCOPE-DT, so only directed reachability and
SCOPE-DT are drawn.
"""

import csv
from pathlib import Path

import matplotlib.pyplot as plt
import matplotlib.patheffects as pe
import numpy as np
from matplotlib.colors import LinearSegmentedColormap, Normalize
from matplotlib.patches import Rectangle

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "src" / "results" / "figure2_gate_off.csv"
OUT = ROOT / "figures"

SCENARIO_LABELS = {
    "local_staleness": "Local staleness",
    "redundant_source_loss": "Redundant-source loss",
    "quorum_loss": "Quorum loss",
    "shared_service_outage": "Shared-service outage",
    "replica_divergence": "Replica divergence",
    "signer_compromise": "Signer compromise",
    "compound_failure": "Compound failure",
    "false_clear_recovery": "False-clear recovery",
}
METHOD_KEYS = ("directed_reachability", "scope_dt_without_gate")
methods = ["Directed\nreachability", "SCOPE-DT"]
n_methods = len(methods)
scope_col = n_methods - 1

rows = list(csv.DictReader(DATA.open(encoding="utf-8")))
scenario_keys = list(dict.fromkeys(r["scenario"] for r in rows))
scenarios = [SCENARIO_LABELS.get(k, k) for k in scenario_keys]
lookup = {(r["scenario"], r["method"]): r for r in rows}

unsafe_execution = np.array([
    [round(float(lookup[s, m]["unsafe_execution_pct"]), 2) for m in METHOD_KEYS]
    for s in scenario_keys
])
unaffected_completion = np.array([
    [round(float(lookup[s, m]["unaffected_completion_pct"]), 2) for m in METHOD_KEYS]
    for s in scenario_keys
])

plt.close("all")
plt.rcdefaults()
plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "text.color": "#26323c",
    "figure.facecolor": "white",
    "axes.facecolor": "white",
    "savefig.facecolor": "white",
    "savefig.edgecolor": "white",
    "savefig.transparent": False,
    "savefig.bbox": None,
    "pdf.fonttype": 42,
    "ps.fonttype": 42,
    "svg.fonttype": "none",
})

unsafe_cmap = LinearSegmentedColormap.from_list(
    "unsafe", ["#fff5eb", "#ffbb78", "#ff7f0e", "#9c3d00"])
completion_cmap = LinearSegmentedColormap.from_list(
    "completion", ["#eff6fc", "#9ecae1", "#1f77b4", "#084a7b"])

fig = plt.figure(figsize=(7.16, 3.30), dpi=400, facecolor="white")
fig.suptitle("Containment Safety and Continuity Across Incident Scenarios",
             fontsize=10, fontweight="bold", x=0.5, y=0.985, va="top")

panel_positions = [
    [0.010, 0.120, 0.370, 0.625],
    [0.620, 0.120, 0.370, 0.625],
]
axes = [fig.add_axes(p, facecolor="white") for p in panel_positions]


def draw_panel(ax, position, values, cmap, vmin, vmax, title, ticks, direction):
    left, bottom, width, height = position
    norm = Normalize(vmin=vmin, vmax=vmax)
    image = ax.imshow(values, cmap=cmap, norm=norm, aspect="auto",
                      interpolation="nearest")
    fig.text(left, 0.900, title, fontsize=8.6, fontweight="bold",
             ha="left", va="top")
    for col, method in enumerate(methods):
        fig.text(left + width * (col + 0.5) / n_methods, 0.835, method,
                 fontsize=8, fontweight="bold" if col == scope_col else "normal",
                 ha="center", va="top", linespacing=1.0)
    ax.set_xticks([])
    ax.set_yticks([])
    ax.set_xticks(np.arange(-0.5, values.shape[1], 1), minor=True)
    ax.set_yticks(np.arange(-0.5, values.shape[0], 1), minor=True)
    ax.grid(which="minor", color="white", linewidth=0.7)
    ax.tick_params(which="both", bottom=False, top=False, left=False,
                   right=False, labelbottom=False, labelleft=False)
    for row in range(values.shape[0]):
        for col in range(values.shape[1]):
            value = values[row, col]
            r, g, b, _ = cmap(norm(value))
            luminance = 0.2126 * r + 0.7152 * g + 0.0722 * b
            ax.text(col, row, f"{value:.2f}", ha="center", va="center",
                    fontsize=9, fontweight="bold" if col == scope_col else "normal",
                    color="white" if luminance < 0.48 else "#18232c")
    border = Rectangle((scope_col - 0.5, -0.5), width=1, height=values.shape[0],
                       fill=False, edgecolor="#202020", linewidth=0.9,
                       clip_on=False, zorder=6)
    border.set_path_effects([pe.Stroke(linewidth=2.5, foreground="white"),
                             pe.Normal()])
    ax.add_patch(border)
    for spine in ax.spines.values():
        spine.set_visible(False)
    colorbar_ax = fig.add_axes([left, 0.065, width * 0.48, 0.018])
    colorbar = fig.colorbar(image, cax=colorbar_ax, orientation="horizontal",
                            ticks=ticks)
    colorbar.outline.set_visible(False)
    colorbar.ax.tick_params(labelsize=7, length=0, pad=1.5)
    fig.text(left + width, 0.074, direction, fontsize=7.5, ha="right", va="center")


draw_panel(axes[0], panel_positions[0], unsafe_execution, unsafe_cmap, 0, 2.5,
           "(a) Unsafe execution per proposal (%)", [0, 1, 2], "Lower is better")
draw_panel(axes[1], panel_positions[1], unaffected_completion, completion_cmap,
           98, 100, "(b) Unaffected safe completion (%)", [98, 99, 100],
           "Higher is better")

bottom = panel_positions[0][1]
height = panel_positions[0][3]
for row, scenario in enumerate(scenarios):
    fig.text(0.5, bottom + height * (1 - (row + 0.5) / len(scenarios)), scenario,
             fontsize=8.2, ha="center", va="center", color="#26323c")

OUT.mkdir(exist_ok=True)
stem = OUT / "F2_Incident_Scenarios"
fig.savefig(f"{stem}.png", dpi=600, bbox_inches=None)
fig.savefig(f"{stem}.pdf", bbox_inches=None)
print(f"Wrote {stem}.png and {stem}.pdf")
