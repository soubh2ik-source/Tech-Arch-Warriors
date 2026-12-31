# Decisions Log: Public Backend Deployment (`feature/public-backend-deploy`)

## D1. Provisional Primary Host: Hugging Face Spaces (Docker SDK, free `CPU basic`)
- **Choice (provisional — re-verify before deploying; checked `2026-12-31`):** Hugging Face Spaces (`sdk: docker`, `CPU basic`: `2 vCPU`, `16 GB RAM`, `50 GB` ephemeral disk, sleeps after `48 h`, no credit card).
- **Alternative:** Google Cloud Run (also fully supported by the exact same `backend/Dockerfile` reading `PORT`).
- **Why HF Spaces:** Meets the `>= 4 GB RAM` requirement with generous headroom (`16 GB`) for 3 PyTorch models + Grad-CAM on CPU, requires no billing card, provides free public HTTPS, and aligns with the repo's existing HF references.

## D2. Keep `http.server`, Upgrade to `ThreadingHTTPServer` in Place
- **Choice:** Harden `backend/api_server.py` directly using Python stdlib (`ThreadingHTTPServer`, `signal`, `threading.Semaphore`, `collections.deque`) and a small `backend/security.py` module, rather than rewriting into FastAPI/uvicorn.
- **Why:** Zero new runtime framework dependencies, preserves every route, header, request format, and response payload identically, and keeps the diff small and auditable.

## D3. `AutoModel.from_config(cfg)` for the 3 Ensemble Models
- **Choice:** Instantiate `MultiTaskCTModel.backbone` via `AutoModel.from_config(cfg)` instead of `AutoModel.from_pretrained(hf_id, config=cfg)`.
- **Why:** All ensemble weights are immediately overwritten by `load_state_dict(sd_fp32, strict=True)` from `backend/models/ensemble_v2/*.pt`. Only the tiny `config.json` files are needed for the 3 ensemble models, while pretrained weights are only genuinely required for the frozen `facebook/dinov2-small` gatekeeper. This cuts build-time download size and startup memory with zero prediction change (verified by golden parity tests).

## D4. Bake Hugging Face Cache into Docker Image + Run Offline
- **Choice:** Pre-download the 3 `AutoConfig` JSONs and `facebook/dinov2-small` pretrained weights into `HF_HOME=/home/user/.cache/huggingface` during `docker build`, and set `HF_HUB_OFFLINE=1` + `TRANSFORMERS_OFFLINE=1` in the container runtime env.
- **Why:** Guarantees zero runtime network dependency, faster cold starts, and predictable builds.

## D5. Separate `backend/requirements-deploy.txt`
- **Choice:** Leave `backend/requirements.txt` untouched for local GPU dev. Create `backend/requirements-deploy.txt` with pinned versions excluding `torch` (installed separately in the Dockerfile from `https://download.pytorch.org/whl/cpu`) and using `opencv-python-headless`.
- **Why:** Avoids pulling multi-gigabyte CUDA wheels into the CPU container image while keeping local RTX 3050 CUDA development intact.

## D6. Device, CPU Threads, and Optional TTA Env Vars
- **Choice:** Add `PULMOAI_DEVICE=auto|cpu|cuda` (default `auto`), `PULMOAI_CPU_THREADS` (default `0` = PyTorch default, set to `2` in Dockerfile to match `2 vCPU`), and `PULMOAI_TTA_VIEWS` (default `5`, matching current behavior; accepts `1`, `3`, or `5`).
- **Why:** Preserves identical default predictions while enabling safe CPU benchmarking and future latency tuning.

