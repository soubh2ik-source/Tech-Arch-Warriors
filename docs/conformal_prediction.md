# Conformal Prediction Sets ("Possible results")

**Status:** Experimental (`small_sample_flag: true`, `experimental: true`)
**Config:** `backend/models/ensemble_v2/conformal_config.json` (`v1.0.0`, `lac_cw_marginal_90`)
**Reports:** `reports/conformal_recon.md`, `reports/conformal_val_selection.json`, `reports/conformal.json`, `reports/conformal_simulation.json`

## 1. What It Is (Plain Language)

Instead of showing only one label, **PulmoAI** can return a short list of lung groups that could still match a chest CT slice.

- If only one group fits inside the list (`SINGLE_CLASS`), the tool prints that one choice.
- If two or three cancer types remain (`CANCER_TYPE_UNSURE`), the tool warns that the exact cancer type is unsure and adds `SUBTYPE_UNCERTAIN` to the confidence panel.
- If both **Normal** and a cancer type remain (`DETECTION_UNSURE`), the tool warns clearly and escalates the triage banner to **`refer_to_radiologist`**.
- The headline prediction and match scores are **never changed**.

## 2. What the Coverage Guarantee Means — and Does Not Mean

With a nominal goal of `1 - alpha` (`90%` here), split conformal prediction targets putting the true class inside the list at least `1 - alpha` of the time **on average** across future scans that are **exchangeable** with the calibration set.

**It does NOT guarantee:**
- A `90%` probability for **this single scan**.
- Coverage on **new hospitals, scanners, or acquisition protocols** (only two datasets were tested: `chest_ct` and `IQ-OTH/NCCD`).
- Coverage for **benign nodules** (excluded from 4-class calibration; see Section 6).
- Exact finite-sample coverage across **correlated slices** from the same patient/scan series (only approximate even with cluster weighting).
- Coverage under **image quality shifts** such as Gaussian noise, heavy dimming, or strong blur.

## 3. Data Discipline & Calibration Sizes

All method selection and quantile calibration used **only the `VAL` split** (grouped by patient/scan series; zero overlap with `TRAIN` or `TEST`). `TRAIN` was never used. `TEST` was touched **once** at the end for verification only.

| Class (`y4`) | `VAL` Slices / Units (Calibration) | `TEST` Slices / Units (Verification) | `min_n` for `α=0.10` | Small? |
| :--- | :---: | :---: | :---: | :---: |
| Adenocarcinoma (`chest_ct`) | 40 / 13 groups | 61 / 13 groups | 9 | No (slice), borderline (units) |
| Large Cell Carcinoma (`chest_ct`) | **8 / 4 groups** | 15 / 4 groups | 9 | **Yes (< 9 slices, < 10 groups)** |
| Normal (`chest_ct` + `iqoth`) | 66 / 9 units (14/3 + 52/6) | 88 / 9 units (14/3 + 74/6) | 9 | **Yes (< 10 units)** |
| Squamous Cell Carcinoma (`chest_ct`) | **7 / 4 groups** | 43 / 5 groups | 9 | **Yes (< 9 slices, < 10 groups)** |
| **Combined 4-class labeled** | **121 / 30 units** | **207 / 31 units** | 9 | **Experimental overall** |

*Excluded from 4-class calibration:*
- `IQ-OTH Malignant` (`71 / 5` in `VAL`, `97 / 5` in `TEST`): no subtype label; used strictly for **detection-level verification** (`any cancer class in set`).
- `IQ-OTH Benign` (`16 / 2` in `VAL`, `22 / 3` in `TEST`): no 4-class or Normal/Malignant label; reported descriptively only.

## 4. Method Chosen & Why

We compared 15 deterministic candidates (`LAC`, unrandomized `APS`, `RAPS` `lam=0.05, k_reg=1`; marginal, class-conditional Mondrian, asymmetric 95% cancer / 90% Normal, and cluster-weighted) across **200 stratified `VAL` patient/group 50/50 splits** (`reports/conformal_val_selection.json`).

- Trivial/noisy candidates (`avg_size >= 3.0` or `det_unsure >= 0.35`) were disqualified (for example, `lac_cw_mondrian_90_incl` passed targets only by returning all 4 classes on every split; `aps_marginal_90` flagged 49% of `VAL` scans as both normal and cancer).
- Among the 7 usable candidates, **none** met ≥ `88%` (`90% - 2%` slack) on every class simultaneously because `Large Cell` has only 4 groups in `VAL`.
- Selected strictly on `VAL`: **`lac_cw_marginal_90`** (`LAC` score `1 - p(y|x)`, cluster-weighted pooled calibration where each patient/scan group sums to weight `1.0`, `alpha = 0.10`, final full-`VAL` threshold **`q = 0.718195`**).

## 5. Verified Held-Out `TEST` Results (One-Shot)

**Trade-off vs single label:** A single top guess got **`76.3%`** right on 4-group unseen scans (`63.2%` on `chest_ct`). The conformal list averages **`1.16` groups** (`84.1%` singletons, `15.9%` two-group lists, `0` lists of size 3–4, `0` raw empty sets) and contained the true class **`83.1%`** of the time (**6.9 pp below the 90% goal**).

### Alpha Sweep (`VAL`-calibrated, `TEST`-verified, 10,000-resample cluster bootstrap)

