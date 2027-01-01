# PulmoAI V2 — Zero-Leakage Multi-Hospital Benchmarks

> **Strict evaluation with ZERO patient or scan-series overlap between train, validation, and test.**  
> *Training sources: deduplicated `mohamedhanyyy/chest-ctscan-images` (grouped by scan series via `audit_chest_ct`, 3 conflicting-label groups removed, 149 exact normal duplicates removed) + patient-level `IQ-OTH/NCCD` (89 patients).*

---

### 1. Before vs. After — Cluster-Aware 95% Intervals & Sample Sizes (NOT Paired)

> **How to read these numbers:** Slices from the same patient or CT scan series are strongly correlated, so headline 95% ranges resample whole **patients** (`IQ-OTH/NCCD`) or **scan groups** (`chest_ct`) with `10,000` stratified bootstrap draws (`docs/benchmark_intervals_methods.md`). Lower bounds round down and upper bounds round up so intervals never shrink artificially.  
> **Small-test rule:** A benchmark is flagged **`Small test`** when it has `< 30` independent units or `< 10` units in its smaller class. **All 9 headline V2 benchmarks below are flagged `Small test`.**  
> **Not a paired comparison:** Legacy `.h5` weights were removed and were tested on **different scans** (`120` `IQ-OTH` images with unknown patient grouping, and `45` non-leaked `chest_ct` images). Legacy ranges below are approximate scan-level Wilson intervals.  
> **What these ranges do NOT cover:** New hospitals, scanners, slice thicknesses, patient demographics, or internet image quality shifts.

| Benchmark | Earlier TF Ensemble *(approx., diff. scans)* | **V2 Tri-Ensemble (`40/40/20`)** | **Cluster-Aware 95% Range** | **Test Size** | **Flag** |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **`IQ-OTH/NCCD` binary accuracy** | `64.17%` (`77/120`, `55.2–72.2%`) | **`100.0%`** (`171/171`) | **At least `71.5%`** (exact unit bound) | `171` slices, `11` patients (`6` N, `5` M) | `Small test` |
| **`IQ-OTH/NCCD` healthy specificity** | `52.50%` (`21/40`, `37.4–67.1%`) | **`100.0%`** (`74/74`) | **At least `54.0%`** (exact unit bound) | `74` slices, `6` patients | `Small test` |
| **`IQ-OTH/NCCD` malignant sensitivity** | `70.00%` (`56/80`, `59.2–79.0%`) | **`100.0%`** (`97/97`) | **At least `47.8%`** (exact unit bound) | `97` slices, `5` patients | `Small test` |
| **`IQ-OTH/NCCD` ROC AUC** | — | **`1.000`** | Perfect separation on `11` patients; **interval not reliable** | `171` slices, `11` patients (`6` N, `5` M) | `Small test` |
| **`chest_ct` binary accuracy** | `97.78%` (`44/45`, `88.4–99.7%`) | **`98.50%`** (`131/133`) | **`95.2%–100.0%`** *(unit exact: `24/25`, `79.6–99.9%`)* | `133` slices, `25` groups (`3` N, `22` C) | `Small test` |
| **Combined cross-hospital binary accuracy** | — | **`99.34%`** (`302/304`) | **`98.1%–100.0%`** *(unit exact: `35/36`, `85.4–100.0%`)* | `304` slices, `36` units (`9` N, `27` M) | `Small test` |
| **Combined cross-hospital ROC AUC** | — | **`1.000`** | Perfect separation on `36` units; **interval not reliable** | `304` slices, `36` units (`9` N, `27` M) | `Small test` |
| **`chest_ct` 4-class subtype accuracy** | `51.11%` (`23/45`, `37.0–65.1%`) | **`63.16%`** (`84/133`) | **`42.4%–82.0%`** *(unit exact: `16/25`, `42.5–82.1%`)* | `133` slices, `25` groups (`13` A, `4` L, `3` N, `5` S) | `Small test` |
| **`chest_ct` 4-class macro F1** | — | **`69.44%`** | **`39.1%–81.3%`** | `133` slices, `25` groups | `Small test` |
| **Total weights size** | `~291 MiB` | **`147.9 MiB`** | — | — | — |
| **Warm latency (5-view TTA, RTX 3050)** | CPU-only | **`159.1 ms` median** (`p95 = 177.9 ms`) | `p50`: `157.3–160.7 ms`; `p95`: `173.5–180.1 ms` | `220` warm direct-model runs *(HTTP incl. gatekeeper: `~285–373 ms`)* | — |

