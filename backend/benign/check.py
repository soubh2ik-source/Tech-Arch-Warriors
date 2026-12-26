"""
Core logic for the experimental Benign Nodule Check using the already-trained
head_iqoth [Normal, Benign, Malignant] output from V2EnsembleEngine.

IMPORTANT:
  - Scores are ALWAYS called "scores", never "probability of benign".
  - If benign_config.json is missing/unreadable, resolved mode is ALWAYS "off"
    and /api/predict omits benign_check completely.
  - Even in "auto-on" or "demo" mode, Benign is never a clearance or headline diagnosis.
"""

import json
import os
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

import numpy as np

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "models" / "ensemble_v2" / "benign_config.json"
VALID_REQUESTED_MODES = ("auto", "off", "demo")


def fuse_iqoth_scores(
    member_iqoth: Dict[str, Sequence[float]],
    weights: Dict[str, float],
) -> np.ndarray:
    """
    Weighted average of per-backbone 5-view-TTA-averaged head_iqoth [Normal, Benign, Malignant]
    outputs using the exact ensemble weights from calibration.json (no re-tuning).
    """
    total = np.zeros(3, dtype=np.float64)
    w_sum = 0.0
    for tag, vec in member_iqoth.items():
        arr = np.asarray(vec, dtype=np.float64)
        if arr.shape != (3,):
            raise ValueError(f"Expected 3-element head_iqoth score vector for '{tag}', got {arr.shape}")
        w = float(weights.get(tag, 0.0))
        if w <= 0.0:
            continue
        total += w * arr
        w_sum += w
    if w_sum <= 1e-12:
        raise ValueError("No positive ensemble weights matched member_iqoth keys.")
    fused = total / w_sum
    s = float(np.sum(fused))
    return fused / s if s > 1e-12 else np.array([1.0 / 3.0, 1.0 / 3.0, 1.0 / 3.0], dtype=np.float64)


def evaluate_evidence_gate(
    val_malig_to_benign_rate: Optional[float],
    test_malig_to_benign_rate: Optional[float],
    test_chest_ct_benign_rate: Optional[float],
    test_benign_ovr_auc: Optional[float],
    val_benign_patients: int,
    test_benign_patients: int,
) -> Dict[str, Any]:
    """
    Strict 4-part evidence gate for auto mode:
      1. malignant -> benign flag rate <= 0.05 on BOTH VAL and TEST
      2. other-domain chest_ct benign flag rate <= 0.05 on TEST
      3. benign one-vs-rest AUC on TEST >= 0.75
      4. >= 1 benign patient in BOTH VAL and TEST
    Returns full per-condition results + auto_resolved_mode ("auto-on" | "off").
    """
    c1_val = val_malig_to_benign_rate is not None and val_malig_to_benign_rate <= 0.05
    c1_test = test_malig_to_benign_rate is not None and test_malig_to_benign_rate <= 0.05
    c1 = bool(c1_val and c1_test)
    c2 = bool(test_chest_ct_benign_rate is not None and test_chest_ct_benign_rate <= 0.05)
    c3 = bool(test_benign_ovr_auc is not None and test_benign_ovr_auc >= 0.75)
    c4 = bool(val_benign_patients >= 1 and test_benign_patients >= 1)

    failed = []
    if not c1:
        failed.append(
            f"malignant_to_benign_rate <= 5% failed (val={val_malig_to_benign_rate}, test={test_malig_to_benign_rate})"
        )
    if not c2:
        failed.append(
            f"other_domain_chest_ct_flag_rate <= 5% failed (test={test_chest_ct_benign_rate})"
        )
    if not c3:
        failed.append(
            f"test_benign_ovr_auc >= 0.75 failed (test={test_benign_ovr_auc})"
        )
    if not c4:
        failed.append(
            f"min_benign_patients >= 1 in VAL & TEST failed (val={val_benign_patients}, test={test_benign_patients})"
        )

    passed = bool(c1 and c2 and c3 and c4)
    return {
        "passed": passed,
        "auto_resolved_mode": "auto-on" if passed else "off",
        "conditions": {
            "malig_to_benign_le_5pct_val_and_test": {
                "passed": c1,
                "val_rate": val_malig_to_benign_rate,
                "test_rate": test_malig_to_benign_rate,
                "threshold": 0.05,
            },
            "other_domain_chest_ct_le_5pct_test": {
                "passed": c2,
                "test_rate": test_chest_ct_benign_rate,
                "threshold": 0.05,
            },
            "test_benign_ovr_auc_ge_0_75": {
                "passed": c3,
                "test_auc": test_benign_ovr_auc,
                "threshold": 0.75,
            },
            "min_1_benign_patient_val_and_test": {
                "passed": c4,
                "val_benign_patients": int(val_benign_patients),
                "test_benign_patients": int(test_benign_patients),
                "threshold": 1,
            },
        },
        "failed_conditions": failed,
    }


