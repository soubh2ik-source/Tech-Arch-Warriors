"""
Interpretable hard/soft triage rule for PulmoAI V2.

States:
  - "confident"            : high model confidence and no active risk triggers
  - "review_recommended"   : intermediate confidence or soft trigger(s)
  - "refer_to_radiologist" : any hard trigger -> inconclusive, refer for specialist review
  - "unavailable"          : triage config missing or signal error (NEVER defaults to confident)
"""

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

from .calibration import apply_binary_temperature, apply_multiclass_temperature
from .signals import CLASSES, MALIGNANT_INDICES

REASON_TEXTS = {
    "LOW_CONFIDENCE": "Detection confidence is below the minimum threshold for an automated call.",
    "NEAR_DECISION_BOUNDARY": "Predicted malignancy probability lies close to the decision threshold.",
    "MODEL_DISAGREEMENT": "Ensemble backbones disagreed on whether this scan appears normal or malignant.",
    "TTA_INSTABILITY": "Predictions shifted noticeably across augmented views (flip, crop, contrast).",
    "HEAD_CONFLICT": "Auxiliary multi-task heads disagreed with the primary binary detection head.",
    "NEAR_OOD_BOUNDARY": "Scan similarity to the thoracic CT reference distribution is near the gatekeeper cutoff.",
    "SUBTYPE_UNCERTAIN": "Cancer subtype probabilities are closely split; the subtype label is unreliable (does not alter binary triage).",
    "TRIAGE_UNAVAILABLE": "Confidence calibration or uncertainty signals could not be computed for this scan.",
}

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "models" / "ensemble_v2" / "triage_config.json"


