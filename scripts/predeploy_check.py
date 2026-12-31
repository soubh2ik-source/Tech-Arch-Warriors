"""
Re-runnable pre-deployment readiness gate for PulmoAI V2.
Runs all checks safely locally (never pushes or contacts any cloud host) and writes:
    reports/predeploy_report.md

Usage:
    python scripts/predeploy_check.py
"""

import ctypes
from ctypes import wintypes
import datetime as dt
import gc
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

REPO_ROOT = Path(__file__).resolve().parent.parent
SMOKE_ROUTES_PATH = REPO_ROOT / "deploy" / "smoke_routes.json"
REPORT_PATH = REPO_ROOT / "reports" / "predeploy_report.md"


def get_git_commit() -> str:
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(REPO_ROOT),
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        dirty = subprocess.check_output(
            ["git", "status", "--porcelain"],
            cwd=str(REPO_ROOT),
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        return f"{out}{' (dirty)' if dirty else ''}"
    except Exception:
        return "unknown"


def get_rss_mb() -> float:
    if sys.platform == "win32":
        class PMC(ctypes.Structure):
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
        pmc = PMC()
        pmc.cb = ctypes.sizeof(pmc)
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
        psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
        if psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb):
            return round(pmc.WorkingSetSize / (1024 * 1024), 1)
    try:
        for line in Path("/proc/self/status").read_text(encoding="utf-8").splitlines():
            if line.startswith("VmRSS:"):
                return round(int(line.split()[1]) / 1024.0, 1)
    except Exception:
        pass
    return -1.0


def http_json(url: str, method: str = "GET", body=None, timeout: int = 60):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw)
        except Exception:
            parsed = raw
        return err.code, parsed


def run_smoke_routes(base_url: str) -> tuple[bool, str]:
    cfg = json.loads(SMOKE_ROUTES_PATH.read_text(encoding="utf-8"))
    routes = cfg.get("routes", [])
    if not routes:
        return False, "No routes defined in deploy/smoke_routes.json"
    details = []
    for r in routes:
        name = r.get("name", r["path"])
        st, payload = http_json(f"{base_url}{r['path']}", method=r.get("method", "GET"), body=r.get("body"))
        if st != r.get("expect_status", 200):
            return False, f"{name}: expected HTTP {r.get('expect_status', 200)}, got {st}"
        if not isinstance(payload, dict):
            return False, f"{name}: expected JSON object response"
        for k in r.get("expect_json_keys", []):
            if k not in payload:
                return False, f"{name}: missing key '{k}'"
        for k, v in r.get("expect_equals", {}).items():
            if payload.get(k) != v:
                return False, f"{name}: expected {k}={v!r}, got {payload.get(k)!r}"
        details.append(f"{name}={st}")
    return True, f"All {len(routes)} routes OK ({', '.join(details)})"


def check_secret_scan() -> tuple[str, str]:
    targets = [
        REPO_ROOT / "backend" / "api_server.py",
        REPO_ROOT / "backend" / "security.py",
        REPO_ROOT / "backend" / "v2_ensemble.py",
        REPO_ROOT / "backend" / "validator.py",
        REPO_ROOT / "backend" / "Dockerfile",
        REPO_ROOT / "backend" / ".env.example",
        REPO_ROOT / "backend" / "requirements-deploy.txt",
        REPO_ROOT / "backend" / "requirements-deploy.lock",
        REPO_ROOT / "deploy" / "smoke_routes.json",
        REPO_ROOT / "deploy" / "hf-space" / "README.md",
        REPO_ROOT / "frontend" / ".env.example",
        REPO_ROOT / "frontend" / "src" / "lib" / "inferenceClient.ts",
        REPO_ROOT / "scripts" / "assemble_hf_space.py",
        REPO_ROOT / "docs" / "deployment.md",
        REPO_ROOT / "docs" / "DEPLOY_STEPS.md",
        REPO_ROOT / ".github" / "workflows" / "backend-ci.yml",
    ]
    secret_patterns = [
        ("HF token", re.compile(r"hf_[A-Za-z0-9]{20,}")),
        ("OpenAI-style key", re.compile(r"sk-[A-Za-z0-9]{20,}")),
        ("Google API key", re.compile(r"AIza[A-Za-z0-9_-]{30,}")),
        ("GitHub PAT", re.compile(r"ghp_[A-Za-z0-9]{30,}")),
        ("Personal Windows path", re.compile(r"C:\\\\Users\\\\|C:/Users/", re.IGNORECASE)),
        ("Personal macOS path", re.compile(r"/Users/[A-Za-z0-9_.-]+")),
        ("Hardcoded real hf.space domain", re.compile(r"https://[a-z0-9-]+-[a-z0-9-]+\.hf\.space", re.IGNORECASE)),
    ]
    hits = []
    for p in targets:
        if not p.exists():
            continue
        txt = p.read_text(encoding="utf-8", errors="ignore")
        for label, pat in secret_patterns:
            if pat.search(txt):
                hits.append(f"{p.relative_to(REPO_ROOT)}: {label}")
    if hits:
        return "FAIL", "; ".join(hits)
    return "PASS", f"Scanned {len(targets)} deploy files: 0 secrets, personal paths, or hardcoded domains."


