"""
Calibration diagnostics (ECE, NLL, Brier, reliability bins) and single-scalar
temperature scaling fitted strictly on the validation split.
"""

from typing import Dict, Any, List, Tuple
import numpy as np
from scipy.optimize import minimize_scalar

EPS = 1e-6


def _sigmoid(x: np.ndarray) -> np.ndarray:
    x = np.clip(x, -40.0, 40.0)
    return 1.0 / (1.0 + np.exp(-x))


def _logit(p: np.ndarray) -> np.ndarray:
    pc = np.clip(p, EPS, 1.0 - EPS)
    return np.log(pc / (1.0 - pc))


def apply_binary_temperature(
    p_mal: np.ndarray | float,
    temperature: float,
    malig_threshold: float = 0.50,
) -> np.ndarray | float:
    """
    Scales logit relative to malig_threshold so the binary label never flips:
      z = logit(p_mal) - logit(malig_threshold)
      p_cal = sigmoid(z / T)
    """
    t = max(1e-3, float(temperature))
    scalar = np.isscalar(p_mal)
    arr = np.asarray(p_mal, dtype=np.float64)
    z = _logit(arr) - float(_logit(np.asarray(np.clip(malig_threshold, EPS, 1.0 - EPS))))
    out = _sigmoid(z / t)
    return float(out) if scalar else out


def apply_multiclass_temperature(probs: np.ndarray, temperature: float) -> np.ndarray:
    """
    Applies temperature scaling in log-probability space: softmax(log(p) / T).
    Strictly preserves argmax ordering so predicted subtype labels never change.
    """
    t = max(1e-3, float(temperature))
    arr = np.asarray(probs, dtype=np.float64)
    squeeze = arr.ndim == 1
    if squeeze:
        arr = arr[None, :]
    logp = np.log(np.clip(arr, EPS, 1.0)) / t
    logp -= np.max(logp, axis=-1, keepdims=True)
    e = np.exp(logp)
    out = e / np.sum(e, axis=-1, keepdims=True)
    return out[0] if squeeze else out


def binary_nll(y_true: np.ndarray, p_mal: np.ndarray) -> float:
    y = np.asarray(y_true, dtype=np.float64)
    p = np.clip(np.asarray(p_mal, dtype=np.float64), EPS, 1.0 - EPS)
    return float(-np.mean(y * np.log(p) + (1.0 - y) * np.log(1.0 - p)))


def binary_brier(y_true: np.ndarray, p_mal: np.ndarray) -> float:
    y = np.asarray(y_true, dtype=np.float64)
    p = np.clip(np.asarray(p_mal, dtype=np.float64), 0.0, 1.0)
    return float(np.mean((p - y) ** 2))


def binary_ece(y_true: np.ndarray, p_mal: np.ndarray, n_bins: int = 10) -> float:
    """Top-label confidence ECE for binary predictions."""
    y = np.asarray(y_true, dtype=np.int64)
    p = np.clip(np.asarray(p_mal, dtype=np.float64), 0.0, 1.0)
    pred = (p >= 0.5).astype(np.int64)
    conf = np.where(pred == 1, p, 1.0 - p)
    acc = (pred == y).astype(np.float64)
    return _ece_from_conf_acc(conf, acc, n_bins=n_bins)


def _ece_from_conf_acc(conf: np.ndarray, acc: np.ndarray, n_bins: int = 10) -> float:
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    n = len(conf)
    if n == 0:
        return 0.0
    ece = 0.0
    for i in range(n_bins):
        lo, hi = edges[i], edges[i + 1]
        if i == n_bins - 1:
            mask = (conf >= lo) & (conf <= hi)
        else:
            mask = (conf >= lo) & (conf < hi)
        if np.any(mask):
            w = float(np.sum(mask)) / float(n)
            ece += w * abs(float(np.mean(acc[mask])) - float(np.mean(conf[mask])))
    return float(ece)


def multiclass_nll(y_true: np.ndarray, probs: np.ndarray) -> float:
    y = np.asarray(y_true, dtype=np.int64)
    p = np.clip(np.asarray(probs, dtype=np.float64), EPS, 1.0)
    return float(-np.mean(np.log(p[np.arange(len(y)), y])))


def multiclass_brier(y_true: np.ndarray, probs: np.ndarray) -> float:
    y = np.asarray(y_true, dtype=np.int64)
    p = np.asarray(probs, dtype=np.float64)
    one_hot = np.zeros_like(p)
    one_hot[np.arange(len(y)), y] = 1.0
    return float(np.mean(np.sum((p - one_hot) ** 2, axis=1)))


def top1_ece(y_true: np.ndarray, probs: np.ndarray, n_bins: int = 10) -> float:
    y = np.asarray(y_true, dtype=np.int64)
    p = np.asarray(probs, dtype=np.float64)
    pred = np.argmax(p, axis=1)
    conf = p[np.arange(len(y)), pred]
    acc = (pred == y).astype(np.float64)
    return _ece_from_conf_acc(conf, acc, n_bins=n_bins)


def reliability_bins_binary(y_true: np.ndarray, p_mal: np.ndarray, n_bins: int = 10) -> List[Dict[str, Any]]:
    """Top-label reliability diagram bins for binary detection confidence."""
    y = np.asarray(y_true, dtype=np.int64)
    p = np.clip(np.asarray(p_mal, dtype=np.float64), 0.0, 1.0)
    pred = (p >= 0.5).astype(np.int64)
    conf = np.where(pred == 1, p, 1.0 - p)
    acc = (pred == y).astype(np.float64)
    return _build_bins(conf, acc, n_bins=n_bins)


