# Phase 0 Recon: Public Backend Deployment

**Branch:** `feature/public-backend-deploy` (from `main` @ `931d69e`)  
**Date verified:** `2026-12-31`  
**Local runtime inspected:** Python `3.14` (`torch 2.13.0+cu126`, CUDA RTX 3050 active, `transformers 5.13.0`, `cv2 5.0.0`, `pillow 11.3.0`, `numpy 2.4.6`, `scipy 1.18.0`).  
**Docker status:** `docker.exe` (`Docker version 29.6.2, build dfc4efb`) is installed, but the Docker Desktop Linux engine daemon is **not running** (`npipe:////./pipe/dockerDesktopLinuxEngine` not found). Container build & smoke tests must therefore be statically validated and listed for manual execution after starting Docker Desktop; live backend hardening & CPU inference will be verified in a real CPU-only process (`PULMOAI_DEVICE=cpu`, `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`).

## 1. Backend Audit (`backend/api_server.py`, `backend/v2_ensemble.py`, `backend/validator.py`)
- **Server class:** Uses single-threaded `http.server.HTTPServer` (no `ThreadingHTTPServer`, no socket timeout, no graceful `SIGTERM` handler).
- **Routes:** `GET /api/health` (aliases `/health`, `/ping`, `/ready`, `/`), `GET /api/samples`, `POST /api/validate` (`/validate`), `POST /api/predict` (`/predict`), `POST /api/explain` (`/explain`), plus `HEAD` and `OPTIONS`.
- **Hugging Face Hub downloads (`backend/v2_ensemble.py`):**
  1. `MultiTaskCTModel.__init__` (lines 61–62): calls **`AutoConfig.from_pretrained(hf_id)`** AND **`AutoModel.from_pretrained(hf_id, config=cfg)`** for:
     - `facebook/convnext-tiny-224` (`convnext_tiny.pt`, `53.14 MiB`)
     - `microsoft/swin-tiny-patch4-window7-224` (`swin_tiny.pt`, `52.58 MiB`)
     - `facebook/dinov2-small` (`dinov2_small.pt`, `42.16 MiB`)
     *Finding:* Calling `AutoModel.from_pretrained(...)` for the 3 ensemble models downloads full pretrained weights even though every parameter is immediately overwritten by `model.load_state_dict(sd_fp32, strict=True)`. Switching those 3 models to `AutoModel.from_config(cfg)` keeps architecture/weights identical while needing only tiny `config.json` files.
  2. `V2EnsembleEngine._load_all` (line 223): calls **`AutoModel.from_pretrained("facebook/dinov2-small")`** for the frozen Tier 2 OOD gatekeeper. These pretrained weights **must** be baked into `HF_HOME` at Docker build time so runtime works with `HF_HUB_OFFLINE=1` and `TRANSFORMERS_OFFLINE=1`.
  3. `backend/api_server.py` line 180 has legacy dead TensorFlow download code (`stellar-merge/pulmovision-models`) that only runs when `backend/models/ensemble_v2/manifest.json` is missing.
