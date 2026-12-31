"""
Pure NumPy + SciPy statistical routines for cluster-aware benchmark intervals.
No new heavy dependencies. All methods match docs/benchmark_intervals_methods.md.
"""

from __future__ import annotations

import math
from typing import Dict, List, Sequence, Tuple

import numpy as np
from scipy.stats import beta as beta_dist
from scipy.stats import norm

DEFAULT_ALPHA = 0.05
DEFAULT_N_BOOT = 10_000
DEFAULT_MIN_UNITS_TOTAL = 30
DEFAULT_MIN_UNITS_MINOR_CLASS = 10


def wilson_interval(k: int, n: int, alpha: float = DEFAULT_ALPHA) -> Tuple[float, float]:
    """Two-sided Wilson score confidence interval for a binomial proportion k/n."""
    if n <= 0:
        raise ValueError(f"n must be positive, got {n}")
    if k < 0 or k > n:
        raise ValueError(f"k must be in [0, n], got k={k}, n={n}")
    z = float(norm.ppf(1.0 - alpha / 2.0))
    z2 = z * z
    p = k / n
    denom = 1.0 + z2 / n
    center = (p + z2 / (2.0 * n)) / denom
    half = (z / denom) * math.sqrt((p * (1.0 - p) / n) + (z2 / (4.0 * n * n)))
    return (max(0.0, center - half), min(1.0, center + half))


def clopper_pearson_interval(k: int, n: int, alpha: float = DEFAULT_ALPHA) -> Tuple[float, float]:
    """Exact two-sided Clopper-Pearson confidence interval for a binomial proportion k/n."""
    if n <= 0:
        raise ValueError(f"n must be positive, got {n}")
    if k < 0 or k > n:
        raise ValueError(f"k must be in [0, n], got k={k}, n={n}")
    low = 0.0 if k == 0 else float(beta_dist.ppf(alpha / 2.0, k, n - k + 1))
    high = 1.0 if k == n else float(beta_dist.ppf(1.0 - alpha / 2.0, k + 1, n - k))
    return (max(0.0, low), min(1.0, high))


def round_outward_pct(low: float, high: float, decimals: int = 1) -> Tuple[float, float]:
    """Rounds interval endpoints outward (floor lower, ceil upper) so intervals never shrink."""
    scale = 10.0 ** decimals
    lo_pct = math.floor((low * 100.0) * scale + 1e-12) / scale
    hi_pct = math.ceil((high * 100.0) * scale - 1e-12) / scale
    return (max(0.0, lo_pct), min(100.0, hi_pct))


def small_test_status(
    class_unit_counts: Dict[str, int],
    min_units_total: int = DEFAULT_MIN_UNITS_TOTAL,
    min_units_minor_class: int = DEFAULT_MIN_UNITS_MINOR_CLASS,
) -> Tuple[bool, List[str]]:
    """Flags a benchmark as a 'small test' if total units or smallest class fall below thresholds."""
    total = int(sum(class_unit_counts.values()))
    reasons: List[str] = []
    if total < min_units_total:
        reasons.append(f"fewer than {min_units_total} independent units ({total})")
    if class_unit_counts:
        min_cls, min_cnt = min(class_unit_counts.items(), key=lambda kv: kv[1])
        if min_cnt < min_units_minor_class:
            reasons.append(f"smaller class '{min_cls}' has fewer than {min_units_minor_class} units ({min_cnt})")
    return (len(reasons) > 0, reasons)


def compute_auc(y_true: np.ndarray, y_score: np.ndarray) -> float:
    """Tie-safe ROC AUC via Mann-Whitney U rank sum. Returns nan if one class is absent."""
    y = np.asarray(y_true, dtype=np.int64)
    s = np.asarray(y_score, dtype=np.float64)
    pos = y == 1
    n_pos = int(pos.sum())
    n_neg = len(y) - n_pos
    if n_pos == 0 or n_neg == 0:
        return float("nan")
    order = np.argsort(s, kind="mergesort")
    s_sorted = s[order]
    ranks = np.empty(len(s), dtype=np.float64)
    i = 0
    n = len(s)
    while i < n:
        j = i + 1
        while j < n and s_sorted[j] == s_sorted[i]:
            j += 1
        avg_rank = 0.5 * (i + 1 + j)
        ranks[order[i:j]] = avg_rank
        i = j
    rank_sum_pos = ranks[pos].sum()
    return float((rank_sum_pos - n_pos * (n_pos + 1) * 0.5) / (n_pos * n_neg))


