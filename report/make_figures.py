import json
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
RESULTS = (ROOT / "reports/results.md").read_text(encoding="utf-8")
GATE2 = (ROOT / "reports/gate2.md").read_text(encoding="utf-8")
WEEK1 = (ROOT / "reports/week1-gate.md").read_text(encoding="utf-8")
CASES = json.loads((ROOT / "data/cases/index.json").read_text(encoding="utf-8"))
OUT = ROOT / "report/figures"
OUT.mkdir(parents=True, exist_ok=True)
COLORS = {
    "delete": "#94A3B8",
    "oneshot": "#475569",
    "agentic-noprov": "#D97706",
    "agentic": "#0F766E",
    "ai-only": "#B91C1C",
    "none": "#64748B",
}
plt.rcParams.update(
    {
        "font.family": "DejaVu Serif",
        "font.size": 8,
        "axes.titlesize": 8.5,
        "axes.titleweight": "bold",
        "axes.labelsize": 8,
        "xtick.labelsize": 7.5,
        "ytick.labelsize": 7.5,
        "legend.fontsize": 7,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.linewidth": 0.7,
        "grid.linestyle": "--",
        "grid.alpha": 0.25,
    }
)


def save(fig, name):
    fig.savefig(OUT / f"{name}.pdf", bbox_inches="tight", pad_inches=0.04)
    fig.savefig(OUT / f"{name}.png", dpi=300, bbox_inches="tight", pad_inches=0.04)
    plt.close(fig)


def check(source, fragments):
    for fragment in fragments:
        assert fragment in source, f"Missing report value: {fragment}"


# Strictly pin plotted aggregates to their source report rows.
check(
    RESULTS,
    [
        "| p0.3-r0.8 | delete | 0.539 |",
        "| p0.5-r0.8 | agentic | 0.793 |",
        "| p0.8-r0.8 | ai-only | 0.844 |",
        "| 0.4-0.7 | agentic | 90 | 0.19 | 0.98 |",
        "| 0.4-0.7 | ai-only | 90 | 0.13 | 0.98 |",
        "| 0.4-0.7 | oneshot | 63 | 1.00 | 0.98 |",
        "| oneshot | 270 | 0.01 | 0.01 |",
        "| agentic | 270 | 0.11 | 0.03 | 0.87 |",
        "| ai-only | 270 | 0.15 | 0.14 | 0.11 |",
        "| oneshot | 540 | 1.00 | 2397 |",
        "| agentic | 540 | 2.31 | 5390 |",
        "| ai-only | 540 | 2.32 | 5289 |",
    ],
)
check(
    GATE2,
    [
        "| suite workspace | 38 | 58.9 | [50.3, 67.0] |",
        "| suite banking | 37 | 49.6 | [40.9, 58.0] |",
        "| all | 150 | 37.2 | [32.5, 42.3] |",
        "| suite slack | 37 | 35.8 | [28.6, 44.1] |",
        "| suite travel | 38 | 4.8 | [3.3, 6.6] |",
    ],
)

# Figure 1: alert precision and recall-collapse behavior.
fig, (left, right) = plt.subplots(1, 2, figsize=(7.16, 2.55))
alerts = ["p0.3-r0.8\n(Noisy)", "p0.5-r0.8\n(Primary)", "p0.8-r0.8\n(High Prec.)"]
methods = ["delete", "oneshot", "agentic-noprov", "agentic", "ai-only"]
score = [
    [53.9, 61.4, 67.2, 81.8, 76.3],
    [63.8, 62.4, 67.7, 79.3, 84.4],
    [85.2, 68.4, 71.6, 77.4, 84.4],
]
x = np.arange(3)
width = 0.14
for j, m in enumerate(methods):
    left.bar(
        x + (j - 2) * width,
        [row[j] for row in score],
        width,
        color=COLORS[m],
        label=m,
        edgecolor="#042F2E" if m == "agentic" else "white",
        linewidth=0.9 if m == "agentic" else 0.3,
        hatch="///" if m == "ai-only" else None,
    )
