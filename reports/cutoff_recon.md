# Cutoff Explorer — Phase 0 Recon Report

**Date:** 2027-01-01
**Branch:** `feature/cutoff-explorer` (from `main` @ `1342083`; prior `feature/conformal-sets` WIP stashed safely in `stash@{0}`).

## 1. Where the Cutoff Is Applied Today

- **`backend/models/ensemble_v2/calibration.json`:**
  - `weights`: `convnext_tiny=0.4`, `swin_tiny=0.4`, `dinov2_small=0.2`
  - `malig_threshold`: **`0.5`** (default cutoff)
  - `iq_blend`: **`0.0`** (IQ-OTH head is NOT blended into the binary probability in production)
- **`backend/v2_ensemble.py` (`fuse_binary_and_subtype`, lines 163–204):**
  - `p_mal = float(ens_bin[1])` (weighted mean of `head_binary` `P(Malignant)` across the 3 backbones, each averaged over 5-view TTA).
  - Logit shift by `malig_threshold = 0.50` is exact identity (`log(0.5 / 0.5) = 0`), so **`p_mal_cal = p_mal = 1.0 - final_probs[2]`**.
  - Malignant mass `p_mal_cal` is split across `[Adenocarcinoma (0), Large Cell (1), Squamous (3)]` using normalized `head_subtype` probabilities.
  - Note subtle edge case: if `p_mal >= 0.50` (e.g. `0.55`) while cancer mass is split almost evenly (`[0.20, 0.20, 0.15]`), `argmax(final_probs)` would yield `Normal (0.45)`, whereas the explicit cutoff rule **`p_mal >= cutoff`** yields **`Malignant (Adenocarcinoma)`**. Our single-source-of-truth decision function implements `p_mal >= cutoff` explicitly.
- **`backend/api_server.py` (`/api/predict`, lines 411–509):**
  - Currently returns `prediction`, `confidence`, `probabilities`, `backbones`, `consensus`, `confidence_triage`, and optional `benign_check`.
  - Does **not** yet expose an unrounded top-level `decision` object (`p_malignant`, `default_cutoff`, `label_at_default`, `class_at_default`, `top_cancer_type`, `fingerprint`). We will add `decision` additively without altering any existing field.
- **`backend/api_server.py` (`/api/health`):**
  - We will add `model_fingerprint` (SHA-256 of the 3 `.pt` weights + `tta_views` + ensemble weights + `malig_threshold` + `iq_blend` + preprocessing version + class list) so the frontend verifies the ROC reference data matches the running model.

## 2. Existing Reusable Modules & Rules

- `scripts/benchmark_intervals/stats.py` — reusable `stratified_cluster_bootstrap_prop`, `stratified_cluster_bootstrap_auc`, `clopper_pearson_interval`, `round_outward_pct`, `small_test_status`, `compute_auc`.
- `backend/confidence/` — exists; kept unchanged (we display the note `"Checks like this were tested at the standard cutoff."` when a custom cutoff is active).
- `backend/conformal/` — stashed in `stash@{0}`, not present on `main`; not touched.
- `.agents/rules/plain-language-ui.md`, `frontend/src/content/glossary.ts`, `scripts/check-copy.mjs` — present. All new UI strings use `"cutoff"`, `"cancer scans caught"`, `"healthy scans correctly recognized"`, `"trade-off chart"` (with `"ROC curve"` inside `<details data-technical-details>`).
- `frontend/src/lib/pdf/` & `frontend/src/content/reportCopy.ts` — present; will add optional cutoff details cleanly.
- `deploy/smoke_routes.json` — present; left untouched (no new HTTP route added).

## 3. Binary Dataset Counts (`data/processed/splits.json`, Zero Leakage Verified)

Source: `data/processed/splits.json` (`splits_sha256 = 3c3a8aa98e8f478439013320d4f1cdc5ba5d6d47c9eb236e40d3f1e91e937cf4`).
`train ∩ val = 0`, `train ∩ test = 0`, `val ∩ test = 0`.
`IQ-OTH Benign` (`16` slices / `2` pts in `VAL`; `22` / `3` in `TEST`) has `binary_y = -1` and is **excluded** from binary Normal-vs-Malignant ROC evaluation.

### Validation Split (`VAL` — used ONLY to choose presets)

| View | Healthy (`0`) Slices / Units | Cancer (`1`) Slices / Units | Total Binary Slices / Units |
| :--- | :---: | :---: | :---: |
| `chest_ct` (scan groups) | 14 / 3 groups | 55 / 21 groups (`Adeno 40/13, Large 8/4, Squamous 7/4`) | 69 / 24 groups |
| `iqoth` (patients) | 52 / 6 patients | 71 / 5 patients | 123 / 11 patients |
| **Combined** | **66 / 9 units** | **126 / 26 units** | **192 / 35 units** |

### Held-Out Test Split (`TEST` — ROC curve & display metrics only)

| View | Healthy (`0`) Slices / Units | Cancer (`1`) Slices / Units | Total Binary Slices / Units |
| :--- | :---: | :---: | :---: |
| `chest_ct` (scan groups) | 14 / 3 groups | 119 / 22 groups (`Adeno 61/13, Large 15/4, Squamous 43/5`) | 133 / 25 groups |
| `iqoth` (patients) | 74 / 6 patients | 97 / 5 patients | 171 / 11 patients |
| **Combined** | **88 / 9 units** | **216 / 27 units** | **304 / 36 units** |
