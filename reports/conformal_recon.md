# Conformal Prediction — Phase 0 Recon Report

**Date:** 2027-01-01
**Branch:** `feature/conformal-sets` (from `main` @ `1342083`)

## 1. Existing Pipeline & Integration Points

- **Ensemble (`backend/v2_ensemble.py`):**
  - 3 backbones loaded from `backend/models/ensemble_v2/*.pt` (`convnext_tiny.pt`, `swin_tiny.pt`, `dinov2_small.pt`).
  - Weights (`calibration.json`): `convnext_tiny=0.4`, `swin_tiny=0.4`, `dinov2_small=0.2`; `malig_threshold=0.5`; `iq_blend=0.0`; `ood_threshold=0.522`; `tta_views=5`.
  - Probability fusion (`fuse_binary_and_subtype`): `P(Normal) = 1 - p_mal_cal` from `head_binary`; malignant mass `p_mal_cal` split across `[Adenocarcinoma, Large Cell Carcinoma, Squamous Cell Carcinoma]` by `head_subtype` normalized over indices `[0, 1, 3]`.
  - Final 4-class vector order (`CLASSES`): `0=Adenocarcinoma`, `1=Large Cell Carcinoma`, `2=Normal (Healthy Lung)`, `3=Squamous Cell Carcinoma`.
- **Confidence & Triage (`backend/confidence/`):** Present. `triage_config.json` v1.0.0 uses `T=1.0` (temperature scaling was not adopted). Integration hook will mirror the existing benign B2 escalation hook in `backend/api_server.py`.
- **Benchmark Intervals (`scripts/benchmark_intervals/stats.py`):** Present. Reusable cluster-bootstrap helpers (`stratified_cluster_bootstrap_prop`, `clopper_pearson_interval`, `wilson_interval`, `round_outward_pct`, `small_test_status`).
- **Plain-language rule & copy check:** Present at `.agents/rules/plain-language-ui.md`, glossary at `frontend/src/content/glossary.ts`, checker at `scripts/check-copy.mjs` (`npm run check:copy` in `frontend/`).
- **PDF report export:** Present at `frontend/src/lib/pdf/` (`displayModel.ts`, `sections.ts`, `buildReportPdf.ts`, `types.ts`) and `frontend/src/content/reportCopy.ts`, tested by `frontend/tests/pdfReport.test.mjs`.
- **Deployment smoke routes:** `deploy/smoke_routes.json` exists — left untouched (no new HTTP route added).
- **API routes:** `backend/api_server.py` exposes `/api/health`, `/api/validate`, `/api/predict`, `/api/explain`, `/api/predict_series`. `frontend/src/app/api/predict/route.ts` forwards the full backend JSON response (`{ ...data, source: "python_backend" }`), so additive `prediction_set` passes straight through.

## 2. Dataset Splits & Sample Sizes (Zero Leakage Verified)

Source: `data/processed/splits.json` (`1,934` records, `splits_sha256 = 3c3a8aa98e8f478439013320d4f1cdc5ba5d6d47c9eb236e40d3f1e91e937cf4`).
Group/patient overlap checks: `train ∩ val = 0`, `train ∩ test = 0`, `val ∩ test = 0`.

### Validation Split (`val` — used ONLY for calibration & method selection)

| Dataset | Class / Label | 4-Class `y` | Slices | Independent Units | Unit Type |
| :--- | :--- | :---: | :---: | :---: | :--- |
| `chest_ct` | Adenocarcinoma | `0` | 40 | 13 | scan groups |
| `chest_ct` | Large Cell Carcinoma | `1` | **8** | **4** | scan groups |
| `chest_ct` | Normal (Healthy Lung) | `2` | 14 | 3 | scan groups |
| `chest_ct` | Squamous Cell Carcinoma | `3` | **7** | **4** | scan groups |
| `iqoth` | Normal | `2` | 52 | 6 | patients |
| `iqoth` | Benign *(excluded: no 4-class/binary label)* | `-1` | 16 | 2 | patients |
| `iqoth` | Malignant *(no subtype label; detection check only)* | `-1` | 71 | 5 | patients |
| **Combined 4-class labeled (`y >= 0`)** | All 4 classes | `0..3` | **121** | **30** | groups + patients |
| **Combined Normal (`y = 2`)** | `chest_ct` + `iqoth` | `2` | 66 | 9 | groups + patients |

### Held-Out Test Split (`test` — touched ONCE in Phase 3 to verify coverage)

| Dataset | Class / Label | 4-Class `y` | Slices | Independent Units | Unit Type |
| :--- | :--- | :---: | :---: | :---: | :--- |
| `chest_ct` | Adenocarcinoma | `0` | 61 | 13 | scan groups |
| `chest_ct` | Large Cell Carcinoma | `1` | 15 | 4 | scan groups |
| `chest_ct` | Normal (Healthy Lung) | `2` | 14 | 3 | scan groups |
| `chest_ct` | Squamous Cell Carcinoma | `3` | 43 | 5 | scan groups |
| `iqoth` | Normal | `2` | 74 | 6 | patients |
| `iqoth` | Benign *(excluded; reported separately)* | `-1` | 22 | 3 | patients |
| `iqoth` | Malignant *(no subtype label; detection check only)* | `-1` | 97 | 5 | patients |
| **Combined 4-class labeled (`y >= 0`)** | All 4 classes | `0..3` | **207** | **31** | groups + patients |
| **Combined Normal (`y = 2`)** | `chest_ct` + `iqoth` | `2` | 88 | 9 | groups + patients |
| **Combined binary (`binary_y >= 0`)** | Normal vs Malignant | — | **304** | **36** | groups + patients |

### Critical Statistical Finding (Small Calibration Classes)

- For split conformal prediction with finite-sample quantile rank `ceil((n + 1)(1 - alpha))`:
  - At `alpha = 0.10` (90% target), at least `n >= 9` examples are needed so the quantile stays finite (`<= n`).
  - At `alpha = 0.05` (95% target), at least `n >= 19` examples are needed.
- In `val`, **Large Cell (`n=8`, 4 groups)** and **Squamous Cell (`n=7`, 4 groups)** are BOTH below `n=9` even at the slice level!
- At the independent-unit level, **every single class** has `< 19` units (`13, 4, 9, 4`), and only Adenocarcinoma (`13`) has `>= 9` units.
- Therefore, class-conditional (Mondrian) calibration at `alpha = 0.10` or `0.05` **must** fall back conservatively on tiny classes and flag them loudly as small-sample / experimental.
- All 3 `.pt` SHA-256 hashes, `splits_sha256`, and `calibration_sha256` match `reports/cache/test_predictions_v2.meta.json`. We will create `reports/cache/val_predictions_v2.csv` (+ `.meta.json`) with frozen 5-view TTA inference and reuse `reports/cache/test_predictions_v2.csv` only after hash verification.