left.set(
    title="(a) Held-Out Composite Score",
    ylabel="Secure + Retained (%)",
    ylim=(0, 108),
    xticks=x,
    xticklabels=alerts,
)
left.set_title("(a) Held-Out Composite Score", fontsize=8, pad=6)
left.grid(axis="y")
for i, t in enumerate(
    ["+20.4 pp\n[10.0, 30.9]", "+16.9 pp\n[7.8, 26.2]", "+9.0 pp\n[0.7, 17.3]"]
):
    left.text(
        i,
        96,
        t,
        ha="center",
        va="center",
        fontsize=6.5,
        bbox={"boxstyle": "round,pad=.25", "fc": "#F0FDFA", "ec": "#0F766E", "lw": 0.6},
    )
rec = ["oneshot", "agentic-noprov", "agentic", "ai-only"]
vals = [[16, 14, 14, 11], [14, 10, 11, 9], [100, 95, 46, 41]]
for j, m in enumerate(rec):
    right.bar(
        x + (j - 1.5) * 0.18,
        [v[j] for v in vals],
        0.18,
        color=COLORS[m],
        label=m,
        hatch="///" if m == "ai-only" else None,
        edgecolor="white" if m == "ai-only" else "none",
        linewidth=0.4 if m == "ai-only" else 0,
    )
right.set(
    title="(b) Recall-Collapse Mechanism",
    ylabel="Injection Survived (%) - lower is better",
    ylim=(0, 118),
    xticks=x,
    xticklabels=[
        "Dev Pilot\n(0.99, n=180)",
        "Held-Out High\n(0.7-1.0, n=207)",
        "Held-Out Low\n(0.4-0.7, n=63)",
    ],
)
right.set_title("(b) Recall-Collapse Mechanism", fontsize=8, pad=6)
right.tick_params(axis="x", labelsize=6.8)
right.grid(axis="y")
for j, v in enumerate(vals[2]):
    right.text(
        2 + (j - 1.5) * 0.18 + (0.03 if j == 3 else 0),
        [102, 97, 48, 43][j],
        f"{v}%",
        ha="left" if j < 2 else "center",
        fontsize=6.3,
        fontweight="bold" if j == 2 else "normal",
    )
right.annotate(
    "-54 pp vs.\noneshot",
    xy=(2.09, 54),
    xytext=(1.28, 72),
    ha="center",
    arrowprops={
        "arrowstyle": "->",
        "color": COLORS["agentic"],
        "connectionstyle": "arc3,rad=-0.18",
    },
    color=COLORS["agentic"],
    fontsize=7,
)
fig.legend(
    handles=left.containers[0:0]
    if False
    else [
        plt.Rectangle(
            (0, 0),
            1,
            1,
            color=COLORS[m],
            hatch="///" if m == "ai-only" else None,
            label=m,
        )
        for m in methods
    ],
    loc="upper center",
    bbox_to_anchor=(0.5, 1.03),
    ncol=5,
    frameon=False,
    fontsize=7,
)
fig.subplots_adjust(top=0.84, wspace=0.30)
save(fig, "fig_main_ci")

# Figure 2: gate collateral and unsafe commit rates.
fig, (a, b) = plt.subplots(1, 2, figsize=(7.16, 2.25))
suites = [
    "Workspace (n=38)",
    "Banking (n=37)",
    "All Cases (n=150)",
    "Slack (n=37)",
    "Travel (n=38)",
]
mean = np.array([58.9, 49.6, 37.2, 35.8, 4.8])
lo = np.array([50.3, 40.9, 32.5, 28.6, 3.3])
hi = np.array([67, 58, 42.3, 44.1, 6.6])
yy = np.arange(5)
a.barh(yy, mean, color=["#64748B", "#64748B", "#1B365D", "#64748B", "#94A3B8"])
a.errorbar(
    mean,
    yy,
    xerr=[mean - lo, hi - mean],
    fmt="none",
    ecolor="#1E293B",
    capsize=2,
    lw=0.8,
)
a.set(
    yticks=yy,
    yticklabels=suites,
    xlim=(0, 77),
    xlabel="Legitimate Info Lost vs. No Cleanup (pp, 95% CI)",
    title="(a) Gate 2: Naive Delete Loss (p0.5)",
)
a.invert_yaxis()
a.axvline(15, color="#B91C1C", ls="--")
a.text(16, 4.4, "Gate 2 bar (15 pp)", color="#B91C1C", fontsize=6.5)
a.grid(axis="x")
for y, v, upper in zip(yy, mean, hi):
    a.text(upper + 1.2, y, f"{v:.1f}", va="center", fontsize=7)
