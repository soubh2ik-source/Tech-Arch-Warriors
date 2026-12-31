"""
Hardening, offline startup, and CPU-vs-GPU golden parity tests for public backend deployment.

Run:
    PULMOAI_DEVICE=cpu HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 python -m pytest -v tests/test_deploy_hardening.py
"""

import base64
import io
import json
import os
from pathlib import Path
import struct
import threading
import time
import urllib.error
import urllib.request
import zlib

import pytest

# Configure CPU + offline production mode BEFORE importing api_server
os.environ.setdefault("PULMOAI_DEVICE", "cpu")
os.environ.setdefault("PULMOAI_ENV", "production")
os.environ.setdefault("ALLOWED_ORIGINS", "https://example-demo.vercel.app,http://localhost:3000")
os.environ.setdefault("RATE_LIMIT_PER_MIN", "0")
os.environ.setdefault("MAX_CONCURRENT_INFERENCE", "1")
os.environ.setdefault("INFERENCE_QUEUE_TIMEOUT_SEC", "5")
os.environ.setdefault("MAX_UPLOAD_BYTES", str(10 * 1024 * 1024))
os.environ.setdefault("MAX_IMAGE_PIXELS", str(16 * 1024 * 1024))
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

from backend import api_server  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent
SAMPLES_DIR = REPO_ROOT / "frontend" / "public" / "samples"
GOLDEN_PATH = REPO_ROOT / "tests" / "fixtures" / "golden_deploy_gpu.json"

SAMPLE_FILES = {
    "sample_adeno": "adenocarcinoma.png",
    "sample_large": "large_cell.png",
    "sample_normal": "normal_lung.png",
    "sample_squamous": "squamous_cell.png",
}


def _make_png_bomb_bytes(width: int = 6000, height: int = 6000) -> bytes:
    """Builds a tiny valid PNG header claiming huge dimensions (no huge memory allocation)."""
    def chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"\x00" * 16)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def _http_request(url, method="GET", data=None, headers=None, timeout=30):
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, dict(resp.headers), resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as err:
        return err.code, dict(err.headers), err.read().decode("utf-8", errors="replace")


@pytest.fixture(scope="module")
def live_cpu_server():
    orig_origins = os.environ.get("ALLOWED_ORIGINS")
    os.environ["ALLOWED_ORIGINS"] = "https://example-demo.vercel.app,http://localhost:3000"
    api_server.reload_security_config()
    if api_server.V2_ENGINE is None or not api_server.SERVER_READY:
        api_server.init_models()
    httpd = api_server.PulmoThreadingServer(("127.0.0.1", 0), api_server.MedicalApiHandler)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)
        if orig_origins is None:
            os.environ.pop("ALLOWED_ORIGINS", None)
        else:
            os.environ["ALLOWED_ORIGINS"] = orig_origins
        api_server.reload_security_config()


def test_health_ready_and_security_headers(live_cpu_server):
    status, hdrs, body = _http_request(
        f"{live_cpu_server}/api/health",
        headers={"Origin": "https://example-demo.vercel.app"},
    )
    assert status == 200
    data = json.loads(body)
    assert data["ready"] is True
    assert data["status"] == "online"
    assert data["device"] == "cpu"
    assert data["tta_views"] == 5
    assert isinstance(data["uptime_s"], (int, float))
    assert hdrs.get("X-Content-Type-Options") == "nosniff"
    assert hdrs.get("X-Frame-Options") == "DENY"
    assert hdrs.get("Referrer-Policy") == "no-referrer"
    assert hdrs.get("Cache-Control") == "no-store"
    assert hdrs.get("Access-Control-Allow-Origin") == "https://example-demo.vercel.app"