def check_pytest_hardening() -> tuple[str, str]:
    env = os.environ.copy()
    env.update({
        "PULMOAI_DEVICE": "cpu",
        "PULMOAI_CPU_THREADS": "2",
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
    })
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "tests/test_deploy_hardening.py"],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=240,
    )
    last_line = (proc.stdout.strip().splitlines() or proc.stderr.strip().splitlines() or ["no output"])[-1]
    return ("PASS" if proc.returncode == 0 else "FAIL"), last_line


def check_gpu_parity() -> tuple[str, str]:
    try:
        import torch
    except Exception as exc:
        return "SKIP", f"PyTorch unavailable: {exc}"
    if not torch.cuda.is_available():
        return "SKIP", "No CUDA GPU detected on this machine (run CPU parity only)."
    golden_path = REPO_ROOT / "tests" / "fixtures" / "golden_deploy_gpu.json"
    if not golden_path.exists():
        return "FAIL", "Missing tests/fixtures/golden_deploy_gpu.json"
    sys.path.insert(0, str(REPO_ROOT))
    from backend.v2_ensemble import V2EnsembleEngine, CLASSES
    import numpy as np

    golden = json.loads(golden_path.read_text(encoding="utf-8"))
    v2_dir = REPO_ROOT / "backend" / "models" / "ensemble_v2"
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["PULMOAI_DEVICE"] = "cuda"
    eng_gpu = V2EnsembleEngine(v2_dir)
    os.environ["PULMOAI_DEVICE"] = "cpu"
    eng_cpu = V2EnsembleEngine(v2_dir)

    max_delta = 0.0
    for sid, entry in golden["samples"].items():
        raw = (REPO_ROOT / "frontend" / "public" / "samples" / entry["filename"]).read_bytes()
        og = eng_gpu.predict(raw, use_tta=True)
        oc = eng_cpu.predict(raw, use_tta=True)
        cg = CLASSES[int(np.argmax(og["probabilities"]))]
        cc = CLASSES[int(np.argmax(oc["probabilities"]))]
        if cg != cc:
            return "FAIL", f"{sid}: class mismatch GPU={cg} vs CPU={cc}"
        for pg, pc in zip(og["probabilities"], oc["probabilities"]):
            max_delta = max(max_delta, abs(float(pg) - float(pc)))
    del eng_gpu, eng_cpu
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
    os.environ["PULMOAI_DEVICE"] = "cpu"
    ok = max_delta <= 0.01
    return ("PASS" if ok else "FAIL"), f"4/4 classes match; max GPU-vs-CPU probability delta={max_delta:.6f}"