def load_triage_config(path: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """Loads triage_config.json; returns None if missing, unreadable, or malformed."""
    cfg_path = Path(path) if path is not None else DEFAULT_CONFIG_PATH
    try:
        if not cfg_path.exists():
            return None
        with open(cfg_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict) or "thresholds" not in data or "calibration" not in data:
            return None
        return data
    except Exception:
        return None


def build_unavailable_payload(reason_text: Optional[str] = None, config_version: Optional[str] = None) -> Dict[str, Any]:
    """Fail-safe payload: never defaults to 'confident'."""
    return {
        "detection": None,
        "subtype": None,
        "signals": None,
        "triage_state": "unavailable",
        "reasons": [
            {
                "code": "TRIAGE_UNAVAILABLE",
                "text": reason_text or REASON_TEXTS["TRIAGE_UNAVAILABLE"],
            }
        ],
        "config_version": config_version,
    }


def _add_reason(reasons: List[Dict[str, str]], seen: set, code: str, custom_text: Optional[str] = None):
    if code not in seen:
        seen.add(code)
        reasons.append({"code": code, "text": custom_text or REASON_TEXTS[code]})


def evaluate_triage(signals: Dict[str, Any], config: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Applies temperature calibration and the interpretable hard/soft triage rule.
    Pure deterministic function: lowering confidence never moves a case from
    refer_to_radiologist toward confident.
    """
    if not config or "thresholds" not in config or "calibration" not in config:
        return build_unavailable_payload("Triage configuration file is missing or invalid.")

    try:
        cal_cfg = config["calibration"]
        thr = config["thresholds"]
        active = config.get("active_signals", {})
        version = str(config.get("version", "unknown"))

        t_bin = float(cal_cfg.get("binary_temperature_used", 1.0))
        t_sub = float(cal_cfg.get("subtype_temperature_used", 1.0))
        malig_thr = float(signals.get("malig_threshold", 0.50))

        p_mal_raw = float(signals["p_malignant_raw"])
        p_mal_cal = float(apply_binary_temperature(p_mal_raw, t_bin, malig_threshold=malig_thr))
        p_norm_cal = 1.0 - p_mal_cal
        is_malignant = signals["detection_label"] == "Malignant"
        det_conf_cal = p_mal_cal if is_malignant else p_norm_cal

        # Separate stricter thresholds for Normal vs Malignant calls
        if is_malignant:
            high_thr = float(thr["malig_high_conf"])
            refer_thr = float(thr["malig_refer_conf"])
        else:
            high_thr = float(thr["normal_high_conf"])
            refer_thr = float(thr["normal_refer_conf"])

        if det_conf_cal >= high_thr:
            det_level = "high"
        elif det_conf_cal >= refer_thr:
            det_level = "moderate"
        else:
            det_level = "low"

        # Evaluate hard and soft triggers
        hard_triggered = False
        soft_triggered = False
        reasons: List[Dict[str, str]] = []
        seen: set = set()

        # Confidence level trigger
        if det_level == "low":
            hard_triggered = True
            _add_reason(
                reasons, seen, "LOW_CONFIDENCE",
                f"Calibrated {signals['detection_label'].lower()} confidence ({det_conf_cal*100:.1f}%) is below the {refer_thr*100:.0f}% referral cutoff.",
            )
        elif det_level == "moderate":
            soft_triggered = True
            _add_reason(
                reasons, seen, "NEAR_DECISION_BOUNDARY",
                f"Calibrated {signals['detection_label'].lower()} confidence ({det_conf_cal*100:.1f}%) is between {refer_thr*100:.0f}% and {high_thr*100:.0f}%.",
            )

        # Model disagreement trigger (if active)
        disagree = int(signals.get("disagreeing_members", 0))
        if active.get("model_disagreement", True) and disagree >= 1:
            refer_disagree = int(thr.get("member_disagree_refer_min", 1))
            if disagree >= refer_disagree:
                hard_triggered = True
            else:
                soft_triggered = True
            _add_reason(
                reasons, seen, "MODEL_DISAGREEMENT",
                f"{disagree} of {signals.get('members_total', 3)} ensemble members disagreed with the {signals['detection_label']} call.",
            )

        # TTA instability trigger (if active)
        tta_std = float(signals.get("tta_p_mal_std", 0.0))
        tta_agree = int(signals.get("tta_views_agree", 5))
        tta_total = int(signals.get("tta_views_total", 5))
        tta_std_review = thr.get("tta_std_review")
        if active.get("tta_instability", True) and tta_std_review is not None:
            if tta_std >= float(tta_std_review) or tta_agree < tta_total:
                soft_triggered = True
                _add_reason(
                    reasons, seen, "TTA_INSTABILITY",
                    f"{tta_agree} of {tta_total} augmented views agreed with the final call (P(Malignant) std {tta_std:.3f}).",
                )

        # Gatekeeper margin trigger (if active and available)
        gk_margin = signals.get("gatekeeper_margin")
        gk_warn = thr.get("gatekeeper_margin_review")
        if active.get("near_ood_boundary", True) and gk_margin is not None and gk_warn is not None:
            if float(gk_margin) < float(gk_warn):
                soft_triggered = True
                _add_reason(
                    reasons, seen, "NEAR_OOD_BOUNDARY",
                    f"CT similarity margin above the gatekeeper cutoff is narrow (+{float(gk_margin):.3f} above {signals.get('gatekeeper_threshold', 0.522):.3f}).",
                )

        # Head conflict trigger (only if kept after VAL analysis)
        head_spread = float(signals.get("head_conflict_spread", 0.0))
        head_thr = thr.get("head_conflict_spread_review")
        if active.get("head_conflict", False) and head_thr is not None:
            if head_spread >= float(head_thr):
                soft_triggered = True
                _add_reason(
                    reasons, seen, "HEAD_CONFLICT",
                    f"Multi-task heads diverged on Normal probability (spread {head_spread:.2f}).",
                )

        if hard_triggered:
            triage_state = "refer_to_radiologist"
        elif soft_triggered:
            triage_state = "review_recommended"
        else:
            triage_state = "confident"

        # Subtype calibration & non-referral SUBTYPE_UNCERTAIN flag (when malignant)
        sub_raw = np.asarray(signals["subtype_dist_raw"], dtype=np.float64)
        sub_cal = apply_multiclass_temperature(sub_raw, t_sub)
        sub_order = np.argsort(-sub_cal)
        sub_top1 = float(sub_cal[sub_order[0]])
        sub_top2 = float(sub_cal[sub_order[1]])
        sub_margin = sub_top1 - sub_top2
        sub_top3 = [
            {"class": CLASSES[MALIGNANT_INDICES[int(i)]], "probability": round(float(sub_cal[int(i)]), 4)}
            for i in sub_order
        ]

        sub_high = float(thr.get("subtype_high_conf", 0.75))
        sub_mod = float(thr.get("subtype_mod_conf", 0.55))
        if is_malignant:
            if sub_top1 >= sub_high:
                sub_level = "high"
            elif sub_top1 >= sub_mod:
                sub_level = "moderate"
            else:
                sub_level = "low"
            if sub_level != "high":
                _add_reason(
                    reasons, seen, "SUBTYPE_UNCERTAIN",
                    f"Leading subtype probability is {sub_top1*100:.1f}% (margin {(sub_margin*100):.1f}% over runner-up); treat subtype label cautiously.",
                )
        else:
            sub_level = None

        return {
            "detection": {
                "label": signals["detection_label"],
                "p_malignant_raw": round(p_mal_raw, 4),
                "p_malignant_calibrated": round(p_mal_cal, 4),
                "confidence_calibrated": round(det_conf_cal, 4),
                "level": det_level,
                "high_threshold": round(high_thr, 4),
                "refer_threshold": round(refer_thr, 4),
            },
            "subtype": {
                "applicable": bool(is_malignant),
                "top3": sub_top3,
                "top1_probability": round(sub_top1, 4) if is_malignant else None,
                "top1_top2_margin": round(sub_margin, 4) if is_malignant else None,
                "entropy_norm": round(float(signals["subtype_entropy_norm"]), 4) if is_malignant else None,
                "level": sub_level,
            },
            "overall_top3": signals.get("overall_top3", []),
            "signals": {
                "member_p_malignant": signals["member_p_malignant"],
                "member_calls": signals["member_calls"],
                "members_agree": signals["members_agree"],
                "members_total": signals["members_total"],
                "disagreeing_members": disagree,
                "member_p_malignant_std": round(float(signals["member_p_malignant_std"]), 4),
                "tta_p_mal_std": round(float(signals["tta_p_mal_std"]), 4),
                "tta_views_agree": tta_agree,
                "tta_views_total": tta_total,
                "margin_to_threshold": round(float(signals["margin_to_threshold"]), 4),
                "head_p_normal": signals["head_p_normal"],
                "head_conflict_spread": round(head_spread, 4),
                "head_conflict": bool(signals["head_conflict"]),
                "gatekeeper_cosine": round(float(signals["gatekeeper_cosine"]), 4) if signals.get("gatekeeper_cosine") is not None else None,
                "gatekeeper_threshold": round(float(signals["gatekeeper_threshold"]), 4),
                "gatekeeper_margin": round(float(signals["gatekeeper_margin"]), 4) if signals.get("gatekeeper_margin") is not None else None,
            },
            "triage_state": triage_state,
            "reasons": reasons,
            "config_version": version,
        }
    except Exception as e:
        return build_unavailable_payload(f"Uncertainty calculation error: {e}")