*Exclusion note:* `IQ-OTH` Benign slices (`22` slices, `3` patients) are excluded from strict `Normal vs Malignant` binary evaluation, matching `evaluate_and_calibrate_v2.py`.  
*Regenerate cache, reconciliation, intervals, JSONs, and forest plot (`reports/figures/benchmark_forest_plot.png`):* **`python scripts/compute_benchmark_intervals.py`**

#### `chest_ct` 4-Class Confusion Matrix & Per-Class Cluster Ranges (`133` slices, `25` scan groups)

| Class (`slices / groups`) | Adeno | Large Cell | Normal | Squamous | Recall (95% range) | Precision (95% range) | Flag |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Adenocarcinoma** (`61 / 13`) | `50` | `0` | `0` | `11` | `82.0%` (`71.4–94.0%`) | `58.8%` (`30.7–90.8%`) | — |
| **Large Cell** (`15 / 4`) | `1` | `11` | `0` | `3` | `73.3%` (`0.0–97.1%`) | `100.0%` (`0.0–100.0%`) *(`0` pred in `3,176` resamples)* | `Small (<10)` |
| **Normal** (`14 / 3`) | `2` | `0` | `12` | `0` | `85.7%` (`60.0–100.0%`) | `100.0%` *(only `3` grps; degenerate)* | `Small (<10)` |
| **Squamous** (`43 / 5`) | `32` | `0` | `0` | `11` | `25.6%` (`3.5–60.0%`) | `44.0%` (`5.5–77.0%`) | `Small (<10)` |

---

### 2. Per-Backbone Unseen Test Performance (5-View TTA, `iq_blend = 0.0`)

*(Reconciliation note: earlier `BENCHMARKS.md` printed per-backbone numbers from `evaluate_and_calibrate_v2.py` line 258 with hardcoded `iq_blend = 0.20`. Corrected values below use production `calibration.json` (`iq_blend = 0.0`), matching `manifest.json`: `DINOv2-Small` `IQ-OTH` binary `98.2% → 97.66%` (`-0.54 pp`) and combined binary `97.0% → 96.71%` (`-0.29 pp`).)*

| Backbone | Input | Weight | Size | `IQ-OTH` Binary (`11` pts) | `chest_ct` Binary (`25` grps) | `chest_ct` 4-Class (`25` grps) | Combined Binary (`36` units) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **ConvNeXt-Tiny** | `288×288` | `0.40` | `53.14 MiB` | `100.0%` *(at least `71.5%`)* | `98.50%` *(`95.0–100.0%`)* | `63.16%` | `99.34%` *(`98.1–100.0%`)* |
| **Swin-Tiny** | `224×224` | `0.40` | `52.58 MiB` | `100.0%` *(at least `71.5%`)* | `99.25%` *(`97.5–100.0%`)* | `63.16%` | `99.67%` *(`99.0–100.0%`)* |
| **DINOv2-Small** | `224×224` | `0.20` | `42.16 MiB` | **`97.66%`** *(`95.0–100.0%`)* | `95.49%` *(`86.2–100.0%`)* | `49.62%` | **`96.71%`** *(`93.3–99.5%`)* |
| **V2 Ensemble (`malig_thr=0.50`)** | — | `1.00` | `147.9 MiB` | **`100.0%`** *(at least `71.5%`)* | **`98.50%`** *(`95.2–100.0%`)* | **`63.16%`** *(`42.4–82.0%`)* | **`99.34%`** *(`98.1–100.0%`)* |

---

### 3. Frozen `DINOv2-Small` Multi-Hospital OOD Gatekeeper

- Calibrated on **1,400** preprocessed CT slices across 2 hospitals (`threshold = 0.522`).
- **Unseen Test CT (`326/326`):** `min = 0.7411`, `mean = 0.8842`, `max = 0.9549`.
- **OOD Negative Controls (`7/7` blocked):** `0.0532–0.2534` (RGB photo, rectangular X-ray, synthetic square X-ray, brain MRI, white doc, dark UI, random noise).
- **Separation gap:** `+0.4877` between worst OOD negative (`0.2534`) and worst unseen test CT (`0.7411`).

---

### 4. Domain-Shift Stress Tests (`adenocarcinoma.png`)

