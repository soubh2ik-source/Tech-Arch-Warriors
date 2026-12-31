# Pre-Deployment Readiness Report

- **Date:** `2026-12-31 10:34:03 UTC`
- **Git commit:** `931d69e (dirty)`
- **Smoke routes manifest:** `deploy/smoke_routes.json`

| Check | Status | Details |
| :--- | :---: | :--- |
| Secret & placeholder scan | **PASS** | Scanned 16 deploy files: 0 secrets, personal paths, or hardcoded domains. |
| Hardening & golden pytest (CPU offline) | **PASS** | 6 passed in 34.11s |
| CPU-vs-GPU parity | **PASS** | 4/4 classes match; max GPU-vs-CPU probability delta=0.000033 |
| Smoke routes (deploy/smoke_routes.json) | **PASS** | All 3 routes OK (health_ready=200, validate_sample_normal=200, predict_sample_adeno=200) (offline CPU, startup=4.4s) |
| Short CPU load check | **PASS** | 2 sequential CPU predicts, errors=0, min/p50=2879.1 ms, max/p95=2930.7 ms, idle_rss=2191.4 MiB, post_rss=2199.2 MiB |
| Docker build & container smoke | **SKIP** | Docker daemon not running (start Docker Desktop to build and smoke-test backend/Dockerfile). |
| Frontend build (API base unset) | **FAIL** | Compiled OK, but TypeScript gate fails on pre-existing files: src/app/page.tsx, src/components/GlassSurface/GlassSurface.tsx, src/components/HeroSection.tsx, src/components/TechText/TechText.tsx |
| Frontend build (API base set to placeholder) | **FAIL** | Compiled OK, but TypeScript gate fails on pre-existing files: src/app/page.tsx, src/components/GlassSurface/GlassSurface.tsx, src/components/HeroSection.tsx, src/components/TechText/TechText.tsx |

**Summary:** `5` PASS, `1` SKIP, `2` FAIL.

*(Re-run anytime via `python scripts/predeploy_check.py`.)*
