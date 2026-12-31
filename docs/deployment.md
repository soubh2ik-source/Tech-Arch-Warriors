# Deployment Architecture & Operations Guide (`PulmoAI V2`)

This guide describes how to deploy the **PulmoAI V2** Python backend to a public CPU host so the live frontend (`<YOUR-FRONTEND-URL>`) works without anyone running a local server.

> **Status (2026-12-31):** **PREPARE-ONLY MODE.** Nothing has been pushed or provisioned yet. The host choice and limits below are **provisional — re-verify before deploying**.

## 1. Architecture

```text
User Browser
  │
  ├── (1) Static UI & assets ──────────────► Public frontend host (<YOUR-FRONTEND-URL>)
  │
  └── (2) Direct HTTPS calls when            Provisional: Hugging Face Spaces (Docker SDK, CPU basic)
          NEXT_PUBLIC_API_BASE_URL is set ──►  (or Google Cloud Run — same Dockerfile)
          /api/health, /api/validate,           • Python 3.11-slim, non-root UID 1000
          /api/predict, /api/explain            • CPU-only PyTorch, HF cache baked offline
                                                • In-memory only (zero scan storage/logging)
```

**Why the browser calls the backend directly (bypassing frontend serverless proxy routes):**
- Official **Vercel** limits (verified `2026-12-31` — **re-verify before deploying**): Serverless Functions cap buffered request/response bodies at **`4.5 MB`** across all plans (`413: FUNCTION_PAYLOAD_TOO_LARGE`). Base64 JSON wraps a `3.4 MB` CT PNG past `4.5 MB`.
- Hobby plan max duration with Fluid Compute (verified `2026-12-31` — **re-verify before deploying**): **`300 s`**.
- When `NEXT_PUBLIC_API_BASE_URL` is **unset** (local dev), the frontend falls back to `/api/*` Next.js proxy routes exactly as before.

## 2. Provisional Host Limits (Checked `2026-12-31` — re-verify before deploying)

| Setting | Hugging Face Spaces (`CPU basic`, Docker SDK) — *Primary* | Google Cloud Run — *Alternative* |
| :--- | :--- | :--- |
| **Compute / RAM** | `2 vCPU`, **`16 GB RAM`** | Always Free: `2M` req/mo, `180k` vCPU-s, `360k` GiB-s; `1 vCPU` up to `4 GiB` / `2 vCPU` up to `8 GiB` |
| **Sleep / Timeout** | Sleeps after **`48 h`** of inactivity | Scales to `0`; max HTTP timeout `60 min` (default `5 min`) |
| **Disk / Request Limits** | `50 GB` ephemeral disk; Git rejects non-LFS files **`> 10 MB`** | `32 MiB` buffered HTTP request body |
| **Port / User** | Default **`7860`** (`app_port: 7860`), non-root **`UID 1000`** required | Reads `PORT` env var |
| **Card Required?** | **No** | **Yes** (billing account) |

Sources:
- Hugging Face Spaces Documentation (*Spaces Overview*, *Docker Spaces*, *Spaces Storage*, accessed `2026-12-31`).
- Vercel Documentation (*Functions Limits & Fluid Compute Duration*, accessed `2026-12-31`).
- Google Cloud Run Documentation (*Pricing, Limits & Runtime Contract*, accessed `2026-12-31`).

## 3. Measured CPU Performance & Memory (`reports/deploy_load_test.json`)

Measured locally on **`2` CPU threads** with `PULMOAI_DEVICE=cpu`, `HF_HUB_OFFLINE=1`, and `TRANSFORMERS_OFFLINE=1` (no GPU, no internet):

