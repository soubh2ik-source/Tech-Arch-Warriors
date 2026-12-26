"""
Phase 6 pytest suite for PulmoAI V2 Benign Nodule Check (Experimental).

Covers:
  1. Golden regression test for existing /api/predict fields on all 4 samples (tol 1e-4)
  2. Hand-computed head_iqoth fusion math (40/40/20 weights)
  3. Flag-rule tests (threshold, benign-is-top, gatekeeper dependence, conflict definition)
  4. Gate-logic tests (each of the 4 conditions failing resolves "auto" to "off")
  5. Mode tests (auto, off, demo) and missing-config behavior (returns None / omits benign_check)
  6. Live HTTP API schema & /api/health flags across all sample scans + latency check
"""

import base64
import json
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import HTTPServer
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend import api_server
from backend.benign import (
    evaluate_benign_check,
    evaluate_evidence_gate,
    fuse_iqoth_scores,
    load_benign_config,
    resolve_benign_mode,
)

SAMPLES_DIR = REPO_ROOT / "frontend" / "public" / "samples"
GOLDEN_PATH = REPO_ROOT / "tests" / "fixtures" / "golden_benign_predict.json"
BENIGN_CFG_PATH = REPO_ROOT / "backend" / "models" / "ensemble_v2" / "benign_config.json"