All variants compressed to JPEG quality 45 & evaluated through `backend/api_server.py` / `V2EnsembleEngine`:
- `orig`: **Adenocarcinoma** (`91.3%` live API)
- `adeno_white_pad_40px`: **Adenocarcinoma** (`90.0%` live API; legacy flipped to Squamous)
- `adeno_dim_0.5x`: **Adenocarcinoma** (`78.5%` live API; legacy flipped to Squamous)
- `adeno_bg_128` / `adeno_bg_220` / `adeno_bright_1.4x` / `adeno_low_contrast`: **Adenocarcinoma** (`72.9%–91.5%` calibrated offline eval)

---

### 5. Reproducibility

- Split & cache: `scripts/build_splits_and_cache.py`
- Trainer: `scripts/train_multitask_ensemble.py`
- Calibration: `scripts/evaluate_and_calibrate_v2.py`
- Runtime engine: `backend/v2_ensemble.py` & `backend/ct_preprocess.py`

---

### 6. Reliability and Triage (Held-Out `TEST`, `T = 1.0`, [`reports/confidence_triage.json`](reports/confidence_triage.json))

- **Temperature scaling (VAL-only):** Rejected for both binary (`T_fit = 0.15001` rejected due to `0/192` separable VAL errors) and subtype (`T_fit = 0.9473` worsened VAL ECE `0.11716 → 0.13495`); raw `T = 1.0` retained.
- **Calibration (`TEST`):** Binary `ECE = 0.05501` (`NLL = 0.07148`, `Brier = 0.00992`, `n = 304`); 3-cancer subtype `ECE = 0.15717` (`NLL = 0.89081`, `Brier = 0.55395`, `n = 119`).
- **Triage (`TEST`, `n = 304` binary / `36` groups, cluster-bootstrap `B = 1000`):**
  - Confident coverage: **`92.11%`** (95% CI `[83.40%, 98.79%]`); `review = 4.28%`, `refer = 3.62%`.
  - Accuracy (`confident`): **`100.0%`**; errors caught: **`2/2` (`100.0%`)** — caveat: too few errors (`0` on `iqoth`, `2` on `chest_ct`) for strong statistical claims.
  - Cost of caution (correct flagged): **`7.29%`** (95% CI `[1.19%, 15.82%]`).
  - Malignant subtype (`n = 119`): high-conf (`≥0.65`, `n = 81`) = **`65.43%`** vs uncertain (`n = 38`) = **`50.00%`** (gap vs `VAL` `89.47%`).
  - `IQ-OTH` Benign (`n = 22`): `22/22` labeled `confident`.
- **Degradations (`n = 40`):** `flagged+rejected` rose under dimming (`30%→77.5%`), JPEG (`30%→90%`), blur (`30%→87.5%`), and crop (`30%→70%`), **failed under Gaussian noise** (flat `27.5%–32.5%` despite accuracy dropping `100%→65.5%`), and dropped under white padding (`30%→7.5%`, square padding restored aspect ratio while border stripping removed margins).

---

### 7. Benign Class Check (`head_iqoth`, Experimental — Gate FAILED, `auto -> off`)

Evaluated without retraining or modifying weights (`40/40/20` ensemble weights, 5-view TTA, `VAL`-selected threshold `0.70`). Source: `reports/benign_check.json` (`2026-12-26 17:55:32 UTC`).

- **Sample sizes (single hospital: `IQ-OTH/NCCD`):** Train `10` benign pts (`77` slices); **`VAL`: `2` benign pts (`16` slices)** + `52` Normal (`6` pts) + `71` Malignant (`5` pts); **`TEST`: `3` benign pts (`22` slices)** + `74` Normal (`6` pts) + `97` Malignant (`5` pts). Other-domain `chest_ct`: `69` `VAL` / `133` `TEST` slices.
- **3-class `TEST` performance (slice / patient):**
  - Slice-level (`n = 193`, `14` pts, `3` benign pts): Benign P/R/F1 **`0.1176 / 0.0909 / 0.1026`**, Macro F1 **`0.6246`**, Benign OvR AUC **`0.4838`** (cluster CI `[0.0505, 0.8715]`, unreliable with `< 5` benign pts).
  - Patient-level (`n = 14`, `3` benign pts): Benign P/R/F1 **`0.0000 / 0.0000 / 0.0000`**, Macro F1 **`0.5714`**, Benign OvR AUC **`0.5152`**.
  - For comparison, `VAL` (`2` benign pts) looked artificially high (`AUC 0.9639` slice / `1.0` patient), illustrating severe small-patient variance.
