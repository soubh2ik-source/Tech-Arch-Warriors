"""
Phase 7 pytest suite for PulmoAI V2 Confidence Calibration & Triage.

Covers:
  1. Golden regression test for existing /api/predict fields on all 4 sample CT scans
     AND 16 degraded variants (tolerance 1e-4)
  2. Hand-computed unit tests for backend.confidence.signals
  3. Triage rule-table tests (monotonicity: lowering confidence never moves refer -> confident;
     Normal thresholds strictly stricter than Malignant thresholds as configured;
     SUBTYPE_UNCERTAIN never causes binary referral alone)
  4. Fail-safe tests: missing triage_config.json & signal exception -> "unavailable", NEVER "confident"
  5. Live HTTP API schema tests on all sample scans + degraded variants + /api/health flags
  6. Latency check: warm /api/predict latency compared with baseline recorded in golden fixture
"""

import base64
import io
import json
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import HTTPServer
from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend import api_server
from backend.confidence import (
    compute_uncertainty_signals,
    evaluate_triage,
    load_triage_config,
    build_unavailable_payload,
    apply_binary_temperature,
    apply_multiclass_temperature,
)

SAMPLES_DIR = REPO_ROOT / "frontend" / "public" / "samples"
GOLDEN_PATH = REPO_ROOT / "tests" / "fixtures" / "golden_confidence_predict.json"
TRIAGE_CFG_PATH = REPO_ROOT / "backend" / "models" / "ensemble_v2" / "triage_config.json"


def _make_degraded(img_bytes: bytes) -> dict:
    pil = Image.open(io.BytesIO(img_bytes)).convert("L")
    arr = np.array(pil, dtype=np.float32)
    out = {}

    b = io.BytesIO()
    Image.fromarray(np.clip(arr * 0.5, 0, 255).astype(np.uint8)).save(b, format="PNG")
    out["dim_0.5x"] = b.getvalue()

    b = io.BytesIO()
    pil.save(b, format="JPEG", quality=35)
    out["jpeg_q35"] = b.getvalue()

    b = io.BytesIO()
    Image.fromarray(cv2.GaussianBlur(arr.astype(np.uint8), (0, 0), sigmaX=2.0)).save(b, format="PNG")
    out["blur_s2"] = b.getvalue()

    b = io.BytesIO()
    pad = Image.new("L", (pil.width + 80, pil.height + 80), 240)
    pad.paste(pil, (40, 40))
    pad.save(b, format="PNG")
    out["white_pad_40px"] = b.getvalue()

    return out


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
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_signals_hand_computed_example():
    member_probs = {
        "m1": {"p_bin": [0.2, 0.8], "p_sub": [0.6, 0.2, 0.1, 0.1], "p_iq": [0.1, 0.1, 0.8]},
        "m2": {"p_bin": [0.6, 0.4], "p_sub": [0.3, 0.3, 0.2, 0.2], "p_iq": [0.7, 0.1, 0.2]},
        "m3": {"p_bin": [0.1, 0.9], "p_sub": [0.5, 0.1, 0.3, 0.1], "p_iq": [0.1, 0.2, 0.7]},
    }
    ens_bin = [0.3, 0.7]
    ens_sub = [0.5, 0.2, 0.2, 0.1]  # cancer sum = 0.8 -> [0.625, 0.25, 0.125]
    ens_iq = [0.3, 0.1, 0.6]
    # 5 views: 4 malignant (p_norm=0.2,0.1,0.3,0.4), 1 normal (p_norm=0.6 -> p_mal=0.4)
    view_fused = np.array([
        [0.5, 0.2, 0.2, 0.1],
        [0.6, 0.2, 0.1, 0.1],
        [0.4, 0.2, 0.3, 0.1],
        [0.3, 0.2, 0.4, 0.1],
        [0.2, 0.1, 0.6, 0.1],
    ])
    sigs = compute_uncertainty_signals(
        member_probs=member_probs,
        ens_bin=ens_bin,
        ens_sub=ens_sub,
        ens_iq=ens_iq,
        view_probs_fused=view_fused,
        malig_threshold=0.50,
        iq_blend=0.0,
        cosine_similarity=0.722,
        ood_threshold=0.522,
    )
    assert sigs["detection_label"] == "Malignant"
    assert abs(sigs["p_malignant_raw"] - 0.70) < 1e-6
    assert abs(sigs["margin_to_threshold"] - 0.20) < 1e-6
    assert sigs["disagreeing_members"] == 1
    assert sigs["members_agree"] == 2
    assert sigs["tta_views_agree"] == 4
    assert sigs["tta_views_total"] == 5
    expected_p_mal_v = np.array([0.8, 0.9, 0.7, 0.6, 0.4])
    assert abs(sigs["tta_p_mal_std"] - float(np.std(expected_p_mal_v))) < 1e-5
    assert abs(sigs["head_conflict_spread"] - 0.10) < 1e-6
    assert abs(sigs["subtype_top1_prob"] - 0.625) < 1e-6
    assert abs(sigs["subtype_top1_top2_margin"] - 0.375) < 1e-6
    assert abs(sigs["gatekeeper_margin"] - 0.20) < 1e-5


