# Benign Nodule Check (Experimental)

> **Current status: `auto` mode resolved to `off`.** The 4-part evidence gate **failed** on held-out `TEST` data (`test_benign_ovr_auc = 0.4838`, required `>= 0.75`). Consequently, `backend/api_server.py` omits `benign_check` by default and the frontend hides the panel entirely.

## 1. What It Is

The Benign Nodule Check exposes the already-trained auxiliary **`head_iqoth`** (`[Normal, Benign, Malignant]`) output from `V2EnsembleEngine` alongside the unchanged main 4-class prediction:

- Uses the existing **`40/40/20`** ensemble weights (`ConvNeXt-Tiny 0.40`, `Swin-Tiny 0.40`, `DINOv2-Small 0.20`) averaged across the 5 deterministic TTA views.
- Adds **zero** extra model forward passes and does **not** alter `calibration.json`, model weights, or any existing `/api/predict` or `/api/validate` field.
- Outputs are labeled **scores** (0–1 scale, displayed 0–100 in UI), **never** "probability of benign".
- A benign flag (`flagged: true`) requires both (a) `Benign` is the highest of the 3 scores and `>= 0.70` (VAL-selected threshold), and (b) Tier 1 and Tier 2 gatekeeper checks passed.
- Modes (`BENIGN_CHECK_MODE` env var overrides `benign_config.json`): `auto` (default, follows the evidence gate), `off` (always hidden), `demo` (forces display with a prominent `"DEMO - not validated"` ribbon). Missing/unreadable `benign_config.json` **always** resolves to `off` and omits `benign_check`.

## 2. Dataset & Sample Sizes (Single Hospital Only)

All benign labels come from a **single hospital source (`IQ-OTH/NCCD`)**. `chest_ct` has zero benign labels and is evaluated purely as an other-domain false-flag check. There is zero patient or scan-group overlap between splits (`data/processed/splits.json`).

| Split | `IQ-OTH` Normal | **`IQ-OTH` Benign** | `IQ-OTH` Malignant | `chest_ct` (Other Domain) |
| :--- | :---: | :---: | :---: | :---: |
| **Train** | `294` slices (`29` pts) | **`77` slices (`10` pts)** | `399` slices (`23` pts) | `630` slices (`115` groups) |
| **Validation (`VAL`)** | `52` slices (`6` pts) | **`16` slices (`2` pts)** | `71` slices (`5` pts) | `69` slices (`24` groups) |
| **Held-out Test (`TEST`)** | `74` slices (`6` pts) | **`22` slices (`3` pts)** | `97` slices (`5` pts) | `133` slices (`25` groups) |

Exact benign patient split: `VAL` = `PatBE01 (8), PatBE04 (8)`; `TEST` = `PatBE06 (8), PatBE09 (7), PatBE12 (7)`.

With only **2 benign patients in `VAL`** and **3 benign patients in `TEST`**, patient-level cluster-bootstrap confidence intervals are unreliable (`< 5` benign patients). Raw counts are reported alongside every metric.

## 3. Threshold Selection (`VAL` Only) & 4-Part Evidence Gate (`TEST` Once)

Source: [`reports/benign_check.json`](../reports/benign_check.json) and [`backend/models/ensemble_v2/benign_config.json`](../backend/models/ensemble_v2/benign_config.json) (generated `2026-12-26 17:55:32 UTC`, `config_version = 1.0.0`, elapsed `327.94 s`).

- On **`VAL`**, every threshold from `0.35` through `0.70` gave identical results (`benign_recall = 11/16 = 68.75%`, `malignant -> benign = 0/71 = 0.0%`, `normal -> benign = 1/52 = 1.923%`). Above `0.70`, benign recall declined (`10/16 = 62.5%` at `0.75`). Tie-breaking selected **`0.70`**.