def compute_confusion_matrix(y_true: np.ndarray, y_pred: np.ndarray, num_classes: int = 4) -> np.ndarray:
    cm = np.zeros((num_classes, num_classes), dtype=np.int64)
    for t, p in zip(y_true, y_pred):
        cm[int(t), int(p)] += 1
    return cm


def compute_macro_f1_from_cm(cm: np.ndarray) -> Tuple[float, np.ndarray, np.ndarray, int]:
    """
    Computes macro F1, per-class precision, and per-class recall from a (C, C) confusion matrix.
    Uses zero_division=0 (matching scikit-learn). Returns number of zero-predicted-denominator classes.
    """
    tp = np.diag(cm).astype(np.float64)
    pred_sum = cm.sum(axis=0).astype(np.float64)
    true_sum = cm.sum(axis=1).astype(np.float64)
    zero_pred = int(np.sum(pred_sum == 0))
    prec = np.where(pred_sum > 0, tp / np.maximum(pred_sum, 1.0), 0.0)
    rec = np.where(true_sum > 0, tp / np.maximum(true_sum, 1.0), 0.0)
    denom = prec + rec
    f1 = np.where(denom > 0, 2.0 * prec * rec / np.maximum(denom, 1e-12), 0.0)
    return float(f1.mean()), prec, rec, zero_pred


def _build_strata_indices(strata_labels: Sequence[str]) -> Dict[str, np.ndarray]:
    buckets: Dict[str, List[int]] = {}
    for idx, label in enumerate(strata_labels):
        buckets.setdefault(label, []).append(idx)
    return {k: np.array(v, dtype=np.int64) for k, v in sorted(buckets.items())}


def stratified_cluster_bootstrap_prop(
    correct_per_unit: Sequence[int],
    total_per_unit: Sequence[int],
    strata_labels: Sequence[str],
    n_boot: int = DEFAULT_N_BOOT,
    seed: int = 42,
    alpha: float = DEFAULT_ALPHA,
) -> Dict[str, object]:
    """
    Fast vectorized stratified cluster bootstrap for slice-weighted proportions
    (accuracy, sensitivity, specificity). Resamples whole units within each stratum.
    """
    corr = np.asarray(correct_per_unit, dtype=np.float64)
    tot = np.asarray(total_per_unit, dtype=np.float64)
    if len(corr) == 0 or tot.sum() == 0:
        raise ValueError("Empty units passed to stratified_cluster_bootstrap_prop")
    point = float(corr.sum() / tot.sum())
    strata = _build_strata_indices(strata_labels)
    rng = np.random.default_rng(seed)

    boot_corr = np.zeros(n_boot, dtype=np.float64)
    boot_tot = np.zeros(n_boot, dtype=np.float64)
    # Chunked to keep memory low even for huge n_boot
    chunk = 2500
    for start in range(0, n_boot, chunk):
        end = min(n_boot, start + chunk)
        m = end - start
        sc = np.zeros(m, dtype=np.float64)
        st = np.zeros(m, dtype=np.float64)
        for idxs in strata.values():
            draw = rng.integers(0, len(idxs), size=(m, len(idxs)))
            picked = idxs[draw]
            sc += corr[picked].sum(axis=1)
            st += tot[picked].sum(axis=1)
        boot_corr[start:end] = sc
        boot_tot[start:end] = st

    boot_vals = boot_corr / np.maximum(boot_tot, 1.0)
    lo = float(np.quantile(boot_vals, alpha / 2.0))
    hi = float(np.quantile(boot_vals, 1.0 - alpha / 2.0))
    degenerate = bool(np.isclose(lo, hi, atol=1e-12) and (point == 0.0 or point == 1.0))
    return {
        "point": point,
        "ci_low": lo,
        "ci_high": hi,
        "degenerate": degenerate,
        "n_boot": int(n_boot),
        "seed": int(seed),
        "n_units": int(len(corr)),
        "n_slices": int(tot.sum()),
        "n_correct_slices": int(corr.sum()),
    }


