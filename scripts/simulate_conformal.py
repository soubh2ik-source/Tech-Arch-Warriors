"""
Synthetic Monte Carlo simulations verifying backend/conformal mathematical properties:
  1. Exchangeable i.i.d. data (>= 1,000 trials): LAC and APS achieve ~1 - alpha coverage.
  2. Class-conditional (Mondrian) with imbalanced/hard minority class (>= 1,000 trials):
     marginal calibration under-covers the hard class, while Mondrian restores per-class coverage.
  3. Clustered slices (within-cluster correlation + unequal cluster sizes, >= 1,000 trials):
     naive slice-level calibration exhibits wider coverage variance and worse lower-tail miscoverage
     than cluster-weighted calibration.

Saves results to reports/conformal_simulation.json.
"""

from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from backend.conformal import calibrate_quantiles, predict_sets_batch

OUT_JSON = REPO_ROOT / "reports" / "conformal_simulation.json"


def _softmax(logits: np.ndarray) -> np.ndarray:
    z = logits - logits.max(axis=1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(axis=1, keepdims=True)


def sim_exchangeable(n_trials: int = 2000, n_cal: int = 200, n_test: int = 200, alpha: float = 0.10, seed: int = 101):
    rng = np.random.default_rng(seed)
    res = {}
    for method in ("lac", "aps"):
        covs = np.empty(n_trials)
        sizes = np.empty(n_trials)
        for t in range(n_trials):
            y_all = rng.integers(0, 4, size=n_cal + n_test)
            logits = rng.normal(0.0, 1.0, size=(n_cal + n_test, 4))
            logits[np.arange(n_cal + n_test), y_all] += 1.6
            p_all = _softmax(logits)
            p_cal, y_cal = p_all[:n_cal], y_all[:n_cal]
            p_te, y_te = p_all[n_cal:], y_all[n_cal:]
            cal = calibrate_quantiles(p_cal, y_cal, alpha_per_class=alpha, method=method, mode="marginal")
            in_set, _ = predict_sets_batch(p_te, cal["quantiles"], method=method, ensure_non_empty=True)
            covs[t] = in_set[np.arange(n_test), y_te].mean()
            sizes[t] = in_set.sum(axis=1).mean()
        res[method] = {
            "n_trials": n_trials,
            "n_cal": n_cal,
            "n_test": n_test,
            "nominal_target": 1.0 - alpha,
            "mean_coverage": round(float(covs.mean()), 4),
            "sd_coverage": round(float(covs.std(ddof=1)), 4),
            "mc_se": round(float(covs.std(ddof=1) / np.sqrt(n_trials)), 4),
            "p05_coverage": round(float(np.percentile(covs, 5)), 4),
            "avg_set_size": round(float(sizes.mean()), 4),
        }
    return res


def sim_mondrian(n_trials: int = 1500, alpha: float = 0.10, seed: int = 202):
    rng = np.random.default_rng(seed)
    # Class 0: easy majority (n=150); Class 1: hard minority (n=50); Class 2/3: medium (n=100 each)
    counts = np.array([150, 50, 100, 100])
    signal = np.array([2.8, 0.7, 1.8, 1.8])
    out = {}
    for mode in ("marginal", "class_conditional"):
        cls_covs = np.empty((n_trials, 4))
        marg_covs = np.empty(n_trials)
        sizes = np.empty(n_trials)
        for t in range(n_trials):
            y_cal = np.repeat(np.arange(4), counts)
            y_te = np.repeat(np.arange(4), counts)
            l_cal = rng.normal(0.0, 1.0, size=(len(y_cal), 4))
            l_te = rng.normal(0.0, 1.0, size=(len(y_te), 4))
            l_cal[np.arange(len(y_cal)), y_cal] += signal[y_cal]
            l_te[np.arange(len(y_te)), y_te] += signal[y_te]
            p_cal, p_te = _softmax(l_cal), _softmax(l_te)
            cal = calibrate_quantiles(p_cal, y_cal, alpha_per_class=alpha, method="lac", mode=mode)
            in_set, _ = predict_sets_batch(p_te, cal["quantiles"], method="lac", ensure_non_empty=True)
            hit = in_set[np.arange(len(y_te)), y_te]
            marg_covs[t] = hit.mean()
            sizes[t] = in_set.sum(axis=1).mean()
            for c in range(4):
                cls_covs[t, c] = hit[y_te == c].mean()
        out[mode] = {
            "n_trials": n_trials,
            "nominal_target": 1.0 - alpha,
            "marginal_mean": round(float(marg_covs.mean()), 4),
            "avg_set_size": round(float(sizes.mean()), 4),
            "per_class_mean": {f"class_{c}": round(float(cls_covs[:, c].mean()), 4) for c in range(4)},
            "hard_minority_class_1_mean": round(float(cls_covs[:, 1].mean()), 4),
            "hard_minority_class_1_p05": round(float(np.percentile(cls_covs[:, 1], 5)), 4),
        }
    return out


def sim_clustered(n_trials: int = 1500, n_clusters_cal: int = 25, n_clusters_te: int = 25, alpha: float = 0.10, seed: int = 303):
    """
    Correlated slices within clusters + heavily unequal cluster sizes (some clusters size 20,
    some size 2). Easy clusters are large; hard clusters are small -> tests slice-level bias
    and coverage variance vs cluster-weighted calibration.
    """
    rng = np.random.default_rng(seed)

    def sample_clusters(prefix: str, n_cl: int):
        probs_list, y_list, g_list = [], [], []
        for cid in range(n_cl):
            is_hard = bool(rng.random() < 0.35)
            # Hard clusters have fewer slices (2-4); easy clusters have many slices (12-20)
            m = int(rng.integers(2, 5)) if is_hard else int(rng.integers(12, 21))
            y_c = int(rng.integers(0, 4))
            # Shared cluster-level difficulty shift (creates strong intra-cluster correlation!)
            base_shift = rng.normal(0.4, 0.4) if is_hard else rng.normal(2.4, 0.4)
            logits = rng.normal(0.0, 0.5, size=(m, 4))
            logits[:, y_c] += base_shift
            probs_list.append(_softmax(logits))
            y_list.append(np.full(m, y_c, dtype=np.int64))
            g_list.extend([f"{prefix}_{cid}"] * m)
        return np.vstack(probs_list), np.concatenate(y_list), g_list

    out = {}
    for mode in ("marginal", "cluster_weighted_marginal"):
        slice_covs = np.empty(n_trials)
        cluster_covs = np.empty(n_trials)
        sizes = np.empty(n_trials)
        for t in range(n_trials):
            p_cal, y_cal, g_cal = sample_clusters("cal", n_clusters_cal)
            p_te, y_te, g_te = sample_clusters("te", n_clusters_te)
            cal = calibrate_quantiles(
                p_cal, y_cal, alpha_per_class=alpha, method="lac", mode=mode, cal_groups=g_cal
            )
            in_set, _ = predict_sets_batch(p_te, cal["quantiles"], method="lac", ensure_non_empty=True)
            hit = in_set[np.arange(len(y_te)), y_te]
            slice_covs[t] = hit.mean()
            sizes[t] = in_set.sum(axis=1).mean()
            # Equal weight per test cluster
            g_arr = np.array(g_te)
            cl_means = [hit[g_arr == g].mean() for g in set(g_te)]
            cluster_covs[t] = float(np.mean(cl_means))
        out[mode] = {
            "n_trials": n_trials,
            "n_clusters_cal": n_clusters_cal,
            "n_clusters_test": n_clusters_te,
            "nominal_target": 1.0 - alpha,
            "cluster_weighted_mean_cov": round(float(cluster_covs.mean()), 4),
            "cluster_weighted_sd_cov": round(float(cluster_covs.std(ddof=1)), 4),
            "cluster_weighted_p05_cov": round(float(np.percentile(cluster_covs, 5)), 4),
            "slice_mean_cov": round(float(slice_covs.mean()), 4),
            "slice_sd_cov": round(float(slice_covs.std(ddof=1)), 4),
            "avg_set_size": round(float(sizes.mean()), 4),
        }
    return out


def main():
    print("Running conformal simulations (exchangeable, Mondrian, clustered)...")
    report = {
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "exchangeable_iid": sim_exchangeable(),
        "mondrian_imbalanced": sim_mondrian(),
        "clustered_unequal_sizes": sim_clustered(),
    }
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    print(f"Saved -> {OUT_JSON}")


if __name__ == "__main__":
    main()
