"""
PulmoAI V2 — Patient-Level Multi-Slice Series Aggregator.

Uses a rolling 3-slice peak window ("rolling_3slice_peak_fusion") across valid slices:
  - Prevents a single noisy/outlier slice from triggering a false-positive cancer call.
  - Still detects localized tumors appearing across a few contiguous slices.
  - Escalates patient-level triage conservatively if the peak slice or a substantial
    fraction of slices trigger review_recommended or refer_to_radiologist.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import numpy as np

CLASSES = [
    "Adenocarcinoma",
    "Large Cell Carcinoma",
    "Normal (Healthy Lung)",
    "Squamous Cell Carcinoma",
]
MALIG_INDICES = (0, 1, 3)


def _norm_prob_vec(vec: np.ndarray) -> np.ndarray:
    s = float(np.sum(vec))
    if s <= 1e-12:
        return np.array([0.25, 0.25, 0.25, 0.25], dtype=np.float64)
    return vec / s


def _aggregate_triage(
    valid_slices: List[Dict[str, Any]],
    peak_slice: Dict[str, Any],
    patient_probs: Dict[str, float],
) -> Dict[str, Any]:
    counts = {
        "confident": 0,
        "review_recommended": 0,
        "refer_to_radiologist": 0,
        "unavailable": 0,
    }
    for s in valid_slices:
        t = s.get("confidence_triage") or {}
        st = t.get("triage_state", "unavailable")
        if st not in counts:
            st = "unavailable"
        counts[st] += 1

    n_valid = len(valid_slices)
    peak_triage = peak_slice.get("confidence_triage") or {}
    peak_state = peak_triage.get("triage_state", "unavailable")
    reasons: List[Dict[str, str]] = []

    if counts["unavailable"] == n_valid:
        state = "unavailable"
        reasons.append({"code": "TRIAGE_UNAVAILABLE", "text": "Slice-level confidence details were unavailable."})
    else:
        refer_frac = counts["refer_to_radiologist"] / max(1, n_valid)
        review_frac = counts["review_recommended"] / max(1, n_valid)
        if peak_state == "refer_to_radiologist":
            state = "refer_to_radiologist"
            reasons.append({
                "code": "PEAK_SLICE_REFER",
                "text": f"Peak slice #{peak_slice['slice_index'] + 1} triggered a radiologist referral.",
            })
        elif refer_frac >= 0.30:
            state = "refer_to_radiologist"
            reasons.append({
                "code": "HIGH_REFER_SLICE_SHARE",
                "text": f"{counts['refer_to_radiologist']} of {n_valid} valid slices triggered a radiologist referral.",
            })
        elif peak_state == "review_recommended" or counts["refer_to_radiologist"] > 0 or review_frac >= 0.25:
            state = "review_recommended"
            reasons.append({
                "code": "SERIES_UNCERTAINTY_REVIEW",
                "text": (
                    f"{counts['review_recommended']} slice(s) recommended review and "
                    f"{counts['refer_to_radiologist']} recommended referral across {n_valid} valid slices."
                ),
            })
        else:
            state = "confident"

    # Carry forward top peak slice reasons (deduplicated) for clinical transparency
    seen_codes = {r["code"] for r in reasons}
    for pr in peak_triage.get("reasons", []) or []:
        c = pr.get("code")
        if c and c not in seen_codes:
            reasons.append(pr)
            seen_codes.add(c)

    ranked = sorted(patient_probs.items(), key=lambda kv: kv[1], reverse=True)
    p_mal = float(1.0 - patient_probs.get("Normal (Healthy Lung)", 0.0))
    label = "Malignant" if p_mal >= 0.5 else "Normal"
    conf_cal = p_mal if label == "Malignant" else (1.0 - p_mal)
    peak_det = peak_triage.get("detection") or {}

    return {
        "triage_state": state,
        "slice_counts": counts,
        "detection": {
            "label": label,
            "p_malignant_raw": round(p_mal, 6),
            "p_malignant_calibrated": round(p_mal, 6),
            "confidence_calibrated": round(conf_cal, 6),
            "level": "high" if state == "confident" else ("moderate" if state == "review_recommended" else "low"),
            "high_threshold": float(peak_det.get("high_threshold", 0.85 if label == "Malignant" else 0.90)),
            "refer_threshold": float(peak_det.get("refer_threshold", 0.75 if label == "Malignant" else 0.80)),
        } if state != "unavailable" else None,
        "subtype": peak_triage.get("subtype"),
        "overall_top3": [{"class": k, "probability": round(float(v), 6)} for k, v in ranked[:3]],
        "signals": peak_triage.get("signals"),
        "reasons": reasons,
        "config_version": peak_triage.get("config_version"),
    }


def aggregate_series_predictions(
    slice_entries: List[Dict[str, Any]],
    malig_threshold: float = 0.50,
    window_size: int = 3,
) -> Dict[str, Any]:
    """
    Aggregates ordered per-slice outputs into a patient-level assessment using
    a contiguous rolling 3-slice peak window.
    """
    total_count = len(slice_entries)
    valid = [s for s in slice_entries if s.get("status") == "valid"]
    rejected_count = total_count - len(valid)

    if not valid:
        raise ValueError("Cannot aggregate a series with zero valid CT slices.")

    probs_mat = np.array(
        [[float(s["probabilities"][c]) for c in CLASSES] for s in valid],
        dtype=np.float64,
    )
    mal_probs = 1.0 - probs_mat[:, 2]

    eff_w = min(max(1, int(window_size)), len(valid))
    best_start = 0
    best_score = -1.0
    for i in range(len(valid) - eff_w + 1):
        sc = float(np.mean(mal_probs[i:i + eff_w]))
        if sc > best_score:
            best_score = sc
            best_start = i

    win_slice_objs = valid[best_start:best_start + eff_w]
    win_probs_mean = _norm_prob_vec(probs_mat[best_start:best_start + eff_w].mean(axis=0))
    local_peak_offset = int(np.argmax(mal_probs[best_start:best_start + eff_w]))
    peak_slice = win_slice_objs[local_peak_offset]
    peak_slice_index = int(peak_slice["slice_index"])

    malignancy_score = float(best_score)
    mean_probs_vec = _norm_prob_vec(probs_mat.mean(axis=0))
    max_probs_vec = probs_mat.max(axis=0)

    # Distribute malignancy_score across malignant subtypes proportionally to peak window mean
    sub_mass = np.array([win_probs_mean[i] for i in MALIG_INDICES], dtype=np.float64)
    sub_sum = float(sub_mass.sum())
    if sub_sum <= 1e-12:
        sub_dist = np.array([1.0 / 3.0, 1.0 / 3.0, 1.0 / 3.0], dtype=np.float64)
    else:
        sub_dist = sub_mass / sub_sum

    fused = np.array([
        malignancy_score * sub_dist[0],
        malignancy_score * sub_dist[1],
        max(0.0, 1.0 - malignancy_score),
        malignancy_score * sub_dist[2],
    ], dtype=np.float64)
    fused = _norm_prob_vec(fused)

    if malignancy_score >= malig_threshold:
        mal_best = max(MALIG_INDICES, key=lambda idx: fused[idx])
        top_idx = int(mal_best)
    else:
        top_idx = 2  # Normal (Healthy Lung)

    patient_probs = {CLASSES[i]: round(float(fused[i]), 6) for i in range(len(CLASSES))}
    triage_summary = _aggregate_triage(valid, peak_slice, patient_probs)

    benign_slices = [s["benign_check"] for s in valid if s.get("benign_check") is not None]
    benign_summary: Optional[Dict[str, Any]] = None
    if benign_slices:
        flagged_n = sum(1 for b in benign_slices if b.get("flagged") is True)
        benign_summary = {
            "mode": benign_slices[0].get("mode"),
            "demo": any(b.get("demo") for b in benign_slices),
            "flagged_slice_count": flagged_n,
            "total_evaluated_slices": len(benign_slices),
            "peak_slice_benign_check": peak_slice.get("benign_check"),
        }

    out: Dict[str, Any] = {
        "predicted_class": CLASSES[top_idx],
        "confidence": round(float(fused[top_idx]), 6),
        "malignancy_score": round(malignancy_score, 6),
        "probabilities": patient_probs,
        "mean_probs": {CLASSES[i]: round(float(mean_probs_vec[i]), 6) for i in range(len(CLASSES))},
        "max_probs": {CLASSES[i]: round(float(max_probs_vec[i]), 6) for i in range(len(CLASSES))},
        "peak_slice_index": peak_slice_index,
        "peak_window_indices": [int(s["slice_index"]) for s in win_slice_objs],
        "aggregation_method": "rolling_3slice_peak_fusion",
        "window_size": eff_w,
        "malig_threshold": float(malig_threshold),
        "valid_slice_count": len(valid),
        "rejected_slice_count": rejected_count,
        "total_slice_count": total_count,
        "triage_summary": triage_summary,
    }
    if benign_summary is not None:
        out["benign_check_summary"] = benign_summary
    return out