| Gate Condition | Requirement | Result | Status |
| :--- | :---: | :---: | :---: |
| Malignant → Benign flag rate (`VAL` & `TEST`) | `<= 5.0%` | `VAL: 0.0%` (`0/71`), `TEST: 0.0%` (`0/97`) | **PASS** |
| Other-domain `chest_ct` → Benign flag rate (`TEST`) | `<= 5.0%` | `TEST: 0.0%` (`0/133`; Normal `0/14`, Cancer `0/119`) | **PASS** |
| Benign one-vs-rest AUC (`TEST`, slice-level) | `>= 0.75` | **`0.4838`** (patient-level: **`0.5152`**) | **FAIL** |
| Minimum benign patients (`VAL` & `TEST`) | `>= 1` each | `VAL: 2` pts, `TEST: 3` pts | **PASS** |

**Outcome:** `passed = false` → **`auto` resolved to `off`**.

## 4. Validation & Held-Out Test Results

### 4.1 `head_iqoth` 3-Class Performance (`[Normal, Benign, Malignant]`)

| Split / Level | Confusion Matrix (`N / B / M` rows = true) | Benign P / R / F1 | Macro F1 | Benign OvR AUC |
| :--- | :---: | :---: | :---: | :---: |
| **`VAL` slice** (`n=139`, `13` pts, `2` benign pts) | `[[51, 1, 0], [5, 11, 0], [0, 0, 71]]` | `0.9167 / 0.6875 / 0.7857` (`16`) | `0.9101` | `0.9639` *(CI `[0.8971, 1.0]`, unreliable, `880` valid resamples)* |
| **`VAL` patient** (`n=13`, `2` benign pts) | `[[6, 0, 0], [0, 2, 0], [0, 0, 5]]` | `1.0000 / 1.0000 / 1.0000` (`2`) | `1.0000` | `1.0000` *(2 benign pts only)* |
| **`TEST` slice** (`n=193`, `14` pts, `3` benign pts) | `[[59, 15, 0], [20, 2, 0], [0, 0, 97]]` | **`0.1176 / 0.0909 / 0.1026`** (`22`) | **`0.6246`** | **`0.4838`** *(CI `[0.0505, 0.8715]`, unreliable, `958` valid resamples)* |
| **`TEST` patient** (`n=14`, `3` benign pts) | `[[5, 1, 0], [3, 0, 0], [0, 0, 5]]` | **`0.0000 / 0.0000 / 0.0000`** (`3`) | **`0.5714`** | **`0.5152`** *(3 benign pts only)* |

The collapse from `VAL` (`AUC 0.9639` slice / `1.0` patient) to `TEST` (`AUC 0.4838` slice / `0.5152` patient) shows extreme variance across tiny patient cohorts: the head memorized patient-specific cues rather than a generalizable benign-nodule signature. Furthermore, on `TEST`, every single slice with a benign score `>= 0.80` (`3` slices in `[0.8, 0.9)` and `5` slices in `[0.9, 1.0]`) was actually a **healthy Normal slice** (`empirical_benign_rate = 0.0`).

### 4.2 Flag Rates at Threshold `0.70`

| Metric | `VAL` (slices / patients) | `TEST` (slices / patients) |
| :--- | :---: | :---: |
| Benign recall (flagged benign) | `11/16` (`68.75%`) / `1/2` pts | **`1/22` (`4.545%`) / `0/3` pts** |
| **Malignant → Benign (dangerous)** | `0/71` (`0.0%`) / `0/5` pts | `0/97` (`0.0%`) / `0/5` pts |
| **Normal → Benign (false benign flag)** | `1/52` (`1.923%`) / `0/6` pts | **`8/74` (`10.811%`) / `0/6` pts** |
| Other-domain `chest_ct` → Benign | `0/69` (`0.0%`; N `0/14`, C `0/55`) | `0/133` (`0.0%`; N `0/14`, C `0/119`) |

*(Note: on `TEST`, the confusion matrix shows `15/74` Normal slices with Benign as argmax, and `8/74` exceeded the `0.70` flag threshold; meanwhile `20/22` benign slices had Normal as argmax and only `1/22` exceeded `0.70`.)*

### 4.3 What the Main 4-Class Pipeline Predicts on Held-Out Benign Scans

