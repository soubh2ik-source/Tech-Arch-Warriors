# PulmoAI V2 — Portable CPU Inference Container
# Works on Hugging Face Spaces (PORT=7860, UID 1000) and Google Cloud Run (reads PORT).
# Build from repository root:
#   docker build -f backend/Dockerfile -t pulmoai-backend:cpu .
# Run locally:
#   docker run --rm -p 7860:7860 -e PULMOAI_ENV=production -e ALLOWED_ORIGINS=http://localhost:3000 pulmoai-backend:cpu

FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HOME=/home/user \
    HF_HOME=/home/user/.cache/huggingface \
    HOST=0.0.0.0 \
    PORT=7860 \
    PULMOAI_ENV=production \
    PULMOAI_DEVICE=cpu \
    PULMOAI_CPU_THREADS=2 \
    PULMOAI_TTA_VIEWS=5 \
    MAX_UPLOAD_BYTES=10485760 \
    MAX_IMAGE_PIXELS=16000000 \
    RATE_LIMIT_PER_MIN=20 \
    MAX_CONCURRENT_INFERENCE=1 \
    INFERENCE_QUEUE_TIMEOUT_SEC=10 \
    REQUEST_TIMEOUT_SEC=60 \
    BENIGN_CHECK_MODE=auto

# Runtime shared libraries required by opencv-python-headless / Pillow (no build compilers).
RUN apt-get update && apt-get install -y --no-install-recommends \
      libglib2.0-0 \
      libgomp1 \
    && rm -rf /var/lib/apt/lists/*

# Non-root user with UID 1000 (required by Hugging Face Spaces).
RUN useradd -m -u 1000 -s /bin/bash user \
    && mkdir -p /home/user/app /home/user/.cache/huggingface \
    && chown -R user:user /home/user

WORKDIR /home/user/app

# Layer-cached CPU dependencies installed BEFORE copying application code.
COPY --chown=user:user backend/requirements-deploy.txt /home/user/app/requirements-deploy.txt
RUN pip install --index-url https://download.pytorch.org/whl/cpu torch==2.6.0 \
    && pip install -r /home/user/app/requirements-deploy.txt

# Switch to non-root user before baking HF cache so all files are owned/readable by UID 1000.
USER user

# Bake the 3 tiny AutoConfig JSONs + frozen DINOv2-Small gatekeeper weights at build time.
# Runtime then runs completely offline (HF_HUB_OFFLINE=1, TRANSFORMERS_OFFLINE=1).
RUN python -c "\
from transformers import AutoConfig, AutoModel; \
AutoConfig.from_pretrained('facebook/convnext-tiny-224'); \
AutoConfig.from_pretrained('microsoft/swin-tiny-patch4-window7-224'); \
AutoConfig.from_pretrained('facebook/dinov2-small'); \
AutoModel.from_pretrained('facebook/dinov2-small'); \
print('HF cache baked successfully.')"

# Enforce offline Hugging Face access at runtime (zero internet required after build).
ENV HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1

# Copy backend code, committed V2 weights (~148 MiB), and public sample scans.
COPY --chown=user:user backend/ /home/user/app/backend/
COPY --chown=user:user frontend/public/samples/ /home/user/app/frontend/public/samples/

EXPOSE 7860

HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
  CMD python -c "import os, urllib.request, json; p=os.environ.get('PORT','7860'); d=json.loads(urllib.request.urlopen(f'http://127.0.0.1:{p}/api/health', timeout=4).read()); exit(0 if d.get('ready') else 1)"

CMD ["sh", "-c", "python -u -m backend.api_server ${PORT:-7860}"]
