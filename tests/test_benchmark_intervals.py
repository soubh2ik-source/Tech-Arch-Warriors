"""
Unit tests for cluster-aware confidence intervals, exact bounds, and JSON schema.
"""

from __future__ import annotations

import json
from pathlib import Path
import sys

import numpy as np
import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

from benchmark_intervals import (
    bootstrap_latency,
    clopper_pearson_interval,
    compute_auc,
    compute_confusion_matrix,
    round_outward_pct,
    small_test_status,
    stratified_cluster_bootstrap_auc,
    stratified_cluster_bootstrap_cm,
    stratified_cluster_bootstrap_prop,
    wilson_interval,
)


def test_clopper_pearson_known_values():
    # Textbook exact 95% CI for 12/19: approx [0.3836, 0.8371]
    lo, hi = clopper_pearson_interval(12, 19, alpha=0.05)
    assert lo == pytest.approx(0.3836, abs=1e-3)
    assert hi == pytest.approx(0.8371, abs=1e-3)

    # Zero errors out of 11 units (rule of 3 sanity: lower bound ~0.715)
    lo0, hi0 = clopper_pearson_interval(11, 11, alpha=0.05)
    assert hi0 == 1.0
    assert lo0 == pytest.approx(0.7151, abs=1e-3)

    # 0 of 10
    lo_z, hi_z = clopper_pearson_interval(0, 10, alpha=0.05)
    assert lo_z == 0.0
    assert hi_z == pytest.approx(0.3085, abs=1e-3)


def test_wilson_known_values():
    # 12/19 Wilson 95%: approx [0.4104, 0.8085]
    lo, hi = wilson_interval(12, 19, alpha=0.05)
    assert lo == pytest.approx(0.4104, abs=1e-3)
    assert hi == pytest.approx(0.8085, abs=1e-3)

    # 21/40 = 52.5% legacy specificity
    lo_s, hi_s = wilson_interval(21, 40, alpha=0.05)
    assert lo_s == pytest.approx(0.3750, abs=1e-3)
    assert hi_s == pytest.approx(0.6706, abs=1e-3)

    # Perfect 11/11 -> lower bound < 1.0
    lo_p, hi_p = wilson_interval(11, 11, alpha=0.05)
    assert hi_p == 1.0
    assert 0.70 < lo_p < 0.80


def test_outward_rounding_never_shrinks():
    lo, hi = round_outward_pct(0.63161, 0.84231, decimals=1)
    assert lo == 63.1
    assert hi == 84.3
    assert lo / 100.0 <= 0.63161
    assert hi / 100.0 >= 0.84231


def test_stratified_bootstrap_preserves_classes_and_handles_tiny():
    # 2 negative units (1 all-right, 1 half-right), 2 positive units (all-right)
    corr = [10, 5, 10, 10]
    tot = [10, 10, 10, 10]
    strata = ["neg", "neg", "pos", "pos"]
    res = stratified_cluster_bootstrap_prop(corr, tot, strata, n_boot=4000, seed=7)
    assert res["point"] == pytest.approx(35 / 40)
    assert res["ci_low"] < res["point"] <= res["ci_high"]
    assert res["degenerate"] is False


def test_degenerate_perfect_score_flagged():
    corr = [10, 12, 8, 15]
    tot = [10, 12, 8, 15]
    strata = ["neg", "neg", "pos", "pos"]
    res = stratified_cluster_bootstrap_prop(corr, tot, strata, n_boot=1000, seed=1)
    assert res["point"] == 1.0
    assert res["degenerate"] is True

    unit_y = [np.zeros(5, dtype=int), np.zeros(5, dtype=int), np.ones(5, dtype=int), np.ones(5, dtype=int)]
    unit_s = [np.full(5, 0.1), np.full(5, 0.2), np.full(5, 0.8), np.full(5, 0.9)]
    auc_res = stratified_cluster_bootstrap_auc(unit_y, unit_s, strata, n_boot=1000, seed=1)
    assert auc_res["point"] == 1.0
    assert auc_res["degenerate"] is True


def test_compute_auc_ties():
    y = np.array([0, 0, 1, 1])
    s = np.array([0.5, 0.5, 0.5, 0.5])
    assert compute_auc(y, s) == pytest.approx(0.5)


def test_cluster_bootstrap_cm_zero_pred_handling():
    # 4 units across 4 classes; class 1 always predicted as class 0 -> zero predicted denominators
    cms = np.zeros((4, 4, 4), dtype=np.int64)
    cms[0, 0, 0] = 5
    cms[1, 1, 0] = 5
    cms[2, 2, 2] = 5
    cms[3, 3, 3] = 5
    res = stratified_cluster_bootstrap_cm(cms, ["c0", "c1", "c2", "c3"], n_boot=500, seed=3)
    assert res["accuracy"]["point"] == pytest.approx(0.75)
    assert res["per_class"][1]["precision"]["point"] == 0.0
    assert res["per_class"][1]["precision"]["zero_pred_resamples"] == 500


def test_small_test_status_thresholds():
    flag, reasons = small_test_status({"Normal": 6, "Malignant": 5}, 30, 10)
    assert flag is True
    assert len(reasons) == 2

    flag2, _ = small_test_status({"Normal": 15, "Malignant": 20}, 30, 10)
    assert flag2 is False


def test_bootstrap_latency():
    lats = [200.0 + i for i in range(100)]
    res = bootstrap_latency(lats, n_boot=500, seed=5)
    assert res["p50_ci_low_ms"] <= res["p50_ms"] <= res["p50_ci_high_ms"]
    assert res["p95_ci_low_ms"] <= res["p95_ms"] <= res["p95_ci_high_ms"]


def test_generated_json_schema_if_present():
    p = REPO / "reports" / "benchmark_intervals.json"
    if not p.exists():
        pytest.skip("reports/benchmark_intervals.json not generated yet")
    data = json.loads(p.read_text(encoding="utf-8"))
    for key in ("metadata", "split_summary", "headline_benchmarks", "legacy_comparison", "per_backbone", "subtype_per_class"):
        assert key in data
    assert data["metadata"]["n_boot"] >= 10000
    assert len(data["metadata"]["weights_sha256"]) == 3
    for b in data["headline_benchmarks"]:
        for field in ("id", "label", "point", "n_slices", "n_units", "cluster_ci", "naive_wilson_ci", "small_test", "display"):
            assert field in b
        if b["cluster_ci"]["degenerate"] and b["metric_type"] != "auc":
            assert b["unit_level_exact"] is not None
            assert b["display"]["summary_text"] != "100% (100-100%)"