def reliability_bins_top1(y_true: np.ndarray, probs: np.ndarray, n_bins: int = 10) -> List[Dict[str, Any]]:
    y = np.asarray(y_true, dtype=np.int64)
    p = np.asarray(probs, dtype=np.float64)
    pred = np.argmax(p, axis=1)
    conf = p[np.arange(len(y)), pred]
    acc = (pred == y).astype(np.float64)
    return _build_bins(conf, acc, n_bins=n_bins)


def _build_bins(conf: np.ndarray, acc: np.ndarray, n_bins: int = 10) -> List[Dict[str, Any]]:
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    bins: List[Dict[str, Any]] = []
    for i in range(n_bins):
        lo, hi = float(edges[i]), float(edges[i + 1])
        mask = (conf >= lo) & (conf <= hi if i == n_bins - 1 else conf < hi)
        cnt = int(np.sum(mask))
        bins.append({
            "bin_low": round(lo, 2),
            "bin_high": round(hi, 2),
            "bin_center": round((lo + hi) / 2.0, 3),
            "count": cnt,
            "mean_confidence": round(float(np.mean(conf[mask])), 5) if cnt > 0 else None,
            "empirical_accuracy": round(float(np.mean(acc[mask])), 5) if cnt > 0 else None,
        })
    return bins


def fit_binary_temperature(
    y_val: np.ndarray,
    p_val: np.ndarray,
    malig_threshold: float = 0.50,
    bounds: Tuple[float, float] = (0.15, 10.0),
) -> Dict[str, Any]:
    """
    Fits a single scalar temperature T on VAL minimizing NLL.
    Adopts T only if it improves BOTH validation NLL and validation ECE.
    """
    nll_before = binary_nll(y_val, p_val)
    ece_before = binary_ece(y_val, p_val)
    brier_before = binary_brier(y_val, p_val)

    pred_val = (np.asarray(p_val, dtype=np.float64) >= float(malig_threshold)).astype(np.int64)
    n_errors_val = int(np.sum(pred_val != np.asarray(y_val, dtype=np.int64)))

    # When VAL is linearly separable (0 binary errors), minimizing NLL pushes T -> 0+,
    # collapsing all probabilities toward 0/1 and destroying uncertainty ranking.
    def obj(t: float) -> float:
        return binary_nll(y_val, apply_binary_temperature(p_val, t, malig_threshold))

    res = minimize_scalar(obj, bounds=bounds, method="bounded")
    t_fit = float(res.x)
    p_after = apply_binary_temperature(p_val, t_fit, malig_threshold)
    nll_after = binary_nll(y_val, p_after)
    ece_after = binary_ece(y_val, p_after)
    brier_after = binary_brier(y_val, p_after)

    if n_errors_val == 0 and t_fit < 1.0:
        adopted = False
        reason = (
            "Rejected (kept T=1.0): VAL has 0 binary errors (separable), so NLL minimization "
            "drives T to the lower bound and collapses uncertainty margins."
        )
    else:
        adopted = bool(nll_after < nll_before and ece_after < ece_before)
        reason = (
            "Adopted: improved both VAL NLL and VAL ECE."
            if adopted
            else "Rejected (kept T=1.0): fitted temperature did not improve BOTH VAL NLL and VAL ECE."
        )
    return {
        "temperature_fitted": round(t_fit, 5),
        "temperature_used": round(t_fit, 5) if adopted else 1.0,
        "adopted": adopted,
        "val_n_errors": n_errors_val,
        "val_before": {"nll": round(nll_before, 5), "ece": round(ece_before, 5), "brier": round(brier_before, 5)},
        "val_after_fitted": {"nll": round(nll_after, 5), "ece": round(ece_after, 5), "brier": round(brier_after, 5)},
        "reason": reason,
    }


def fit_multiclass_temperature(
    y_val: np.ndarray,
    probs_val: np.ndarray,
    bounds: Tuple[float, float] = (0.15, 10.0),
) -> Dict[str, Any]:
    """
    Fits a single scalar temperature T on VAL minimizing multiclass NLL.
    Adopts T only if it improves BOTH validation NLL and validation ECE.
    """
    nll_before = multiclass_nll(y_val, probs_val)
    ece_before = top1_ece(y_val, probs_val)
    brier_before = multiclass_brier(y_val, probs_val)

    def obj(t: float) -> float:
        return multiclass_nll(y_val, apply_multiclass_temperature(probs_val, t))

    res = minimize_scalar(obj, bounds=bounds, method="bounded")
    t_fit = float(res.x)
    p_after = apply_multiclass_temperature(probs_val, t_fit)
    nll_after = multiclass_nll(y_val, p_after)
    ece_after = top1_ece(y_val, p_after)
    brier_after = multiclass_brier(y_val, p_after)

    adopted = bool(nll_after < nll_before and ece_after < ece_before)
    return {
        "temperature_fitted": round(t_fit, 5),
        "temperature_used": round(t_fit, 5) if adopted else 1.0,
        "adopted": adopted,
        "val_before": {"nll": round(nll_before, 5), "ece": round(ece_before, 5), "brier": round(brier_before, 5)},
        "val_after_fitted": {"nll": round(nll_after, 5), "ece": round(ece_after, 5), "brier": round(brier_after, 5)},
        "reason": (
            "Adopted: improved both VAL NLL and VAL ECE."
            if adopted
            else "Rejected (kept T=1.0): fitted temperature did not improve BOTH VAL NLL and VAL ECE."
        ),
    }
