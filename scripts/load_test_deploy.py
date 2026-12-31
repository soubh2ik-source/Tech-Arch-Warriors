"""
CPU load, latency, peak RSS memory, and TTA-view trade-off benchmark.
Saves measured results to reports/deploy_load_test.json (no guesses).

Run:
    python scripts/load_test_deploy.py
"""

import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import sys
import threading
import time
import urllib.error
import urllib.request

import numpy as np

os.environ["PULMOAI_DEVICE"] = "cpu"
os.environ["PULMOAI_CPU_THREADS"] = os.environ.get("PULMOAI_CPU_THREADS", "2")
os.environ["PULMOAI_ENV"] = "production"
os.environ["ALLOWED_ORIGINS"] = "http://localhost:3000"
os.environ["RATE_LIMIT_PER_MIN"] = "0"
os.environ["MAX_CONCURRENT_INFERENCE"] = "1"
os.environ["INFERENCE_QUEUE_TIMEOUT_SEC"] = "30"
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
from backend import api_server  # noqa: E402

SAMPLES_DIR = REPO_ROOT / "frontend" / "public" / "samples"
GOLDEN_PATH = REPO_ROOT / "tests" / "fixtures" / "golden_deploy_gpu.json"
OUT_PATH = REPO_ROOT / "reports" / "deploy_load_test.json"


def get_rss_mb() -> float:
    """Returns current process RSS memory in MiB (Windows ctypes or /proc/self/status)."""
    if sys.platform == "win32":
        class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]
        pmc = PROCESS_MEMORY_COUNTERS()
        pmc.cb = ctypes.sizeof(pmc)
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESS_MEMORY_COUNTERS), wintypes.DWORD]
        psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
        if psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb):
            return round(pmc.WorkingSetSize / (1024 * 1024), 1)
    try:
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                kb = int(line.split()[1])
                return round(kb / 1024.0, 1)
    except Exception:
        pass
    return -1.0