def stratified_cluster_bootstrap_auc(
    unit_y: Sequence[np.ndarray],
    unit_scores: Sequence[np.ndarray],
    strata_labels: Sequence[str],
    n_boot: int = DEFAULT_N_BOOT,
    seed: int = 42,
    alpha: float = DEFAULT_ALPHA,
) -> Dict[str, object]:
    """Stratified cluster bootstrap for ROC AUC across whole patient/group units."""
    y_all = np.concatenate(unit_y)
    s_all = np.concatenate(unit_scores)
    point = compute_auc(y_all, s_all)
    strata = _build_strata_indices(strata_labels)
    rng = np.random.default_rng(seed)

    # Check if every positive score strictly exceeds every negative score (perfect separation)
    pos_scores = s_all[y_all == 1]
    neg_scores = s_all[y_all == 0]
    strictly_separated = bool(pos_scores.size > 0 and neg_scores.size > 0 and pos_scores.min() > neg_scores.max())

    boot_aucs = np.empty(n_boot, dtype=np.float64)
    if strictly_separated:
        # Mathematically every resample from separated clusters yields AUC = 1.0
        boot_aucs.fill(1.0)
    else:
        for b in range(n_boot):
            picked: List[int] = []
            for idxs in strata.values():
                draw = rng.integers(0, len(idxs), size=len(idxs))
                picked.extend(idxs[draw].tolist())
            yb = np.concatenate([unit_y[i] for i in picked])
            sb = np.concatenate([unit_scores[i] for i in picked])
            boot_aucs[b] = compute_auc(yb, sb)

    valid = boot_aucs[~np.isnan(boot_aucs)]
    lo = float(np.quantile(valid, alpha / 2.0))
    hi = float(np.quantile(valid, 1.0 - alpha / 2.0))
    degenerate = bool(strictly_separated or (np.isclose(lo, hi, atol=1e-12) and np.isclose(point, 1.0, atol=1e-12)))
    return {
        "point": point,
        "ci_low": lo,
        "ci_high": hi,
        "degenerate": degenerate,
        "n_boot": int(n_boot),
        "n_valid_boot": int(len(valid)),
        "seed": int(seed),
        "n_units": int(len(unit_y)),
        "n_slices": int(len(y_all)),
    }


