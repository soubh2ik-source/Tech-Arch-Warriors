"""
Single source of truth for PulmoAI V2 binary cutoff decision rule,
model fingerprint calculation, and 1,000-scan base-rate calculator.

Mirrored identically in frontend/src/lib/decision.ts and verified against
tests/fixtures/decision_vectors.json.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

CLASSES: List[str] = [
    "Adenocarcinoma",
    "Large Cell Carcinoma",
    "Normal (Healthy Lung)",
    "Squamous Cell Carcinoma",
]
NORMAL_IDX = 2
CANCER_INDICES = (0, 1, 3)
DEFAULT_CUTOFF = 0.50
PREPROCESSING_VERSION = "ct_preprocess_3ch_v2"
BACKBONE_TAGS = ("convnext_tiny", "swin_tiny", "dinov2_small")

_HASH_CACHE: Dict[Tuple[str, int, int], str] = {}


def _sha256_file_cached(path: Path) -> str:
    st = path.stat()
    key = (str(path.resolve()), int(st.st_mtime_ns), int(st.st_size))
    if key in _HASH_CACHE:
        return _HASH_CACHE[key]
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    digest = h.hexdigest()
    _HASH_CACHE[key] = digest
    return digest


def compute_model_fingerprint(
    models_dir: Path,
    tta_views: int,
    calibration: Optional[Dict[str, Any]],
    classes: Optional[Sequence[str]] = None,
) -> str:
    """Deterministic SHA-256 fingerprint of weights + TTA + fusion + ensemble weights."""
    md = Path(models_dir)
    weight_hashes: Dict[str, str] = {}
    for tag in BACKBONE_TAGS:
        p = md / f"{tag}.pt"
        weight_hashes[f"{tag}.pt"] = _sha256_file_cached(p) if p.exists() else "MISSING"
    cal = calibration or {}
    raw_weights = cal.get("weights", {})
    canonical = {
        "weights_sha256": weight_hashes,
        "preprocessing_version": PREPROCESSING_VERSION,
        "classes": list(classes or CLASSES),
        "tta_views": int(tta_views),
        "ensemble_weights": {k: round(float(v), 8) for k, v in sorted(raw_weights.items())},
        "malig_threshold": round(float(cal.get("malig_threshold", DEFAULT_CUTOFF)), 8),
        "iq_blend": round(float(cal.get("iq_blend", 0.0)), 8),
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def apply_cutoff_decision(
    probabilities: Sequence[float],
    cutoff: float = DEFAULT_CUTOFF,
    p_malignant_override: Optional[float] = None,
    classes: Sequence[str] = CLASSES,
) -> Dict[str, Any]:
    """
    Applies the Normal-vs-Malignant cutoff rule:
      - p_malignant = p_malignant_override if provided else clamp(1.0 - P(Normal), 0, 1)
      - label is Malignant if p_malignant >= cutoff, else Normal
      - when Malignant, predicted_class is the top cancer subtype among [0, 1, 3]
        (ties broken deterministically by lowest class index)
    """
    if len(probabilities) != 4:
        raise ValueError(f"Expected 4 probabilities, got {len(probabilities)}")
    t = float(cutoff)
    if not (0.0 <= t <= 1.0):
        raise ValueError(f"cutoff must be in [0, 1], got {cutoff}")

    p_norm = float(probabilities[NORMAL_IDX])
    if p_malignant_override is not None:
        p_mal = float(min(1.0, max(0.0, p_malignant_override)))
    else:
        p_mal = float(min(1.0, max(0.0, 1.0 - p_norm)))

    best_idx = CANCER_INDICES[0]
    best_val = float(probabilities[best_idx])
    for idx in CANCER_INDICES[1:]:
        val = float(probabilities[idx])
        if val > best_val:
            best_val = val
            best_idx = idx

    top_cancer_type = str(classes[best_idx])
    is_malignant = p_mal >= t
    return {
        "p_malignant": p_mal,
        "cutoff": t,
        "binary_label": "Malignant" if is_malignant else "Normal",
        "predicted_class": top_cancer_type if is_malignant else str(classes[NORMAL_IDX]),
        "top_cancer_type": top_cancer_type,
        "is_malignant": is_malignant,
    }


def compute_example_per_1000(
    cancer_per_1000: float,
    tpr: float,
    tnr: float,
) -> Dict[str, float]:
    """
    Example calculator for 1,000 hypothetical scans given cancer count per 1,000,
    cancer scans caught rate (TPR), and healthy scans correctly recognized rate (TNR).
    """
    c = float(min(1000.0, max(0.0, cancer_per_1000)))
    h = 1000.0 - c
    caught = c * float(min(1.0, max(0.0, tpr)))
    missed = c - caught
    healthy_correct = h * float(min(1.0, max(0.0, tnr)))
    false_alarms = h - healthy_correct
    total_flagged = caught + false_alarms
    ppv = (caught / total_flagged) if total_flagged > 0.0 else 0.0
    return {
        "cancer_total": c,
        "healthy_total": h,
        "cancers_caught": caught,
        "cancers_missed": missed,
        "healthy_correct": healthy_correct,
        "false_alarms": false_alarms,
        "total_flagged": total_flagged,
        "flagged_truly_cancer_share": ppv,
    }