def post_json(url: str, payload: bytes, timeout: int = 90):
    t0 = time.perf_counter()
    req = urllib.request.Request(
        url, data=payload, method="POST", headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            return resp.status, (time.perf_counter() - t0) * 1000.0, body
    except urllib.error.HTTPError as err:
        return err.code, (time.perf_counter() - t0) * 1000.0, None
    except Exception:
        return 0, (time.perf_counter() - t0) * 1000.0, None


def main():
    t_start = time.perf_counter()
    api_server.reload_security_config()
    api_server.init_models()
    startup_s = round(time.perf_counter() - t_start, 2)
    idle_rss_mb = get_rss_mb()

    httpd = api_server.PulmoThreadingServer(("127.0.0.1", 0), api_server.MedicalApiHandler)
    port = httpd.server_address[1]
    base = f"http://127.0.0.1:{port}"
    thr = threading.Thread(target=httpd.serve_forever, daemon=True)
    thr.start()

    sample_files = [
        ("sample_adeno", "adenocarcinoma.png"),
        ("sample_large", "large_cell.png"),
        ("sample_normal", "normal_lung.png"),
        ("sample_squamous", "squamous_cell.png"),
    ]
    payloads = {}
    for sid, fname in sample_files:
        raw = (SAMPLES_DIR / fname).read_bytes()
        payloads[sid] = json.dumps({
            "image_data": f"data:image/png;base64,{base64.b64encode(raw).decode('ascii')}",
            "sample_id": sid,
        }).encode("utf-8")

    golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))

    # 1. Sequential CPU benchmark (default 5-view TTA, 8 requests = 2 per sample)
    seq_lat_ms = []
    seq_errors = 0
    peak_rss_mb = idle_rss_mb
    for _ in range(2):
        for sid, _ in sample_files:
            st, dt, _ = post_json(f"{base}/api/predict", payloads[sid])
            peak_rss_mb = max(peak_rss_mb, get_rss_mb())
            if st == 200:
                seq_lat_ms.append(dt)
            else:
                seq_errors += 1

    # 2. Concurrent burst test (4 simultaneous requests against MAX_CONCURRENT_INFERENCE=1)
    conc_lat_ms = []
    conc_statuses = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        futs = [pool.submit(post_json, f"{base}/api/predict", payloads[sid]) for sid, _ in sample_files]
        for fut in as_completed(futs):
            st, dt, _ = fut.result()
            peak_rss_mb = max(peak_rss_mb, get_rss_mb())
            conc_statuses[str(st)] = conc_statuses.get(str(st), 0) + 1
            if st == 200:
                conc_lat_ms.append(dt)

    # 3. TTA views trade-off (1 vs 3 vs 5 views directly on CPU engine)
    tta_results = {}
    for n_views in (1, 3, 5):
        api_server.V2_ENGINE.tta_views = n_views
        lats = []
        max_delta = 0.0
        class_matches = 0
        for sid, fname in sample_files:
            raw = (SAMPLES_DIR / fname).read_bytes()
            t0 = time.perf_counter()
            out = api_server.V2_ENGINE.predict(raw, use_tta=True)
            lats.append((time.perf_counter() - t0) * 1000.0)
            exp = golden["samples"][sid]["predict"]
            pred_cls = api_server.CLASSES[int(np.argmax(out["probabilities"]))]
            if pred_cls == exp["prediction"]:
                class_matches += 1
            for i, cls in enumerate(api_server.CLASSES):
                max_delta = max(max_delta, abs(float(out["probabilities"][i]) - float(exp["probabilities"][cls])))
        tta_results[f"{n_views}_views"] = {
            "p50_ms": round(float(np.percentile(lats, 50)), 1),
            "p95_ms": round(float(np.percentile(lats, 95)), 1),
            "class_matches_vs_gpu_5v": f"{class_matches}/{len(sample_files)}",
            "max_prob_delta_vs_gpu_5v": round(max_delta, 6),
        }

    # 4. Single /api/explain latency on CPU (default method)
    raw_adeno = (SAMPLES_DIR / "adenocarcinoma.png").read_bytes()
    ex_payload = json.dumps({
        "image_data": f"data:image/png;base64,{base64.b64encode(raw_adeno).decode('ascii')}",
        "target": "auto",
    }).encode("utf-8")
    ex_status, ex_ms, _ = post_json(f"{base}/api/explain", ex_payload, timeout=120)
    peak_rss_mb = max(peak_rss_mb, get_rss_mb())

    httpd.shutdown()
    httpd.server_close()
    thr.join(timeout=5)

    report = {
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "device": "cpu",
        "cpu_threads": int(os.environ["PULMOAI_CPU_THREADS"]),
        "offline_mode": True,
        "startup_warmup_s": startup_s,
        "idle_rss_mb": idle_rss_mb,
        "peak_rss_mb": peak_rss_mb,
        "sequential_5view_predict": {
            "requests": len(seq_lat_ms) + seq_errors,
            "errors": seq_errors,
            "p50_ms": round(float(np.percentile(seq_lat_ms, 50)), 1) if seq_lat_ms else None,
            "p95_ms": round(float(np.percentile(seq_lat_ms, 95)), 1) if seq_lat_ms else None,
            "min_ms": round(float(min(seq_lat_ms)), 1) if seq_lat_ms else None,
            "max_ms": round(float(max(seq_lat_ms)), 1) if seq_lat_ms else None,
        },
        "concurrent_burst_4_clients": {
            "max_concurrent_inference": 1,
            "statuses": conc_statuses,
            "p50_ms_200_only": round(float(np.percentile(conc_lat_ms, 50)), 1) if conc_lat_ms else None,
            "p95_ms_200_only": round(float(np.percentile(conc_lat_ms, 95)), 1) if conc_lat_ms else None,
        },
        "explain_single_cpu": {
            "status": ex_status,
            "latency_ms": round(ex_ms, 1),
        },
        "tta_views_tradeoff_cpu": tta_results,
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