- **`VAL` (`16` benign slices, `2` pts):** `Normal (Healthy Lung): 16` (`0` called Adenocarcinoma or any malignant class `>= 80%`). Agreement with benign check: `conflict: 10`, `consistent: 6` (flagged benign while main Normal confidence `>= 0.90`). Across all `208` `VAL` slices: `consistent: 197`, `conflict: 11`.
- **`TEST` (`22` benign slices, `3` pts):** `Normal (Healthy Lung): 22` (`0` called Adenocarcinoma or any malignant class `>= 80%`). Agreement with benign check: `consistent: 21`, `conflict: 1`. Across all `326` `TEST` slices: `consistent: 317`, `conflict: 9`.

### 4.4 Degradation Responsiveness (`n = 40` Held-Out `TEST` Images)

Evaluated on 10 slices each from `IQ-OTH` Benign, Normal, Malignant, and `chest_ct` (`8` slices were rejected by the gatekeeper at baseline):

| Degradation | Severities | Rejected | Benign Flagged (of 40) | False-Benign Rate (non-benign) | Benign Recall |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `dimming` | `[1.0, 0.70, 0.45, 0.25]` | `[8, 8, 8, 8]` | `[1, 1, 0, 0]` | `[4.55%, 4.55%, 0.0%, 0.0%]` | `[0%, 0%, 0%, 0%]` |
| `jpeg` | `[95, 40, 15, 5]` | `[8, 8, 8, 8]` | `[1, 1, 1, 0]` | `[4.55%, 4.55%, 4.55%, 0.0%]` | `[0%, 0%, 0%, 0%]` |
| `blur` | `[0.0, 1.5, 3.0, 5.0]` | `[8, 8, 8, 8]` | `[1, 1, 0, 0]` | `[4.55%, 4.55%, 0.0%, 0.0%]` | `[0%, 0%, 0%, 0%]` |
| `noise` | `[0.0, 15.0, 30.0, 50.0]` | `[8, 8, 8, 8]` | `[1, 2, 0, 0]` | **`[4.55%, 9.09%, 0.0%, 0.0%]`** | `[0%, 0%, 0%, 0%]` |
| `white_padding` | `[0.0, 0.12, 0.25, 0.40]` | **`[8, 4, 2, 0]`** | `[1, 1, 1, 1]` | `[4.55%, 3.85%, 3.57%, 3.33%]` | `[0%, 0%, 0%, 0%]` |

Two notable findings: (1) mild Gaussian noise (`sigma = 15.0`) doubled false-benign flags from `4.55%` to `9.09%`; (2) adding white padding dropped gatekeeper rejections from `8` down to `0` at `0.40` pad fraction (while keeping benign recall at `0%`).

Figures saved in `reports/figures/`:
- [`benign_confusion_and_auc.png`](../reports/figures/benign_confusion_and_auc.png)
- [`benign_main_pipeline_audit.png`](../reports/figures/benign_main_pipeline_audit.png)
- [`benign_degradation.png`](../reports/figures/benign_degradation.png)

## 5. Limitations & What Data Would Fix It

- **Single-hospital benign labels & tiny patient count:** Only `15` total benign patients (`10` train / `2` val / `3` test) from `IQ-OTH/NCCD`. A single patient drives 33%–50% of the validation/test benign metric.
- **No reliable 2D single-slice separation:** Even visually, benign vs malignant nodules often cannot be separated reliably from one axial 2D slice without 3D volume context, growth tracking over time, or biopsy confirmation.
- **Unvalidated feature kept off:** Do **not** switch `BENIGN_CHECK_MODE` to `demo` for clinical or external evaluation; `demo` is strictly for UI inspection with a prominent `"DEMO - not validated"` ribbon.
- **What would unblock the gate:** Multi-hospital, patient-level, pathology- or longitudinal-CT-confirmed benign nodule datasets with at least ~50–100+ benign patients per split (including challenging benign look-alikes such as hamartomas, granulomas, and calcified vs non-calcified nodules), plus 3D volume / multi-slice evaluation and proper probability calibration on held-out patients before re-running the gate.
- **Required caveat everywhere the panel appears:** *"A benign-looking pattern does not rule out cancer. Benign nodules still need clinical follow-up. Radiologist review is required."*