## D7. Security & Public-Demo Protection Model
- **Limitation (honest):** Because the Next.js frontend is public, no API key placed in browser JS can be secret. Protection relies on:
  - Strict CORS allowlist (`ALLOWED_ORIGINS`, never `*` when configured or in production).
  - Pre-read upload size cap (`MAX_UPLOAD_BYTES`, default `10 MB`) + `Content-Type: application/json` check (`415`).
  - Header-only decompression-bomb guard (`MAX_IMAGE_PIXELS`, default `16_000_000`) before decoding full pixels.
  - Per-IP sliding-window rate limit (`RATE_LIMIT_PER_MIN`, default `20`, trusting `X-Forwarded-For` carefully using `TRUSTED_PROXY_HOPS`).
  - Bounded inference concurrency (`MAX_CONCURRENT_INFERENCE`, default `1`, queue wait `INFERENCE_QUEUE_TIMEOUT_SEC`, default `10`) returning `503` when busy to prevent OOM crashes.
  - Generic error bodies (no stack traces or paths), security headers, request timeouts, SIGTERM graceful shutdown, non-root `UID 1000`.

## D8. Direct Browser → Backend via `NEXT_PUBLIC_API_BASE_URL`
- **Choice:** When `NEXT_PUBLIC_API_BASE_URL` is set, the frontend calls `${NEXT_PUBLIC_API_BASE_URL}/api/...` directly; when unset, it uses relative `/api/...` Next.js proxy routes as before.
- **Why:** Vercel Serverless Functions cap buffered request/response payloads at `4.5 MB` (`413: FUNCTION_PAYLOAD_TOO_LARGE`). Base64 JSON expands a `3.4 MB` scan past `4.5 MB`. Direct calls bypass the proxy limit completely while keeping local dev unchanged.

## D9. Weights Strategy for `deploy/hf-space/`
- **Choice:** `scripts/assemble_hf_space.py` copies `backend/` (including `backend/models/ensemble_v2/*.pt`, `147.88 MiB` total) into `deploy/hf-space/` along with a `README.md` (YAML front matter `sdk: docker`, `app_port: 7860`), `Dockerfile`, `.dockerignore`, and `.gitattributes` tracking `*.pt` and `*.npy` via Git LFS (since HF rejects standard Git blobs `> 10 MB`).
- **Alternative documented:** Fetching weights from the public GitHub repo at build time if the user prefers not to push LFS binaries to the Space repo.

## D10. Docker Desktop Daemon Status & Local Testing
- `docker.exe` (`29.6.2`) is installed, but the Docker Desktop Linux engine is not running during this session. We write and statically review the Dockerfile, `.dockerignore`, and Space assembler, run full hardening/parity/offline/load tests in a real CPU-only Python process (`PULMOAI_DEVICE=cpu`), and list the exact `docker build` / `docker run` smoke-test commands for the user to run once Docker Desktop is started.

## D11. Prior Working-Tree Stashes
- Before creating `feature/public-backend-deploy` from `main` (`931d69e`), uncommitted changes on `feature/pdf-report-export` (including restored `chore/plain-language-ui`) were stashed cleanly as `stash@{0}`, shifting the earlier `chore/plain-language-ui` snapshot to `stash@{1}`. Neither stash was modified or dropped.

## D12. PREPARE-ONLY Readiness Gate, Route Manifest & Lock Snapshot
- **Smoke route manifest:** `deploy/smoke_routes.json` lists routes (`/api/health`, `/api/validate`, `/api/predict`) so future features can register endpoints without editing test code.
- **Re-runnable gate:** `scripts/predeploy_check.py` runs secret/placeholder scan, hardening pytest, optional GPU parity, offline smoke routes, short CPU load check, optional Docker build/smoke, and dual frontend builds (`NEXT_PUBLIC_API_BASE_URL` unset and set to `<YOUR-BACKEND-URL>`), saving `reports/predeploy_report.md`.
- **Lockfile:** `backend/requirements-deploy.lock` captures exact versions from the verified local Windows Python `3.14` environment; refresh it inside the Linux Python `3.11` CPU Docker container on deploy day.
- **Placeholders only:** All deploy docs and scripts use `<YOUR-FRONTEND-URL>` and `<YOUR-BACKEND-URL>`.