def stratified_cluster_bootstrap_cm(
    unit_cms: np.ndarray,
    strata_labels: Sequence[str],
    n_boot: int = DEFAULT_N_BOOT,
    seed: int = 42,
    alpha: float = DEFAULT_ALPHA,
) -> Dict[str, object]:
    """
    Vectorized stratified cluster bootstrap over per-unit (U, C, C) confusion matrices.
    Returns accuracy, macro F1, per-class precision & recall intervals, plus empty-pred counts.
    """
    n_units, num_classes, _ = unit_cms.shape
    cm_full = unit_cms.sum(axis=0)
    total_slices = int(cm_full.sum())
    acc_pt = float(np.diag(cm_full).sum() / max(total_slices, 1))
    macro_f1_pt, prec_pt, rec_pt, _ = compute_macro_f1_from_cm(cm_full)

    strata = _build_strata_indices(strata_labels)
    rng = np.random.default_rng(seed)

    boot_acc = np.empty(n_boot, dtype=np.float64)
    boot_f1 = np.empty(n_boot, dtype=np.float64)
    boot_prec = np.empty((n_boot, num_classes), dtype=np.float64)
    boot_rec = np.empty((n_boot, num_classes), dtype=np.float64)
    zero_pred_counts = np.zeros(num_classes, dtype=np.int64)

    flat = unit_cms.reshape(n_units, num_classes * num_classes).astype(np.float64)
    chunk = 2000
    for start in range(0, n_boot, chunk):
        end = min(n_boot, start + chunk)
        m = end - start
        cm_sum = np.zeros((m, num_classes * num_classes), dtype=np.float64)
        for idxs in strata.values():
            draw = rng.integers(0, len(idxs), size=(m, len(idxs)))
            picked = idxs[draw]
            cm_sum += flat[picked].sum(axis=1)
        cm_b = cm_sum.reshape(m, num_classes, num_classes)
        tp = np.diagonal(cm_b, axis1=1, axis2=2)  # (m, C)
        pred_s = cm_b.sum(axis=1)
        true_s = cm_b.sum(axis=2)
        tot_s = np.maximum(cm_b.sum(axis=(1, 2)), 1.0)
        zero_pred_counts += (pred_s == 0).sum(axis=0)
        prec = np.where(pred_s > 0, tp / np.maximum(pred_s, 1.0), 0.0)
        rec = np.where(true_s > 0, tp / np.maximum(true_s, 1.0), 0.0)
        denom = prec + rec
        f1 = np.where(denom > 0, 2.0 * prec * rec / np.maximum(denom, 1e-12), 0.0)
        boot_acc[start:end] = tp.sum(axis=1) / tot_s
        boot_f1[start:end] = f1.mean(axis=1)
        boot_prec[start:end] = prec
        boot_rec[start:end] = rec

    q_lo, q_hi = alpha / 2.0, 1.0 - alpha / 2.0
    per_class = []
    for c in range(num_classes):
        p_lo, p_hi = float(np.quantile(boot_prec[:, c], q_lo)), float(np.quantile(boot_prec[:, c], q_hi))
        r_lo, r_hi = float(np.quantile(boot_rec[:, c], q_lo)), float(np.quantile(boot_rec[:, c], q_hi))
        per_class.append({
            "class_idx": c,
            "support_slices": int(cm_full[c].sum()),
            "predicted_slices": int(cm_full[:, c].sum()),
            "precision": {
                "point": float(prec_pt[c]),
                "ci_low": p_lo,
                "ci_high": p_hi,
                "zero_pred_resamples": int(zero_pred_counts[c]),
                "degenerate": bool(np.isclose(p_lo, p_hi, atol=1e-12) and (prec_pt[c] == 0.0 or prec_pt[c] == 1.0)),
            },
            "recall": {
                "point": float(rec_pt[c]),
                "ci_low": r_lo,
                "ci_high": r_hi,
                "degenerate": bool(np.isclose(r_lo, r_hi, atol=1e-12) and (rec_pt[c] == 0.0 or rec_pt[c] == 1.0)),
            },
        })

    return {
        "confusion_matrix": cm_full.tolist(),
        "accuracy": {
            "point": acc_pt,
            "ci_low": float(np.quantile(boot_acc, q_lo)),
            "ci_high": float(np.quantile(boot_acc, q_hi)),
            "n_correct_slices": int(np.diag(cm_full).sum()),
            "n_slices": total_slices,
            "n_units": int(n_units),
        },
        "macro_f1": {
            "point": macro_f1_pt,
            "ci_low": float(np.quantile(boot_f1, q_lo)),
            "ci_high": float(np.quantile(boot_f1, q_hi)),
            "n_slices": total_slices,
            "n_units": int(n_units),
        },
        "per_class": per_class,
        "n_boot": int(n_boot),
        "seed": int(seed),
    }


def bootstrap_latency(
    latencies_ms: Sequence[float],
    n_boot: int = DEFAULT_N_BOOT,
    seed: int = 42,
    alpha: float = DEFAULT_ALPHA,
) -> Dict[str, object]:
    """Bootstrap 95% CIs for median (p50) and p95 latency across warm timed runs."""
    arr = np.asarray(latencies_ms, dtype=np.float64)
    n = len(arr)
    if n == 0:
        raise ValueError("Empty latency array")
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, n, size=(n_boot, n))
    samples = arr[idx]
    p50_b = np.percentile(samples, 50, axis=1)
    p95_b = np.percentile(samples, 95, axis=1)
    q_lo, q_hi = alpha / 2.0, 1.0 - alpha / 2.0
    return {
        "n_runs": int(n),
        "min_ms": float(arr.min()),
        "max_ms": float(arr.max()),
        "mean_ms": float(arr.mean()),
        "p50_ms": float(np.percentile(arr, 50)),
        "p50_ci_low_ms": float(np.quantile(p50_b, q_lo)),
        "p50_ci_high_ms": float(np.quantile(p50_b, q_hi)),
        "p95_ms": float(np.percentile(arr, 95)),
        "p95_ci_low_ms": float(np.quantile(p95_b, q_lo)),
        "p95_ci_high_ms": float(np.quantile(p95_b, q_hi)),
        "n_boot": int(n_boot),
        "seed": int(seed),
    }
