<div align="center">

<img src="docs/assets/logo.png" alt="PulmoAI Logo" width="280"/>

# PulmoAI — Pulmonary AI Classification Engine (V2)
### *Scanner-Invariant Multi-Task Tri-Ensemble for Axial Thoracic CT Diagnostics*

[![Deployed on Vercel](https://img.shields.io/badge/Frontend-Deployed%20on%20Vercel-black?style=for-the-badge&logo=vercel)](https://vercel.com)
[![Engine](https://img.shields.io/badge/Engine-V2%20Multi--Task%20CUDA-76B900?style=for-the-badge&logo=nvidia)](backend/v2_ensemble.py)
[![Cross-Hospital Binary](https://img.shields.io/badge/Cross--Hospital%20Binary-99.34%25-brightgreen?style=for-the-badge)](BENCHMARKS.md)
[![IQ-OTH Unseen Patients](https://img.shields.io/badge/IQ--OTH%20Unseen%20AUC-1.000-blue?style=for-the-badge)](BENCHMARKS.md)
[![OOD Gatekeeper](https://img.shields.io/badge/Gatekeeper-Frozen%20DINOv2--Small-00d4b8?style=for-the-badge)](backend/v2_ensemble.py)

<p align="center">
  <b>An end-to-end medical deep learning platform featuring scanner-invariant CT preprocessing, a 2-tier Out-of-Distribution (OOD) modality gatekeeper, and a multi-task Vision Transformer + ConvNet ensemble for axial chest CT analysis.</b>
</p>

[What's New in V2](#whats-new-in-v2) · [Architecture](#system-architecture) · [Diagnostic Classes](#diagnostic-categories) · [Benchmarks](#clinical-benchmarks) · [Confidence & Triage](#confidence-triage) · [Explainability](#explainability-grad-cam) · [Benign Check](#benign-nodule-check) · [Studio UI Updates](#studio-ui-updates) · [Quickstart](#quickstart) · [Repository Structure](#repository-structure)

---

</div>

<a id="whats-new-in-v2"></a>

## 🚀 What's New in V2

The legacy TensorFlow `.h5` models (`DenseNet121+CLAHE`, `EfficientNetV2-S`, `Xception`) and the old Xception centroid have been **removed and replaced** with the V2 PyTorch/Transformers Multi-Task Tri-Ensemble (`backend/models/ensemble_v2/`).

**Why V2 was built:**
An audit of the original single-source `mohamedhanyyy/chest-ctscan-images` dataset revealed severe flaws that hurt real-world generalization on internet-downloaded CT scans:
- **Severe brightness shortcut:** `normal` slices averaged `body_p75 = 200.3–201.2` vs `107.8–132.1` for cancer slices—so the legacy models largely reacted to chest-wall brightness instead of lung pathology.
- **Train/test leakage & duplicates:** `270 / 315` test images shared scan groups with train, `149 / 215` (`69.3%`) `normal` images were exact duplicates, and 3 scan groups (`C0068`, `C0072`, `C0074`) had conflicting class labels.
- **Poor external-hospital generalization:** On unseen **IQ-OTH/NCCD** hospital scans, the legacy ensemble scored only **52.5%** specificity on healthy Normal lungs (falsely flagging 19/40 as Adenocarcinoma) and **70.0%** sensitivity on Malignant lungs (missing 24/80 cancers as Normal).

**Key V2 upgrades:**
1. **Multi-hospital, zero-leakage training (`1,934` clean slices):** Deduplicated, series-grouped `chest_ct` combined with patient-level **IQ-OTH/NCCD** (`89` patients across `Normal`, `Benign`, `Malignant`). Confounded datasets (`lidc_png`, `orvile_ct`) were inspected visually and excluded.
2. **Scanner-invariant 3-channel CT preprocessing ([`backend/ct_preprocess.py`](backend/ct_preprocess.py)):** Strips black/gray/white outer borders (including web/HUD margins), segments & fills the thoracic body silhouette, normalizes intensities inside the body mask (`p2 → 0`, `p90 → 210`), and produces `[NormCT, CLAHE, GammaLungWindow]`.
3. **New Multi-Task Tri-Ensemble (`147.9 MiB` / `~155 MB` total, half the legacy size):**
   - **ConvNeXt-Tiny** (`288×288`, `40%` weight, `53.14 MiB`)
   - **Swin-Tiny** (`224×224`, `40%` weight, `52.58 MiB`)
   - **DINOv2-Small** (`224×224`, `20%` weight, `42.16 MiB`)
   - Trained on RTX 3050 CUDA (AMP fp16) with strong domain-randomization augmentations (affine, brightness/contrast/gamma jitter, noise, blur, JPEG compression, cutout) and 3 joint heads (`4-class subtype`, cross-hospital `Normal vs Malignant`, and `Normal / Benign / Malignant`).
4. **Upgraded 2-Tier OOD Modality Gatekeeper:**
   - **Tier 1 ([`backend/validator.py`](backend/validator.py)):** Validates decode integrity, aspect ratio (`0.75–1.35`), chroma variance (`≤ 6.5`), and blank/uniform guard (`pixel_std ≥ 8.0`). Replaced the brittle corner-darkness/contrast check that falsely rejected valid axial CT scans with gray/white borders or tight crops (including `hero_ct_scan.png`).
   - **Tier 2 ([`backend/v2_ensemble.py`](backend/v2_ensemble.py)):** **Frozen pretrained `DINOv2-Small`** multi-hospital CT manifold centroid (`384-dim`, calibrated on `1,400` CT slices across 2 hospitals, `threshold = 0.522`). All `326/326` unseen test CTs scored **`0.7411–0.9549`** (mean `0.8842`) while all `7/7` OOD negatives scored **`0.0532–0.2534`**.

---

<a id="tech-stack"></a>

## 🛠️ Core Technology Stack

| Domain | Technologies & Frameworks |
| :--- | :--- |
| **Frontend Clinical Studio** | Next.js 16 (Turbopack), React 19, TypeScript 5, CSS Glassmorphism UI |
| **Deep Learning (V2)** | PyTorch (CUDA AMP fp16 / CPU), Hugging Face `transformers` (`ConvNeXt-Tiny`, `Swin-Tiny`, `DINOv2-Small`) |
| **Medical Imaging & Eval** | OpenCV (CLAHE, morphological body masking), Pillow, NumPy, SciPy, scikit-learn |
| **Backend API** | Python 3.10+, HTTP/REST server (`backend/api_server.py`, port `8001`), auto-logging `[Gatekeeper 422]` diagnostics |

---

<a id="system-architecture"></a>

## 🏗️ System Architecture

### End-to-End V2 Inference & Gatekeeper Pipeline

```mermaid
flowchart TD
    A["Axial CT Upload"] --> B["Tier 1 Heuristics<br/>(AR 0.75-1.35, Chroma <= 6.5, Std >= 8.0)"]
    B -->|"Fail"| R1["422 Rejected + Gatekeeper Card"]
    B -->|"Pass"| C["ct_preprocess.py<br/>(Border Strip + Body Mask + 3-Ch Multi-Window)"]
    C --> D["Tier 2: Frozen DINOv2-Small<br/>CT Manifold (cos >= 0.522)"]
    D -->|"Fail (OOD)"| R1
    D -->|"Pass"| E["VALID_READY (Awaiting User Click)"]
    E -->|"Run Tri-Ensemble Consensus"| F["5-View Geometric & Contrast TTA"]
    F --> M1["ConvNeXt-Tiny 288px (40%)"]
    F --> M2["Swin-Tiny 224px (40%)"]
    F --> M3["DINOv2-Small 224px (20%)"]
    M1 --> G["Cross-Hospital Binary + Subtype Fusion"]
    M2 --> G
    M3 --> G
    G --> H["4-Class Diagnosis + Confidence Triage<br/>+ Optional Benign Check (auto -> off)"]
    H -.->|"Async (non-blocking)"| I["POST /api/explain<br/>(ConvNeXt-Tiny Grad-CAM / LayerCAM)"]
```

### Multi-Task Heads & Fusion

Each backbone predicts 3 joint heads from its normalized pooled representation:
- **`head_binary` (2 classes):** `Normal` vs `Malignant` — trained jointly across **both** `chest_ct` and `IQ-OTH/NCCD` so brightness/window shortcuts cannot dominate.
- **`head_subtype` (4 classes):** `Adenocarcinoma`, `Large Cell Carcinoma`, `Normal`, `Squamous Cell Carcinoma` — supervised on `chest_ct` groups.
- **`head_iqoth` (3 classes):** `Normal`, `Benign`, `Malignant` — uses all `1,102` patient-level `IQ-OTH/NCCD` slices (including `115` benign slices) to sharpen lesion representations.

At inference, the ensemble fuses weighted probabilities (`40% ConvNeXt-Tiny + 40% Swin-Tiny + 20% DINOv2-Small`, `malig_threshold = 0.50`) so `P(Normal)` comes from the cross-hospital binary head and malignant mass is distributed proportionally across `[Adenocarcinoma, Large Cell Carcinoma, Squamous Cell Carcinoma]`.

---

<a id="diagnostic-categories"></a>

## 🔬 The 4 Diagnostic Categories

| Class | Type | Clinical Presentation on CT |
| :--- | :--- | :--- |
| **Normal (Healthy Lung)** | Healthy Parenchyma | Clear bilateral lung fields, intact vascular markings, sharp pleural margins. |
| **Adenocarcinoma** | NSCLC (Peripheral) | Subsolid nodules, ground-glass opacities (GGO), or irregular spiculated lesions. |
| **Squamous Cell Carcinoma** | NSCLC (Central Airway) | Hilar or peribronchial cavitary masses, bronchial obstruction, atelectasis. |
| **Large Cell Carcinoma** | NSCLC (Undifferentiated) | Bulky, rapidly expanding peripheral or central lesions prone to central necrosis. |

---

<a id="clinical-benchmarks"></a>

## 📊 Honest Zero-Leakage Benchmarks (Before vs. After)

All V2 test scores are evaluated strictly on **held-out scan groups (`chest_ct`) and held-out patients (`IQ-OTH/NCCD`)** with zero overlap against training/validation:

| Benchmark | Legacy TF Ensemble | **V2 Tri-Ensemble (`40/40/20`)** |
| :--- | :---: | :---: |
| **`IQ-OTH/NCCD` unseen patients (`Normal` vs `Malignant`)** | `64.2%` *(52.5% N / 70.0% M)* | **`100.0%`** *(Sens `100%`, Spec `100%`, AUC `1.000`)* |
| **`chest_ct` unseen groups (`Normal` vs `Cancer`)** | `97.8%` *(45 non-leaked imgs)* | **`98.5%`** |
| **Combined cross-hospital binary (`Normal` vs `Malignant`)** | — | **`99.34%`** *(AUC `1.000`)* |
| **`chest_ct` unseen groups (4-class subtype)** | `51.1%` *(23/45 non-leaked)* | **`63.16%`** *(Macro F1 `69.44%`)* |
| **Model Weights Size** | `~291 MiB` (`.h5` removed) | **`147.9 MiB`** (`.pt` committed in repo) |
| **Warm Inference Latency (5-view TTA)** | CPU-only | **`~285–373 ms`** on RTX 3050 CUDA |

### Live End-to-End API Smoke Tests (`http://127.0.0.1:8001`)
- **`/api/validate` (5/5 PASS):** `normal_lung.png` (`200`, `cos=0.8649`), `hero_ct_scan.png` (`200`, `cos=0.8070`), `case2_rgb_photo.png` (`422 NON_GRAYSCALE_IMAGE`), `case3_chest_xray_rect.png` (`422 INVALID_ASPECT_RATIO`), `case4_brain_mri.png` (`422 OUT_OF_DISTRIBUTION_ANATOMY`).
- **`/api/predict` (6/6 accurate):** `adenocarcinoma.png` (`91.3%`), `large_cell.png` (`93.4%`), `normal_lung.png` (`99.2%`), `squamous_cell.png` (`91.7%`), `adeno_white_pad_40px` (`90.0%`), `adeno_dim_0.5x` (`78.5%`).

### Limitations & Clinical Disclaimer
- Cross-hospital **binary detection (`Normal` vs `Malignant`)** jumped from `64.2%` to **`100.0%`** on unseen `IQ-OTH/NCCD` patients (`99.34%` combined), but **2D histological subtyping** (`Adenocarcinoma` vs `Squamous` vs `Large Cell`) remains harder (`63.16%` non-leaked accuracy, `Macro F1 = 69.44%`).
- Benign pulmonary nodules are excluded from the strict `Normal vs Malignant` binary head during training. An experimental auxiliary benign nodule check (`head_iqoth`) was evaluated and **automatically kept `off`** after failing the evidence gate on held-out patients (see [Benign Nodule Check](#benign-nodule-check) below).
- No 2D image classifier guarantees `100%` accuracy on every arbitrary image from the internet. PulmoAI is strictly for research and decision support—not a substitute for certified radiological or histopathological diagnosis.

---

<a id="benign-nodule-check"></a>

## 🧪 Benign Nodule Check (Experimental — Currently `auto → off`)

PulmoAI wraps the existing auxiliary **`head_iqoth`** (`Normal / Benign / Malignant`, `40/40/20` ensemble weights, 5-view TTA, `VAL`-chosen threshold `0.70`, zero extra forward passes) behind a strict 4-part evidence gate in [`backend/benign/`](backend/benign/). Outputs are uncalibrated **scores**, never "probability of benign". See [`docs/benign_check.md`](docs/benign_check.md), [`docs/DECISIONS_benign.md`](docs/DECISIONS_benign.md), and [`reports/benign_check.json`](reports/benign_check.json).

- **Sample sizes (single hospital: `IQ-OTH/NCCD`):** Train `10` benign patients (`77` slices), `VAL` **`2` benign patients (`16` slices)**, `TEST` **`3` benign patients (`22` slices)** (`chest_ct` has `0` benign labels and is used as an other-domain false-flag check: `69` `VAL` / `133` `TEST` slices).
- **4-part evidence gate outcome: `FAILED` (`auto` resolved to `off`).**
  - Malignant → Benign flag rate `<= 5.0%` (`VAL` & `TEST`): **PASS** (`VAL: 0/71 = 0.0%`, `TEST: 0/97 = 0.0%`).
  - Other-domain `chest_ct` → Benign flag rate `<= 5.0%` (`TEST`): **PASS** (`0/133 = 0.0%`; Normal `0/14`, Cancer `0/119`).
  - Benign one-vs-rest AUC `>= 0.75` (`TEST`, slice-level): **FAIL** (**`0.4838`** slice-level; **`0.5152`** patient-level — vs. `VAL` `0.9639` slice / `1.0` patient on only `2` patients).
  - Minimum `1` benign patient in `VAL` & `TEST`: **PASS** (`VAL: 2`, `TEST: 3`).
- **Additional `TEST` findings at threshold `0.70`:** Benign recall was **`1/22` (`4.545%`, `0/3` pts)**; healthy Normal → Benign false flags reached **`8/74` (`10.811%`, `0/6` pts)**; every slice with benign score `>= 0.80` (`8/8`) was actually a healthy Normal slice. The main 4-class pipeline predicted `Normal (Healthy Lung)` on `22/22` held-out benign `TEST` slices (`16/16` on `VAL`).
- **Degradation findings (`n = 40` held-out `TEST` slices, `8` rejected at baseline):** Mild Gaussian noise (`sigma = 15.0`) doubled false-benign flags from `4.55%` to `9.09%`; adding white padding (`0.0 → 0.40`) dropped gatekeeper rejections from `8 → 0`.
- **Runtime behavior & Decision B2 triage hook:** Because the gate failed, `GET /api/health` reports `benign_mode: "off"`, `POST /api/predict` omits `benign_check`, and the UI hides the panel. When explicitly enabled via `BENIGN_CHECK_MODE=demo` (shows a `"DEMO - not validated"` ribbon) or if a future dataset passes the gate, a flagged benign pattern (`flagged === true`) escalates `confidence_triage.triage_state` from `"confident"` to `"review_recommended"` with reason code `BENIGN_PATTERN_CONFLICT` in `backend/api_server.py`. In development builds only, the `BENIGN DEV` bar (`live | off | consistent | conflict | demo`) previews all states in both the Diagnostic Studio and `ReportModal`. A benign-looking pattern never rules out cancer and always requires radiologist review.

---

<a id="confidence-triage"></a>

## 🛡️ Confidence Calibration & Refer-to-Radiologist Triage

Every `/api/predict` response includes an additive **`confidence_triage`** object (leaving existing `confidence` and probability fields untouched) computed from the **same 5-view TTA forward passes**: calibrated detection & subtype confidence levels, uncertainty signals (member disagreement, TTA stability, gatekeeper margin, subtype entropy), and a 3-state triage label (`confident`, `review_recommended`, `refer_to_radiologist`, or fail-safe `unavailable`).

See [`docs/confidence_triage.md`](docs/confidence_triage.md), [`docs/DECISIONS_confidence.md`](docs/DECISIONS_confidence.md), and [`reports/confidence_triage.json`](reports/confidence_triage.json) for full details:
- **Calibration (`T = 1.0` kept):** Binary temperature scaling (`T_fit = 0.15001`) was rejected because `VAL` had `0/192` binary errors (separable); subtype scaling (`T_fit = 0.9473`) worsened `VAL` ECE.
- **Held-out `TEST` (`n = 304` binary, `36` groups, `2` errors):** `92.11%` confident coverage, `100.0%` confident accuracy, `2/2` errors flagged (`7.29%` correct predictions flagged). *Caveat:* `0` errors on `iqoth` and `2` on `chest_ct` limit statistical power; `22/22` benign nodules were marked `confident`; `subtype_high_conf` (`≥0.65`) scored `65.43%` on `TEST` (`n = 81`) vs `89.47%` on `VAL`.
- **Degradation honesty:** Flagging rose under dimming (`30%→77.5%`), JPEG (`30%→90%`), blur (`30%→87.5%`), and cropping (`30%→70%`), **but failed under additive Gaussian noise** (`27.5%–32.5%` despite accuracy dropping `100%→65.5%`).

---

<a id="explainability-grad-cam"></a>

## 🔍 Explainability (Grad-CAM)

After `/api/predict` finishes, the frontend asynchronously calls **`POST /api/explain`** (proxied via `/api/explain` in Next.js) to render a relative **Model attention** heatmap from **`ConvNeXt-Tiny` (40% of the Tri-Ensemble vote)** on the canonical non-TTA preprocessed view (`Grad-CAM` default on `stages[3]` `9×9`; `LayerCAM` on `stages[2]` `18×18` under **Advanced**). See [`docs/gradcam.md`](docs/gradcam.md) and [`docs/DECISIONS_gradcam.md`](docs/DECISIONS_gradcam.md) for full details.

**Honest held-out validation summary (`n = 200` test images, `0` train/val overlap — [`reports/gradcam_validation.json`](reports/gradcam_validation.json)):**
- **Model dependence (randomization sanity check, `n = 56`):** Passed via Spearman rank correlation inside the body mask (`Grad-CAM` drops to `0.02044` after randomizing heads and `-0.05102` after full randomization; `LayerCAM` drops to `0.18431` → `-0.10461`).
- **Deletion faithfulness (0–50% body-mask pixels replaced with body mean):** **Failed vs. random.** `Grad-CAM` AUC = `0.84997` and `LayerCAM` AUC = `0.87048`, compared with `0.49791` for 5-seed random deletion (beats random on only `28.0%` / `33.5%` of images). `Grad-CAM` stays default because it beat `LayerCAM` on paired deletion AUC (`-0.02051`, 95% CI `[-0.03202, -0.00901]`).
- **Approximate lung focus (`136` `ok` / `64` `low`-quality classical masks; baseline area `0.18951`):** `Grad-CAM` averaged `0.18917` (`0.9532×` baseline, and `0.13033` vs `0.19157` on `iqoth:Malignant`), indicating **chest-wall/shoulder sensitivity persists** despite body masking. `LayerCAM` averaged `0.29542` (`1.56195×` baseline, above baseline on `79.41%` of `ok` scans).
- **Important caveat:** Heatmaps are **not** lesion segmentations and **not** diagnostic evidence; they only reflect relative sensitivity of `ConvNeXt-Tiny` within each scan.

### API Endpoints
- `GET  /api/health` — engine status, active backbones, `triage_available`, `triage_config_version`, `triage_state_counts`, `explain_available`, `benign_mode`, and `benign_config_version` flags
- `GET  /api/samples` — curated sample CT scan metadata
- `POST /api/validate` — 2-tier OOD modality gatekeeper (`200` or `422`)
- `POST /api/predict` — Tri-Ensemble 4-class prediction with 5-view TTA + additive `confidence_triage` (with Decision B2 `BENIGN_PATTERN_CONFLICT` escalation when active) + optional `benign_check` (omitted when `off`; `200` or `422`)
- `POST /api/explain` — `ConvNeXt-Tiny` Grad-CAM / LayerCAM overlay (`target`, `method`, `predicted_class`; `200`, `422` gatekeeper pass-through, or `500 EXPLAIN_FAILED`)

---

<a id="studio-ui-updates"></a>

## 🖥️ Diagnostic Studio, Report & Benchmarks Updates

- **3-column Diagnostic Studio layout:** Moved **Probability Distribution** beneath **Upload CT Scan** in the left column, widened the left track (`350px`) with `repeat(4, minmax(0, 1fr))` and concise labels (`Adeno`, `Squamous`, `Large Cell`, `Normal`) to eliminate side clipping, and stretched all 3 columns (`align-items: stretch`) so their bottom edges align.
- **Integrated diagnostic panels:** Added [`ConfidencePanel`](frontend/src/components/ConfidencePanel.tsx) (level bar, threshold markers, `"Why?"` breakdown, calm non-alarmist refer state), [`BenignCheckPanel`](frontend/src/components/BenignCheckPanel.tsx) (collapsible uncalibrated score bars, conflict banner, `"DEMO - not validated"` ribbon, hidden in `auto → off`), and [`ModelAttentionPanel`](frontend/src/components/ModelAttentionPanel.tsx) (non-blocking async fetch, client-side Turbo/Grayscale colorization, opacity slider `0–100%`, target selector, Advanced `Grad-CAM`/`LayerCAM` toggle, approximate lung-focus badge).
- **Clinical Report Modal ([`ReportModal.tsx`](frontend/src/components/ReportModal.tsx)):** Now renders Consensus Finding, Multi-Class Probabilities, **Confidence & Triage Assessment**, **Benign Nodule Check (Experimental)** (when active on the API or previewed via the dev-only `BENIGN DEV` bar), and the **Model Attention** overlay thumbnail.
- **Benchmarks View ([`BenchmarksView.tsx`](frontend/src/components/BenchmarksView.tsx)):** Added **Trust and Reliability** ([`TrustReliabilitySection.tsx`](frontend/src/components/TrustReliabilitySection.tsx)) and **Benign Class Check (Experimental • Single Hospital)** ([`BenignBenchmarksSection.tsx`](frontend/src/components/BenignBenchmarksSection.tsx)) subsections rendered directly from `frontend/src/data/*_public.json` (no hardcoded values).
- **Branch-merge fixes:** Removed a stray closing brace in `globals.css` after combining feature branches (`3f7ac43`) and mirrored dev-only `BENIGN DEV` preview selections into `ReportModal` (`cbe2597`).

---

<a id="repository-structure"></a>

## 📑 Repository Structure

```text
Tech-Arch-Warriors/
├── frontend/                          # Next.js 16 Clinical Diagnostic Studio
│   ├── src/app/                       # App Router pages & /api/validate, /api/predict, /api/explain proxies
│   ├── src/components/                # DiagnosticStudio, ConfidencePanel, BenignCheckPanel, ModelAttentionPanel,
│   │                                  # TrustReliabilitySection, BenignBenchmarksSection, BenchmarksView, ReportModal
│   ├── src/data/                      # Slim generated JSONs (confidence_triage_public.json, benign_check_public.json)
│   └── public/samples/                # Sample axial CT scans
│
├── backend/                           # V2 Inference API Server & Preprocessing
│   ├── api_server.py                  # REST server (Port 8001): /api/health, /api/validate, /api/predict, /api/explain
│   ├── benign/                        # Evidence-gated head_iqoth benign nodule check (currently auto -> off)
│   ├── confidence/                    # Uncertainty signals, calibration & triage rule (v1.0.0, T=1.0)
│   ├── explain/                       # ConvNeXt-Tiny Grad-CAM / LayerCAM, approx. lung mask & rendering
│   ├── v2_ensemble.py                 # V2 PyTorch Multi-Task Tri-Ensemble + Frozen DINOv2 Gatekeeper
│   ├── ct_preprocess.py               # Scanner-invariant border strip + body mask + 3-channel windowing
│   ├── validator.py                   # Tier 1 pixel/geometry/blank heuristics & ScanValidationError
│   ├── models/ensemble_v2/            # Committed V2 weights & calibration/triage/benign artifacts
│   │   ├── convnext_tiny.pt           # 53.14 MiB (fp16 state dict)
│   │   ├── swin_tiny.pt               # 52.58 MiB (fp16 state dict)
│   │   ├── dinov2_small.pt            # 42.16 MiB (fp16 state dict)
│   │   ├── dinov2_frozen_centroid.npy # 384-dim multi-hospital CT centroid
│   │   ├── dinov2_frozen_stats.json   # Gatekeeper calibration metadata (thr=0.522)
│   │   ├── calibration.json           # Optimal ensemble weights & test metrics (untouched)
│   │   ├── triage_config.json         # Validated triage thresholds (v1.0.0, T=1.0)
│   │   ├── benign_config.json         # Benign gate outcome (v1.0.0, thr=0.70, resolved=off)
│   │   └── manifest.json              # Model specs & class metadata
│   └── requirements.txt               # Backend Python dependencies
│
├── scripts/                           # Reproducible V2 Data, Training & Evaluation Scripts
│   ├── build_splits_and_cache.py      # Leak-free grouped splits + 288x288x3 preprocessing cache
│   ├── train_multitask_ensemble.py    # RTX 3050 AMP fp16 trainer for ConvNeXt, Swin, and DINOv2
│   ├── evaluate_and_calibrate_v2.py   # 5-view TTA evaluation & VAL-based calibration
│   ├── evaluate_gradcam.py            # Deletion, randomization & lung-focus validation
│   ├── evaluate_confidence_triage.py  # Calibration, signal analysis, cluster-bootstrap & degradation eval
│   ├── evaluate_benign_check.py       # 3-class head_iqoth eval, 4-part evidence gate & degradation eval
│   └── smoke_explain_live.py          # Live /api/explain sample smoke test
│
├── tests/                             # pytest suites + golden /api/predict regression fixtures
│   ├── test_gradcam.py                # CAM range, geometry, hook cleanup, 422/200 & golden regression
│   ├── test_confidence_triage.py      # Signals, rule table, fail-safe unavailable & golden regression
│   └── test_benign_check.py           # Fusion math, 4-part gate, modes, missing config & golden regression
│
├── reports/                           # Executed evaluation JSONs, recon notes & generated figures
├── BENCHMARKS.md                      # Detailed V2 zero-leakage benchmarks, §6 Reliability & §7 Benign Check
└── docs/                              # gradcam.md, confidence_triage.md, benign_check.md & DECISIONS_*.md
```

*(Note: `Lung-cancer-model-train/` retains the original legacy training scripts for historical reference, while all legacy `.h5` weights and Xception centroid files have been removed.)*

---

<a id="quickstart"></a>

## 🚀 Quickstart: Clone & Run Locally

### 1. Clone the Repository
The V2 `.pt` weights and frozen DINOv2 centroid are committed directly in `backend/models/ensemble_v2/` (each file `< 55 MiB`), so a standard clone includes them:

```bash
git clone https://github.com/soubh2ik-source/Tech-Arch-Warriors.git
cd Tech-Arch-Warriors
```

### 2. Start the V2 Backend API Server (Port `8001`)

```bash
pip install -r backend/requirements.txt
python -u backend/api_server.py
```

*(On Windows with a CUDA-enabled Python installation, e.g., `C:\Python314\python.exe -u backend\api_server.py`, inference automatically runs on GPU; otherwise it runs on CPU.)*

- Health endpoint: `http://localhost:8001/api/health` (returns `version: "3.0.0-v2-multitask"`, `active_engine: "v2_multitask_scanner_invariant"`)

### 3. Start the Frontend Studio (Port `3000`)

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:3000` in your browser.

### 4. Reproducing V2 Training (Optional)
Download the source datasets via Kaggle CLI (`mohamedhanyyy/chest-ctscan-images`, `hamdallak/the-iq-othnccd-patient-level-lung-cancer-dataset`, and `rajandasguptaml/chest-ct-scan-images-copies-series-and-folds`) into `data/raw/`, then run:

```bash
python -u scripts/build_splits_and_cache.py
python -u scripts/train_multitask_ensemble.py
python -u scripts/evaluate_and_calibrate_v2.py
```

### 5. Running Test Suites & Re-running Evaluation Reports (Optional)

```bash
python -m pytest -v tests/test_gradcam.py tests/test_confidence_triage.py tests/test_benign_check.py
```

*(Optionally set `BENIGN_CHECK_MODE=demo` before starting `backend/api_server.py` to force the unvalidated benign nodule check panel on for UI inspection only; default is `auto`, which resolves to `off`.)*

---

## 👥 Acknowledgements

- **Maintainers:** [Tech Arch Warriors](https://github.com/soubh2ik-source)
- **Datasets:**
  - [Chest CT-Scan Images Dataset](https://www.kaggle.com/datasets/mohamedhanyyy/chest-ctscan-images) (Mohamed Hany)
  - [IQ-OTH/NCCD Patient-Level Lung Cancer Dataset](https://www.kaggle.com/datasets/hamdallak/the-iq-othnccd-patient-level-lung-cancer-dataset)
  - [Chest CT-Scan Images: Copies, Series & Folds Audit](https://www.kaggle.com/datasets/rajandasguptaml/chest-ct-scan-images-copies-series-and-folds)
- **Pretrained Backbones:** `facebook/convnext-tiny-224`, `microsoft/swin-tiny-patch4-window7-224`, `facebook/dinov2-small` via Hugging Face `transformers`.

<div align="center">

---

*PulmoAI is intended for clinical decision support and investigational research. Always correlate algorithmic predictions with certified radiological review and histopathological confirmation.*

</div>