def test_temperature_scaling_preserves_labels():
    for p in (0.12, 0.49, 0.51, 0.88):
        p_cal = apply_binary_temperature(p, temperature=2.3, malig_threshold=0.50)
        assert (p_cal >= 0.50) == (p >= 0.50)
    probs = np.array([0.52, 0.31, 0.17])
    probs_cal = apply_multiclass_temperature(probs, temperature=1.8)
    assert int(np.argmax(probs_cal)) == int(np.argmax(probs))


def test_triage_rule_monotonicity_and_normal_stricter():
    cfg = load_triage_config(TRIAGE_CFG_PATH)
    assert cfg is not None, "Expected trained triage_config.json to exist"
    thr = cfg["thresholds"]
    assert thr["normal_high_conf"] >= thr["malig_high_conf"], "Normal high threshold must be >= Malignant"
    assert thr["normal_refer_conf"] >= thr["malig_refer_conf"], "Normal refer threshold must be >= Malignant"

    rank = {"confident": 0, "review_recommended": 1, "refer_to_radiologist": 2}

    def _base_sig(label: str, conf: float):
        pm = conf if label == "Malignant" else (1.0 - conf)
        return {
            "detection_label": label,
            "p_malignant_raw": pm,
            "malig_threshold": 0.50,
            "member_p_malignant": {"convnext_tiny": pm, "swin_tiny": pm, "dinov2_small": pm},
            "member_calls": {"convnext_tiny": label, "swin_tiny": label, "dinov2_small": label},
            "members_agree": 3,
            "members_total": 3,
            "disagreeing_members": 0,
            "member_p_malignant_std": 0.01,
            "tta_p_mal_std": 0.005,
            "tta_views_agree": 5,
            "tta_views_total": 5,
            "margin_to_threshold": abs(pm - 0.50),
            "head_p_normal": {"head_binary": 1.0 - pm, "head_iqoth": 1.0 - pm, "head_subtype": 1.0 - pm},
            "head_conflict_spread": 0.0,
            "head_conflict": False,
            # Uncertain subtype must NOT cause binary referral alone!
            "subtype_dist_raw": [0.36, 0.33, 0.31],
            "subtype_entropy_norm": 0.99,
            "overall_top3": [],
            "gatekeeper_cosine": 0.90,
            "gatekeeper_threshold": 0.522,
            "gatekeeper_margin": 0.378,
        }

    # Lowering confidence must never move state from worse toward confident
    for label in ("Normal", "Malignant"):
        confs = [0.995, 0.96, 0.92, 0.87, 0.80, 0.72, 0.60, 0.52]
        ranks = [rank[evaluate_triage(_base_sig(label, c), cfg)["triage_state"]] for c in confs]
        assert ranks == sorted(ranks), f"Non-monotonic triage for {label}: {list(zip(confs, ranks))}"

    # Verify SUBTYPE_UNCERTAIN alone does not trigger referral or review when detection is very high
    high_mal = evaluate_triage(_base_sig("Malignant", 0.995), cfg)
    assert high_mal["triage_state"] == "confident"
    assert any(r["code"] == "SUBTYPE_UNCERTAIN" for r in high_mal["reasons"])


