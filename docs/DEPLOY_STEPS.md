# Step-by-Step Deployment Checklist (`PulmoAI V2`) — **TO DO LATER**

> **Status: TO DO LATER (PREPARE-ONLY MODE).** Nothing has been pushed, provisioned, or deployed yet. Run these steps only after all remaining features are finished. Replace every `<PLACEHOLDER>` with your own value. **Do not commit tokens or secrets.**

## Before you deploy
- [ ] Re-run the readiness gate: **`python scripts/predeploy_check.py`** and confirm `reports/predeploy_report.md` shows no unexpected failures.
- [ ] Re-verify the provisional host limits in [`docs/deployment.md`](deployment.md) (recorded `2026-12-31` — **re-verify before deploying**).
- [ ] Update golden regression fixtures (`tests/fixtures/golden_deploy_gpu.json`) **only** for intentional prediction changes, and add any new endpoints to `deploy/smoke_routes.json`.
- [ ] Replace `<YOUR-FRONTEND-URL>` and `<YOUR-BACKEND-URL>` placeholders when configuring your host and frontend environment variables (do not commit real URLs to `.env.example` files).
- [ ] Regenerate `backend/requirements-deploy.lock` inside the built Linux Python `3.11` CPU container (`docker run --rm pulmoai-backend:cpu pip freeze > backend/requirements-deploy.lock`).

## Step 1: Verify the Docker Container Locally (Docker Desktop must be running)
Docker Desktop was stopped during development, so run these commands once you open Docker Desktop:

```bash
# From the repository root:
docker build -f backend/Dockerfile -t pulmoai-backend:cpu .

# Check final image size:
docker image ls pulmoai-backend:cpu

# Run container with a 4 GB memory cap (matching cheap/free CPU hosts):
docker run --rm --name pulmo-test --memory="4g" --cpus="2" \
  -p 127.0.0.1:7860:7860 \
  -e PULMOAI_ENV=production \
  -e ALLOWED_ORIGINS=http://localhost:3000 \
  -e HF_HUB_OFFLINE=1 \
  -e TRANSFORMERS_OFFLINE=1 \
  pulmoai-backend:cpu
```

In a **second terminal**, verify readiness, non-root `UID 1000`, offline inference, and memory:

```bash
curl http://127.0.0.1:7860/api/health
curl -X POST http://127.0.0.1:7860/api/predict -H "Content-Type: application/json" -d '{"sample_id":"sample_normal"}'
docker exec pulmo-test id -u   # Must print: 1000
docker stats --no-stream pulmo-test
```

Press `Ctrl+C` in the first terminal when done (verifies graceful `SIGTERM` shutdown).

## Step 2: Assemble the Hugging Face Space Folder
From the repository root:

```bash
python scripts/assemble_hf_space.py
```

This builds `deploy/hf-space/` containing `README.md` (YAML `sdk: docker`, `app_port: 7860`), `Dockerfile`, `.dockerignore`, `.gitattributes` (Git LFS rules for `*.pt`, `*.npy`, `*.png`), `backend/` (including `147.88 MiB` V2 weights), and `frontend/public/samples/`.

## Step 3: Create Your Hugging Face Space (No Card Required)
1. Sign in at `https://huggingface.co` and click **New Space**.
2. Set:
   - **Space name:** `<YOUR-SPACE-NAME>` (e.g. `pulmoai-v2-api`)
   - **SDK:** **Docker** (Blank)
   - **Hardware:** **CPU basic — 2 vCPU · 16 GB RAM (Free)**
   - **Visibility:** Public (or Private if preferred; note public frontend needs unauthenticated HTTPS calls)
3. Click **Create Space**.

## Step 4: Push `deploy/hf-space/` Using Git LFS
Make sure Git LFS is installed (`git lfs install`). Then run:

```bash
cd deploy/hf-space
git init
git lfs install
git branch -M main
git remote add origin https://huggingface.co/spaces/<YOUR-HF-USERNAME>/<YOUR-SPACE-NAME>
git add .
git commit -m "Deploy PulmoAI V2 CPU backend"
git push -u origin main
```

*(When prompted for credentials, use your Hugging Face username and a **Write** Access Token created at `https://huggingface.co/settings/tokens` — never paste it into repo files.)*

## Step 5: Set Backend Environment Variables in Space Settings
In your Space, open **Settings → Variables and secrets → New variable** and add:

- `PULMOAI_ENV` = `production`
- `ALLOWED_ORIGINS` = `https://<YOUR-FRONTEND-URL>,http://localhost:3000` *(replace with your real frontend origin, no trailing slash)*
- `RATE_LIMIT_PER_MIN` = `20`
- `MAX_CONCURRENT_INFERENCE` = `1`
- `MAX_UPLOAD_BYTES` = `10485760`
- `PULMOAI_TTA_VIEWS` = `5` *(optional: set to `3` or `1` if you want faster CPU responses)*

Wait for the Space build to turn **Running** (first build downloads CPU PyTorch + bakes DINOv2-Small into `HF_HOME`, typically several minutes).

## Step 6: Wire the Frontend Host to Your Backend URL
1. Note your backend's direct HTTPS URL (referred to below as `<YOUR-BACKEND-URL>`, no trailing slash).
2. Open your **frontend project settings → Environment Variables**.
3. Add:
   - **Key:** `NEXT_PUBLIC_API_BASE_URL`
   - **Value:** `https://<YOUR-BACKEND-URL>` *(no trailing slash)*
   - **Environments:** Production (and Preview if desired)
4. Trigger a **Redeploy** in Vercel so `NEXT_PUBLIC_API_BASE_URL` is bundled into the frontend build.

## Step 7: Final Live Smoke Verification

```bash
# 1. Readiness check (expect "ready": true, "device": "cpu")
curl -i https://<YOUR-BACKEND-URL>/api/health

# 2. CORS check (expect Access-Control-Allow-Origin matching your frontend origin)
curl -i -X OPTIONS https://<YOUR-BACKEND-URL>/api/predict \
  -H "Origin: https://<YOUR-FRONTEND-URL>"

# 3. Sample prediction
curl -s -X POST https://<YOUR-BACKEND-URL>/api/predict \
  -H "Content-Type: application/json" \
  -d '{"sample_id":"sample_adeno"}' | python -m json.tool
```

Then open `https://<YOUR-FRONTEND-URL>`, verify the waking-up banner clears once ready, upload a sample scan from `frontend/public/samples/`, confirm prediction + highlight map succeed, and check DevTools Network confirms requests go straight to `<YOUR-BACKEND-URL>`.

## Alternative: Google Cloud Run (Optional)
If you prefer Cloud Run (requires billing card; Always Free tier covers light demo traffic — **re-verify limits before deploying**):

```bash
gcloud run deploy pulmoai-backend \
  --source . \
  --dockerfile backend/Dockerfile \
  --region us-central1 \
  --memory 4Gi \
  --cpu 2 \
  --concurrency 1 \
  --max-instances 1 \
  --allow-unauthenticated \
  --set-env-vars PULMOAI_ENV=production,ALLOWED_ORIGINS=https://<YOUR-FRONTEND-URL>,PULMOAI_DEVICE=cpu,PULMOAI_CPU_THREADS=2,MAX_CONCURRENT_INFERENCE=1
```

*(Note: `--source` supports `Dockerfile` at root; copy `backend/Dockerfile` or build with `gcloud builds submit` if your `gcloud` version omits `--dockerfile`.)*
