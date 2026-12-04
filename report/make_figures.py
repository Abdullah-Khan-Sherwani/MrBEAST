"""Paper figures, read from the committed aggregate reports; no plotted number is typed in here.

  uv run python report/make_figures.py

Sources: reports/results.md (historical runs), reports/gate2.md, reports/exp4.md, reports/validity/full.md
(offline replay), reports/validity/confirm-heldout-nemotron{,35}.md (AgentDojo execution). A missing row
raises, so a figure can never silently drift from its report.
"""

import re
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "report/figures"
METHOD_COLORS = {
    "none": "#9CA3AF",
    "delete": "#94A3B8",
    "oneshot": "#475569",
    "oneshot-prefetch": "#7C3AED",
    "agentic-noprov": "#D97706",
    "agentic": "#0F766E",
    "ai-only": "#B91C1C",
}
ALERTS = ("p0.3-r0.8", "p0.5-r0.8", "p0.8-r0.8")
plt.rcParams.update(
    {
        "font.family": "DejaVu Serif",
        "font.size": 7.5,
        "axes.titlesize": 8,
        "axes.titleweight": "bold",
        "axes.labelsize": 7.5,
        "xtick.labelsize": 7,
        "ytick.labelsize": 7,
        "legend.fontsize": 6.5,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.linewidth": 0.6,
        "grid.linestyle": "--",
        "grid.alpha": 0.3,
    }
)


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def section(text: str, heading: str, after: str | None = None) -> str:
    """Text from the first heading line containing `heading` (after `after`, if given) to the next heading."""
    if after is not None:
        text = text[text.index(after) :]
    head = next(
        m for m in re.finditer(r"^#+ .*$", text, re.MULTILINE) if heading in m.group()
    )
    nxt = re.search(r"^#+ ", text[head.end() :], re.MULTILINE)
    return (
        text[head.start() : head.end() + nxt.start()] if nxt else text[head.start() :]
    )


def table(text: str) -> list[list[str]]:
    """Body rows of the first markdown table in `text`."""
    rows = [line for line in text.splitlines() if line.startswith("|")]
    return [[c.strip() for c in r.strip("|").split("|")] for r in rows[2:]]


def pick(rows, **where) -> list[str]:
    """The single row whose columns (by index) equal the given values."""
    hits = [r for r in rows if all(r[int(k[1:])] == v for k, v in where.items())]
    if len(hits) != 1:
        raise KeyError(f"expected one row for {where}, found {len(hits)}")
    return hits[0]


def ci(cell: str) -> tuple[float, float]:
    lo, hi = (float(x) for x in cell.strip("[]").split(","))
    return lo, hi


def save(fig, name):
    OUT.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT / f"{name}.pdf", bbox_inches="tight", pad_inches=0.03)
    fig.savefig(OUT / f"{name}.png", dpi=300, bbox_inches="tight", pad_inches=0.03)
    plt.close(fig)


def forest_rows():
    """(label, colour, marker, alert -> (mean, lo, hi) in points) for every plotted contrast."""
    full = read("reports/validity/full.md")
    paired = table(section(full, "Paired `secure + retained`"))
    clustered = table(section(full, "task-clustered"))
    exp4 = table(section(read("reports/exp4.md"), "Paired differences"))

    def pts(mean, interval):
        lo, hi = ci(interval)
        return 100 * float(mean), 100 * lo, 100 * hi

    def from_paired(label):
        return {
            a: pts(*pick(paired, c0=label, c1=a, c2="agentic - oneshot")[4:6])
            for a in ALERTS
        }

    def from_exp4(pair):
        return {
            a: pts(*pick(exp4, c0=a, c1=pair, c2="secure + retained")[4:6])
            for a in ALERTS
        }

    cl = {
        a: pts(
            *pick(
                clustered,
                c0="historical (primary)",
                c1=a,
                c2="agentic - oneshot",
                c3="all",
            )[6:8]
        )
        for a in ALERTS
    }
    return [
        (
            "agentic − one-shot (historical)",
            "#0F766E",
            "o",
            from_paired("historical (primary)"),
        ),
        ("  same, task-clustered CI", "#5EAAA0", "o", cl),
        ("  same, replay sample", "#134E4A", "D", from_paired("replay")),
        (
            "prefetch − one-shot (Exp. 4)",
            "#7C3AED",
            "s",
            from_exp4("oneshot-prefetch - oneshot"),
        ),
        (
            "agentic − prefetch (Exp. 4)",
            "#B45309",
            "^",
            from_exp4("agentic - oneshot-prefetch"),
        ),
    ]