| Metric | Measured Value |
| :--- | :--- |
| **Model load + warm-up** | **`16.33 s`** (before `ready: true`) |
| **Idle RAM (after warm-up)** | **`1,274.4 MiB`** (`~1.24 GiB`) |
| **RAM after `/api/predict` (5-view TTA)** | **`1,277.1 MiB`** |
| **RAM after `/api/explain` (Grad-CAM)** | **`1,361.3 MiB`** (`peak 1,467.6 MiB` / `~1.43 GiB`) |
| **Sequential `/api/predict` (`5` views, `8` reqs, `0` errors)** | **`p50 = 2,526.3 ms`**, **`p95 = 2,860.4 ms`** |
| **4-client burst (`MAX_CONCURRENT_INFERENCE=1`)** | **`4/4` HTTP `200`**, `p50 = 6,186.2 ms`, `p95 = 9,648.9 ms` |
| **Single `/api/explain` (CPU)** | **`3,634.7 ms`** (`200 OK`) |
| **CPU-vs-GPU parity (`5` views)** | `4/4` class match, max prob delta **`0.000033`**, max gatekeeper cosine delta **`0.000200`** |

**Optional TTA views trade-off (CPU, measured):**
- `PULMOAI_TTA_VIEWS=1`: `p50 = 505.7 ms`, `4/4` class match, max prob delta vs GPU 5-view `0.004581`.
- `PULMOAI_TTA_VIEWS=3`: `p50 = 1,398.3 ms`, `4/4` class match, max prob delta vs GPU 5-view `0.003661`.
- `PULMOAI_TTA_VIEWS=5` *(default)*: `p50 = 2,336.2 ms`, `4/4` class match, max prob delta vs GPU 5-view `0.000033`.

*(Local Windows CPU speeds may differ slightly from hosted Xeon/EPYC vCPUs; re-check live latency after deploying.)*

## 4. Environment Variables

### Backend (`backend/.env.example`)
| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `PULMOAI_ENV` | `development` (`production` in Docker) | Disables wildcard CORS fallback when `production` |
| `HOST` | `0.0.0.0` | Bind address |
| `PORT` | `8001` (`7860` in Docker) | HTTP port |
| `ALLOWED_ORIGINS` | local dev defaults (`""` in prod) | Exact comma-separated CORS origins (no `*`) |
| `PULMOAI_DEVICE` | `auto` (`cpu` in Docker) | `auto \| cpu \| cuda` |
| `PULMOAI_CPU_THREADS` | `0` (`2` in Docker) | PyTorch CPU thread cap |
| `PULMOAI_TTA_VIEWS` | `5` | Optional TTA view count (`1 \| 3 \| 5`) |
| `MAX_UPLOAD_BYTES` | `10485760` (`10 MB`) | Pre-read JSON upload cap (`413`) |
| `MAX_IMAGE_PIXELS` | `16000000` (`16 MP`) | Header-only decompression-bomb guard (`422`) |
| `RATE_LIMIT_PER_MIN` | `20` | Per-IP sliding-window limit (`429` + `Retry-After`) |
| `TRUSTED_PROXY_HOPS` | `1` | Hops peeled from right of `X-Forwarded-For` |
| `MAX_CONCURRENT_INFERENCE` | `1` | Bounded inference semaphore (`503` when full) |
| `INFERENCE_QUEUE_TIMEOUT_SEC` | `10` | Queue wait before returning `503` |
| `REQUEST_TIMEOUT_SEC` | `60` | Socket read timeout |
| `BENIGN_CHECK_MODE` | `auto` | `auto` (resolves to `off`) \| `off` \| `demo` |
| `HF_HOME` / `HF_HUB_OFFLINE` / `TRANSFORMERS_OFFLINE` | baked in Docker | Forces offline cache lookup at runtime |

### Frontend (`frontend/.env.example`)
| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `NEXT_PUBLIC_API_BASE_URL` | unset | Public backend origin (`https://<YOUR-BACKEND-URL>`); unset keeps `/api/*` proxies |
| `PYTHON_API_URL` | unset | Optional server-side proxy target used only when `NEXT_PUBLIC_API_BASE_URL` is unset |

## 5. Security & Privacy Notes
- **Public frontend limitation:** No API key placed in browser JavaScript can be kept secret. Protection relies on **strict CORS allowlist**, **upload size / pixel-bomb caps**, **per-IP rate limits (`429`)**, **bounded concurrency (`503`)**, **generic error bodies**, **security headers**, and **non-root `UID 1000` execution**.
- **Privacy:** Uploaded CT images are decoded and analyzed strictly in memory (`io.BytesIO`). Nothing is written to disk, stored in a database, or logged. Request bodies and image bytes are never printed in server logs.
- **UI notice:** Users are plainly warned not to upload scans showing personal names or identifiers.