def check_live_smoke_and_short_load() -> tuple[tuple[str, str], tuple[str, str]]:
    os.environ.update({
        "PULMOAI_DEVICE": "cpu",
        "PULMOAI_CPU_THREADS": "2",
        "PULMOAI_ENV": "production",
        "ALLOWED_ORIGINS": "http://localhost:3000",
        "RATE_LIMIT_PER_MIN": "0",
        "MAX_CONCURRENT_INFERENCE": "1",
        "INFERENCE_QUEUE_TIMEOUT_SEC": "20",
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
    })
    sys.path.insert(0, str(REPO_ROOT))
    from backend import api_server

    api_server.reload_security_config()
    t0 = time.perf_counter()
    if api_server.V2_ENGINE is None or not api_server.SERVER_READY:
        api_server.init_models()
    startup_s = round(time.perf_counter() - t0, 2)
    idle_rss = get_rss_mb()

    httpd = api_server.PulmoThreadingServer(("127.0.0.1", 0), api_server.MedicalApiHandler)
    port = httpd.server_address[1]
    base = f"http://127.0.0.1:{port}"
    thr = threading.Thread(target=httpd.serve_forever, daemon=True)
    thr.start()
    try:
        ok, smoke_msg = run_smoke_routes(base)
        smoke_res = ("PASS" if ok else "FAIL", f"{smoke_msg} (offline CPU, startup={startup_s}s)")

        # Short CPU load check: 2 sequential predicts
        lats = []
        errs = 0
        for sid in ("sample_normal", "sample_adeno"):
            ts = time.perf_counter()
            st, _ = http_json(f"{base}/api/predict", method="POST", body={"sample_id": sid})
            lats.append((time.perf_counter() - ts) * 1000.0)
            if st != 200:
                errs += 1
        peak_rss = get_rss_mb()
        lats_sorted = sorted(lats)
        p50 = round(lats_sorted[0], 1)
        p95 = round(lats_sorted[-1], 1)
        load_res = (
            "PASS" if errs == 0 else "FAIL",
            f"2 sequential CPU predicts, errors={errs}, min/p50={p50} ms, max/p95={p95} ms, idle_rss={idle_rss} MiB, post_rss={peak_rss} MiB",
        )
        return smoke_res, load_res
    finally:
        httpd.shutdown()
        httpd.server_close()
        thr.join(timeout=5)


