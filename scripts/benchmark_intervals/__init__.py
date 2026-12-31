"""Cluster-aware 95% confidence interval utilities for PulmoAI V2 benchmarks."""

from .stats import (
    DEFAULT_ALPHA,
    DEFAULT_MIN_UNITS_MINOR_CLASS,
    DEFAULT_MIN_UNITS_TOTAL,
    DEFAULT_N_BOOT,
    bootstrap_latency,
    clopper_pearson_interval,
    compute_auc,
    compute_confusion_matrix,
    compute_macro_f1_from_cm,
    round_outward_pct,
    small_test_status,
    stratified_cluster_bootstrap_auc,
    stratified_cluster_bootstrap_cm,
    stratified_cluster_bootstrap_prop,
    wilson_interval,
)

__all__ = [
    "DEFAULT_ALPHA",
    "DEFAULT_MIN_UNITS_MINOR_CLASS",
    "DEFAULT_MIN_UNITS_TOTAL",
    "DEFAULT_N_BOOT",
    "bootstrap_latency",
    "clopper_pearson_interval",
    "compute_auc",
    "compute_confusion_matrix",
    "compute_macro_f1_from_cm",
    "round_outward_pct",
    "small_test_status",
    "stratified_cluster_bootstrap_auc",
    "stratified_cluster_bootstrap_cm",
    "stratified_cluster_bootstrap_prop",
    "wilson_interval",
]
