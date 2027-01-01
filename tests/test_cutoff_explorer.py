"""
Tests for PulmoAI V2 Cutoff Explorer:
  - Shared decision vectors parity (matches frontend/src/lib/decision.ts)
  - 1,000-scan base-rate calculator exact known case
  - ROC curve and confusion counts match sklearn.metrics.roc_curve & direct counts
  - VAL-only preset selection isolation (no TEST rows passed in)
  - Degenerate perfect-separation AUC & interval handling (never '100 to 100')
  - Privacy check: roc_data.json contains aggregate stats only (no slice IDs / images)
  - Live /api/health fingerprint + /api/predict golden regression + additive decision schema
"""

from __future__ import annotations

import base64
import csv
import inspect
import json
import math
import urllib.request
from pathlib import Path

import numpy as np
import pytest
from sklearn.metrics import roc_curve

from backend.decision import apply_cutoff_decision, compute_example_per_1000

REPO_ROOT = Path(__file__).resolve().parent.parent
VECTORS_PATH = REPO_ROOT / "tests" / "fixtures" / "decision_vectors.json"
ROC_JSON = REPO_ROOT / "reports" / "roc_data.json"
PUBLIC_ROC_JSON = REPO_ROOT / "frontend" / "src" / "data" / "roc_data_public.json"
TEST_CACHE_CSV = REPO_ROOT / "reports" / "cache" / "test_predictions_v2.csv"
GOLDEN_PATH = REPO_ROOT / "tests" / "fixtures" / "golden_cutoff_baseline.json"
SAMPLES_DIR = REPO_ROOT / "frontend" / "public" / "samples"


def test_shared_decision_vectors_python():
    data = json.loads(VECTORS_PATH.read_text(encoding="utf-8"))
    for vec in data["vectors"]:
        out = apply_cutoff_decision(
            vec["probabilities"],
            cutoff=vec["cutoff"],
            p_malignant_override=vec["p_malignant_override"],
        )
        assert out["binary_label"] == vec["expected_binary_label"], vec["name"]
        assert out["predicted_class"] == vec["expected_predicted_class"], vec["name"]
        assert out["top_cancer_type"] == vec["expected_top_cancer_type"], vec["name"]
        assert math.isclose(out["p_malignant"], vec["expected_p_malignant"], abs_tol=1e-9), vec["name"]


def test_example_1000_known_case():
    data = json.loads(VECTORS_PATH.read_text(encoding="utf-8"))
    for case in data["example_1000_cases"]:
        res = compute_example_per_1000(case["cancer_per_1000"], case["tpr"], case["tnr"])
        assert math.isclose(res["cancers_caught"], case["expected_cancers_caught"], abs_tol=1e-9)
        assert math.isclose(res["cancers_missed"], case["expected_cancers_missed"], abs_tol=1e-9)
        assert math.isclose(res["false_alarms"], case["expected_false_alarms"], abs_tol=1e-9)
        assert math.isclose(res["healthy_correct"], case["expected_healthy_correct"], abs_tol=1e-9)
        assert math.isclose(res["flagged_truly_cancer_share"], case["expected_ppv"], abs_tol=1e-6)


def test_roc_matches_sklearn_and_direct_confusion_counts():
    assert ROC_JSON.exists() and PUBLIC_ROC_JSON.exists()
    roc = json.loads(ROC_JSON.read_text(encoding="utf-8"))
    rows = [r for r in csv.DictReader(open(TEST_CACHE_CSV, encoding="utf-8")) if int(r["binary_y"]) >= 0]

    for vid, filt in [
        ("combined", lambda r: True),
        ("chest_ct", lambda r: r["dataset"] == "chest_ct"),
        ("iqoth", lambda r: r["dataset"] == "iqoth"),
    ]:
        sub = [r for r in rows if filt(r)]
        y = np.array([int(r["binary_y"]) for r in sub], dtype=np.int64)
        s = np.array([float(r["ens_p_malig"]) for r in sub], dtype=np.float64)

        fpr_sk, tpr_sk, _ = roc_curve(y, s)
        stored_curve = roc["views"][vid]["roc_curve"]
        assert len(stored_curve) == len(fpr_sk)
        for pt, fp, tp in zip(stored_curve, fpr_sk, tpr_sk):
            assert math.isclose(pt["fpr"], float(fp), abs_tol=1e-5)
            assert math.isclose(pt["tpr"], float(tp), abs_tol=1e-5)

        for entry in roc["views"][vid]["cutoffs"]:
            t = entry["cutoff"]
            pred = (s >= t).astype(np.int64)
            assert entry["tp"] == int(np.sum((pred == 1) & (y == 1)))
            assert entry["fn"] == int(np.sum((pred == 0) & (y == 1)))
            assert entry["tn"] == int(np.sum((pred == 0) & (y == 0)))
            assert entry["fp"] == int(np.sum((pred == 1) & (y == 0)))


def test_presets_chosen_from_val_only_and_aggregate_privacy():
    import scripts.compute_roc_data as crd

    sig = inspect.signature(crd.select_presets_from_val)
    assert list(sig.parameters.keys()) == ["val_scores", "val_y", "val_groups"]
    src = inspect.getsource(crd.select_presets_from_val)
    assert "TEST_CACHE" not in src and "test_rows" not in src

    raw_text = ROC_JSON.read_text(encoding="utf-8")
    assert "chest_ct_c0008" not in raw_text
    assert "slice_id" not in raw_text
    assert "data:image" not in raw_text

    roc = json.loads(raw_text)
    assert roc["views"]["combined"]["auc"]["degenerate"] is True
    assert "not reliable" in roc["views"]["combined"]["auc"]["note"].lower()
    # Histogram counts sum exactly to view totals
    for vid in ("combined", "chest_ct", "iqoth"):
        v = roc["views"][vid]
        assert sum(b["healthy_count"] for b in v["histogram"]) == v["sizes"]["healthy_slices"]
        assert sum(b["cancer_count"] for b in v["histogram"]) == v["sizes"]["cancer_slices"]


def test_live_api_decision_fields_fingerprint_and_golden_regression():
    assert GOLDEN_PATH.exists()
    golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    roc = json.loads(PUBLIC_ROC_JSON.read_text(encoding="utf-8"))

    try:
        health = json.loads(urllib.request.urlopen("http://127.0.0.1:8001/api/health", timeout=5).read().decode("utf-8"))
    except Exception as exc:
        pytest.skip(f"Local backend not reachable on 8001: {exc}")

    assert health.get("model_fingerprint") == roc["metadata"]["fingerprint"]
    assert health.get("default_cutoff") == 0.5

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
        ep = exp["predict"]
        assert pred["prediction"] == ep["prediction"]
        assert abs(float(pred["confidence"]) - float(ep["confidence"])) <= 1e-4
        for cls, p_exp in ep["probabilities"].items():
            assert abs(float(pred["probabilities"][cls]) - float(p_exp)) <= 1e-4

        dec = pred.get("decision")
        assert isinstance(dec, dict)
        assert dec["default_cutoff"] == 0.5
        assert dec["fingerprint"] == roc["metadata"]["fingerprint"]
        assert dec["class_at_default"] == ep["prediction"]
        assert 0.0 <= float(dec["p_malignant"]) <= 1.0