- **Flag rates at `threshold = 0.70` (`VAL` / `TEST`):**
  - Benign recall: `11/16` (`68.75%`, `1/2` pts) / **`1/22` (`4.545%`, `0/3` pts)**
  - **Malignant → Benign (dangerous):** `0/71` (`0.0%`) / `0/97` (`0.0%`)
  - **Normal → Benign (false benign flag):** `1/52` (`1.923%`) / **`8/74` (`10.811%`)**
  - Other-domain `chest_ct` → Benign: `0/69` (`0.0%`) / `0/133` (`0.0%`)
- **Main 4-class pipeline on held-out benign `TEST` slices:** **`Normal (Healthy Lung): 22/22`** (`0` called Adenocarcinoma or any malignant class `>= 80%`).
- **4-part evidence gate outcome:** **FAILED** on `test_benign_ovr_auc >= 0.75` (`test = 0.4838`). **`auto` mode resolved to `off`** (panel hidden, API omits `benign_check`). Full analysis: [`docs/benign_check.md`](docs/benign_check.md).


---

## Reliability of the list (Conformal Prediction Sets — `v1.0.0`, Experimental)

*Existing benchmark numbers above are unchanged. Figures below come from `reports/conformal.json` (`lac_cw_marginal_90`, calibrated strictly on `VAL` — 121 slices / 30 units — and checked once on held-out `TEST` — 207 4-class slices / 31 units, plus 97 IQ-OTH Malignant detection-only slices / 5 patients).*

- **Trade-off vs single guess:** Single top-1 accuracy was **76.3%** on combined 4-class unseen scans (**63.2%** on `chest_ct`). At the **90%** goal, the prediction list averaged **1.16 groups** (`84.1%` singletons, `15.9%` 2-group lists, `0` raw empty sets) and contained the true class **83.1%** of the time (**95% cluster CI: 71.0–94.5%** — 6.9 pp below goal).
- **Per-class `TEST` coverage:** Adenocarcinoma **91.8%** (`85.4–100.0%`, 61/13); Large Cell **73.3%** (`0.0–97.1%`, 15/4, *small*); Normal **100.0%** (`100.0–100.0%*`, 88/9, *small, degenerate bootstrap*); **Squamous 39.5% (`25.0–80.0%`, 43/5, *small — below 90% goal beyond 95% CI*)**.
- **Detection-level `TEST` coverage (`304` slices, `36` units):** **100.00%** (`0/216` missed-cancer sets; `0/97` on IQ-OTH Malignant).
- **Benign exclusion (descriptive only):** All **22/22** unseen `IQ-OTH Benign` slices (3 patients) received `Normal only` sets (`size = 1.0`). Benign nodules are excluded from calibration and guarantees.
- **Shift stress test (`48` `TEST` scans):** Drops under dimming (`62.5%`), JPEG (`68.8–70.8%`), and collapses completely under Gaussian noise (`noise_15` / `noise_30`: **25.0% coverage, 100.0% missed-cancer sets**).
- Full details: [`docs/conformal_prediction.md`](docs/conformal_prediction.md) and [`docs/DECISIONS_conformal.md`](docs/DECISIONS_conformal.md).

## Cutoff Trade-Off (`feature/cutoff-explorer`, 2027-01-01)

*Existing benchmark numbers above are unchanged. Interactive explorer uses `reports/roc_data.json` (generated by `scripts/compute_roc_data.py`; presets selected strictly on `VAL` — 192 slices / 35 units; `TEST` display — 304 binary slices / 36 units across 2 hospitals, `IQ-OTH Benign` excluded).*

- **Standard (`0.50`) on combined `TEST` (`304 / 36`):** `TP=216, FN=0, TN=86, FP=2`; cancer scans caught **100.0%** (exact unit CP `87.2–100.0%`, `27/27`), healthy scans quiet **97.7%** (cluster bootstrap `91.5–100.0%`).
- **`chest_ct` (`133 / 25`) at `0.50`:** `TP=119, FN=0, TN=12, FP=2` (`85.7%` healthy quiet, `60.0–100.0%`). **`iqoth` (`171 / 11`) at `0.50`:** `TP=97, FN=0, TN=74, FP=0` (small-sample unit CP: `47.8–100.0%` cancer, `54.0–100.0%` healthy).
- **High cutoff (`0.90`) warning on combined `TEST`:** catches **86.6%** (`69.7–98.8%`) — **29 cancer scans missed** vs `0` at `0.50`.
- Full note: [`docs/cutoff_explorer.md`](docs/cutoff_explorer.md) and [`docs/DECISIONS_cutoff.md`](docs/DECISIONS_cutoff.md).