def test_missing_config_and_signal_error_return_unavailable(monkeypatch, live_api_base):
    assert load_triage_config(REPO_ROOT / "does_not_exist.json") is None
    assert evaluate_triage({}, None)["triage_state"] == "unavailable"
    assert evaluate_triage({"bad": 1}, {"version": "1", "calibration": {}, "thresholds": {}})["triage_state"] == "unavailable"
    assert build_unavailable_payload()["triage_state"] == "unavailable"

    # Simulate missing triage_config on live server -> must return "unavailable", never "confident"
    orig_cfg = api_server.V2_ENGINE.triage_config
    try:
        monkeypatch.setattr(api_server.V2_ENGINE, "triage_config", None)
        img_bytes = (SAMPLES_DIR / "normal_lung.png").read_bytes()
        b64 = "data:image/png;base64," + base64.b64encode(img_bytes).decode("ascii")
        st, out = _http_json(f"{live_api_base}/api/predict", method="POST", payload={"image_data": b64})
        assert st == 200
        assert out["confidence_triage"]["triage_state"] == "unavailable"
        assert out["confidence_triage"]["triage_state"] != "confident"
    finally:
        api_server.V2_ENGINE.triage_config = orig_cfg


def test_golden_regression_schema_and_latency(live_api_base):
    golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))

    # /api/health triage flags
    st_h, health = _http_json(f"{live_api_base}/api/health", method="GET")
    assert st_h == 200
    assert health.get("triage_available") is True
    assert health.get("triage_config_version") is not None

    # Warm-up
    adeno_b = (SAMPLES_DIR / "adenocarcinoma.png").read_bytes()
    _http_json(
        f"{live_api_base}/api/predict",
        method="POST",
        payload={"image_data": "data:image/png;base64," + base64.b64encode(adeno_b).decode("ascii")},
    )

    valid_states = {"confident", "review_recommended", "refer_to_radiologist"}
    warm_latencies_ms = []

    for sp in sorted(p for p in SAMPLES_DIR.iterdir() if p.suffix.lower() in (".png", ".jpg", ".jpeg")):
        raw = sp.read_bytes()
        cases = [(sp.name, raw)] + [(f"{sp.stem}__{k}", v) for k, v in _make_degraded(raw).items()]
        for key, img_bytes in cases:
            b64 = "data:image/png;base64," + base64.b64encode(img_bytes).decode("ascii")
            t0 = time.perf_counter()
            st, out = _http_json(f"{live_api_base}/api/predict", method="POST", payload={"image_data": b64})
            dt = (time.perf_counter() - t0) * 1000.0
            if key == sp.name:
                warm_latencies_ms.append(dt)

            ref = golden["cases"][key]
            if ref.get("rejected"):
                assert st == 422
                continue
            assert st == 200, f"Unexpected status {st} on {key}"
            assert out["prediction"] == ref["prediction"], f"Class drift on {key}"
            assert abs(out["confidence"] - ref["confidence"]) <= 1e-4, f"Confidence drift on {key}"
            for cls, ref_p in ref["probabilities"].items():
                assert abs(out["probabilities"][cls] - ref_p) <= 1e-4, f"Prob drift on {key} [{cls}]"

            # Additive confidence_triage schema validation
            ct = out["confidence_triage"]
            assert ct["triage_state"] in valid_states
            assert ct["config_version"] is not None
            assert ct["detection"]["level"] in ("high", "moderate", "low")
            assert 0.0 <= ct["detection"]["p_malignant_calibrated"] <= 1.0
            assert isinstance(ct["reasons"], list)
            assert ct["signals"]["tta_views_total"] == 5
            assert ct["signals"]["members_total"] == 3

    base_mean = float(golden["baseline_warm_latency_mean_ms"])
    new_mean = float(np.mean(warm_latencies_ms))
    # Allow generous headroom for HTTP JSON overhead & Windows timer jitter while catching regressions
    assert new_mean < base_mean + 250.0, f"Latency regressed too much: {new_mean:.1f}ms vs baseline {base_mean:.1f}ms"
