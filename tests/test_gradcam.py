"""
Phase 5 pytest suite for PulmoAI V2 Grad-CAM / LayerCAM explainability.

Covers:
  1. Golden regression test for /api/predict against tests/fixtures/golden_predict.json (tol 1e-4)
  2. Transform equivalence (return_transform=True is bit-exact with False)
  3. CAM output shape, [0, 1] range, body-mask/exterior zeroing, and determinism
  4. Geometry test with synthetic padded image + monkeypatched CAM peak (within 2 px)
  5. Approximate classical lung-mask phantom test (valid + border air pocket + degenerate low-q)
  6. Endpoint tests (GET /api/health explain_available, POST /api/explain 200 on samples,
     422 identical to /api/predict on non-CT fixtures, 500 EXPLAIN_FAILED on bad target)
  7. Hook-cleanup & GPU memory leak test across 50 consecutive calls
"""

import base64
import io
import json
import sys
import threading
import urllib.error
import urllib.request
from http.server import HTTPServer
from pathlib import Path

import cv2
import numpy as np
import pytest
import torch
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend import api_server
from backend.ct_preprocess import preprocess_ct_3ch
from backend.explain import (
    ConvNeXtCAMExplainer,
    compute_approximate_lung_mask,
    compute_lung_focus,
)

SAMPLES_DIR = REPO_ROOT / "frontend" / "public" / "samples"
FIXTURES_DIR = REPO_ROOT / "test_fixtures"
GOLDEN_PATH = REPO_ROOT / "tests" / "fixtures" / "golden_predict.json"
SAMPLE_FILES = [
    "adenocarcinoma.png",
    "large_cell.png",
    "normal_lung.png",
    "squamous_cell.png",
]


def _decode_data_url_gray(data_url: str) -> np.ndarray:
    b64 = data_url.split(",", 1)[1] if "," in data_url else data_url
    raw = base64.b64decode(b64)
    img = Image.open(io.BytesIO(raw)).convert("L")
    return np.array(img, dtype=np.uint8)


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
    """Boots api_server once in-process on an ephemeral localhost port (single model load)."""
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


@pytest.fixture(scope="module")
def explainer(live_api_base) -> ConvNeXtCAMExplainer:
    exp = getattr(api_server.V2_ENGINE, "explainer", None)
    assert exp is not None, "V2_ENGINE.explainer was not initialized"
    return exp


def test_golden_predict_regression(live_api_base):
    golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    for fname in SAMPLE_FILES:
        img_bytes = (SAMPLES_DIR / fname).read_bytes()
        b64 = "data:image/png;base64," + base64.b64encode(img_bytes).decode("ascii")
        status, out = _http_json(f"{live_api_base}/api/predict", method="POST", payload={"image_data": b64})
        assert status == 200, f"/api/predict failed on {fname}: {status} {out}"

        ref = golden[fname]
        assert out["prediction"] == ref["prediction"], f"Class drift on {fname}"
        assert abs(out["confidence"] - ref["confidence"]) <= 1e-4, f"Confidence drift on {fname}"
        for cls, ref_p in ref["probabilities"].items():
            assert abs(out["probabilities"][cls] - ref_p) <= 1e-4, (
                f"Prob drift on {fname} [{cls}]: {out['probabilities'][cls]} vs {ref_p}"
            )


def test_preprocess_return_transform_equivalence():
    for fname in SAMPLE_FILES:
        img_bytes = (SAMPLES_DIR / fname).read_bytes()
        arr_plain = preprocess_ct_3ch(img_bytes, target_size=288, return_transform=False)
        arr_tx, tx = preprocess_ct_3ch(img_bytes, target_size=288, return_transform=True)
        assert np.array_equal(arr_plain, arr_tx), f"Numerical drift with return_transform on {fname}"
        x0, y0, x1, y1 = tx.analysis_box
        assert 0 <= x0 < x1 <= tx.orig_w
        assert 0 <= y0 < y1 <= tx.orig_h


@pytest.mark.parametrize("method", ["gradcam", "layercam"])
def test_cam_shape_range_and_determinism(explainer, method):
    img_bytes = (SAMPLES_DIR / "adenocarcinoma.png").read_bytes()
    orig = Image.open(io.BytesIO(img_bytes))
    orig_w, orig_h = orig.size

    out1 = explainer.explain_bytes(img_bytes, target="malignant", method=method)
    out2 = explainer.explain_bytes(img_bytes, target="malignant", method=method)

    h1 = _decode_data_url_gray(out1["heatmap_png_b64"])
    h2 = _decode_data_url_gray(out2["heatmap_png_b64"])

    assert h1.shape == (orig_h, orig_w)
    assert h1.min() >= 0 and h1.max() <= 255
    assert h1.max() > 0, "CAM map is unexpectedly all zeros"
    # Deterministic within 1 LSB (exact float match)
    assert int(np.max(np.abs(h1.astype(np.int16) - h2.astype(np.int16)))) <= 1

    # Strictly zero outside analysis_box
    ab = out1["analysis_box"]
    mask_in = np.zeros_like(h1, dtype=bool)
    mask_in[ab["y0"]:ab["y1"], ab["x0"]:ab["x1"]] = True
    assert int(np.max(h1[~mask_in])) == 0 if np.any(~mask_in) else True