def test_cors_allows_configured_and_blocks_disallowed_origin(live_cpu_server):
    st_ok, hdr_ok, _ = _http_request(
        f"{live_cpu_server}/api/predict",
        method="OPTIONS",
        headers={"Origin": "https://example-demo.vercel.app"},
    )
    assert st_ok == 204
    assert hdr_ok.get("Access-Control-Allow-Origin") == "https://example-demo.vercel.app"

    st_bad, hdr_bad, _ = _http_request(
        f"{live_cpu_server}/api/predict",
        method="OPTIONS",
        headers={"Origin": "https://evil.example.com"},
    )
    assert st_bad == 403
    assert hdr_bad.get("Access-Control-Allow-Origin") is None

    # Regular GET from disallowed origin omits ACAO (never wildcard '*')
    st_get, hdr_get, _ = _http_request(
        f"{live_cpu_server}/api/health",
        headers={"Origin": "https://evil.example.com"},
    )
    assert st_get == 200
    assert hdr_get.get("Access-Control-Allow-Origin") is None


def test_cpu_vs_gpu_golden_parity(live_cpu_server):
    assert GOLDEN_PATH.exists(), "Missing golden GPU baseline fixture"
    golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    max_prob_delta = 0.0
    max_cos_delta = 0.0

    for sid, fname in SAMPLE_FILES.items():
        raw = (SAMPLES_DIR / fname).read_bytes()
        b64 = base64.b64encode(raw).decode("ascii")
        payload = json.dumps({"image_data": f"data:image/png;base64,{b64}", "sample_id": sid}).encode("utf-8")

        st_v, _, body_v = _http_request(
            f"{live_cpu_server}/api/validate",
            method="POST",
            data=payload,
            headers={"Content-Type": "application/json"},
            timeout=60,
        )
        assert st_v == 200
        val = json.loads(body_v)
        assert val["valid"] is True

        st_p, _, body_p = _http_request(
            f"{live_cpu_server}/api/predict",
            method="POST",
            data=payload,
            headers={"Content-Type": "application/json"},
            timeout=60,
        )
        assert st_p == 200
        pred = json.loads(body_p)
        exp = golden["samples"][sid]["predict"]

        assert pred["prediction"] == exp["prediction"], f"{sid}: class mismatch {pred['prediction']} vs {exp['prediction']}"
        for cls, exp_prob in exp["probabilities"].items():
            delta = abs(float(pred["probabilities"][cls]) - float(exp_prob))
            max_prob_delta = max(max_prob_delta, delta)
            assert delta <= 0.01, f"{sid}/{cls}: delta {delta:.6f} > 0.01"

        cos_cpu = float(val["telemetry"]["cosine_similarity"])
        cos_gpu = float(golden["samples"][sid]["validate"]["telemetry"]["cosine_similarity"])
        max_cos_delta = max(max_cos_delta, abs(cos_cpu - cos_gpu))

    print(f"[Parity] max_prob_delta={max_prob_delta:.6f}, max_cos_delta={max_cos_delta:.6f}")


def test_oversize_upload_413_and_wrong_content_type_415(live_cpu_server):
    # Wrong Content-Type -> 415
    st_415, _, body_415 = _http_request(
        f"{live_cpu_server}/api/predict",
        method="POST",
        data=b"hello",
        headers={"Content-Type": "text/plain"},
    )
    assert st_415 == 415
    assert "Traceback" not in body_415

    # Oversize body (> 10 MB) -> rejected pre-read with 413 (no body buffered or traceback)
    oversize_len = 10 * 1024 * 1024 + 512
    st_413, _, body_413 = _http_request(
        f"{live_cpu_server}/api/predict",
        method="POST",
        data=b"{}",
        headers={
            "Content-Type": "application/json",
            "Content-Length": str(oversize_len),
        },
    )
    assert st_413 == 413
    assert "Traceback" not in body_413


