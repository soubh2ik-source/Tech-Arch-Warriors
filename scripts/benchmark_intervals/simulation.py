"""
Monte Carlo coverage simulation verifying that:
  1. Cluster bootstrap covers the true slice-level accuracy near 95% on clustered data
  2. Naive slice-level Wilson intervals substantially undercover under realistic ICC
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List

import numpy as np

from .stats import wilson_interval


def simulate_scenario(
    name: str,
    true_p: float,
    rho_icc: float,
    n_clusters: int,
    cluster_sizes: List[int],
    n_trials: int = 500,
    n_boot: int = 1000,
    seed: int = 2026,
) -> Dict[str, Any]:
    """
    Beta-Binomial clustered simulation with exact mean E[p_i] = true_p and ICC = rho_icc.
    Concentration parameter kappa = (1 - rho) / rho.
    """
    rng = np.random.default_rng(seed)
    kappa = (1.0 - rho_icc) / rho_icc
    a_param = true_p * kappa
    b_param = (1.0 - true_p) * kappa
    sizes_arr = np.asarray(cluster_sizes, dtype=np.int64)

    cluster_hits = 0
    wilson_hits = 0
    cluster_widths: List[float] = []
    wilson_widths: List[float] = []

    for _ in range(n_trials):
        # Sample cluster sizes from the empirical size distribution
        ni = rng.choice(sizes_arr, size=n_clusters, replace=True)
        pi = rng.beta(a_param, b_param, size=n_clusters)
        ki = rng.binomial(ni, pi)

        total_k = int(ki.sum())
        total_n = int(ni.sum())
        w_lo, w_hi = wilson_interval(total_k, total_n, alpha=0.05)
        if w_lo <= true_p <= w_hi:
            wilson_hits += 1
        wilson_widths.append(w_hi - w_lo)

        draw = rng.integers(0, n_clusters, size=(n_boot, n_clusters))
        boot_p = ki[draw].sum(axis=1) / ni[draw].sum(axis=1)
        c_lo = float(np.quantile(boot_p, 0.025))
        c_hi = float(np.quantile(boot_p, 0.975))
        if c_lo <= true_p <= c_hi:
            cluster_hits += 1
        cluster_widths.append(c_hi - c_lo)

    c_cov = cluster_hits / n_trials
    w_cov = wilson_hits / n_trials
    mc_se_c = math.sqrt(c_cov * (1.0 - c_cov) / n_trials)
    mc_se_w = math.sqrt(w_cov * (1.0 - w_cov) / n_trials)
    return {
        "scenario": name,
        "true_accuracy": true_p,
        "within_cluster_icc": rho_icc,
        "n_clusters": n_clusters,
        "n_trials": n_trials,
        "n_boot_per_trial": n_boot,
        "seed": seed,
        "cluster_bootstrap_coverage": round(c_cov, 4),
        "cluster_bootstrap_mc_se": round(mc_se_c, 4),
        "cluster_bootstrap_mean_width": round(float(np.mean(cluster_widths)), 4),
        "naive_wilson_coverage": round(w_cov, 4),
        "naive_wilson_mc_se": round(mc_se_w, 4),
        "naive_wilson_mean_width": round(float(np.mean(wilson_widths)), 4),
        "width_ratio": round(float(np.mean(cluster_widths) / max(np.mean(wilson_widths), 1e-9)), 3),
    }


def run_coverage_simulations(out_path: Path, n_trials: int = 500, n_boot: int = 1000) -> Dict[str, Any]:
    # Cluster sizes matching the real held-out chest_ct (25 groups) and IQ-OTH/combined distributions
    chest_sizes = [9, 3, 3, 25, 1, 3, 6, 3, 3, 11, 2, 1, 8, 5, 1, 16, 24, 1, 2, 1, 1, 1, 1, 1, 1]
    iqoth_sizes = [15, 11, 12, 28, 31, 16, 10, 9, 10, 15, 14]
    combined_sizes = chest_sizes + iqoth_sizes

    scenarios = [
        simulate_scenario(
            "chest_ct_like_subtype_acc_0.65_icc_0.50",
            true_p=0.65,
            rho_icc=0.50,
            n_clusters=25,
            cluster_sizes=chest_sizes,
            n_trials=n_trials,
            n_boot=n_boot,
            seed=202601,
        ),
        simulate_scenario(
            "combined_like_binary_acc_0.90_icc_0.50",
            true_p=0.90,
            rho_icc=0.50,
            n_clusters=36,
            cluster_sizes=combined_sizes,
            n_trials=n_trials,
            n_boot=n_boot,
            seed=202602,
        ),
        simulate_scenario(
            "iqoth_like_patients_acc_0.85_icc_0.60",
            true_p=0.85,
            rho_icc=0.60,
            n_clusters=11,
            cluster_sizes=iqoth_sizes,
            n_trials=n_trials,
            n_boot=n_boot,
            seed=202603,
        ),
    ]
    payload = {
        "nominal_level": 0.95,
        "data_generating_model": "Beta-Binomial clustered slices (ICC = 1 / (1 + alpha + beta))",
        "scenarios": scenarios,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload
