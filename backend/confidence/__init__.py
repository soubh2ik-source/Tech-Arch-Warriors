"""
PulmoAI V2 — Confidence, Calibration & Triage Package
Provides uncertainty signal extraction from existing forward passes, validation-only
temperature scaling, and an interpretable triage rule (confident / review_recommended /
refer_to_radiologist / unavailable).
"""

from .signals import compute_uncertainty_signals, CLASSES
from .calibration import (
    apply_binary_temperature,
    apply_multiclass_temperature,
    binary_nll,
    binary_brier,
    binary_ece,
    multiclass_nll,
    multiclass_brier,
    top1_ece,
    reliability_bins_binary,
    reliability_bins_top1,
    fit_binary_temperature,
    fit_multiclass_temperature,
)
from .triage import (
    load_triage_config,
    evaluate_triage,
    build_unavailable_payload,
    REASON_TEXTS,
)

__all__ = [
    "CLASSES",
    "compute_uncertainty_signals",
    "apply_binary_temperature",
    "apply_multiclass_temperature",
    "binary_nll",
    "binary_brier",
    "binary_ece",
    "multiclass_nll",
    "multiclass_brier",
    "top1_ece",
    "reliability_bins_binary",
    "reliability_bins_top1",
    "fit_binary_temperature",
    "fit_multiclass_temperature",
    "load_triage_config",
    "evaluate_triage",
    "build_unavailable_payload",
    "REASON_TEXTS",
]