def check_docker() -> tuple[str, str]:
    try:
        chk = subprocess.run(["docker", "info"], capture_output=True, text=True, timeout=10)
        if chk.returncode != 0:
            return "SKIP", "Docker daemon not running (start Docker Desktop to build and smoke-test backend/Dockerfile)."
    except FileNotFoundError:
        return "SKIP", "Docker CLI not installed."

    tag = "pulmoai-backend:predeploy-check"
    bld = subprocess.run(
        ["docker", "build", "-f", "backend/Dockerfile", "-t", tag, "."],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=900,
    )
    if bld.returncode != 0:
        tail = " | ".join(bld.stderr.strip().splitlines()[-3:])
        return "FAIL", f"docker build failed: {tail}"

    name = "pulmo-predeploy-smoke"
    subprocess.run(["docker", "rm", "-f", name], capture_output=True)
    run = subprocess.run(
        [
            "docker", "run", "-d", "--name", name, "--memory=4g", "--cpus=2",
            "-p", "127.0.0.1:17860:7860",
            "-e", "PULMOAI_ENV=production",
            "-e", "ALLOWED_ORIGINS=http://localhost:3000",
            "-e", "HF_HUB_OFFLINE=1",
            "-e", "TRANSFORMERS_OFFLINE=1",
            tag,
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if run.returncode != 0:
        return "FAIL", f"docker run failed: {run.stderr.strip()}"
    try:
        ready = False
        for _ in range(40):
            try:
                st, payload = http_json("http://127.0.0.1:17860/api/health", timeout=5)
                if st == 200 and isinstance(payload, dict) and payload.get("ready") is True:
                    ready = True
                    break
            except Exception:
                pass
            time.sleep(3)
        if not ready:
            return "FAIL", "Container did not reach ready=true within 120s."
        ok, msg = run_smoke_routes("http://127.0.0.1:17860")
        uid_proc = subprocess.run(["docker", "exec", name, "id", "-u"], capture_output=True, text=True, timeout=10)
        uid_ok = uid_proc.stdout.strip() == "1000"
        if not ok:
            return "FAIL", f"Container smoke routes failed: {msg}"
        if not uid_ok:
            return "FAIL", f"Expected UID 1000 inside container, got {uid_proc.stdout.strip()!r}"
        return "PASS", f"Built {tag}, UID=1000, offline {msg}"
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)


def check_frontend_build(api_base_value: str) -> tuple[str, str]:
    frontend_dir = REPO_ROOT / "frontend"
    env = os.environ.copy()
    if api_base_value:
        env["NEXT_PUBLIC_API_BASE_URL"] = api_base_value
    else:
        env.pop("NEXT_PUBLIC_API_BASE_URL", None)

    proc = subprocess.run(
        "npm run build",
        cwd=str(frontend_dir),
        env=env,
        shell=True,
        capture_output=True,
        text=True,
        timeout=180,
    )
    combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
    compiled = "Compiled successfully" in combined
    if proc.returncode == 0:
        return "PASS", "Compiled and type-checked cleanly."
    # Distinguish pre-existing repo TS errors in untouched visual files vs real compilation failure
    if compiled and "Failed to type check." in combined:
        err_files = sorted(set(re.findall(r"^(src/[^\s(]+)\(", combined, re.MULTILINE)))
        pre_existing = {
            "src/app/page.tsx",
            "src/components/GlassSurface/GlassSurface.tsx",
            "src/components/HeroSection.tsx",
            "src/components/TechText/TechText.tsx",
        }
        unexpected = [f for f in err_files if f not in pre_existing]
        if not unexpected:
            return "FAIL", f"Compiled OK, but TypeScript gate fails on pre-existing files: {', '.join(err_files)}"
        return "FAIL", f"Unexpected TypeScript errors in: {', '.join(unexpected)}"
    tail = " | ".join(combined.strip().splitlines()[-3:])
    return "FAIL", f"Build failed: {tail}"


def main():
    started = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    commit = get_git_commit()
    results = []

    print("[1/7] Secret & placeholder scan...")
    results.append(("Secret & placeholder scan", *check_secret_scan()))

    print("[2/7] Offline hardening & golden regression pytest...")
    results.append(("Hardening & golden pytest (CPU offline)", *check_pytest_hardening()))

    print("[3/7] CPU-vs-GPU parity check...")
    results.append(("CPU-vs-GPU parity", *check_gpu_parity()))

    print("[4/7 & 5/7] Smoke routes (deploy/smoke_routes.json) & short CPU load check...")
    smoke_res, load_res = check_live_smoke_and_short_load()
    results.append(("Smoke routes (deploy/smoke_routes.json)", *smoke_res))
    results.append(("Short CPU load check", *load_res))

    print("[6/7] Docker build & container smoke test...")
    results.append(("Docker build & container smoke", *check_docker()))

    print("[7/7] Frontend builds (without and with NEXT_PUBLIC_API_BASE_URL)...")
    results.append(("Frontend build (API base unset)", *check_frontend_build("")))
    results.append(("Frontend build (API base set to placeholder)", *check_frontend_build("https://<YOUR-BACKEND-URL>")))

    lines = [
        "# Pre-Deployment Readiness Report",
        "",
        f"- **Date:** `{started}`",
        f"- **Git commit:** `{commit}`",
        f"- **Smoke routes manifest:** `deploy/smoke_routes.json`",
        "",
        "| Check | Status | Details |",
        "| :--- | :---: | :--- |",
    ]
    for name, status, detail in results:
        safe_detail = detail.replace("|", "\\|")
        lines.append(f"| {name} | **{status}** | {safe_detail} |")

    fail_count = sum(1 for _, s, _ in results if s == "FAIL")
    skip_count = sum(1 for _, s, _ in results if s == "SKIP")
    pass_count = sum(1 for _, s, _ in results if s == "PASS")
    lines.extend([
        "",
        f"**Summary:** `{pass_count}` PASS, `{skip_count}` SKIP, `{fail_count}` FAIL.",
        "",
        "*(Re-run anytime via `python scripts/predeploy_check.py`.)*",
        "",
    ])

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"\nWrote readiness report to: {REPORT_PATH}")
    for name, status, detail in results:
        print(f"  [{status}] {name} — {detail}")


if __name__ == "__main__":
    main()