def load_benign_config(path: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """Loads benign_config.json; returns None if missing, unreadable, or malformed."""
    cfg_path = Path(path) if path is not None else DEFAULT_CONFIG_PATH
    try:
        if not cfg_path.exists():
            return None
        with open(cfg_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict) or "threshold" not in data or "gate" not in data:
            return None
        return data
    except Exception:
        return None


def resolve_benign_mode(
    config: Optional[Dict[str, Any]],
    mode_override: Optional[str] = None,
) -> str:
    """
    Resolves effective runtime mode into one of: "auto-on" | "demo" | "off".
    Missing/unreadable config ALWAYS resolves to "off".
    Precedence: mode_override -> BENIGN_CHECK_MODE env var -> config["requested_mode"] -> "auto".
    """
    if config is None:
        return "off"

    raw = mode_override
    if raw is None:
        raw = os.environ.get("BENIGN_CHECK_MODE")
    if not raw:
        raw = config.get("requested_mode", "auto")
    req = str(raw).strip().lower()
    if req not in VALID_REQUESTED_MODES:
        req = "auto"

    if req == "off":
        return "off"
    if req == "demo":
        return "demo"
    # "auto" follows the validated evidence gate outcome
    gate_passed = bool(config.get("gate", {}).get("passed", False))
    return "auto-on" if gate_passed else "off"


def compute_agreement(
    flagged: bool,
    scores: Sequence[float],
    main_predicted_class: str,
    main_probabilities: Dict[str, float],
    gatekeeper_passed: bool = True,
) -> str:
    """
    Computes agreement_with_main ("consistent" | "conflict" | "not_applicable"):
      - conflict if benign check flags AND main result is Malignant
      - conflict if benign check flags AND main result is Normal with >= 0.90 confidence
      - conflict if benign check is NOT flagged, score_malignant >= 0.50, AND main result is Normal
      - not_applicable if gatekeeper failed
    """
    if not gatekeeper_passed:
        return "not_applicable"
    main_is_normal = "normal" in (main_predicted_class or "").lower()
    main_is_malignant = not main_is_normal
    main_norm_p = float(main_probabilities.get("Normal (Healthy Lung)", 0.0))
    score_mal = float(scores[2])

    if flagged and main_is_malignant:
        return "conflict"
    if flagged and main_is_normal and main_norm_p >= 0.90:
        return "conflict"
    if (not flagged) and main_is_normal and score_mal >= 0.50:
        return "conflict"
    return "consistent"


def evaluate_benign_check(
    p_iq: Sequence[float],
    main_predicted_class: str,
    main_probabilities: Dict[str, float],
    config: Optional[Dict[str, Any]],
    gatekeeper_passed: bool = True,
    mode_override: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """
    Returns the additive benign_check API dict when resolved mode is "auto-on" or "demo",
    or None when resolved mode is "off" (API omits benign_check completely).
    """
    mode = resolve_benign_mode(config, mode_override=mode_override)
    if mode == "off" or config is None:
        return None

    arr = np.asarray(p_iq, dtype=np.float64)
    if arr.shape != (3,) or not np.all(np.isfinite(arr)):
        return None
    s = float(np.sum(arr))
    if s <= 1e-12:
        return None
    scores = arr / s
    sc_norm, sc_ben, sc_mal = float(scores[0]), float(scores[1]), float(scores[2])

    thr = float(config["threshold"])
    benign_is_top = bool(sc_ben >= sc_norm and sc_ben >= sc_mal)
    flagged = bool(gatekeeper_passed and benign_is_top and sc_ben >= thr)

    agreement = compute_agreement(
        flagged=flagged,
        scores=scores,
        main_predicted_class=main_predicted_class,
        main_probabilities=main_probabilities,
        gatekeeper_passed=gatekeeper_passed,
    )

    ev = config.get("evidence", {})
    n_ben_pts = int(ev.get("benign_patients_validated", 0))
    n_ben_slices = int(ev.get("benign_slices_validated", 0))
    notes = [
        "Experimental auxiliary check from head_iqoth; outputs are uncalibrated scores, not probability of benign.",
        "A benign-looking pattern does not rule out cancer. Benign nodules still need clinical follow-up. Radiologist review is required.",
    ]
    if mode == "demo":
        notes.insert(0, "DEMO MODE — evidence gate not passed; shown strictly for demonstration and not clinically validated.")
    if agreement == "conflict":
        notes.append("The two checks disagree. Treat this scan as inconclusive and refer to a radiologist.")

    return {
        "scores": {
            "normal": round(sc_norm, 4),
            "benign": round(sc_ben, 4),
            "malignant": round(sc_mal, 4),
        },
        "flagged": flagged,
        "threshold": round(thr, 4),
        "mode": mode,
        "demo": mode == "demo",
        "experimental": True,
        "agreement_with_main": agreement,
        "evidence": {
            "benign_patients_validated": n_ben_pts,
            "benign_slices_validated": n_ben_slices,
            "val_benign_patients": int(ev.get("val_benign_patients", 0)),
            "val_benign_slices": int(ev.get("val_benign_slices", 0)),
            "test_benign_patients": int(ev.get("test_benign_patients", 0)),
            "test_benign_slices": int(ev.get("test_benign_slices", 0)),
            "hospital_count": int(ev.get("hospital_count", 1)),
            "source": str(ev.get("source", "IQ-OTH/NCCD")),
        },
        "notes": notes,
        "config_version": str(config.get("version", "unknown")),
    }