def test_geometry_inverse_mapping_peak_within_2px(explainer, monkeypatch):
    # Construct a padded rectangular image (H=420, W=560) with bright white margins
    # and a dark-bg CT-like thorax placed asymmetrically inside the canvas
    orig_h, orig_w = 420, 560
    img = np.full((orig_h, orig_w, 3), 240, dtype=np.uint8)
    # Place a dark CT sub-panel shifted right and down: x=[110, 490], y=[60, 360]
    img[60:360, 110:490] = 0
    cv2.ellipse(img, (300, 210), (140, 110), 0, 0, 360, (190, 190, 190), thickness=-1)
    cv2.ellipse(img, (245, 205), (42, 55), 0, 0, 360, (18, 18, 18), thickness=-1)
    cv2.ellipse(img, (355, 205), (42, 55), 0, 0, 360, (18, 18, 18), thickness=-1)

    _proc, tx = preprocess_ct_3ch(img, target_size=288, return_transform=True)
    # Choose a known canvas point inside the resized body region
    peak_cy = tx.pad_y0 + int(tx.resized_h * 0.35)
    peak_cx = tx.pad_x0 + int(tx.resized_w * 0.68)

    yy, xx = np.mgrid[0:288, 0:288]
    synth_cam = np.exp(-((yy - peak_cy) ** 2 + (xx - peak_cx) ** 2) / (2.0 * 4.5 ** 2)).astype(np.float32)
    synth_cam /= synth_cam.max()

    def fake_cam(**_kwargs):
        return synth_cam, 1.0, {
            "head": "head_binary",
            "class": "Malignant",
            "requested": "malignant",
            "probability": 0.99,
        }

    monkeypatch.setattr(explainer, "_compute_cam_from_tensor", fake_cam)

    buf = io.BytesIO()
    Image.fromarray(img).save(buf, format="PNG")
    out = explainer.explain_bytes(buf.getvalue(), target="malignant", method="gradcam")

    hmap = _decode_data_url_gray(out["heatmap_png_b64"])
    assert hmap.shape == (orig_h, orig_w)

    # Expected original coordinates of (peak_cx, peak_cy)
    x0, y0, x1, y1 = tx.analysis_box
    expected_x = x0 + ((peak_cx - tx.pad_x0) / tx.resized_w) * (x1 - x0)
    expected_y = y0 + ((peak_cy - tx.pad_y0) / tx.resized_h) * (y1 - y0)

    got_y, got_x = np.unravel_index(np.argmax(hmap), hmap.shape)
    err_px = float(np.hypot(got_x - expected_x, got_y - expected_y))
    assert err_px <= 2.0, f"Peak mapping error {err_px:.2f}px > 2px (got {(got_x, got_y)}, expected {(expected_x, expected_y)})"

    # Exterior outside analysis_box must be strictly 0
    outside = np.ones((orig_h, orig_w), dtype=bool)
    outside[y0:y1, x0:x1] = False
    assert np.max(hmap[outside]) == 0


def test_lung_mask_synthetic_phantom():
    size = 288
    body_mask = np.zeros((size, size), dtype=bool)
    norm_ct = np.zeros((size, size), dtype=np.uint8)

    bm_u8 = np.zeros((size, size), dtype=np.uint8)
    cv2.ellipse(bm_u8, (144, 144), (110, 90), 0, 0, 360, 255, thickness=-1)
    body_mask = bm_u8 > 0
    norm_ct[body_mask] = 195

    # Two interior dark lungs
    cv2.ellipse(norm_ct, (100, 144), (32, 48), 0, 0, 360, 12, thickness=-1)
    cv2.ellipse(norm_ct, (188, 144), (32, 48), 0, 0, 360, 12, thickness=-1)
    # Dark border-connected notch touching body edge (should be excluded!)
    cv2.ellipse(norm_ct, (144, 232), (24, 18), 0, 0, 360, 5, thickness=-1)

    lmask, info = compute_approximate_lung_mask(norm_ct, body_mask)
    assert info["quality"] == "ok", f"Expected ok quality, got {info}"
    assert info["num_components"] == 2
    assert info["approximate"] is True
    assert lmask[144, 100] and lmask[144, 188]
    assert not lmask[230, 144], "Border-connected pocket must be excluded"

    # Heatmap centered inside left lung should yield high lung focus
    yy, xx = np.mgrid[0:size, 0:size]
    cam_left = np.exp(-((yy - 144) ** 2 + (xx - 100) ** 2) / (2.0 * 10.0 ** 2)).astype(np.float32)
    lf, _ = compute_lung_focus(cam_left, norm_ct, body_mask)
    assert lf["quality"] == "ok"
    assert lf["score"] is not None and lf["score"] > 0.85

    # Degenerate phantom: solid bright body with no interior air pockets
    solid = np.zeros((size, size), dtype=np.uint8)
    solid[body_mask] = 190
    lf_low, _ = compute_lung_focus(cam_left, solid, body_mask)
    assert lf_low["quality"] == "low"
    assert lf_low["score"] is None