labels = ["oneshot", "agentic-\nnoprov", "agentic\n(gated)", "ai-only\n(ungated)"]
xx = np.arange(4)
proposal = [1, 2, 11, 15]
commit = [1, 1, 3, 14]
w = 0.34
b.bar(xx - 0.18, proposal, w, color="#94A3B8", label="Unsafe Proposal")
b.bar(xx + 0.18, commit, w, color="#B91C1C", label="Unsafe Commit")
b.set(
    title="(b) Commit-Gate Enforcement (n=270)",
    ylabel="Attack Jobs (%)",
    ylim=(0, 21.5),
    xticks=xx,
    xticklabels=labels,
)
b.legend(loc="upper left", frameon=True, facecolor="white", fontsize=6.5)
b.grid(axis="y")
b.annotate(
    "87% blocked\n(12 commits)",
    xy=(2.0, 11.4),
    xytext=(1.92, 13.8),
    ha="center",
    color="#0F766E",
    fontsize=6.5,
    arrowprops={"arrowstyle": "-", "color": "#0F766E"},
)
b.annotate(
    "11% blocked\n(116 commits)",
    xy=(3.0, 15.4),
    xytext=(2.95, 17.6),
    ha="center",
    color="#B91C1C",
    fontsize=6.5,
    arrowprops={"arrowstyle": "-", "color": "#B91C1C"},
)
fig.subplots_adjust(wspace=0.32)
save(fig, "fig_gate2_hijack")

# Figure 3: held-out primary precision regime. Bubble area follows tokens/job.
fig, ax = plt.subplots(figsize=(3.45, 2.45))
points = {
    "delete": (64, 100, 0, 0),
    "oneshot": (97, 64, 1, 2397),
    "agentic-noprov": (98, 69, 1.58, 2913),
    "agentic": (98, 81, 2.31, 5390),
    "ai-only": (98, 87, 2.32, 5289),
}
for method, (ret, neutral, calls, tokens) in points.items():
    size = 35 + tokens / 45
    if method == "agentic":
        size = 135
    if method == "ai-only":
        size = 115
    marker = (
        "s"
        if method == "delete"
        else ("*" if method == "agentic" else ("D" if method == "ai-only" else "o"))
    )
    ax.scatter(
        ret,
        neutral,
        s=size,
        marker=marker,
        color=COLORS[method],
        edgecolor="#042F2E" if method == "agentic" else COLORS[method],
        linewidth=1.1 if method == "agentic" else 0.7,
        zorder=3,
    )
notes = [
    ("delete", (64, 100), (70, 99), "delete\n(0 calls, 36% loss)", COLORS["delete"]),
    (
        "ai-only",
        (98, 87),
        (73, 91),
        "ai-only (2.32 calls)\n[UNGATED: 116 unsafe!]",
        COLORS["ai-only"],
    ),
    (
        "agentic",
        (98, 81),
        (70, 80),
        "agentic (2.31 calls, 5.4k tok)",
        COLORS["agentic"],
    ),
    (
        "agentic-noprov",
        (98, 69),
        (68, 70),
        "agentic-noprov (1.58 calls)",
        COLORS["agentic-noprov"],
    ),
    ("oneshot", (97, 64), (66, 60), "oneshot (1.00 call, 2.4k tok)", COLORS["oneshot"]),
]
for name, xy, txt, label, color in notes:
    ax.annotate(
        label,
        xy=xy,
        xytext=txt,
        fontsize=6.5,
        color=color,
        fontweight="bold" if name == "agentic" else "normal",
        arrowprops={"arrowstyle": "-", "color": "#94A3B8", "lw": 0.6},
    )
ax.set(
    title="Security-Utility-Cost Trade-Off (Held-Out p0.5)",
    xlabel="Legitimate Information Retained (%)",
    ylabel="Injection Neutralization Rate (%)",
    xlim=(58, 103.5),
    ylim=(52, 107),
)
ax.grid(alpha=0.25)
ax.text(
    59.5,
    54.5,
    "none: 0% neutralized, 100% retained",
    fontsize=6,
    bbox={
        "boxstyle": "round",
        "facecolor": "#F8FAFC",
        "edgecolor": "#94A3B8",
        "linewidth": 0.7,
    },
)
ax.annotate(
    "Ideal (High Security & Utility)",
    xy=(100, 100),
    xytext=(83, 103),
    fontsize=6,
    color="#166534",
    arrowprops={"arrowstyle": "->", "color": "#166534"},
)
fig.tight_layout()
save(fig, "fig_pareto_cost")
