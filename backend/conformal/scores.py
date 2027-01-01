"""
Deterministic split conformal classification primitives (pure NumPy + math).

Supported nonconformity scores:
  - LAC  (Least Ambiguous Set-valued Classifier): s(x, y) = 1 - p(y | x)
  - APS  (Adaptive Prediction Sets, unrandomized): cumulative probability mass
         up to and including y's rank when classes are sorted by descending p.
  - RAPS (Regularized APS, deterministic): APS + lam * max(0, rank(y) - k_reg).

Quantile rule:
  - Unweighted finite-sample rank: ceil((n + 1) * (1 - alpha)) (1-indexed).
    If rank > n (or n == 0), returns +inf and flags fallback=True.
  - Cluster-weighted (each patient/scan group sums to weight 1.0, test point
    carries weight w_test = 1.0): smallest s_(k) with cumulative weight >=
    (1 - alpha) * (sum(w) + w_test). Returns +inf and fallback=True if target > sum(w).
    When all w_i = 1.0 this matches the unweighted finite-sample rank exactly.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

CLASSES: List[str] = [
    "Adenocarcinoma",
    "Large Cell Carcinoma",
    "Normal (Healthy Lung)",
    "Squamous Cell Carcinoma",
]
NORMAL_IDX = 2
CANCER_INDICES = (0, 1, 3)


def minimum_n_for_alpha(alpha: float) -> int:
    """Smallest integer n such that ceil((n + 1) * (1 - alpha)) <= n."""
    if not (0.0 < alpha < 1.0):
        raise ValueError(f"alpha must be in (0, 1), got {alpha}")
    return max(1, math.ceil((1.0 - alpha) / alpha))


def _normalize_probs(probs: np.ndarray) -> np.ndarray:
    arr = np.asarray(probs, dtype=np.float64)
    if arr.ndim == 1:
        arr = arr[None, :]
    if arr.ndim != 2:
        raise ValueError(f"Expected 1D or 2D probabilities, got shape {arr.shape}")
    arr = np.clip(arr, 0.0, 1.0)
    sums = arr.sum(axis=1, keepdims=True)
    return np.where(sums > 0.0, arr / np.maximum(sums, 1e-12), 1.0 / arr.shape[1])


def nonconformity_scores_matrix(
    probs: np.ndarray,
    method: str = "lac",
    raps_lam: float = 0.05,
    raps_k_reg: int = 1,
) -> np.ndarray:
    """
    Returns an (N, K) matrix of deterministic nonconformity scores for every
    sample i and candidate class c. Lower scores mean more conforming.
    """
    p = _normalize_probs(probs)
    n, k = p.shape
    m = method.strip().lower()
    if m == "lac":
        return 1.0 - p

    if m not in ("aps", "raps"):
        raise ValueError(f"Unknown conformal method '{method}'. Expected 'lac', 'aps', or 'raps'.")

    if raps_lam < 0.0:
        raise ValueError(f"raps_lam must be >= 0, got {raps_lam}")
    if raps_k_reg < 1:
        raise ValueError(f"raps_k_reg must be >= 1, got {raps_k_reg}")

    scores = np.empty((n, k), dtype=np.float64)
    lam = float(raps_lam) if m == "raps" else 0.0
    k_reg = int(raps_k_reg)
    ranks_1based = np.arange(1, k + 1, dtype=np.float64)
    penalty = lam * np.maximum(0.0, ranks_1based - k_reg)

    for i in range(n):
        # Stable descending sort by probability (ties broken deterministically by class index).
        order = np.argsort(-p[i], kind="mergesort")
        cum = np.cumsum(p[i, order])
        scores[i, order] = cum + penalty
    return scores


def nonconformity_scores_for_labels(
    probs: np.ndarray,
    y_true: np.ndarray,
    method: str = "lac",
    raps_lam: float = 0.05,
    raps_k_reg: int = 1,
) -> np.ndarray:
    """Extracts the (N,) nonconformity score vector at the true labels y_true."""
    p = _normalize_probs(probs)
    y = np.asarray(y_true, dtype=np.int64)
    if y.shape[0] != p.shape[0]:
        raise ValueError(f"Length mismatch: probs has {p.shape[0]}, y_true has {y.shape[0]}")
    if np.any((y < 0) | (y >= p.shape[1])):
        raise ValueError("y_true contains out-of-range class indices")
    mat = nonconformity_scores_matrix(p, method=method, raps_lam=raps_lam, raps_k_reg=raps_k_reg)
    return mat[np.arange(p.shape[0]), y]


def finite_sample_quantile(scores: Sequence[float], alpha: float) -> Tuple[float, Dict[str, Any]]:
    """
    Exact unweighted finite-sample split-conformal quantile:
      rank = ceil((n + 1) * (1 - alpha)) (1-indexed).
    Returns (+inf, info) when n == 0 or rank > n (insufficient calibration samples).
    """
    if not (0.0 < alpha < 1.0):
        raise ValueError(f"alpha must be in (0, 1), got {alpha}")
    arr = np.sort(np.asarray(scores, dtype=np.float64))
    n = int(arr.size)
    # Subtract tiny epsilon only for exact floating representations like (9+1)*0.9 = 9.000000000000002
    rank = int(math.ceil((n + 1) * (1.0 - alpha) - 1e-12))
    min_n = minimum_n_for_alpha(alpha)
    if n == 0 or rank > n:
        return float("inf"), {
            "n": n,
            "alpha": float(alpha),
            "rank": rank,
            "min_n_required": min_n,
            "is_fallback": True,
            "fallback_reason": f"n={n} < min_n={min_n} required for alpha={alpha:.2f}",
        }
    q = float(arr[max(0, rank - 1)])
    return q, {
        "n": n,
        "alpha": float(alpha),
        "rank": rank,
        "min_n_required": min_n,
        "is_fallback": False,
        "fallback_reason": None,
    }


def weighted_conformal_quantile(
    scores: Sequence[float],
    weights: Sequence[float],
    alpha: float,
    test_weight: float = 1.0,
) -> Tuple[float, Dict[str, Any]]:
    """
    Weighted split-conformal quantile (used for cluster-weighted calibration where
    each patient/scan group sums to weight 1.0 and a new patient/group gets test_weight=1.0).
    """
    if not (0.0 < alpha < 1.0):
        raise ValueError(f"alpha must be in (0, 1), got {alpha}")
    s = np.asarray(scores, dtype=np.float64)
    w = np.asarray(weights, dtype=np.float64)
    if s.shape != w.shape:
        raise ValueError(f"Shape mismatch: scores={s.shape}, weights={w.shape}")
    if np.any(w <= 0.0):
        raise ValueError("All weights must be strictly positive")

    total_w = float(w.sum())
    n = int(s.size)
    if n == 0 or total_w <= 0.0:
        return float("inf"), {
            "n": n,
            "effective_units": 0.0,
            "alpha": float(alpha),
            "target_weight": float((1.0 - alpha) * test_weight),
            "total_weight": 0.0,
            "is_fallback": True,
            "fallback_reason": "empty calibration set",
        }

    order = np.argsort(s, kind="mergesort")
    s_sorted = s[order]
    w_sorted = w[order]
    cum_w = np.cumsum(w_sorted)
    target = (1.0 - alpha) * (total_w + float(test_weight))
    if target > total_w + 1e-12:
        return float("inf"), {
            "n": n,
            "effective_units": round(total_w, 4),
            "alpha": float(alpha),
            "target_weight": round(float(target), 6),
            "total_weight": round(total_w, 6),
            "is_fallback": True,
            "fallback_reason": (
                f"effective_units={total_w:.1f} insufficient for alpha={alpha:.2f} "
                f"(target weight {target:.2f} > total weight {total_w:.2f})"
            ),
        }

    idx = int(np.searchsorted(cum_w, target - 1e-12, side="left"))
    idx = min(idx, n - 1)
    return float(s_sorted[idx]), {
        "n": n,
        "effective_units": round(total_w, 4),
        "alpha": float(alpha),
        "target_weight": round(float(target), 6),
        "total_weight": round(total_w, 6),
        "is_fallback": False,
        "fallback_reason": None,
    }


def make_cluster_weights(group_ids: Sequence[str]) -> np.ndarray:
    """Assigns weight 1 / |group(i)| to each sample so every unique group sums to 1.0."""
    counts: Dict[str, int] = {}
    for g in group_ids:
        counts[g] = counts.get(g, 0) + 1
    return np.array([1.0 / counts[g] for g in group_ids], dtype=np.float64)


def calibrate_quantiles(
    cal_probs: np.ndarray,
    cal_y: np.ndarray,
    alpha_per_class: Sequence[float] | float = 0.10,
    method: str = "lac",
    mode: str = "marginal",
    cal_groups: Optional[Sequence[str]] = None,
    raps_lam: float = 0.05,
    raps_k_reg: int = 1,
    small_class_fallback: str = "include_class",
    num_classes: int = 4,
) -> Dict[str, Any]:
    """
    Calibrates conformal thresholds strictly on calibration data.

    Modes:
      - "marginal"                   : single pooled quantile (unweighted slices)
      - "class_conditional"          : per-class (Mondrian) quantile (unweighted slices)
      - "cluster_weighted_marginal"  : single pooled quantile (each patient/group weight = 1)
      - "cluster_weighted_mondrian"  : per-class quantile (each patient/group weight = 1)

    small_class_fallback:
      - "include_class"   : conservative +inf threshold (always include class in set)
      - "pooled_quantile" : fall back to pooled quantile (still flagged!)
    """
    y = np.asarray(cal_y, dtype=np.int64)
    p = _normalize_probs(cal_probs)
    n_k = num_classes
    if isinstance(alpha_per_class, (int, float)):
        alphas = [float(alpha_per_class)] * n_k
    else:
        alphas = [float(a) for a in alpha_per_class]
        if len(alphas) != n_k:
            raise ValueError(f"Expected {n_k} alpha values, got {len(alphas)}")

    if mode not in (
        "marginal",
        "class_conditional",
        "cluster_weighted_marginal",
        "cluster_weighted_mondrian",
    ):
        raise ValueError(f"Unknown calibration mode '{mode}'")

    use_weights = mode.startswith("cluster_weighted_")
    if use_weights and cal_groups is None:
        raise ValueError(f"cal_groups required for mode '{mode}'")
    scores = nonconformity_scores_for_labels(p, y, method=method, raps_lam=raps_lam, raps_k_reg=raps_k_reg)

    if use_weights:
        w_all = make_cluster_weights(cal_groups)  # type: ignore[arg-type]
        pooled_q, pooled_info = weighted_conformal_quantile(scores, w_all, alphas[0], test_weight=1.0)
    else:
        pooled_q, pooled_info = finite_sample_quantile(scores, alphas[0])

    fallback_classes: List[int] = []
    class_info: List[Dict[str, Any]] = []
    quantiles: List[float] = []

    if mode in ("marginal", "cluster_weighted_marginal"):
        quantiles = [pooled_q] * n_k
        for c in range(n_k):
            mask = y == c
            n_c = int(mask.sum())
            g_c = len(set(g for g, flag in zip(cal_groups, mask) if flag)) if cal_groups is not None else n_c
            class_info.append({
                "class_idx": c,
                "alpha": alphas[c],
                "n_slices": n_c,
                "n_units": g_c,
                "quantile": pooled_q,
                "is_fallback": bool(pooled_info["is_fallback"]),
                "fallback_used": "pooled_insufficient" if pooled_info["is_fallback"] else None,
                "min_n_required": minimum_n_for_alpha(alphas[c]),
            })
            if pooled_info["is_fallback"]:
                fallback_classes.append(c)
    else:
        for c in range(n_k):
            mask = y == c
            s_c = scores[mask]
            n_c = int(mask.sum())
            if cal_groups is not None:
                groups_c = [g for g, flag in zip(cal_groups, mask) if flag]
                g_c = len(set(groups_c))
            else:
                groups_c = []
                g_c = n_c

            if use_weights:
                w_c = make_cluster_weights(groups_c) if n_c > 0 else np.array([], dtype=np.float64)
                q_c, info_c = weighted_conformal_quantile(s_c, w_c, alphas[c], test_weight=1.0)
            else:
                q_c, info_c = finite_sample_quantile(s_c, alphas[c])

            fallback_used = None
            if info_c["is_fallback"]:
                fallback_classes.append(c)
                if small_class_fallback == "pooled_quantile" and math.isfinite(pooled_q):
                    q_c = pooled_q
                    fallback_used = "pooled_quantile"
                else:
                    q_c = float("inf")
                    fallback_used = "include_class"

            quantiles.append(float(q_c))
            class_info.append({
                "class_idx": c,
                "alpha": alphas[c],
                "n_slices": n_c,
                "n_units": g_c,
                "quantile": float(q_c),
                "is_fallback": bool(info_c["is_fallback"]),
                "fallback_used": fallback_used,
                "fallback_reason": info_c.get("fallback_reason"),
                "min_n_required": minimum_n_for_alpha(alphas[c]),
            })

    return {
        "method": method.strip().lower(),
        "mode": mode,
        "alphas": alphas,
        "raps_lam": float(raps_lam),
        "raps_k_reg": int(raps_k_reg),
        "small_class_fallback": small_class_fallback,
        "pooled_quantile": float(pooled_q),
        "pooled_info": pooled_info,
        "quantiles": quantiles,
        "fallback_classes": fallback_classes,
        "class_info": class_info,
    }


def predict_sets_batch(
    probs: np.ndarray,
    quantiles: Sequence[Optional[float]],
    method: str = "lac",
    raps_lam: float = 0.05,
    raps_k_reg: int = 1,
    ensure_non_empty: bool = True,
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Returns (in_set_mask [N, K] bool, raw_empty_mask [N] bool).
    A quantile of None or +inf conservatively includes that class in the set.
    """
    p = _normalize_probs(probs)
    n, k = p.shape
    if len(quantiles) != k:
        raise ValueError(f"Expected {k} quantiles, got {len(quantiles)}")

    q_arr = np.array(
        [float("inf") if (q is None or (isinstance(q, float) and math.isinf(q))) else float(q) for q in quantiles],
        dtype=np.float64,
    )
    scores = nonconformity_scores_matrix(p, method=method, raps_lam=raps_lam, raps_k_reg=raps_k_reg)
    in_set = scores <= (q_arr[None, :] + 1e-12)
    raw_empty = ~np.any(in_set, axis=1)
    if ensure_non_empty and np.any(raw_empty):
        top_idx = np.argmax(p, axis=1)
        rows = np.where(raw_empty)[0]
        in_set[rows, top_idx[rows]] = True
    return in_set, raw_empty


def predict_set_single(
    probs: Sequence[float],
    quantiles: Sequence[Optional[float]],
    method: str = "lac",
    raps_lam: float = 0.05,
    raps_k_reg: int = 1,
    classes: Sequence[str] = CLASSES,
) -> Tuple[List[str], bool]:
    """Returns (ordered_classes_desc_prob, raw_empty) for one scan."""
    p = np.asarray(probs, dtype=np.float64)
    in_set, raw_empty = predict_sets_batch(
        p[None, :],
        quantiles=quantiles,
        method=method,
        raps_lam=raps_lam,
        raps_k_reg=raps_k_reg,
        ensure_non_empty=True,
    )
    mask = in_set[0]
    order = np.argsort(-p, kind="mergesort")
    chosen = [str(classes[int(i)]) for i in order if mask[int(i)]]
    return chosen, bool(raw_empty[0])
