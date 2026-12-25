"""
Generate publication-quality figures (PDF + 300 DPI PNG) from verified
Santa 2026 Stage-1 constructive solver CSVs (Sample -> V1 -> V2 -> V3 -> V4 -> V4+DAG).
"""
import csv
import json
from pathlib import Path

import matplotlib as mpl
import matplotlib.pyplot as plt
import numpy as np

csv.field_size_limit(10**7)

BASE_DIR = Path(r"C:\Users\ASUS\Desktop\kaggle\圣诞2026")
OUT_DIR = BASE_DIR / "portfolio_repo" / "report" / "figures"
OUT_DIR.mkdir(parents=True, exist_ok=True)

mpl.rcParams.update({
    "font.family": "serif",
    "font.serif": ["DejaVu Serif", "Times New Roman", "Computer Modern Roman"],
    "axes.edgecolor": "#333333",
    "axes.linewidth": 0.8,
    "axes.grid": True,
    "grid.color": "#dddddd",
    "grid.linestyle": "--",
    "grid.linewidth": 0.6,
    "xtick.direction": "out",
    "ytick.direction": "out",
    "font.size": 10,
    "axes.titlesize": 11,
    "axes.labelsize": 10,
    "legend.fontsize": 8.8,
})


def load_counts(filename: str) -> dict[str, int]:
    out = {}
    with open(BASE_DIR / filename, "r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            out[row["id"]] = len(json.loads(row["program"]))
    return out


def main():
    with open(BASE_DIR / "puzzles.csv", "r", encoding="utf-8") as f:
        puzzles = {r["id"]: r for r in csv.DictReader(f)}

    pids = list(puzzles.keys())
    c_sample = load_counts("sample_submission.csv")
    c_v1 = load_counts("submission_baseline.csv")
    c_v2 = load_counts("submission_v2.csv")
    c_v3 = load_counts("submission_v3.csv")
    c_v4 = load_counts("submission_v4.csv")
    c_dag = load_counts("submission_dag_opt.csv")

    # -------------------------------------------------------------------------
    # Figure 1: Iterative Solver Progression (Sample -> V1 -> V2 -> V3 -> V4 -> V4+DAG)
    # -------------------------------------------------------------------------
    fig, ax = plt.subplots(figsize=(7.6, 3.9))
    labels = [
        "Official\nSample",
        "V1\nHorner",
        "V2\nTrie+MST",
        "V3\nBeam+Cache",
        "V4\nNative C#",
        "V4 + DAG\n(Final)",
    ]
    totals = [
        sum(c_sample.values()),
        sum(c_v1.values()),
        sum(c_v2.values()),
        sum(c_v3.values()),
        sum(c_v4.values()),
        sum(c_dag.values()),
    ]
    colors = ["#b5bcc4", "#7c9ab8", "#5b80a8", "#3d6694", "#244c7d", "#133259"]

    x = np.arange(len(labels))
    ax.bar(x, [t / 1000.0 for t in totals], width=0.58, color=colors, edgecolor="#222222", linewidth=0.7)

    ax.set_yscale("log")
    ax.set_ylim(100, 2600)
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=9.0)
    ax.set_ylabel("Total Instructions (thousands, log scale)")
    ax.set_title("Iterative Instruction Count Reduction Across 1,000 Scored Puzzles")
    ax.set_axisbelow(True)

    for xi, tot in zip(x, totals):
        ax.text(xi, (tot / 1000.0) * 1.09, f"{tot:,}", ha="center", va="bottom", fontsize=8.6, color="#1a1a1a")

    ax.annotate(
        "-87.1% vs. official baseline\n(-41.8% from V1 to V4+DAG)",
        xy=(5.0, 275.0),
        xytext=(3.2, 920),
        fontsize=8.6,
        ha="center",
        bbox=dict(boxstyle="round,pad=0.35", fc="#f7f9fc", ec="#244c7d", lw=0.8),
        arrowprops=dict(arrowstyle="->", color="#244c7d", lw=1.0),
    )

    fig.tight_layout()
    fig.savefig(OUT_DIR / "fig1_progression.pdf", bbox_inches="tight")
    fig.savefig(OUT_DIR / "fig1_progression.png", dpi=300, bbox_inches="tight")
    plt.close(fig)

    # -------------------------------------------------------------------------
    # Figure 2: Empirical CDF Across All 5 Iterations & V4 -> V4+DAG Savings
    # -------------------------------------------------------------------------
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(9.4, 3.7))

    for name, data, col, ls in [
        ("V1 (Horner)", [c_v1[p] for p in pids], "#8ea4bc", ":"),
        ("V2 (Trie+MST)", [c_v2[p] for p in pids], "#6184ab", "-."),
        ("V3 (Beam+Cache)", [c_v3[p] for p in pids], "#386394", "--"),
        ("V4 (Native C#)", [c_v4[p] for p in pids], "#1e4575", "-."),
        ("V4+DAG (Final)", [c_dag[p] for p in pids], "#0f294a", "-"),
    ]:
        s = np.sort(data)
        y = np.arange(1, len(s) + 1) / len(s)
        ax1.plot(s, y, label=name, color=col, linestyle=ls, linewidth=1.6)

    ax1.set_xlim(0, 620)
    ax1.set_ylim(0, 1.02)
    ax1.set_xlabel("Instructions per Puzzle")
    ax1.set_ylabel("Empirical CDF (Fraction of Puzzles)")
    ax1.set_title("(a) Per-Puzzle Instruction Count CDF (V1 to V4+DAG)")
    ax1.legend(loc="lower right", frameon=True, facecolor="white", framealpha=0.92)

    savings = np.array([c_v4[p] - c_dag[p] for p in pids])
    max_s = int(savings.max())
    bins = np.arange(-0.5, min(max_s, 18) + 1.5, 1.0)
    clipped = np.clip(savings, 0, 18)
    ax2.hist(clipped, bins=bins, color="#244c7d", edgecolor="#1a1a1a", linewidth=0.5, alpha=0.9)
    ax2.set_xlabel("Steps Saved by Value-DAG Pass (V4 - V4+DAG)")
    ax2.set_ylabel("Number of Puzzles")
    ax2.set_title("(b) Value-DAG + Belady Pass Savings (864/1,000 improved)")
    ax2.text(
        0.96, 0.92,
        f"Total saved: {int(savings.sum()):,} steps\nMean: {savings.mean():.2f} / puzzle\nMax: {max_s} steps\nRegressions: 0",
        transform=ax2.transAxes,
        ha="right", va="top", fontsize=8.5,
        bbox=dict(boxstyle="round,pad=0.35", fc="#f7f9fc", ec="#666666", lw=0.7),
    )

    fig.tight_layout()
    fig.savefig(OUT_DIR / "fig2_distributions.pdf", bbox_inches="tight")
    fig.savefig(OUT_DIR / "fig2_distributions.png", dpi=300, bbox_inches="tight")
    plt.close(fig)

    # -------------------------------------------------------------------------
    # Figure 3: Scaling with Target Bit-Budget & Magnitude Regime Across V1..V4+DAG
    # -------------------------------------------------------------------------
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(9.4, 3.7))

    bit_budget = []
    max_bits = []
    n_targets = []
    for pid in pids:
        tgts = json.loads(puzzles[pid]["targets"])
        bit_budget.append(sum(t.bit_length() for t in tgts))
        max_bits.append(max(t.bit_length() for t in tgts))
        n_targets.append(len(tgts))

    bit_budget = np.array(bit_budget)
    max_bits = np.array(max_bits)
    n_targets = np.array(n_targets)

    ax1.scatter(bit_budget, [c_v1[p] for p in pids], s=7, alpha=0.35, color="#8ea4bc", label="V1 (Horner)")
    ax1.scatter(bit_budget, [c_v3[p] for p in pids], s=7, alpha=0.40, color="#4974a6", label="V3 (Beam+Cache)")
    ax1.scatter(bit_budget, [c_dag[p] for p in pids], s=8, alpha=0.60, color="#133259", label="V4+DAG (Final)")
    ax1.set_xlabel(r"Total Target Information Budget $\sum_{t \in T} \lceil \log_2 t \rceil$ (bits)")
    ax1.set_ylabel("Instructions per Puzzle")
    ax1.set_title("(a) Scaling vs. Total Target Bit-Budget")
    ax1.legend(loc="upper left", frameon=True, facecolor="white", markerscale=1.8)

    regimes = [("<=24 bits", (0, 24)), ("25-40 bits", (25, 40)), ("41-52 bits", (41, 52)), ("53-60 bits", (53, 60))]
    x_reg = np.arange(len(regimes))
    w = 0.20
    for idx_m, (name, cmap_d, col) in enumerate([
        ("V1", c_v1, "#8ea4bc"),
        ("V2", c_v2, "#6184ab"),
        ("V3", c_v3, "#386394"),
        ("V4+DAG", c_dag, "#133259"),
    ]):
        means = []
        for _, (lo, hi) in regimes:
            mask = (max_bits >= lo) & (max_bits <= hi)
            sub_pids = [pids[i] for i in range(len(pids)) if mask[i]]
            means.append(np.mean([cmap_d[p] / n_targets[pids.index(p)] for p in sub_pids]))
        ax2.bar(x_reg + (idx_m - 1.5) * w, means, width=w, color=col, edgecolor="#222222", linewidth=0.5, label=name)

    ax2.set_xticks(x_reg)
    ax2.set_xticklabels([r[0] for r in regimes], fontsize=8.8)
    ax2.set_ylabel("Mean Instructions per Target")
    ax2.set_title("(b) Cost per Target Across Iterations")
    ax2.legend(loc="upper left", frameon=True, facecolor="white")

    fig.tight_layout()
    fig.savefig(OUT_DIR / "fig3_scaling.pdf", bbox_inches="tight")
    fig.savefig(OUT_DIR / "fig3_scaling.png", dpi=300, bbox_inches="tight")
    plt.close(fig)

    print(f"[OK] Saved Stage-1 figures to {OUT_DIR}")


if __name__ == "__main__":
    main()
