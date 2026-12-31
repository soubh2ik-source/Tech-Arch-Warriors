"""
Assembles a self-contained Hugging Face Space repository layout in deploy/hf-space/.
Does NOT push, create remote resources, or touch any credentials.

Usage:
    python scripts/assemble_hf_space.py
"""

from pathlib import Path
import shutil

REPO_ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = REPO_ROOT / "deploy" / "hf-space"

SPACE_README = """---
title: PulmoAI V2 Backend
emoji: 🫁
colorFrom: blue
colorTo: gray
sdk: docker
app_port: 7860
pinned: false
license: mit
---

# PulmoAI V2 — Automated Lung CT Analysis API (Research Use Only)

CPU-only Docker inference backend serving the PulmoAI V2 multi-task ensemble (`ConvNeXt-Tiny`, `Swin-Tiny`, `DINOv2-Small`) and frozen DINOv2 out-of-distribution scan check.

## Endpoints
- `GET /api/health` — lightweight readiness check (`ready`, `device`, `version`, `uptime_s`)
- `POST /api/validate` — Tier 1 + Tier 2 chest CT check
- `POST /api/predict` — 4-class model scores, confidence & triage payload
- `POST /api/explain` — ConvNeXt-Tiny Grad-CAM / LayerCAM highlight map

## Required Space Variables (Settings → Variables and secrets)
- `PULMOAI_ENV=production`
- `ALLOWED_ORIGINS=https://<YOUR-FRONTEND-URL>,http://localhost:3000`
- `RATE_LIMIT_PER_MIN=20`
- `MAX_CONCURRENT_INFERENCE=1`
- `MAX_UPLOAD_BYTES=10485760`
- `PULMOAI_TTA_VIEWS=5`

Research use only. Not a medical diagnosis. Scans are processed in memory and are not stored or logged.
"""

GITATTRIBUTES = """*.pt filter=lfs diff=lfs merge=lfs -text
*.npy filter=lfs diff=lfs merge=lfs -text
*.png filter=lfs diff=lfs merge=lfs -text
"""

SPACE_DOCKERFILE_SRC = REPO_ROOT / "backend" / "Dockerfile"
SPACE_DOCKERIGNORE = """.git
__pycache__
*.pyc
.env
.env.*
!.env.example
backend/app.py
"""


def copy_clean_tree(src: Path, dst: Path, skip_names=None):
    skip_names = set(skip_names or ())
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True, exist_ok=True)
    for item in src.iterdir():
        if item.name in skip_names or item.name == "__pycache__":
            continue
        if item.suffix in (".pyc", ".pyo", ".env"):
            continue
        target = dst / item.name
        if item.is_dir():
            copy_clean_tree(item, target, skip_names=skip_names)
        else:
            shutil.copy2(item, target)


def main():
    if OUT_DIR.exists():
        shutil.rmtree(OUT_DIR)
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Space README with YAML front matter
    (OUT_DIR / "README.md").write_text(SPACE_README, encoding="utf-8")

    # 2. Git LFS rules (HF rejects standard Git files > 10 MB; V2 .pt weights are 42–53 MiB)
    (OUT_DIR / ".gitattributes").write_text(GITATTRIBUTES, encoding="utf-8")

    # 3. Copy backend code & committed V2 weights (~148 MiB)
    copy_clean_tree(REPO_ROOT / "backend", OUT_DIR / "backend", skip_names={"app.py", ".env"})

    # 4. Copy sample CT PNGs so sample_id smoke tests work standalone inside the Space
    copy_clean_tree(REPO_ROOT / "frontend" / "public" / "samples", OUT_DIR / "frontend" / "public" / "samples")

    # 5. Copy Dockerfile (adjusted paths match root context) & .dockerignore
    dockerfile_text = SPACE_DOCKERFILE_SRC.read_text(encoding="utf-8")
    (OUT_DIR / "Dockerfile").write_text(dockerfile_text, encoding="utf-8")
    (OUT_DIR / ".dockerignore").write_text(SPACE_DOCKERIGNORE, encoding="utf-8")

    # Summary stats
    total_bytes = sum(p.stat().st_size for p in OUT_DIR.rglob("*") if p.is_file())
    weights_bytes = sum(p.stat().st_size for p in (OUT_DIR / "backend" / "models" / "ensemble_v2").rglob("*") if p.is_file())
    print(f"Assembled HF Space layout at: {OUT_DIR}")
    print(f"Total files size: {total_bytes / (1024 * 1024):.2f} MiB (weights dir: {weights_bytes / (1024 * 1024):.2f} MiB)")
    print("Note: .pt weights are tracked by Git LFS in .gitattributes. Nothing was pushed.")


if __name__ == "__main__":
    main()