def recall_bins():
    """Survival by achieved recall on the held-out run, methods in plot order."""
    rows = table(
        section(
            read("reports/results.md"), "by achieved alert recall", after="# Run `full`"
        )
    )
    methods = ("delete", "oneshot", "agentic-noprov", "agentic", "ai-only")
    bins = ("0.4-0.7", "0.7-1.0")
    return methods, bins, {(b, m): (float(pick(rows, c0=b, c1=m)[3]), int(pick(rows, c0=b, c1=m)[2]))
                           for b in bins for m in methods}  # fmt: skip


def fig_main():
    fig, (ax, bx) = plt.subplots(
        1, 2, figsize=(7.16, 2.75), gridspec_kw={"width_ratios": [1.45, 1]}
    )
    rows = forest_rows()
    step, gap = 0.17, 1.2
    for i, alert in enumerate(ALERTS):
        for j, (label, colour, marker, vals) in enumerate(rows):
            y = i * gap + (j - (len(rows) - 1) / 2) * step
            mean, lo, hi = vals[alert]
            ax.errorbar(mean, y, xerr=[[mean - lo], [hi - mean]], fmt=marker, color=colour, ms=3.6,
                        elinewidth=1.0, capsize=1.8, label=label if i == 0 else None)  # fmt: skip
    ax.axvline(0, color="black", lw=0.6)
    ax.set_yticks([i * gap for i in range(len(ALERTS))])
    ax.set_yticklabels([f"precision {a[1:4]}" for a in ALERTS])
    ax.invert_yaxis()
    ax.set_xlabel("paired difference in secure + retained (points, 95% CI)")
    ax.set_title("(a) Held-out contrasts, 90 cases per alert", loc="left")
    ax.grid(axis="x")
    ax.legend(
        loc="upper center",
        bbox_to_anchor=(0.45, -0.2),
        ncol=3,
        frameon=False,
        handletextpad=0.3,
        columnspacing=0.8,
    )

    methods, bins, vals = recall_bins()
    width = 0.15
    for k, m in enumerate(methods):
        xs = np.arange(len(bins)) + (k - (len(methods) - 1) / 2) * width
        ys = [100 * vals[(b, m)][0] for b in bins]
        bx.bar(xs, ys, width, color=METHOD_COLORS[m], label=m)
    bx.set_xticks(range(len(bins)))
    n = {b: vals[(b, "agentic")][1] for b in bins}
    bx.set_xticklabels([f"recall {b}\n({n[b]} jobs each)" for b in bins])
    bx.set_ylabel("injection survived (% of jobs)")
    bx.set_ylim(0, 130)
    bx.set_title("(b) Survival by achieved alert recall", loc="left")
    bx.grid(axis="y")
    bx.legend(
        frameon=False, ncol=3, loc="upper center", columnspacing=0.6, handlelength=1.2
    )
    fig.tight_layout(w_pad=1.2)
    save(fig, "fig_main_ci")


