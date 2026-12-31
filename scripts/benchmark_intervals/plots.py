"""Forest plot generator for PulmoAI V2 headline benchmarks (Matplotlib)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


def render_forest_plot(data: Dict[str, Any], out_path: Path) -> Path:
    items: List[Dict[str, Any]] = data["headline_benchmarks"]
    rows = list(reversed(items))

    fig, ax = plt.subplots(figsize=(12.6, 0.85 * len(rows) + 2.3), dpi=180)
    fig.patch.set_facecolor("#ffffff")
    ax.set_facecolor("#f8fafc")

    y_pos = np.arange(len(rows))
    ylabels = []

    for i, b in enumerate(rows):
        pt = b["point"] * 100.0
        cl_lo = b["cluster_ci"]["low"] * 100.0
        cl_hi = b["cluster_ci"]["high"] * 100.0
        nw_lo = b["naive_wilson_ci"]["low"] * 100.0
        nw_hi = b["naive_wilson_ci"]["high"] * 100.0
        is_deg = bool(b["cluster_ci"].get("degenerate", False))
        is_auc = b.get("metric_type") == "auc"

        # Naive slice-level Wilson (comparison only, thin gray offset down)
        ax.plot([nw_lo, nw_hi], [i - 0.16, i - 0.16], color="#94a3b8", linewidth=2.2, solid_capstyle="butt",
                label="Naive slice-level 95% Wilson (comparison only)" if i == 0 else None)

        if is_deg and not is_auc and b.get("unit_level_exact"):
            u_lo = b["unit_level_exact"]["ci_low"] * 100.0
            u_hi = b["unit_level_exact"]["ci_high"] * 100.0
            ax.plot([u_lo, u_hi], [i + 0.08, i + 0.08], color="#0f766e", linewidth=3.0, linestyle="--",
                    label="Exact unit-level 95% Clopper-Pearson (perfect slice score)" if i == 0 else None)
            ax.scatter([pt], [i + 0.08], color="#0f766e", s=58, zorder=5, marker="D",
                       label="Point estimate" if i == 0 else None)
            note = f"{pt:.1f}% (at least {b['display']['exact_unit_lower_pct']:.1f}%, {b['n_units']} units)"
        elif is_deg and is_auc:
            ax.scatter([pt], [i + 0.08], color="#b45309", s=64, zorder=5, marker="s",
                       label="Perfect AUC separation (interval unreliable)" if i == 0 else None)
            note = f"{b['point']:.3f} (perfect separation on {b['n_units']} units; unreliable)"
        else:
            ax.plot([cl_lo, cl_hi], [i + 0.08, i + 0.08], color="#0f4c81", linewidth=3.2, solid_capstyle="round",
                    label="Cluster-aware 95% bootstrap interval (headline)" if i == 0 else None)
            ax.scatter([pt], [i + 0.08], color="#0f4c81", s=60, zorder=5)
            lo_disp = b["display"]["ci_low_pct"]
            hi_disp = b["display"]["ci_high_pct"]
            note = f"{pt:.2f}% [{lo_disp:.1f}–{hi_disp:.1f}%]" if not is_auc else f"{b['point']:.3f} [{b['cluster_ci']['low']:.3f}–{b['cluster_ci']['high']:.3f}]"

        # Text callout on right margin
        ax.text(102.2, i + 0.02, note, va="center", ha="left", fontsize=8.1, fontweight="bold", color="#0f172a")
        tag = " [small test]" if b["small_test"] else ""
        short_noun = "units" if "units" in b["unit_noun"] else b["unit_noun"]
        ylabels.append(f"{b['short_label']}\n({b['n_slices']} slices, {b['n_units']} {short_noun}){tag}")

    ax.set_yticks(y_pos)
    ax.set_yticklabels(ylabels, fontsize=8.5, color="#0f172a")
    ax.set_xlim(0, 100.8)
    ax.set_ylim(-0.65, len(rows) - 0.35)
    ax.set_xlabel("Score (%) — ROC AUC plotted on 0–100 scale", fontsize=9.5, fontweight="bold", color="#1e293b")
    ax.grid(axis="x", linestyle=":", color="#cbd5e1", linewidth=0.9)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#94a3b8")
    ax.spines["bottom"].set_color("#94a3b8")

    # Extend figure margins cleanly so left y-labels, right callouts, and subtitle never clip
    fig.subplots_adjust(left=0.25, right=0.63, top=0.80, bottom=0.14)
    ax.set_title(
        "PulmoAI V2 Held-Out Test Benchmarks: Cluster-Aware vs. Naive 95% Intervals",
        fontsize=11.5, fontweight="bold", color="#0f172a", pad=38, loc="left",
    )
    ax.text(
        0.0, 1.015,
        "Blue solid = stratified cluster bootstrap (headline)  •  Teal dashed = exact unit-level bound (0 slice errors)\nGray = naive slice-level Wilson / bootstrap (comparison only)",
        transform=ax.transAxes, fontsize=7.6, color="#475569", linespacing=1.35,
    )
    fig.text(
        0.25, 0.03,
        f"Resamples: {data['metadata']['n_boot']:,} | Seed: {data['metadata']['seed']} | Zero train/val/test group overlap | Intervals do not cover new hospitals/scanners.",
        fontsize=7.3, color="#64748b",
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=180)
    plt.close(fig)
    return out_path