- **Committed weights (`backend/models/ensemble_v2/`):** `convnext_tiny.pt` (`53.14 MiB`), `swin_tiny.pt` (`52.58 MiB`), `dinov2_small.pt` (`42.16 MiB`) = **`147.88 MiB`** total, plus `manifest.json`, `calibration.json`, `triage_config.json`, `benign_config.json`, `dinov2_frozen_centroid.npy`, `dinov2_frozen_stats.json`.
- **Device & dtype handling:** `self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")` (not configurable). Checkpoints are already safely cast to float32 (`v.float() if v.is_floating_point() else v`) before `load_state_dict`. `torch.amp.autocast("cuda", enabled=(self.device.type == "cuda"))` disables CUDA autocast on CPU. `inference_mode()` and CPU thread tuning are not yet set.
- **Legacy `backend/app.py`:** Gradio/FastAPI wrapper targeting old TF/Keras `DUAL_XCEPTION_MODEL` code (unused by `api_server.py`; leave untouched).
- **Security gaps in `api_server.py` today:**
  - `Access-Control-Allow-Origin: *` wildcard on every response.
  - Reads full `Content-Length` into memory with no max size check, no `Content-Type` check, and no malformed `Content-Length` guard.
  - No `Image.MAX_IMAGE_PIXELS` / decompression-bomb check prior to full decode in `validator.py` (`load_image_normalized` calls `Image.open(...).load()`).
  - No per-IP rate limiting, no concurrency cap/queue, no request timeout.
  - Returns raw `str(e)` on `400`/`500` errors (can leak filesystem paths or internal details).
  - No security response headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Cache-Control`).
  - `/api/health` lacks `ready`, `uptime_s`, `tta_views`, and config indicators.

## 2. Frontend API Proxy Audit
- `frontend/src/lib/inferenceClient.ts` calls relative `/api/predict`, `/api/validate`, `/api/explain`.
- `AppNavbar.tsx`, `Header.tsx`, and `ReportModal.tsx` call relative `/api/health`.
- `frontend/src/app/api/{health,validate,predict,explain}/route.ts` read `process.env.PYTHON_API_URL`, fall back to `127.0.0.1:8001`, `localhost:8001`, `127.0.0.1:8000`, `localhost:8000`, and hardcoded `https://stellar-merge-pulmovision-api.hf.space`.
- **Why direct browser → backend (`NEXT_PUBLIC_API_BASE_URL`) matters on Vercel:**
  - Official Vercel docs (verified `2026-12-31`): **4.5 MB max request & response body size** across all plans (`413: FUNCTION_PAYLOAD_TOO_LARGE`). Base64-encoded JSON adds ~33% overhead, so even a `3.4 MB` CT PNG hits Vercel's `4.5 MB` limit through a proxy.
  - Hobby plan max function duration with Fluid Compute (verified `2026-12-31`): **300 s** (`504: FUNCTION_INVOCATION_TIMEOUT`).

## 3. Provisional Host Limits Checked from Official Documentation (`2026-12-31` — re-verify before deploying)

| Host | Specs (Free / Low-Cost) | Sleep / Timeout | Storage / File Limits | Port / User | Card Required? |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Hugging Face Spaces (Docker SDK, `CPU basic`)** — *Chosen* | `2 vCPU`, **`16 GB RAM`** | Sleeps after **48 h** of inactivity | `50 GB` ephemeral disk; Git rejects non-LFS files **> 10 MB** (`.pt` weights use Git LFS) | **`7860`** (`app_port: 7860`), mandatory non-root **`UID 1000`** | **No** |
| **Google Cloud Run** — *Alternative* | Always Free: `2M` req/mo, `180k` vCPU-s, `360k` GiB-s, `1 GiB` NA egress; `1 vCPU` up to `4 GiB` / `2 vCPU` up to `8 GiB` | Scales to 0; HTTP timeout up to `60 min` (default `5 min`) | `32 MiB` HTTP buffered request size | Reads **`PORT`** env var | **Yes** (billing account) |

Sources:
- Hugging Face Spaces Docs — *Spaces Overview / Hardware & Storage / Docker Spaces* (`https://huggingface.co/docs/hub/spaces-overview`, `spaces-sdks-docker`, `spaces-storage`, accessed `2026-12-31`).
- Vercel Docs — *Functions Limits & Fluid Compute Duration* (accessed `2026-12-31`).
- Google Cloud Run Docs — *Pricing / Limits / Container Runtime Contract* (accessed `2026-12-31`).

## 4. Golden GPU Baseline (`tests/fixtures/golden_deploy_gpu.json`)
Recorded on `http://127.0.0.1:8001` (`cuda`, `3.0.0-v2-multitask`) **before any edits**:
- `sample_adeno`: `Adenocarcinoma`, `0.912938`, `483 ms`, `cos = 0.8828`
- `sample_large`: `Large Cell Carcinoma`, `0.934500`, `231 ms`, `cos = 0.8797`
- `sample_normal`: `Normal (Healthy Lung)`, `0.991769`, `218 ms`, `cos = 0.8649`
- `sample_squamous`: `Squamous Cell Carcinoma`, `0.916857`, `236 ms`, `cos = 0.9022`
