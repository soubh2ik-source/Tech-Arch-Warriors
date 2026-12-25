"""
Pure uncertainty signal extraction from already-executed V2 ensemble forward passes.
Adds zero model inference calls and never modifies existing /api/predict outputs.
"""

from typing import Any, Dict, List, Optional, Sequence
import numpy as np

CLASSES = [
    "Adenocarcinoma",
    "Large Cell Carcinoma",
    "Normal (Healthy Lung)",
    "Squamous Cell Carcinoma",
]
MALIGNANT_INDICES = (0, 1, 3)


def _safe_float(x: float, default: float = 0.0) -> float:
    val = float(x)
    return val if np.isfinite(val) else default


def compute_uncertainty_signals(
    member_probs: Dict[str, Dict[str, Sequence[float]]],
    ens_bin: Sequence[float],
    ens_sub: Sequence[float],
    ens_iq: Sequence[float],
    view_probs_fused: np.ndarray,
    malig_threshold: float = 0.50,
    iq_blend: float = 0.0,
    cosine_similarity: Optional[float] = None,
    ood_threshold: float = 0.522,
    final_probs: Optional[Sequence[float]] = None,
) -> Dict[str, Any]:
    """
    Computes all uncertainty signals from the exact forward passes already executed:
      - member_probs: {tag: {"p_bin": [p_norm, p_mal], "p_sub": [4], "p_iq": [3]}}
      - ens_bin: weighted mean [p_norm, p_mal]
      - ens_sub: weighted mean [Adeno, Large, Normal, Squamous]
      - ens_iq: weighted mean [Normal, Benign, Malignant]
      - view_probs_fused: (V, 4) per-TTA-view fused probabilities
    """
    eb = np.asarray(ens_bin, dtype=np.float64)
    es = np.asarray(ens_sub, dtype=np.float64)
    ei = np.asarray(ens_iq, dtype=np.float64)
    vpf = np.asarray(view_probs_fused, dtype=np.float64)
    if vpf.ndim == 1:
        vpf = vpf[None, :]

    thr = float(np.clip(malig_threshold, 0.05, 0.95))
    iqb = float(np.clip(iq_blend, 0.0, 1.0))

    # Effective raw detection probability (identical to fuse_binary_and_subtype input)
    p_mal_raw = float((1.0 - iqb) * eb[1] + iqb * (1.0 - ei[0]))
    p_mal_raw = float(np.clip(p_mal_raw, 0.0, 1.0))
    signed_margin = p_mal_raw - thr
    margin_to_threshold = abs(signed_margin)
    pred_is_malignant = p_mal_raw >= thr
    det_label = "Malignant" if pred_is_malignant else "Normal"

    # 1. Ensemble member disagreement
    member_p_mal: Dict[str, float] = {}
    member_calls: Dict[str, str] = {}
    disagreeing = 0
    for tag, mp in member_probs.items():
        mp_bin = np.asarray(mp["p_bin"], dtype=np.float64)
        mp_iq = np.asarray(mp["p_iq"], dtype=np.float64)
        pm = float(np.clip((1.0 - iqb) * mp_bin[1] + iqb * (1.0 - mp_iq[0]), 0.0, 1.0))
        m_is_mal = pm >= thr
        member_p_mal[tag] = round(pm, 6)
        member_calls[tag] = "Malignant" if m_is_mal else "Normal"
        if m_is_mal != pred_is_malignant:
            disagreeing += 1

    mp_vals = list(member_p_mal.values())
    member_std = float(np.std(mp_vals)) if mp_vals else 0.0
    member_range = float(max(mp_vals) - min(mp_vals)) if mp_vals else 0.0
    members_total = len(member_p_mal)
    members_agree = members_total - disagreeing

    # 2. TTA view stability across V views (fused per view; 0.50 aligns with malig_threshold after logit shift)
    view_p_mal = np.clip(1.0 - vpf[:, 2], 0.0, 1.0)
    tta_std = float(np.std(view_p_mal)) if view_p_mal.size else 0.0
    tta_views_total = int(view_p_mal.size)
    tta_views_agree = int(np.sum((view_p_mal >= 0.50) == pred_is_malignant))

    # 3. Cross-head consistency across head_binary, head_iqoth, head_subtype
    p_norm_bin = float(np.clip(eb[0], 0.0, 1.0))
    p_norm_iq = float(np.clip(ei[0], 0.0, 1.0))
    p_norm_sub = float(np.clip(es[2], 0.0, 1.0))
    norm_list = [p_norm_bin, p_norm_iq, p_norm_sub]
    head_spread = float(max(norm_list) - min(norm_list))
    head_disagreements = int((p_norm_iq < 0.50) != pred_is_malignant) + int((p_norm_sub < 0.50) != pred_is_malignant)
    head_conflict_flag = bool(head_disagreements >= 1 or head_spread >= 0.35)

    # 4. Conditional 3-cancer subtype uncertainty
    c_raw = np.array([es[0], es[1], es[3]], dtype=np.float64)
    c_raw = np.clip(c_raw, 0.0, None)
    c_sum = float(c_raw.sum())
    if c_sum < 1e-8:
        c_dist = np.array([1.0 / 3.0, 1.0 / 3.0, 1.0 / 3.0], dtype=np.float64)
    else:
        c_dist = c_raw / c_sum
    order = np.argsort(-c_dist)
    sub_top1 = float(c_dist[order[0]])
    sub_top2 = float(c_dist[order[1]])
    sub_margin = float(sub_top1 - sub_top2)
    sub_entropy_norm = float(-np.sum(c_dist * np.log(c_dist + 1e-12)) / np.log(3.0))
    sub_entropy_norm = float(np.clip(sub_entropy_norm, 0.0, 1.0))

    subtype_top3: List[Dict[str, Any]] = [
        {"class": CLASSES[MALIGNANT_INDICES[int(idx)]], "probability": round(float(c_dist[int(idx)]), 6)}
        for idx in order
    ]

    # Overall 4-class top-3 for refer banner hypothesis display
    overall_probs = np.asarray(final_probs, dtype=np.float64) if final_probs is not None else np.mean(vpf, axis=0)
    ov_order = np.argsort(-overall_probs)[:3]
    overall_top3 = [
        {"class": CLASSES[int(idx)], "probability": round(float(np.clip(overall_probs[int(idx)], 0.0, 1.0)), 6)}
        for idx in ov_order
    ]

    # 5. Gatekeeper margin (cosine similarity minus threshold)
    gk_cos = _safe_float(cosine_similarity) if cosine_similarity is not None else None
    gk_thr = float(ood_threshold)
    gk_margin = (gk_cos - gk_thr) if gk_cos is not None else None

    return {
        "detection_label": det_label,
        "p_malignant_raw": round(p_mal_raw, 6),
        "p_normal_raw": round(1.0 - p_mal_raw, 6),
        "malig_threshold": round(thr, 4),
        "signed_margin_to_threshold": round(signed_margin, 6),
        "margin_to_threshold": round(margin_to_threshold, 6),
        "member_p_malignant": member_p_mal,
        "member_calls": member_calls,
        "members_agree": members_agree,
        "members_total": members_total,
        "disagreeing_members": disagreeing,
        "member_p_malignant_std": round(member_std, 6),
        "member_p_malignant_range": round(member_range, 6),
        "tta_p_mal_std": round(tta_std, 6),
        "tta_views_agree": tta_views_agree,
        "tta_views_total": tta_views_total,
        "tta_view_p_malignant": [round(float(x), 6) for x in view_p_mal],
        "head_p_normal": {
            "head_binary": round(p_norm_bin, 6),
            "head_iqoth": round(p_norm_iq, 6),
            "head_subtype": round(p_norm_sub, 6),
        },
        "head_conflict_spread": round(head_spread, 6),
        "head_disagreements": head_disagreements,
        "head_conflict": head_conflict_flag,
        "subtype_dist_raw": [round(float(x), 6) for x in c_dist],
        "subtype_top3_raw": subtype_top3,
        "subtype_top1_prob": round(sub_top1, 6),
        "subtype_top1_top2_margin": round(sub_margin, 6),
        "subtype_entropy_norm": round(sub_entropy_norm, 6),
        "overall_top3": overall_top3,
        "gatekeeper_cosine": round(gk_cos, 6) if gk_cos is not None else None,
        "gatekeeper_threshold": round(gk_thr, 4),
        "gatekeeper_margin": round(gk_margin, 6) if gk_margin is not None else None,
    }