## 6. Readiness Gate, Smoke Route Manifest & Version Lock

### Re-runnable Readiness Gate (`scripts/predeploy_check.py`)
Run one command anytime before deploying (or after merging new features):

```bash
python scripts/predeploy_check.py
```

It runs locally (never pushes or contacts any cloud host) and writes **`reports/predeploy_report.md`** with `PASS`, `SKIP`, or `FAIL`, the UTC timestamp, and the current git commit:
1. Secret, personal-path, and hardcoded-domain scan.
2. Offline CPU hardening & golden regression suite (`tests/test_deploy_hardening.py`).
3. CPU-vs-GPU parity check (automatically skipped when no CUDA GPU is available).
4. Live offline smoke test reading routes from `deploy/smoke_routes.json`.
5. Short CPU load check (`2` sequential `/api/predict` calls + RSS snapshot).
6. Docker build & container smoke test (automatically skipped if the Docker daemon is not running).
7. Frontend build both **without** and **with** `NEXT_PUBLIC_API_BASE_URL=https://<YOUR-BACKEND-URL>`.

### Route Manifest (`deploy/smoke_routes.json`)
Smoke checks are data-driven so future features can register endpoints without editing test code. `deploy/smoke_routes.json` is currently seeded with `/api/health`, `/api/validate`, and `/api/predict`. To add a route (for example `/api/explain`), append an entry matching the same schema:

```json
{
  "name": "explain_normal",
  "method": "POST",
  "path": "/api/explain",
  "body": { "sample_id": "sample_normal" },
  "expect_status": 200,
  "expect_json_keys": ["heatmap_png_b64", "method"]
}
```

### Version Lock (`backend/requirements-deploy.lock`)
- `backend/Dockerfile` installs pinned CPU-safe packages from `backend/requirements-deploy.txt`.
- `backend/requirements-deploy.lock` records the exact installed versions from the local Windows Python `3.14` verified environment (including `torch==2.13.0+cu126`). On deploy day, regenerate it inside the built Linux Python `3.11` CPU container:

```bash
docker run --rm pulmoai-backend:cpu pip freeze > backend/requirements-deploy.lock
```

## 7. Future Work (Out of Scope)
- **ONNX Runtime / INT8 dynamic quantization:** Exporting ConvNeXt-Tiny, Swin-Tiny, and DINOv2-Small could reduce CPU latency by ~`1.5x–2.5x` and RAM by ~`2x–3x` after re-validating zero-leakage parity.

## 8. Demo-Day Checklist
1. Open `https://<YOUR-BACKEND-URL>/api/health` **5 minutes before your demo** to wake the host from sleep.
2. Confirm `"ready": true` and `"device": "cpu"`.
3. Open `https://<YOUR-FRONTEND-URL>` and run **one sample CT scan** end-to-end (check Prediction + Highlight Map).
4. Keep your local server (`python -u backend/api_server.py` + `npm run dev`) as a fallback in case conference Wi-Fi or free-tier traffic throttles the host.

## 9. Troubleshooting
- **CORS error in browser console:** Ensure `ALLOWED_ORIGINS` on the backend matches `https://<YOUR-FRONTEND-URL>` exactly (including `https://`, **no trailing slash**).
- **HTTP `503` on first load:** The backend is still warming up (`~16 s` + Space boot time); wait for `/api/health` to report `"ready": true`.
- **HTTP `429`:** Per-IP limit (`RATE_LIMIT_PER_MIN`, default `20/min`) tripped — check `Retry-After` header or raise slightly for a live workshop demo.
- **HTTP `413`:** Base64-wrapped JSON exceeded `MAX_UPLOAD_BYTES` (`10 MB`); resize the PNG/JPG under ~`7 MB` raw.
- **Container image build failure:** Make sure Docker Desktop is running locally and check `backend/Dockerfile` (`python:3.11-slim` + CPU PyTorch wheel index).
