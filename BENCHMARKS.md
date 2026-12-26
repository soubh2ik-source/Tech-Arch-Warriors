# PulmoAI V2 — Zero-Leakage Multi-Hospital Benchmarks

> **Strict evaluation with ZERO patient or scan-series overlap between train, validation, and test.**  
> *Training sources: deduplicated `mohamedhanyyy/chest-ctscan-images` (grouped by scan series via `audit_chest_ct`, 3 conflicting-label groups removed, 149 exact normal duplicates removed) + patient-level `IQ-OTH/NCCD` (89 patients).*

---

### 1. Before vs. After (Legacy TF Ensemble vs. V2 Multi-Task Tri-Ensemble)

| Benchmark | Legacy TF Ensemble (`.h5`, removed) | **V2 Tri-Ensemble (`40/40/20`)** |
| :--- | :---: | :---: |
| **`IQ-OTH/NCCD` unseen patients (`Normal` vs `Malignant`)** | `64.2%` *(52.5% N / 70.0% M)* | **`100.0%`** *(Sens `100%`, Spec `100%`, AUC `1.000`)* |
| **`chest_ct` unseen groups (`Normal` vs `Cancer`)** | `97.8%` *(45 non-leaked imgs)* | **`98.5%`** |
| **Combined cross-hospital binary (`Normal` vs `Malignant`)** | — | **`99.34%`** *(AUC `1.000`)* |
| **`chest_ct` unseen groups (4-class subtype)** | `51.1%` *(23/45 non-leaked)* | **`63.16%`** *(Macro F1 `69.44%`)* |
| **Total weights size** | `~291 MiB` | **`147.9 MiB`** |
| **Warm latency (5-view TTA)** | CPU-only | **`~285–373 ms`** (RTX 3050 CUDA) |

---

### 2. Per-Backbone Unseen Test Performance (5-View TTA)

| Backbone | Input | Weight | Size | `IQ-OTH` Binary | `chest_ct` Binary | `chest_ct` 4-Class Subtype | Combined Binary |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **ConvNeXt-Tiny** | `288×288` | `0.40` | `53.14 MiB` | `100.0%` (`AUC=1.000`) | `98.5%` | `63.2%` | `99.3%` |
| **Swin-Tiny** | `224×224` | `0.40` | `52.58 MiB` | `100.0%` (`AUC=1.000`) | `99.2%` | `63.2%` | `99.7%` |
| **DINOv2-Small** | `224×224` | `0.20` | `42.16 MiB` | `98.2%` (`AUC=0.998`) | `95.5%` | `49.6%` | `97.0%` |
| **V2 Ensemble (`malig_thr=0.50`)** | — | `1.00` | `147.9 MiB` | **`100.0%`** (`AUC=1.000`) | **`98.5%`** | **`63.16%`** (`F1=69.44%`) | **`99.34%`** (`AUC=1.000`) |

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

### 6. Benign Class Check (`head_iqoth`, Experimental — Gate FAILED, `auto -> off`)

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