def test_decompression_bomb_malformed_traversal_and_404(live_cpu_server):
    # Decompression bomb -> 422 IMAGE_TOO_LARGE
    bomb = _make_png_bomb_bytes(6000, 6000)
    bomb_payload = json.dumps({"image_data": f"data:image/png;base64,{base64.b64encode(bomb).decode()}"}).encode()
    st_b, _, body_b = _http_request(
        f"{live_cpu_server}/api/validate",
        method="POST",
        data=bomb_payload,
        headers={"Content-Type": "application/json"},
    )
    assert st_b == 422
    assert json.loads(body_b)["error"]["code"] == "IMAGE_TOO_LARGE"

    # Malformed image -> 422 CORRUPT_FILE (no stack trace)
    bad_payload = json.dumps({"image_data": base64.b64encode(b"not-an-image").decode()}).encode()
    st_m, _, body_m = _http_request(
        f"{live_cpu_server}/api/validate",
        method="POST",
        data=bad_payload,
        headers={"Content-Type": "application/json"},
    )
    assert st_m == 422
    assert "Traceback" not in body_m
    assert "C:\\" not in body_m

    # Path traversal attempt -> 400 INVALID_SAMPLE
    trav_payload = json.dumps({"image_data": "/samples/../../backend/api_server.py"}).encode()
    st_t, _, body_t = _http_request(
        f"{live_cpu_server}/api/validate",
        method="POST",
        data=trav_payload,
        headers={"Content-Type": "application/json"},
    )
    assert st_t == 400
    assert "api_server.py" not in body_t

    # Unknown GET & POST routes -> 404
    st_g404, _, _ = _http_request(f"{live_cpu_server}/api/does-not-exist")
    assert st_g404 == 404
    st_p404, _, _ = _http_request(
        f"{live_cpu_server}/api/does-not-exist",
        method="POST",
        data=b"{}",
        headers={"Content-Type": "application/json"},
    )
    assert st_p404 == 404


def test_rate_limit_429_and_concurrency_limit_503(live_cpu_server):
    # Rate limit test (isolated via reload_security_config)
    orig_rate = os.environ.get("RATE_LIMIT_PER_MIN")
    orig_q = os.environ.get("INFERENCE_QUEUE_TIMEOUT_SEC")
    try:
        os.environ["RATE_LIMIT_PER_MIN"] = "2"
        os.environ["INFERENCE_QUEUE_TIMEOUT_SEC"] = "0.1"
        api_server.reload_security_config()
        raw_payload = json.dumps({"sample_id": "sample_normal"}).encode()
        hdrs = {"Content-Type": "application/json", "X-Forwarded-For": "203.0.113.99"}

        s1, _, _ = _http_request(f"{live_cpu_server}/api/validate", method="POST", data=raw_payload, headers=hdrs)
        s2, _, _ = _http_request(f"{live_cpu_server}/api/validate", method="POST", data=raw_payload, headers=hdrs)
        s3, h3, b3 = _http_request(f"{live_cpu_server}/api/validate", method="POST", data=raw_payload, headers=hdrs)
        assert s1 == 200 and s2 == 200
        assert s3 == 429
        assert h3.get("Retry-After") is not None
        assert "Traceback" not in b3

        # Concurrency limit test: hold the single semaphore slot, next call -> 503
        os.environ["RATE_LIMIT_PER_MIN"] = "0"
        api_server.reload_security_config()
        with api_server.CONCURRENCY_GATE.slot():
            s503, h503, b503 = _http_request(
                f"{live_cpu_server}/api/predict",
                method="POST",
                data=raw_payload,
                headers={"Content-Type": "application/json"},
            )
            assert s503 == 503
            assert h503.get("Retry-After") is not None
            assert json.loads(b503)["error"]["code"] == "SERVER_BUSY"
    finally:
        if orig_rate is None:
            os.environ.pop("RATE_LIMIT_PER_MIN", None)
        else:
            os.environ["RATE_LIMIT_PER_MIN"] = orig_rate
        if orig_q is None:
            os.environ.pop("INFERENCE_QUEUE_TIMEOUT_SEC", None)
        else:
            os.environ["INFERENCE_QUEUE_TIMEOUT_SEC"] = orig_q
        api_server.reload_security_config()