| Goal (`1-α`) | `TEST` Coverage | 95% Cluster CI | Avg List Size | Singleton Rate |
| :---: | :---: | :---: | :---: | :---: |
| 99% | 100.0% | 100.0–100.0% | 4.00 | 0.0% |
| 95% | 98.1% | 95.5–100.0% | 1.78 | 45.4% |
| **90% (active)** | **83.1%** | **71.0–94.5%** | **1.16** | **84.1%** |
| 80% | 76.8% | 61.3–90.5% | 1.00 | 99.5% |
| 70% | 76.3% | 61.3–89.9% | 1.00 | 100.0% |

### Per-Class & Per-Dataset `TEST` Coverage (at Active `90%` Goal)

| Slice Group | Coverage | 95% Cluster CI | Slices / Units | Avg Size | Notes |
| :--- | :---: | :---: | :---: | :---: | :--- |
| Adenocarcinoma | 91.8% | 85.4–100.0% | 61 / 13 | — | Meets 90% point |
| Large Cell | **73.3%** | 0.0–97.1% | 15 / 4 | — | Small cell; below point |
| Normal | 100.0% | 100.0–100.0%* | 88 / 9 | — | Small cell; degenerate bootstrap |
| **Squamous** | **39.5%** | **25.0–80.0%** | **43 / 5** | — | **Shortfall beyond 95% CI!** |
| `chest_ct` (4-class) | 73.7% | 57.2–90.5% | 133 / 25 | — | Subtype task is hard |
| `iqoth` Normal | 100.0% | 100.0–100.0%* | 74 / 6 | — | Small cell |

*\*Degenerate zero-error bootstrap interval — do not read `100–100%` as certainty; only 9 Normal units (6 `iqoth` patients, 3 `chest_ct` groups) were tested.*

### Detection-Level Coverage & Benign Exclusion

- **Combined binary (`304` slices, `36` units):** **`100.00%`** (`0 / 216` missed-cancer sets — no cancer slice had a set lacking a cancer class).
- **`IQ-OTH Malignant` (`97` slices, `5` patients):** **`100.00%`** (`0 / 97` missed-cancer sets).
- **`IQ-OTH Benign` (`22` slices, `3` patients — descriptive only, excluded from guarantees):** **`22 / 22` (`100%`) returned `Normal only` (`size = 1.0`)**. This reinforces that **benign nodules are not covered by the list**.

## 6. Shift Stress Test (`48` Held-Out `TEST` Scans, Live 5-View TTA)

Coverage drops under image degradation, confirming the list does **not** protect against out-of-distribution shifts:

| Condition | Coverage | Avg Size | Missed-Cancer Sets | Top-1 Acc |
| :--- | :---: | :---: | :---: | :---: |
| `clean` (balanced 12/class) | 75.0% | 1.17 | 0.0% | 66.7% |
| `dim_0.5` / `dim_0.35` | 62.5% / 62.5% | 1.27 / 1.27 | 0.0% / 0.0% | 58.3% / 54.2% |
| `jpeg_q40` / `jpeg_q15` | 68.8% / 70.8% | 1.12 / 1.19 | 0.0% / 0.0% | 64.6% / 64.6% |
| `blur_s1.5` / `blur_s3.0` | 81.2% / 77.1% | 1.31 / 1.48 | 0.0% / 0.0% | 66.7% / 56.2% |
| **`noise_15` / `noise_30`** | **25.0% / 25.0%** | **1.00 / 1.00** | **100.0% / 100.0%** | **25.0% / 25.0%** |
| `pad_40` / `pad_80` | 72.9% / 72.9% | 1.15 / 1.15 | 0.0% / 0.0% | 68.8% / 68.8% |

**Critical finding:** Under additive Gaussian noise (`std=15` or `30`), the model collapsed to predicting `Normal` on every scan (`100%` missed cancer sets).

## 7. Synthetic Simulations (`reports/conformal_simulation.json`)

- **Exchangeable i.i.d. (2,000 trials, goal 90%):** `LAC` = **`89.95%`** (±`0.07%` SE, avg size `1.65`); deterministic unrandomized `APS` = **`92.57%`** (conservative, avg size `2.10`).
- **Mondrian / imbalanced (1,500 trials, goal 90%):** Marginal under-covered the hard minority class (`64.32%`), while class-conditional Mondrian restored all 4 classes to **`90.09–90.15%`**.
- **Clustered unequal sizes (1,500 trials, 25 clusters, goal 90%):** Naive slice-level marginal collapsed to **`81.86%`** cluster-weighted mean (`sd=0.0625`, p05 `71.0%`), while cluster-weighted calibration reached **`92.54%`** (`sd=0.0536`, p05 `82.11%`).

## 8. Figures

- `reports/figures/conformal_coverage_vs_nominal.png`
- `reports/figures/conformal_class_and_size.png`
- `reports/figures/conformal_shift_stress.png`

## 9. How to Recalibrate After Any Model Change

The runtime module checks a SHA-256 **fingerprint** covering all 3 `.pt` weights, `tta_views`, ensemble weights, `malig_threshold`, `iq_blend`, temperature scaling, preprocessing version, and class order. Any mismatch automatically forces `prediction_set.status = "unavailable"` (and hides the UI panel).

To recalibrate after an intentional change:
1. Run `python scripts/calibrate_conformal.py` (uses `VAL` only; rebuilds `val_predictions_v2.csv`).
2. Run `python scripts/evaluate_conformal.py` (re-verifies once on `TEST`, updates `reports/conformal.json`, `frontend/src/data/conformal_public.json`, figures, and `conformal_config.json`).
3. Run `python -m pytest -v tests/test_conformal.py` and `npm run check:copy` in `frontend/`.
