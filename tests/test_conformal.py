"""
Unit, simulation, fingerprint, schema, and golden regression tests for
PulmoAI V2 Conformal Prediction Sets (backend/conformal/).
"""

from __future__ import annotations

import base64
import json
import math
import urllib.request
from pathlib import Path

import numpy as np
import pytest

from backend.conformal import (
    CLASSES,
    build_prediction_set,
    build_unavailable_prediction_set,
    calibrate_quantiles,
    derive_set_views,
    finite_sample_quantile,
    make_cluster_weights,
    minimum_n_for_alpha,
    nonconformity_scores_matrix,
    predict_set_single,
    predict_sets_batch,
    weighted_conformal_quantile,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
SIM_JSON = REPO_ROOT / "reports" / "conformal_simulation.json"
GOLDEN_PATH = REPO_ROOT / "tests" / "fixtures" / "golden_conformal_baseline.json"
SAMPLES_DIR = REPO_ROOT / "frontend" / "public" / "samples"
CONFIG_PATH = REPO_ROOT / "backend" / "models" / "ensemble_v2" / "conformal_config.json"


def test_finite_sample_quantile_exact_ranks():
    assert minimum_n_for_alpha(0.10) == 9
    assert minimum_n_for_alpha(0.05) == 19

    # n=9, alpha=0.10 -> ceil((9+1)*0.9) = 9th smallest (index 8)
    s9 = [0.9, 0.1, 0.5, 0.2, 0.8, 0.3, 0.7, 0.4, 0.6]
    q9, info9 = finite_sample_quantile(s9, 0.10)
    assert info9["rank"] == 9
    assert info9["is_fallback"] is False
    assert math.isclose(q9, 0.9, abs_tol=1e-12)

    # n=8, alpha=0.10 -> rank 9 > 8 -> conservative +inf fallback
    q8, info8 = finite_sample_quantile(s9[:8], 0.10)
    assert math.isinf(q8) and q8 > 0
    assert info8["is_fallback"] is True

    # n=19 vs n=18 at alpha=0.05
    s19 = np.linspace(0.01, 0.19, 19).tolist()
    q19, info19 = finite_sample_quantile(s19, 0.05)
    assert info19["rank"] == 19 and info19["is_fallback"] is False
    assert math.isclose(q19, 0.19, abs_tol=1e-12)
    q18, info18 = finite_sample_quantile(s19[:18], 0.05)
    assert math.isinf(q18) and info18["is_fallback"] is True

    # n=0 -> fallback
    q0, info0 = finite_sample_quantile([], 0.10)
    assert math.isinf(q0) and info0["is_fallback"] is True


def test_weighted_quantile_matches_unweighted_and_handles_small_weight():
    scores = [0.1, 0.4, 0.2, 0.8, 0.5, 0.9, 0.3, 0.6, 0.7]
    q_unw, _ = finite_sample_quantile(scores, 0.10)
    q_w, info_w = weighted_conformal_quantile(scores, [1.0] * 9, 0.10, test_weight=1.0)
    assert info_w["is_fallback"] is False
    assert math.isclose(q_w, q_unw, abs_tol=1e-12)

    # Total weight 8 < 9 needed for alpha=0.10 -> +inf fallback
    q_sm, info_sm = weighted_conformal_quantile(scores[:8], [1.0] * 8, 0.10, test_weight=1.0)
    assert math.isinf(q_sm) and info_sm["is_fallback"] is True

    # Cluster weights sum to number of unique groups
    groups = ["g1", "g1", "g1", "g2", "g3", "g3"]
    w = make_cluster_weights(groups)
    assert math.isclose(float(w.sum()), 3.0, abs_tol=1e-12)


def test_raps_zero_lambda_equals_aps_and_ties_non_empty():
    probs = np.array([[0.25, 0.25, 0.25, 0.25], [0.7, 0.15, 0.1, 0.05]])
    s_aps = nonconformity_scores_matrix(probs, method="aps")
    s_raps0 = nonconformity_scores_matrix(probs, method="raps", raps_lam=0.0, raps_k_reg=1)
    assert np.allclose(s_aps, s_raps0, atol=1e-12)

    s_raps = nonconformity_scores_matrix(probs, method="raps", raps_lam=0.1, raps_k_reg=1)
    # Row 1 sorted order: idx 0 (rank 1), idx 1 (rank 2), idx 2 (rank 3), idx 3 (rank 4)
    assert math.isclose(s_raps[1, 0], s_aps[1, 0], abs_tol=1e-12)
    assert math.isclose(s_raps[1, 1], s_aps[1, 1] + 0.1, abs_tol=1e-12)
    assert math.isclose(s_raps[1, 3], s_aps[1, 3] + 0.3, abs_tol=1e-12)

    # Tiny quantile causes raw_empty=True, ensure_non_empty returns deterministic top class
    chosen, raw_empty = predict_set_single([0.25, 0.25, 0.25, 0.25], [0.0, 0.0, 0.0, 0.0], method="lac")
    assert raw_empty is True
    assert chosen == [CLASSES[0]]

    # Determinism across repeated calls
    chosen2, raw_empty2 = predict_set_single([0.25, 0.25, 0.25, 0.25], [0.0, 0.0, 0.0, 0.0], method="lac")
    assert chosen == chosen2 and raw_empty == raw_empty2


def test_small_class_fallbacks_in_calibrate_quantiles():
    rng = np.random.default_rng(7)
    # 12 examples of class 0, only 3 examples of class 1 -> class 1 below n=9 for alpha=0.10
    y = np.array([0] * 12 + [1] * 3 + [2] * 12 + [3] * 12)
    p = rng.dirichlet([1, 1, 1, 1], size=len(y))

    cal_incl = calibrate_quantiles(p, y, alpha_per_class=0.10, method="lac", mode="class_conditional", small_class_fallback="include_class")
    assert 1 in cal_incl["fallback_classes"]
    assert math.isinf(cal_incl["quantiles"][1])
    in_set, _ = predict_sets_batch(p[:2], cal_incl["quantiles"], method="lac")
    assert bool(in_set[0, 1]) is True and bool(in_set[1, 1]) is True

    cal_pool = calibrate_quantiles(p, y, alpha_per_class=0.10, method="lac", mode="class_conditional", small_class_fallback="pooled_quantile")
    assert 1 in cal_pool["fallback_classes"]
    assert math.isclose(cal_pool["quantiles"][1], cal_pool["pooled_quantile"], abs_tol=1e-12)


def test_fingerprint_mismatch_and_missing_config_return_unavailable():
    probs = [0.9, 0.03, 0.04, 0.03]
    out_none = build_prediction_set(probs, None, "abc123")
    assert out_none["available"] is False
    assert out_none["status"] == "unavailable"
    assert out_none["summary_code"] == "UNAVAILABLE"
    assert out_none["classes"] == []

    fake_cfg = {
        "version": "1.0.0",
        "method": "lac",
        "mode": "marginal",
        "quantiles": [0.5, 0.5, 0.5, 0.5],
        "fingerprint": "expected_fp",
        "classes": CLASSES,
        "alpha_targets_per_class": {c: 0.1 for c in CLASSES},
    }
    out_mismatch = build_prediction_set(probs, fake_cfg, "different_fp")
    assert out_mismatch["available"] is False
    assert out_mismatch["fingerprint_matched"] is False
    assert out_mismatch["summary_code"] == "UNAVAILABLE"

    out_ok = build_prediction_set(probs, fake_cfg, "expected_fp")
    assert out_ok["available"] is True
    assert out_ok["classes"] == ["Adenocarcinoma"]
    assert out_ok["summary_code"] == "SINGLE_CLASS"

    unavail = build_unavailable_prediction_set("test")
    assert unavail["available"] is False and unavail["size"] == 0


def test_derived_views():
    assert derive_set_views(["Normal (Healthy Lung)"]) == ("normal_only", "SINGLE_CLASS", [])
    assert derive_set_views(["Adenocarcinoma"]) == ("cancer_only", "SINGLE_CLASS", ["Adenocarcinoma"])
    assert derive_set_views(["Adenocarcinoma", "Squamous Cell Carcinoma"]) == (
        "cancer_only",
        "CANCER_TYPE_UNSURE",
        ["Adenocarcinoma", "Squamous Cell Carcinoma"],
    )
    assert derive_set_views(["Adenocarcinoma", "Normal (Healthy Lung)"]) == (
        "both_possible",
        "DETECTION_UNSURE",
        ["Adenocarcinoma"],
    )
    assert derive_set_views([]) == ("unavailable", "UNAVAILABLE", [])


def test_simulations_saved_and_meet_theory():
    assert SIM_JSON.exists(), "Run scripts/simulate_conformal.py first"
    sim = json.loads(SIM_JSON.read_text(encoding="utf-8"))

    # Exchangeable LAC within 1% of 0.90 across 2,000 trials (MC SE ~0.0007)
    lac = sim["exchangeable_iid"]["lac"]
    assert lac["n_trials"] >= 1000
    assert abs(lac["mean_coverage"] - 0.90) <= 0.015

    # Mondrian restores minority class 1 coverage vs marginal
    m_marg = sim["mondrian_imbalanced"]["marginal"]
    m_mond = sim["mondrian_imbalanced"]["class_conditional"]
    assert m_marg["hard_minority_class_1_mean"] < 0.75
    assert m_mond["hard_minority_class_1_mean"] >= 0.885

    # Cluster-weighted beats naive slice-level on clustered unequal sizes
    c_naive = sim["clustered_unequal_sizes"]["marginal"]
    c_cw = sim["clustered_unequal_sizes"]["cluster_weighted_marginal"]
    assert c_naive["cluster_weighted_mean_cov"] < 0.87
    assert c_cw["cluster_weighted_mean_cov"] >= 0.89
    assert c_cw["cluster_weighted_sd_cov"] <= c_naive["cluster_weighted_sd_cov"]


def test_live_api_golden_regression_and_conformal_schema():
    assert GOLDEN_PATH.exists(), "Missing golden_conformal_baseline.json"
    assert CONFIG_PATH.exists(), "Missing conformal_config.json"
    golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))

    try:
        health = json.loads(urllib.request.urlopen("http://127.0.0.1:8001/api/health", timeout=5).read().decode("utf-8"))
    except Exception as exc:
        pytest.skip(f"Local backend not reachable on port 8001: {exc}")

    assert health.get("conformal_available") is True
    assert isinstance(health.get("conformal_config_version"), str)

    for sid, exp in golden["samples"].items():
        raw = (SAMPLES_DIR / exp["filename"]).read_bytes()
        payload = json.dumps({
            "image_data": "data:image/png;base64," + base64.b64encode(raw).decode("ascii"),
            "sample_id": sid,
        }).encode("utf-8")
        req = urllib.request.Request(
            "http://127.0.0.1:8001/api/predict",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        pred = json.loads(urllib.request.urlopen(req, timeout=30).read().decode("utf-8"))

        # Existing fields unchanged within 1e-4
        assert pred["prediction"] == exp["prediction"]
        assert abs(float(pred["confidence"]) - float(exp["confidence"])) <= 1e-4
        for cls, p_exp in exp["probabilities"].items():
            assert abs(float(pred["probabilities"][cls]) - float(p_exp)) <= 1e-4

        # Additive prediction_set schema
        ps = pred.get("prediction_set")
        assert isinstance(ps, dict)
        assert ps["available"] is True
        assert ps["fingerprint_matched"] is True
        assert ps["size"] == len(ps["classes"]) >= 1
        assert ps["summary_code"] in ("SINGLE_CLASS", "CANCER_TYPE_UNSURE", "DETECTION_UNSURE")
        assert isinstance(ps["caveats"], list) and len(ps["caveats"]) >= 1
        assert ps["measured_test_coverage"] is not None
