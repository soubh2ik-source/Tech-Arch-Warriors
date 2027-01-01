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

[What's New in V2](#whats-new-in-v2) · [Architecture](#system-architecture) · [Benchmarks](#clinical-benchmarks) · [Confidence & Triage](#confidence-triage) · [Possible Results](#conformal-prediction-sets) · [Cutoff Explorer](#cutoff-explorer) · [Explainability](#explainability-grad-cam) · [Benign Check](#benign-nodule-check) · [Multi-Slice & DICOM](#multi-slice-dicom) · [PDF Report](#pdf-report-export) · [Plain-Language UI](#plain-language-ui) · [Deployment](#public-deployment) · [Quickstart](#quickstart) · [Repository Structure](#repository-structure)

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
| **Medical Imaging & Eval** | OpenCV (CLAHE, morphological body masking), Pillow, NumPy, SciPy, scikit-learn, `pydicom` (in-memory HU windowing & PHI stripping), Matplotlib |
| **Client PDF & UI** | `pdf-lib` (lazy client-side formal A4 PDF export), plain-language glossary & copy checker |
| **Backend API** | Python 3.10+, hardened `ThreadingHTTPServer` (`backend/api_server.py`, port `8001`; `7860` in Docker), CORS allowlist, rate limiter, bounded concurrency |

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

## 📊 Honest Zero-Leakage Benchmarks (With Cluster-Aware 95% Ranges)

All V2 test scores are evaluated strictly on **held-out scan groups (`chest_ct`) and held-out patients (`IQ-OTH/NCCD`)** with zero overlap against training/validation. Because slices from the same patient or scan series are correlated, headline ranges resample whole **patients** or **scan groups** (`10,000` stratified bootstrap draws). **Every benchmark below is flagged `Small test`** (`< 30` independent units or `< 10` in the smaller class).

> **Not a paired comparison:** Earlier TensorFlow models (removed) were tested on **different scans** (`120` `IQ-OTH` images with unknown patient grouping, and `45` non-leaked `chest_ct` images), so they cannot be re-run on V2's held-out patients. Legacy ranges below are approximate scan-level Wilson intervals.

| Benchmark | Earlier TF Ensemble *(approx., diff. scans)* | **V2 Tri-Ensemble (`40/40/20`)** | **Cluster-Aware 95% Range & Test Size** |
| :--- | :---: | :---: | :--- |
| **`IQ-OTH/NCCD` unseen patients (`Normal` vs `Malignant`)** | `64.2%` (`77/120`, `55.2–72.2%`) | **`100.0%`** (`171/171`) | **At least `71.5%`** across `11` patients (`171` slices: `6` N, `5` M) — *Small test* |
| **`IQ-OTH/NCCD` healthy specificity** | `52.5%` (`21/40`, `37.4–67.1%`) | **`100.0%`** (`74/74`) | **At least `54.0%`** across `6` patients (`74` slices) — *Small test* |
| **`IQ-OTH/NCCD` malignant sensitivity** | `70.0%` (`56/80`, `59.2–79.0%`) | **`100.0%`** (`97/97`) | **At least `47.8%`** across `5` patients (`97` slices) — *Small test* |
| **`IQ-OTH/NCCD` ROC AUC** | — | **`1.000`** | Perfect separation on `11` patients (`6` N, `5` M); **interval not reliable** — *Small test* |
| **`chest_ct` unseen groups (`Normal` vs `Cancer`)** | `97.8%` (`44/45`, `88.4–99.7%`) | **`98.50%`** (`131/133`) | **`95.2%–100.0%`** (`133` slices, `25` scan groups: `3` N, `22` Cancer) — *Small test* |
| **Combined cross-hospital binary (`Normal` vs `Malignant`)** | — | **`99.34%`** (`302/304`) | **`98.1%–100.0%`** (`304` slices, `36` units: `9` N, `27` M) — *Small test* |
| **Combined cross-hospital ROC AUC** | — | **`1.000`** | Perfect separation on `36` units (`9` N, `27` M); **interval not reliable** — *Small test* |
| **`chest_ct` unseen groups (4-class subtype)** | `51.1%` (`23/45`, `37.0–65.1%`) | **`63.16%`** (`84/133`) | **`42.4%–82.0%`** (`133` slices, `25` groups: `13` A, `4` L, `3` N, `5` S) — *Small test* |
| **`chest_ct` unseen groups (4-class macro F1)** | — | **`69.44%`** | **`39.1%–81.3%`** (`133` slices, `25` scan groups) — *Small test* |
| **Model Weights Size** | `~291 MiB` (`.h5` removed) | **`147.9 MiB`** (`.pt` committed in repo) | — |
| **Warm Inference Latency (5-view TTA)** | CPU-only | **`159.1 ms` model median** *(p95 `177.9 ms`)* | `220` warm runs on RTX 3050 (`157.3–160.7 ms` p50; HTTP API incl. gatekeeper was `~285–373 ms`) |

*How to read these ranges:* A 95% range shows where the true score most likely lies within these same two hospitals' scans — **not** a guarantee for new hospitals, scanners, or populations. For zero-error scores, we report the exact unit-level Clopper-Pearson lower bound (`"at least X%"`) instead of `"100% (100–100%)"`. Full methodology, coverage simulation, and forest plot: [`docs/benchmark_intervals_methods.md`](docs/benchmark_intervals_methods.md), [`BENCHMARKS.md`](BENCHMARKS.md), and [`reports/figures/benchmark_forest_plot.png`](reports/figures/benchmark_forest_plot.png).

*Regenerate all cached test predictions, reconciliation checks, intervals, and the forest plot with one command:*
```bash
python scripts/compute_benchmark_intervals.py
```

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

<a id="conformal-prediction-sets"></a>

## 🎯 Possible Results List (Conformal Prediction Sets — Experimental)

Every `/api/predict` response also returns an additive, SHA-256 fingerprint-checked **`prediction_set`** field (`conformal_available` / `conformal_config_version` on `GET /api/health`) — **without changing the headline prediction or probabilities**. Instead of showing only one label, [`PossibleResultsPanel`](frontend/src/components/PossibleResultsPanel.tsx) lists the lung groups that could still match the scan, hooks into triage (`DETECTION_UNSURE` → `refer_to_radiologist`; `CANCER_TYPE_UNSURE` → `SUBTYPE_UNCERTAIN`), appears in `Benchmarks` ([`ConformalBenchmarksSection`](frontend/src/components/ConformalBenchmarksSection.tsx)) and `ReportModal` / formal PDF exports, and hides cleanly if the model fingerprint changes. See [`docs/conformal_prediction.md`](docs/conformal_prediction.md) and [`docs/DECISIONS_conformal.md`](docs/DECISIONS_conformal.md).

- **Method chosen strictly on `VAL` (`121` 4-class slices / `30` units; `TRAIN` unused):** Cluster-weighted marginal `LAC` (`lac_cw_marginal_90`, nominal goal **`90%`**, `q = 0.718195`, flagged **`experimental` / `small_sample_flag: true`** because `Large Cell` has only `8` slices / `4` groups and `Squamous` has `7` slices / `4` groups in `VAL`).
- **One-shot held-out `TEST` verification (`207` 4-class slices / `31` units):** **`83.1%`** coverage (**`95%` cluster CI `71.0–94.5%`**, `6.9 pp` below the `90%` goal), average list size **`1.16`** (`84.1%` singletons, `15.9%` two-group lists, `0` raw empty sets). Per-class: `Adenocarcinoma` **`91.8%`** (`85.4–100.0%`), `Large Cell` **`73.3%`** (`0.0–97.1%`, *small*), `Normal` **`100.0%`** (`100.0–100.0%*`, *small degenerate bootstrap*), **`Squamous` `39.5%` (`25.0–80.0%`, *small — below `90%` goal beyond `95%` CI*)**.
- **Detection-level & benign check:** Combined binary (`304` slices / `36` units) reached **`100.00%`** (`0/216` missed-cancer sets; `0/97` on `IQ-OTH Malignant`). All **`22/22`** unseen `IQ-OTH Benign` slices (`3` patients) returned **`Normal only`** (excluded from calibration and guarantees).
- **Shift stress test (`48` held-out `TEST` scans):** Coverage fell under dimming (`62.5%`) and JPEG (`68.8%–70.8%`), and **collapsed to `25.0%` (`100.0%` missed-cancer sets)** under synthetic Gaussian noise (`noise_15` / `noise_30`).
- **Caveat:** Average over many exchangeable scans from these two hospitals only — **not** a per-scan probability, **not** valid on new hospitals or benign nodules, and **not** a diagnosis or clearance.

---

<a id="cutoff-explorer"></a>

## 🎚️ Cutoff Explorer (Interactive Trade-Off Preview)

An interactive **Cutoff explorer** (`"Explore the cutoff"` in Diagnostic Studio and on the Benchmarks page) lets you slide the Normal-vs-Malignant cutoff across **`0.05–0.95`** using the shared Python/TypeScript decision rule ([`backend/decision.py`](backend/decision.py), [`frontend/src/lib/decision.ts`](frontend/src/lib/decision.ts)) and inspect a **trade-off chart** (ROC curve), score spread histogram, cluster-aware 95% ranges, and an adjustable **1,000-scan example calculator** (plus optional `"Cutoff setting used"` section in `ReportModal` / PDF export when custom ≠ `0.50`). See [`docs/cutoff_explorer.md`](docs/cutoff_explorer.md) and [`docs/DECISIONS_cutoff.md`](docs/DECISIONS_cutoff.md).

- **Session-only & safe:** Never changes the server default (`0.50`), resets on every new scan, keeps the standard `0.50` result visible alongside any custom cutoff, warns prominently if a custom cutoff flips a scan to `Normal`, flags extra missed `TEST` cancers when raised above `0.50`, flags extreme edges (`<= 0.10`, `>= 0.90`, or `< 5` nearby scores), and pauses automatically if the model fingerprint changes.
- **Full-width Studio layout:** Clicking **Explore the cutoff** (**Open below**) inside the **Result** column opens the explorer cleanly at full width directly below the 3-column Studio grid (`4`-column presets on desktop, `2` at `<=960px`, `1` at `<=720px`) so all 3 columns stay compact and balanced.
- **Presets chosen strictly on `VAL` (`192` binary slices / `35` units; `IQ-OTH Benign` excluded):** **`Standard 0.50`**, **`Balanced 0.50`** (`45` tied cutoffs across the clean gap `[0.19, 0.63]`), **`Catch more cancers 0.65`** (highest `VAL` cutoff keeping ≥ `99%` caught), and **`Fewer false alarms 0.19`** (lowest `VAL` cutoff keeping ≥ `99%` healthy quiet) — the apparent inversion is documented transparently as an artifact of clean separation on a small `VAL` set (`9` healthy units).
- **Held-out `TEST` highlights (`304` slices / `36` units, `AUC = 1.0000` degenerate across all views):** At **`0.50`**, combined `TP=216, FN=0, TN=86, FP=2` (cancer caught `100.0%`, exact unit CP `87.2–100.0%`; healthy quiet `97.7%`, bootstrap `91.5–100.0%`); `chest_ct` (`133/25`) had `FP=2` (`85.7%`, `60.0–100.0%`); `iqoth` (`171/11`) had `FP=0`. Raising the cutoff to **`0.90`** missed **`29` cancer scans** (`86.6%` caught, `69.7–98.8%`). Data lives in [`reports/roc_data.json`](reports/roc_data.json) & [`frontend/src/data/roc_data_public.json`](frontend/src/data/roc_data_public.json) (aggregate counts only; zero images or per-scan records).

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
- `GET  /api/health` — readiness & capability flags (`ready`, `device`, `tta_views`, `env`, `triage_available`, `triage_config_version`, `triage_state_counts`, `conformal_available`, `conformal_config_version`, `model_fingerprint`, `default_cutoff`, `explain_available`, `benign_mode`, `benign_config_version`, `dicom_supported`, `multi_slice_supported`, `max_series_slices`)
- `GET  /api/samples` — curated sample CT scan metadata
- `POST /api/validate` — 2-tier OOD modality gatekeeper (`200` or `422`)
- `POST /api/predict` — Tri-Ensemble 4-class prediction with 5-view TTA + additive `confidence_triage` (with conformal `DETECTION_UNSURE` / `CANCER_TYPE_UNSURE` and Decision B2 `BENIGN_PATTERN_CONFLICT` hooks) + `prediction_set` + `decision` + optional `benign_check` (omitted when `off`; `200`, `422`, `429`, or `503`)
- `POST /api/explain` — `ConvNeXt-Tiny` Grad-CAM / LayerCAM overlay (`target`, `method`, `predicted_class`; `200`, `422` gatekeeper pass-through, or `500 EXPLAIN_FAILED`)
- `POST /api/predict_series` — multipart upload for single `.dcm`, multi-slice `.dcm`/`.png`/`.jpg`/`.webp`, or `.zip` archive (max `250` slices, strict in-memory PHI stripping, HU window presets `lung | mediastinum | auto`, rolling 3-slice peak aggregation; `200` or `422 NO_VALID_CT_SLICES`)

---

<a id="multi-slice-dicom"></a>

## 🩻 Multi-Slice & DICOM Series Upload

Upload a single `.dcm` file, multiple `.dcm`/`.png`/`.jpg` axial CT slices, or a `.zip` archive in **`Multi-Slice / DICOM`** mode:
- **In-memory DICOM safety ([`backend/dicom_utils.py`](backend/dicom_utils.py)):** Extracts Hounsfield Units (`RescaleSlope` / `RescaleIntercept`), handles `MONOCHROME1` inversion, applies CT window presets (`lung: -600/1500`, `mediastinum: 40/400`, `auto`), guards against zip-slip paths, enforces `MAX_SERIES_SLICES = 250`, and **strips all patient/institution/date/UID/private/PN PHI tags** strictly in memory before any logging or API response.
- **Deterministic anatomical sorting:** `ImagePositionPatient[2]` → `SliceLocation` → `InstanceNumber` → natural filename order.
- **Patient-level aggregation ([`backend/series_aggregator.py`](backend/series_aggregator.py)):** Contiguous **3-slice rolling peak window (`rolling_3slice_peak_fusion`)** prevents a single noisy outlier slice from triggering a false alarm while still catching multi-slice tumors; conservatively escalates patient-level triage if the peak slice or a high share of slices trigger review/refer.
- **Interactive UI:** [`SliceSliderViewer`](frontend/src/components/SliceSliderViewer.tsx) (`←`/`→`/`Space`, `5 fps` play/pause cine loop, peak & rejected ticks, Gatekeeper 422 overlay on rejected slices) + [`SliceProbabilityCurve`](frontend/src/components/SliceProbabilityCurve.tsx) (click/drag bidirectional sync, `50%` threshold, optional subtype curves) + **side-by-side** layout with `ModelAttentionPanel` whenever both appear together.
- *Transfer-syntax caveat:* Uncompressed CT DICOMs work out of the box via `pydicom>=2.4.0`. Compressed JPEG/JPEG2000/JPEG-LS DICOMs return a clear per-slice `DICOM_DECODE_FAILED` notice recommending optional `pylibjpeg` + `pylibjpeg-libjpeg`.

---

<a id="pdf-report-export"></a>

## 📄 Formal White-Page A4 PDF Report Export

[`ReportModal.tsx`](frontend/src/components/ReportModal.tsx) renders matching **UI preview, print preview, and client-side downloaded PDF** (formal white-page A4, ≤ 2 pages, navy accent, grayscale-legible, permanent disclaimers on every page, blank optional reviewer-notes section, optional sanitized 40-char case label, zero prescription/doctor/patient-ID fields) built entirely in the browser via lazily loaded `pdf-lib` (`1.17.1`, MIT). See [`docs/pdf_report.md`](docs/pdf_report.md) and [`docs/DECISIONS_pdf_report.md`](docs/DECISIONS_pdf_report.md).

---

<a id="plain-language-ui"></a>

## 💬 Plain-Language UI & Glossary

User-facing copy across pages, modals, tooltips, and backend messages follows the always-on writing rule in [`.agents/rules/plain-language-ui.md`](.agents/rules/plain-language-ui.md), backed by [`frontend/src/components/GlossaryTooltip.tsx`](frontend/src/components/GlossaryTooltip.tsx), [`frontend/src/content/glossary.ts`](frontend/src/content/glossary.ts), [`docs/plain-language-glossary.md`](docs/plain-language-glossary.md), and the automated copy checker `node scripts/check-copy.mjs`. Safety caveats and numbers are never softened or altered.

---

<a id="public-deployment"></a>

## ☁️ Public Backend Deployment *(Prepared — Not Deployed Yet)*

- **Hardening ([`backend/security.py`](backend/security.py)):** `ThreadingHTTPServer`, strict `ALLOWED_ORIGINS` CORS allowlist, pre-read upload limit (`10 MB`), header-only decompression-bomb guard (`16 MP`), per-IP rate limiting (`429` + `Retry-After`), bounded inference concurrency (`503`), generic error bodies, security headers, `SIGTERM` graceful shutdown, and non-root `UID 1000`.
- **Portable CPU container:** [`backend/Dockerfile`](backend/Dockerfile) (`python:3.11-slim`, CPU-only PyTorch, baked offline `HF_HOME`, `HF_HUB_OFFLINE=1`), [`backend/requirements-deploy.txt`](backend/requirements-deploy.txt), [`backend/requirements-deploy.lock`](backend/requirements-deploy.lock) (local Windows Python `3.14` snapshot — regenerate inside the Linux Python `3.11` container on deploy day), and [`scripts/assemble_hf_space.py`](scripts/assemble_hf_space.py) (provisional HF Spaces Docker SDK target; `deploy/hf-space/` is gitignored as a generated artifact).
- **Direct frontend wiring:** When `NEXT_PUBLIC_API_BASE_URL` is set, the browser calls the backend directly (bypassing Vercel's `4.5 MB` serverless body limit checked `2026-12-31` — re-verify before deploying) and shows a calm waking-up banner with backoff + privacy notice. When unset, local `/api/*` proxies are used.
- **Re-runnable readiness gate:** `python scripts/predeploy_check.py` (reads [`deploy/smoke_routes.json`](deploy/smoke_routes.json)) writes `reports/predeploy_report.md`. See [`docs/deployment.md`](docs/deployment.md) and [`docs/DEPLOY_STEPS.md`](docs/DEPLOY_STEPS.md) (*TO DO LATER*).

---

<a id="studio-ui-updates"></a>

## 🖥️ Diagnostic Studio, Report & Benchmarks Updates

- **3-column Diagnostic Studio layout:** Probability Distribution / Match Scores sits beneath **Upload CT Scan** in the left column with aligned bottom edges across all 3 columns; clicking **Explore the cutoff** opens the full-width [`CutoffExplorer`](frontend/src/components/CutoffExplorer.tsx) directly below the grid so all 3 columns stay balanced; **Per-Slice Probability Curve** and **Model attention** automatically render **side by side** whenever both are visible (stacking cleanly on narrow screens).
- **Integrated diagnostic panels:** [`ConfidencePanel`](frontend/src/components/ConfidencePanel.tsx), [`PossibleResultsPanel`](frontend/src/components/PossibleResultsPanel.tsx), [`BenignCheckPanel`](frontend/src/components/BenignCheckPanel.tsx), [`CutoffExplorer`](frontend/src/components/CutoffExplorer.tsx), [`ModelAttentionPanel`](frontend/src/components/ModelAttentionPanel.tsx), [`SliceSliderViewer`](frontend/src/components/SliceSliderViewer.tsx), [`SliceProbabilityCurve`](frontend/src/components/SliceProbabilityCurve.tsx), [`GlossaryTooltip`](frontend/src/components/GlossaryTooltip.tsx), server waking-up banner, and upload privacy notice. Both **Possible results list** and **Cutoff setting used** (when custom ≠ `0.50`) also integrate into [`ReportModal`](frontend/src/components/ReportModal.tsx) and the client-side A4 PDF export with automatic section renumbering.
- **Benchmarks View ([`BenchmarksView.tsx`](frontend/src/components/BenchmarksView.tsx)):** Fully data-driven from [`benchmark_intervals_public.json`](frontend/src/data/benchmark_intervals_public.json) (legacy hardcoded 315-scan cards removed!), displaying cluster-aware 95% dot-and-whisker bars, `Small test` badges, `"at least X%"` bounds for zero-error scores, non-paired legacy disclaimer, expandable **Technical details**, plus [`TrustReliabilitySection`](frontend/src/components/TrustReliabilitySection.tsx), [`ConformalBenchmarksSection`](frontend/src/components/ConformalBenchmarksSection.tsx), [`CutoffExplorer`](frontend/src/components/CutoffExplorer.tsx) (`benchmarks` mode), and [`BenignBenchmarksSection`](frontend/src/components/BenignBenchmarksSection.tsx).

---

<a id="repository-structure"></a>

## 📑 Repository Structure

```text
Tech-Arch-Warriors/
├── .agents/                           # Repo rules & workflows (incl. plain-language-ui.md)
├── .github/workflows/backend-ci.yml   # Hardening & container smoke CI workflow
├── deploy/smoke_routes.json           # Data-driven smoke route manifest
├── frontend/                          # Next.js 16 Clinical Diagnostic Studio
│   ├── src/app/                       # App Router pages & /api/{health,validate,predict,explain,predict_series}
│   ├── src/components/                # DiagnosticStudio, SliceSliderViewer, SliceProbabilityCurve, ConfidencePanel,
│   │                                  # PossibleResultsPanel, BenignCheckPanel, CutoffExplorer, ModelAttentionPanel,
│   │                                  # GlossaryTooltip, BenchmarksView, ConformalBenchmarksSection, ReportModal
│   ├── src/content/                   # glossary.ts, reportCopy.ts
│   ├── src/data/                      # benchmark_intervals_public.json, confidence_triage_public.json,
│   │                                  # conformal_public.json, roc_data_public.json, benign_check_public.json
│   ├── src/lib/decision.ts            # Shared cutoff decision rule & 1,000-scan example calculator
│   ├── src/lib/pdf/                   # Pure browser/Node formal A4 PDF builder (pdf-lib)
│   ├── tests/                         # pdfReport.test.mjs, decisionParity.test.mjs
│   └── public/samples/                # Sample axial CT scans
│
├── backend/                           # V2 Inference API Server & Preprocessing
│   ├── api_server.py                  # Hardened ThreadingHTTPServer (Port 8001; 7860 in Docker)
│   ├── security.py                    # CORS allowlist, rate limiter, concurrency gate, pixel-bomb & path guards
│   ├── dicom_utils.py                 # In-memory DICOM parsing, PHI stripping, HU windowing & series sorting
│   ├── series_aggregator.py           # Rolling 3-slice peak fusion & patient triage escalation
│   ├── benign/                        # Evidence-gated head_iqoth benign nodule check (currently auto -> off)
│   ├── confidence/                    # Uncertainty signals, calibration & triage rule (v1.0.0, T=1.0)
│   ├── conformal/                     # Experimental split conformal prediction sets (LAC/APS/RAPS, fingerprint-checked)
│   ├── decision.py                    # Shared cutoff decision function, model fingerprint & base-rate calculator
│   ├── explain/                       # ConvNeXt-Tiny Grad-CAM / LayerCAM, approx. lung mask & rendering
│   ├── v2_ensemble.py                 # V2 PyTorch Multi-Task Tri-Ensemble + Frozen DINOv2 Gatekeeper (CPU/CUDA/offline)
│   ├── ct_preprocess.py               # Scanner-invariant border strip + body mask + 3-channel windowing
│   ├── validator.py                   # Tier 1 pixel/geometry/blank/pixel-bomb heuristics & ScanValidationError
│   ├── Dockerfile                     # Portable python:3.11-slim CPU-only container (non-root UID 1000)
│   ├── requirements-deploy.txt / lock # Pinned CPU deploy deps & local Python 3.14 snapshot
│   ├── models/ensemble_v2/            # Committed V2 weights (.pt) & calibration/triage/benign/conformal configs
│   └── requirements.txt               # Backend Python dependencies (incl. pydicom>=2.4.0)
│
├── scripts/                           # Reproducible Data, Training, Evaluation & Verification Scripts
│   ├── benchmark_intervals/           # Wilson, Clopper-Pearson, cluster bootstrap, coverage sim & forest plot
│   ├── compute_benchmark_intervals.py # One-command cache, reconciliation, 95% CIs & forest plot generator
│   ├── calibrate_conformal.py         # VAL-only conformal method selection & quantile calibration
│   ├── evaluate_conformal.py          # One-shot TEST verification, shift stress test & conformal figures
│   ├── simulate_conformal.py          # Synthetic i.i.d. / Mondrian / clustered conformal coverage checks
│   ├── compute_roc_data.py            # VAL presets + TEST ROC/histogram/CI grid -> roc_data*.json
│   ├── assemble_hf_space.py           # Builds gitignored deploy/hf-space/ bundle
│   ├── predeploy_check.py             # Re-runnable readiness gate -> reports/predeploy_report.md
│   ├── load_test_deploy.py            # CPU latency & RSS load-test script
│   ├── check-copy.mjs                 # Plain-language copy & readability checker
│   ├── check_benchmark_numbers.mjs    # Verifies BenchmarksView.tsx has zero hardcoded benchmark numbers
│   ├── verify_pdf_samples.py          # Renders & checks formal PDF sample fixtures
│   └── build_splits_and_cache.py / train_multitask_ensemble.py / evaluate_*.py / smoke_explain_live.py
│
├── tests/                             # pytest suites + golden regression fixtures
│   ├── test_dicom_series.py           # PHI stripping, HU windowing, sorting, zip-slip, aggregator & /api/predict_series
│   ├── test_benchmark_intervals.py    # Clopper-Pearson, Wilson, degenerate scores, cluster bootstrap & schema
│   ├── test_conformal.py              # Split conformal scores, Mondrian fallbacks, fingerprint & API hooks
│   ├── test_cutoff_explorer.py        # Shared decision vectors, VAL preset discipline, ROC invariants & API fields
│   ├── test_deploy_hardening.py       # Security, 413/415/429/503, CORS, offline startup & parity tests
│   └── test_gradcam.py / test_confidence_triage.py / test_benign_check.py
│
├── reports/                           # Executed JSONs, reconciliation, PDF samples, conformal/ROC artifacts & caches
├── BENCHMARKS.md                      # Zero-leakage benchmarks w/ 95% CIs, conformal, cutoff, §6 Reliability & §7 Benign
└── docs/                              # gradcam, confidence_triage, conformal_prediction, cutoff_explorer, benign_check,
                                       # benchmark_intervals_methods, plain-language, pdf_report, deployment & DECISIONS_*.md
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

### 5. Running Test Suites & Quality Checks (Optional)

```bash
# Python regression, DICOM/multi-slice, interval, conformal, cutoff & deploy hardening tests
RATE_LIMIT_PER_MIN=0 python -m pytest -v tests/test_dicom_series.py tests/test_benchmark_intervals.py tests/test_conformal.py tests/test_cutoff_explorer.py tests/test_gradcam.py tests/test_confidence_triage.py tests/test_benign_check.py tests/test_deploy_hardening.py

# Regenerate benchmark confidence intervals, conformal calibration/eval, and ROC cutoff data
python scripts/compute_benchmark_intervals.py
python scripts/calibrate_conformal.py
python scripts/evaluate_conformal.py
python scripts/compute_roc_data.py

# Frontend PDF tests, decision-rule parity check, copy check & hardcoded-number guard
node --test frontend/tests/pdfReport.test.mjs
node --test frontend/tests/decisionParity.test.mjs
node scripts/check-copy.mjs
node scripts/check_benchmark_numbers.mjs

# Re-runnable pre-deployment readiness gate
python scripts/predeploy_check.py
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