def test_endpoints_health_explain_and_422(live_api_base):
    st, health = _http_json(f"{live_api_base}/api/health", method="GET")
    assert st == 200
    assert health.get("explain_available") is True

    # 200 on every sample CT
    required_keys = {
        "method", "model", "target", "heatmap_png_b64", "overlay_png_b64",
        "analysis_box", "image_size", "raw_peak", "lung_focus", "notes", "latency_ms",
    }
    for fname in SAMPLE_FILES:
        img_bytes = (SAMPLES_DIR / fname).read_bytes()
        b64 = "data:image/png;base64," + base64.b64encode(img_bytes).decode("ascii")
        status, res = _http_json(
            f"{live_api_base}/api/explain",
            method="POST",
            payload={"image_data": b64, "target": "auto"},
        )
        assert status == 200, f"/api/explain failed on {fname}: {status} {res}"
        assert required_keys.issubset(res.keys())
        assert res["model"] == "convnext_tiny"
        assert res["heatmap_png_b64"].startswith("data:image/png;base64,")
        assert res["overlay_png_b64"].startswith("data:image/png;base64,")

    # 422 unchanged on non-CT fixtures
    fixture_files = sorted(p for p in FIXTURES_DIR.iterdir() if p.suffix.lower() in (".png", ".jpg", ".jpeg"))
    assert fixture_files, "Expected non-CT fixtures in test_fixtures/"
    for fp in fixture_files:
        b64 = "data:image/png;base64," + base64.b64encode(fp.read_bytes()).decode("ascii")
        st_p, err_p = _http_json(f"{live_api_base}/api/predict", method="POST", payload={"image_data": b64})
        st_e, err_e = _http_json(f"{live_api_base}/api/explain", method="POST", payload={"image_data": b64})
        assert st_p == 422, f"Expected 422 on /api/predict for {fp.name}, got {st_p}"
        assert st_e == 422, f"Expected 422 on /api/explain for {fp.name}, got {st_e}"
        assert err_e["error"]["code"] == err_p["error"]["code"]
        assert err_e["error"]["title"] == err_p["error"]["title"]

    # Invalid target -> HTTP 500 EXPLAIN_FAILED
    img_bytes = (SAMPLES_DIR / "adenocarcinoma.png").read_bytes()
    b64 = "data:image/png;base64," + base64.b64encode(img_bytes).decode("ascii")
    st_bad, err_bad = _http_json(
        f"{live_api_base}/api/explain",
        method="POST",
        payload={"image_data": b64, "target": "subtype:BogusClass"},
    )
    assert st_bad == 500
    assert err_bad["error"]["code"] == "EXPLAIN_FAILED"


def test_hook_cleanup_and_memory_50_calls(explainer):
    img_bytes = (SAMPLES_DIR / "adenocarcinoma.png").read_bytes()

    def count_hooks(mod):
        return sum(
            len(m._forward_hooks) + len(m._backward_hooks) + len(m._forward_pre_hooks)
            for m in mod.modules()
        )

    before_hooks = count_hooks(explainer.model)
    # Warm-up pass
    explainer.explain_bytes(img_bytes, target="auto", method="gradcam", predicted_class="Adenocarcinoma")
    explainer.explain_bytes(img_bytes, target="auto", method="layercam", predicted_class="Adenocarcinoma")

    use_cuda = torch.cuda.is_available() and explainer.device.type == "cuda"
    if use_cuda:
        torch.cuda.synchronize()
        mem_start = torch.cuda.memory_allocated()

    for i in range(50):
        m = "gradcam" if i % 2 == 0 else "layercam"
        explainer.explain_bytes(img_bytes, target="malignant", method=m)

    after_hooks = count_hooks(explainer.model)
    assert after_hooks == before_hooks, f"Hook leak detected: {before_hooks} -> {after_hooks}"

    if use_cuda:
        torch.cuda.synchronize()
        mem_end = torch.cuda.memory_allocated()
        delta_mb = (mem_end - mem_start) / (1024.0 * 1024.0)
        assert delta_mb < 10.0, f"Potential CUDA memory leak: +{delta_mb:.2f} MiB over 50 calls"