def _http_json(url: str, method: str = "GET", payload: dict = None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if payload is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


@pytest.fixture(scope="module")
def live_api_base():
    if api_server.V2_ENGINE is None:
        api_server.init_models()
    httpd = HTTPServer(("127.0.0.1", 0), api_server.MedicalApiHandler)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_fuse_iqoth_hand_computed():
    members = {
        "convnext_tiny": [0.1, 0.7, 0.2],
        "swin_tiny": [0.2, 0.5, 0.3],
        "dinov2_small": [0.5, 0.1, 0.4],
    }
    weights = {"convnext_tiny": 0.4, "swin_tiny": 0.4, "dinov2_small": 0.2}
    fused = fuse_iqoth_scores(members, weights)
    expected = np.array([
        0.4 * 0.1 + 0.4 * 0.2 + 0.2 * 0.5,  # 0.22
        0.4 * 0.7 + 0.4 * 0.5 + 0.2 * 0.1,  # 0.50
        0.4 * 0.2 + 0.4 * 0.3 + 0.2 * 0.4,  # 0.28
    ])
    assert np.allclose(fused, expected, atol=1e-7)


def test_evidence_gate_each_failed_condition_resolves_off():
    # All 4 pass -> auto-on
    ok = evaluate_evidence_gate(0.01, 0.02, 0.03, 0.85, 2, 3)
    assert ok["passed"] is True
    assert ok["auto_resolved_mode"] == "auto-on"

    # Fail condition 1 (VAL or TEST malig->benign > 5%)
    assert evaluate_evidence_gate(0.06, 0.01, 0.01, 0.90, 2, 3)["auto_resolved_mode"] == "off"
    assert evaluate_evidence_gate(0.01, 0.06, 0.01, 0.90, 2, 3)["auto_resolved_mode"] == "off"
    # Fail condition 2 (other-domain chest_ct > 5%)
    assert evaluate_evidence_gate(0.01, 0.01, 0.08, 0.90, 2, 3)["auto_resolved_mode"] == "off"
    # Fail condition 3 (TEST benign OvR AUC < 0.75)
    assert evaluate_evidence_gate(0.01, 0.01, 0.01, 0.74, 2, 3)["auto_resolved_mode"] == "off"
    # Fail condition 4 (0 benign patients in VAL or TEST)
    assert evaluate_evidence_gate(0.01, 0.01, 0.01, 0.90, 0, 3)["auto_resolved_mode"] == "off"
    assert evaluate_evidence_gate(0.01, 0.01, 0.01, 0.90, 2, 0)["auto_resolved_mode"] == "off"


def test_flag_rule_modes_and_missing_config():
    cfg_pass = {
        "version": "1.0.0",
        "requested_mode": "auto",
        "threshold": 0.50,
        "gate": {"passed": True},
        "evidence": {"benign_patients_validated": 5, "benign_slices_validated": 38, "hospital_count": 1, "source": "IQ-OTH/NCCD"},
    }
    cfg_fail = {**cfg_pass, "gate": {"passed": False}}

    # Missing config -> always off / None
    assert load_benign_config(REPO_ROOT / "nonexistent_benign.json") is None
    assert resolve_benign_mode(None, mode_override="demo") == "off"
    assert evaluate_benign_check([0.1, 0.8, 0.1], "Adenocarcinoma", {}, None) is None

    # Auto mode follows gate
    assert resolve_benign_mode(cfg_pass, mode_override="auto") == "auto-on"
    assert resolve_benign_mode(cfg_fail, mode_override="auto") == "off"
    assert resolve_benign_mode(cfg_fail, mode_override="demo") == "demo"
    assert resolve_benign_mode(cfg_pass, mode_override="off") == "off"

    # Flag rule requires threshold AND benign_is_top AND gatekeeper_passed
    r_flag = evaluate_benign_check([0.1, 0.7, 0.2], "Adenocarcinoma", {"Adenocarcinoma": 0.9}, cfg_pass, gatekeeper_passed=True, mode_override="auto")
    assert r_flag["flagged"] is True
    assert r_flag["agreement_with_main"] == "conflict"
    assert r_flag["demo"] is False

    # Gatekeeper False -> never flags
    r_gk = evaluate_benign_check([0.1, 0.7, 0.2], "Adenocarcinoma", {"Adenocarcinoma": 0.9}, cfg_pass, gatekeeper_passed=False, mode_override="auto")
    assert r_gk["flagged"] is False
    assert r_gk["agreement_with_main"] == "not_applicable"

    # Benign below threshold -> not flagged
    r_low = evaluate_benign_check([0.2, 0.45, 0.35], "Normal (Healthy Lung)", {"Normal (Healthy Lung)": 0.95}, cfg_pass, mode_override="auto")
    assert r_low["flagged"] is False
    assert r_low["agreement_with_main"] == "consistent"

    # High-confidence Normal vs flagged benign -> conflict
    r_norm_c = evaluate_benign_check([0.1, 0.7, 0.2], "Normal (Healthy Lung)", {"Normal (Healthy Lung)": 0.96}, cfg_pass, mode_override="auto")
    assert r_norm_c["flagged"] is True
    assert r_norm_c["agreement_with_main"] == "conflict"

    # Demo mode sets demo=True even when gate failed
    r_demo = evaluate_benign_check([0.1, 0.7, 0.2], "Adenocarcinoma", {"Adenocarcinoma": 0.9}, cfg_fail, mode_override="demo")
    assert r_demo["mode"] == "demo"
    assert r_demo["demo"] is True


def test_golden_regression_api_schema_and_latency(live_api_base, monkeypatch):
    golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    cfg = load_benign_config(BENIGN_CFG_PATH)
    assert cfg is not None, "Expected benign_config.json to exist"

    st_h, health = _http_json(f"{live_api_base}/api/health", method="GET")
    assert st_h == 200
    assert health["benign_mode"] in ("auto-on", "demo", "off")
    assert health["benign_config_version"] == cfg["version"]

    # Warm-up
    adeno_b = (SAMPLES_DIR / "adenocarcinoma.png").read_bytes()
    _http_json(f"{live_api_base}/api/predict", method="POST", payload={"image_data": "data:image/png;base64," + base64.b64encode(adeno_b).decode("ascii")})

    lats = []
    for sp in sorted(p for p in SAMPLES_DIR.iterdir() if p.suffix.lower() in (".png", ".jpg", ".jpeg")):
        b64 = "data:image/png;base64," + base64.b64encode(sp.read_bytes()).decode("ascii")
        t0 = time.perf_counter()
        st, out = _http_json(f"{live_api_base}/api/predict", method="POST", payload={"image_data": b64})
        lats.append((time.perf_counter() - t0) * 1000.0)
        assert st == 200
        ref = golden["samples"][sp.name]
        assert out["prediction"] == ref["prediction"]
        assert abs(out["confidence"] - ref["confidence"]) <= 1e-4
        for cls, ref_p in ref["probabilities"].items():
            assert abs(out["probabilities"][cls] - ref_p) <= 1e-4

        # Check benign_check presence matches resolved mode
        if health["benign_mode"] == "off":
            assert "benign_check" not in out
        else:
            bc = out["benign_check"]
            assert set(bc["scores"].keys()) == {"normal", "benign", "malignant"}
            assert bc["experimental"] is True
            assert bc["agreement_with_main"] in ("consistent", "conflict", "not_applicable")

    # Verify demo mode via env var returns benign_check with demo=True
    monkeypatch.setenv("BENIGN_CHECK_MODE", "demo")
    st_d, out_d = _http_json(f"{live_api_base}/api/predict", method="POST", payload={"image_data": "data:image/png;base64," + base64.b64encode(adeno_b).decode("ascii")})
    assert st_d == 200
    assert out_d["benign_check"]["mode"] == "demo"
    assert out_d["benign_check"]["demo"] is True

    # Verify off mode omits benign_check completely
    monkeypatch.setenv("BENIGN_CHECK_MODE", "off")
    st_o, out_o = _http_json(f"{live_api_base}/api/predict", method="POST", payload={"image_data": "data:image/png;base64," + base64.b64encode(adeno_b).decode("ascii")})
    assert st_o == 200
    assert "benign_check" not in out_o

    base_mean = float(golden["baseline_warm_latency_mean_ms"])
    new_mean = float(np.mean(lats))
    assert new_mean < base_mean + 250.0, f"Latency regressed: {new_mean:.1f}ms vs {base_mean:.1f}ms"
