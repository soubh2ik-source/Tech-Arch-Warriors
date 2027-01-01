"""
PulmoAI V2 — Pure NumPy/SciPy split conformal prediction package.
Provides deterministic LAC, APS, and RAPS nonconformity scores, finite-sample
and cluster-weighted quantiles, fingerprint-checked config loading, and runtime
prediction-set construction with derived detection/type views.
"""

from .scores import (
    CLASSES,
    NORMAL_IDX,
    CANCER_INDICES,
    finite_sample_quantile,
    weighted_conformal_quantile,
    make_cluster_weights,
    nonconformity_scores_matrix,
    nonconformity_scores_for_labels,
    calibrate_quantiles,
    predict_sets_batch,
    predict_set_single,
    minimum_n_for_alpha,
)
from .config import (
    DEFAULT_CONFORMAL_CONFIG_PATH,
    PREPROCESSING_VERSION,
    compute_model_fingerprint,
    load_conformal_config,
    save_conformal_config,
)
from .runtime import (
    derive_set_views,
    build_unavailable_prediction_set,
    build_prediction_set,
)

__all__ = [
    "CLASSES",
    "NORMAL_IDX",
    "CANCER_INDICES",
    "finite_sample_quantile",
    "weighted_conformal_quantile",
    "make_cluster_weights",
    "nonconformity_scores_matrix",
    "nonconformity_scores_for_labels",
    "calibrate_quantiles",
    "predict_sets_batch",
    "predict_set_single",
    "minimum_n_for_alpha",
    "DEFAULT_CONFORMAL_CONFIG_PATH",
    "PREPROCESSING_VERSION",
    "compute_model_fingerprint",
    "load_conformal_config",
    "save_conformal_config",
    "derive_set_views",
    "build_unavailable_prediction_set",
    "build_prediction_set",
]
