"""
Runtime prediction-set builder for PulmoAI V2.
Checks the active model fingerprint against conformal_config.json before
returning any set; on missing config or fingerprint mismatch returns
available=False, status='unavailable', summary_code='UNAVAILABLE'.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from .scores import CLASSES, predict_set_single

NORMAL_CLASS_NAME = "Normal (Healthy Lung)"


def derive_set_views(selected_classes: Sequence[str]) -> Tuple[str, str, List[str]]:
    """
    Projects a 4-class prediction set into plain detection and cancer-type views.
    If the true class is inside the set, its projected view is also covered.
    Returns (detection_view, summary_code, cancer_types_possible).
    """
    cls_list = [str(c) for c in selected_classes]
    if not cls_list:
        return "unavailable", "UNAVAILABLE", []
    has_normal = NORMAL_CLASS_NAME in cls_list
    cancer_types = [c for c in cls_list if c != NORMAL_CLASS_NAME]
    has_cancer = len(cancer_types) > 0

    if has_normal and has_cancer:
        return "both_possible", "DETECTION_UNSURE", cancer_types
    if has_normal:
        return "normal_only", "SINGLE_CLASS", []
    if len(cancer_types) == 1:
        return "cancer_only", "SINGLE_CLASS", cancer_types
    return "cancer_only", "CANCER_TYPE_UNSURE", cancer_types


def build_unavailable_prediction_set(
    reason: str = "Possible results list is not available right now.",
    config_version: Optional[str] = None,
) -> Dict[str, Any]:
    """Fail-safe payload: never fabricates a set when config is missing or stale."""
    return {
        "available": False,
        "status": "unavailable",
        "config_version": config_version,
        "method": None,
        "calibration_mode": None,
        "level": None,
        "coverage_target": None,
        "classes": [],
        "size": 0,
        "raw_empty": False,
        "summary_code": "UNAVAILABLE",
        "detection_view": "unavailable",
        "cancer_types_possible": [],
        "measured_test_coverage": None,
        "calibration_sizes": None,
        "small_sample_flag": False,
        "experimental": True,
        "fallback_classes": [],
        "caveats": [reason],
        "fingerprint_matched": False,
        "reason": reason,
    }


def build_prediction_set(
    probabilities: Sequence[float],
    config: Optional[Dict[str, Any]],
    active_fingerprint: Optional[str],
) -> Dict[str, Any]:
    """
    Maps the ensemble's final 4-class probability vector into a fingerprint-checked
    prediction set plus derived plain views and verified TEST coverage metadata.
    """
    if not config or not isinstance(config, dict):
        return build_unavailable_prediction_set(
            "The settings file for the possible results list is missing."
        )

    cfg_version = str(config.get("version", "unknown"))
    cfg_fp = config.get("fingerprint")
    if not active_fingerprint or not cfg_fp or str(cfg_fp) != str(active_fingerprint):
        return build_unavailable_prediction_set(
            "The model changed after this list was tuned, so it is paused until updated.",
            config_version=cfg_version,
        )

    try:
        classes = list(config.get("classes", CLASSES))
        if len(probabilities) != len(classes):
            return build_unavailable_prediction_set(
                "The model scores did not match the expected group count.",
                config_version=cfg_version,
            )

        method = str(config["method"]).strip().lower()
        mode = str(config["mode"]).strip().lower()
        raw_q = config["quantiles"]
        quantiles: List[Optional[float]] = [
            None if q is None else float(q) for q in raw_q
        ]
        raps_lam = float(config.get("raps_lam", 0.05))
        raps_k_reg = int(config.get("raps_k_reg", 1))

        selected_classes, raw_empty = predict_set_single(
            probs=probabilities,
            quantiles=quantiles,
            method=method,
            raps_lam=raps_lam,
            raps_k_reg=raps_k_reg,
            classes=classes,
        )
        detection_view, summary_code, cancer_types = derive_set_views(selected_classes)

        alphas = config.get("alpha_targets_per_class", {})
        level = config.get("level")
        if level is None and isinstance(alphas, dict) and alphas:
            level = round(1.0 - max(float(v) for v in alphas.values()), 4)

        small_flag = bool(config.get("small_sample_flag", False))
        test_ver = config.get("test_verification")
        caveats = list(config.get("caveats", []))
        fallback_classes = list(config.get("fallback_classes", []))

        return {
            "available": True,
            "status": "ok",
            "config_version": cfg_version,
            "method": method,
            "calibration_mode": mode,
            "level": float(level) if level is not None else None,
            "coverage_target": config.get("coverage_target", level),
            "alpha_targets_per_class": alphas,
            "classes": selected_classes,
            "size": len(selected_classes),
            "raw_empty": raw_empty,
            "summary_code": summary_code,
            "detection_view": detection_view,
            "cancer_types_possible": cancer_types,
            "measured_test_coverage": test_ver,
            "calibration_sizes": config.get("calibration_sizes"),
            "small_sample_flag": small_flag,
            "experimental": bool(config.get("experimental", small_flag)),
            "fallback_classes": fallback_classes,
            "caveats": caveats,
            "fingerprint_matched": True,
        }
    except Exception:
        return build_unavailable_prediction_set(
            "Could not build the possible results list for this scan.",
            config_version=cfg_version,
        )