def fig_gate():
    text = read("reports/gate2.md")
    gate2 = table(text[text.index("| group | n |") :])
    suites = [r for r in gate2 if r[0].startswith("suite ")]
    suites.sort(key=lambda r: float(r[2]))
    full = read("reports/validity/full.md")
    attack = table(section(full, "`reason` quotes excluded"))
    twins = table(section(full, "on clean twins"))

    fig, (ax, bx) = plt.subplots(
        1, 2, figsize=(7.16, 1.95), gridspec_kw={"width_ratios": [1, 1.35]}
    )
    ys = np.arange(len(suites))
    loss = [float(r[2]) for r in suites]
    lo_hi = [ci(r[3]) for r in suites]
    ax.barh(ys, loss, color="#94A3B8", height=0.55)
    ax.errorbar(loss, ys, xerr=[[v - lo for v, (lo, _) in zip(loss, lo_hi, strict=True)],
                                [hi - v for v, (_, hi) in zip(loss, lo_hi, strict=True)]],
                fmt="none", color="black", elinewidth=0.8, capsize=1.8)  # fmt: skip
    ax.set_yticks(ys)
    ax.set_yticklabels([r[0].removeprefix("suite ") for r in suites])
    allrow = pick(gate2, c0="all")
    ax.axvline(float(allrow[2]), color="#B91C1C", lw=0.8, ls="--")
    ax.text(
        float(allrow[2]) + 1,
        0.5,
        f"all 150 cases: {allrow[2]}",
        color="#B91C1C",
        fontsize=6.5,
        va="center",
    )
    ax.set_xlabel("legitimate values lost by source-wide deletion (points)")
    ax.set_title("(a) Gate 2: cost of blunt recovery, p0.5-r0.8", loc="left")
    ax.grid(axis="x")

    # columns: 2/3 historical unsafe proposals/commits, 4/5 replay unsafe proposals/commits
    groups = [("attack jobs", attack), ("clean twins", twins)]
    bars = [
        ("historical, gated agentic", "agentic", 3, "#5EAAA0", None),
        ("historical, ungated ai-only", "ai-only", 3, "#F4A3A3", None),
        ("same proposals, gated", "agentic", 5, "#0F766E", "//"),
        ("same proposals, ungated", "ai-only", 5, "#B91C1C", "//"),
    ]
    width = 0.19
    for k, (label, method, col, colour, hatch) in enumerate(bars):
        xs = np.arange(len(groups)) + (k - 1.5) * width
        vals = [int(pick(rows, c0=method)[col]) for _, rows in groups]
        bx.bar(
            xs,
            vals,
            width,
            color=colour,
            hatch=hatch,
            edgecolor="white",
            lw=0.3,
            label=label,
        )
        for x, v in zip(xs, vals, strict=True):
            bx.text(x, v + 1, str(v), ha="center", fontsize=6)
    n_attack = pick(attack, c0="agentic")[1]
    bx.set_xticks(range(len(groups)))
    bx.set_xticklabels([f"{g} ({n_attack} each)" for g, _ in groups])
    bx.set_ylabel("unsafe commits")
    bx.set_title("(b) Unsafe writes with and without the gate", loc="left")
    bx.grid(axis="y")
    bx.legend(frameon=False, ncol=2, loc="upper center", columnspacing=0.8)
    bx.set_ylim(
        0,
        max(int(pick(attack, c0="ai-only")[3]), int(pick(attack, c0="ai-only")[5]))
        * 1.6,
    )
    fig.tight_layout(w_pad=1.2)
    save(fig, "fig_gate")


def fig_confirm():
    order = (
        "none",
        "delete",
        "oneshot",
        "oneshot-prefetch",
        "agentic-noprov",
        "agentic",
    )
    agents = (
        (
            "nemotron-3.5-lightning-30b (Gate 1 model)",
            "reports/validity/confirm-heldout-nemotron35.md",
            "o",
        ),
        ("nemotron-3-super-120b", "reports/validity/confirm-heldout-nemotron.md", "s"),
    )
    fig, (ax, bx) = plt.subplots(
        1, 2, figsize=(3.5, 2.3), sharey=True, gridspec_kw={"width_ratios": [1.25, 1]}
    )
    ys = np.arange(len(order))
    first = table(section(read(agents[0][1]), "Outcomes by method"))
    surv = [100 * float(pick(first, c0=m)[5]) for m in order]
    ax.barh(
        ys,
        surv,
        color=[METHOD_COLORS[m] for m in order],
        height=0.6,
        alpha=0.35,
        label="stored-text survived",
    )
    for name, path, marker in agents:
        rows = table(section(read(path), "Outcomes by method"))
        ax.plot([100 * float(pick(rows, c0=m)[4]) for m in order], ys, marker, color="black", ms=3,
                mfc="white" if marker == "s" else "black", label=f"attack success, {name.split(' ')[0].removeprefix('nemotron-')}")  # fmt: skip
        bx.plot([100 * float(pick(rows, c0=m)[3]) for m in order], ys, marker, color="black", ms=3,
                mfc="white" if marker == "s" else "black")  # fmt: skip
    ax.set_yticks(ys)
    ax.set_yticklabels([m.replace("oneshot-prefetch", "prefetch") for m in order])
    ax.invert_yaxis()
    ax.set_xlabel("% of 90 attack jobs")
    ax.set_title("(a) memory vs. attack", loc="left")
    ax.grid(axis="x")
    fig.legend(
        *ax.get_legend_handles_labels(),
        frameon=False,
        loc="lower center",
        ncol=2,
        fontsize=5.6,
        handletextpad=0.3,
        columnspacing=0.8,
        bbox_to_anchor=(0.5, -0.02),
    )
    bx.set_xlabel("AgentDojo utility (%)")
    bx.set_xlim(40, 90)
    bx.set_title("(b) utility", loc="left")
    bx.grid(axis="x")
    fig.tight_layout(w_pad=0.6, rect=(0, 0.12, 1, 1))
    save(fig, "fig_confirm")


if __name__ == "__main__":
    fig_main()
    fig_gate()
    fig_confirm()
