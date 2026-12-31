# Phase 0 Recon: Benchmark Definitions, Split Counts & Legacy Provenance

**Branch:** `feature/benchmark-intervals` (from `main` @ `931d69e`)  
**Sources inspected:** `scripts/build_splits_and_cache.py`, `scripts/evaluate_and_calibrate_v2.py`, `backend/v2_ensemble.py`, `backend/models/ensemble_v2/calibration.json`, `backend/models/ensemble_v2/manifest.json`, `data/processed/splits.json`, `README.md`, `BENCHMARKS.md`, `frontend/src/components/BenchmarksView.tsx`, and git commit `7748e98`.

## 1. Frozen V2 Model Checkpoints (SHA-256)
Ensemble config (`backend/models/ensemble_v2/calibration.json`):
- `weights`: `convnext_tiny = 0.4`, `swin_tiny = 0.4`, `dinov2_small = 0.2`
- `malig_threshold = 0.5`, `iq_blend = 0.0`
- `ood_threshold = 0.522` (frozen `facebook/dinov2-small` gatekeeper)
- Inference: 5 deterministic TTA views (`orig`, `hflip`, `center 92% crop`, `contrast 1.12x`, `contrast 0.88x`) on `288x288x3` preprocessed tensors (`backend/ct_preprocess.py`).

| Weight file | SHA-256 |
| :--- | :--- |
| `convnext_tiny.pt` | `4547e8364c41d1f70f58a9d4432cc09ea81cd2e88fe10ca1f3ffc39c09e8e8b5` |
| `swin_tiny.pt` | `c9a6a14159b20c6ae60d87d87b93365422db0fd49ca384ec7228077ddde4e302` |
| `dinov2_small.pt` | `f14e3a6df7e1faeb25cee6470f71e8309b0bc84b0e2573a0fa4322af36172273` |

## 2. Exact Zero-Leakage Split Counts (`data/processed/splits.json`, 1,934 records)
Overlaps verified: `train & val = 0`, `train & test = 0`, `val & test = 0`. Zero mixed-label groups or patients.

| Dataset | Split | Slices | Independent Units | Class Counts (Slices / Units) |
| :--- | :---: | :---: | :---: | :--- |
| `chest_ct` | `train` | 630 | 115 scan groups | Adeno: 233/61, Large: 152/20, Normal: 38/14, Squamous: 207/20 |
| `chest_ct` | `val` | 69 | 24 scan groups | Adeno: 40/13, Large: 8/4, Normal: 14/3, Squamous: 7/4 |
| **`chest_ct`** | **`test`** | **133** | **25 scan groups** | **Adeno: 61/13, Large: 15/4, Normal: 14/3, Squamous: 43/5** |
| `iqoth` | `train` | 770 | 62 patients | Normal: 294/29, Benign: 77/10, Malignant: 399/23 |
| `iqoth` | `val` | 139 | 13 patients | Normal: 52/6, Benign: 16/2, Malignant: 71/5 |
| **`iqoth`** | **`test`** | **193** | **14 patients** | **Normal: 74/6, Benign: 22/3, Malignant: 97/5** |

*Note on exclusions (unchanged from `evaluate_and_calibrate_v2.py`):* Benign `IQ-OTH` slices (`binary_y = -1`: `22` slices from `3` patients in `test`) are excluded from strict `Normal vs Malignant` binary evaluation. All `326` test slices (`133 + 193`) are included in the OOD gatekeeper check.

## 3. Headline Benchmarks Mapping

| Benchmark | Source / Split | Evaluation Unit (Headline) | Slices (`n`) | Independent Units (`N`) | Per-Class Counts (Slices / Units) | README Value | `calibration.json` |
| :--- | :--- | :--- | :---: | :---: | :--- | :---: | :---: |
| `IQ-OTH/NCCD` binary accuracy | `iqoth` TEST (`binary_y >= 0`) | Patient-clustered slices (also patient-level mean) | 171 | 11 patients | Normal: 74 / 6 pts; Malignant: 97 / 5 pts | 100.0% | `1.0` |
| `IQ-OTH/NCCD` sensitivity | `iqoth` TEST (`binary_y = 1`) | Patient-clustered slices | 97 | 5 patients | Malignant: 97 / 5 pts | 100% | `1.0` |
| `IQ-OTH/NCCD` specificity | `iqoth` TEST (`binary_y = 0`) | Patient-clustered slices | 74 | 6 patients | Normal: 74 / 6 pts | 100% | `1.0` |
| `IQ-OTH/NCCD` ROC AUC | `iqoth` TEST (`binary_y >= 0`) | Patient-clustered slices (`p_mal = 1 - fused[2]`) | 171 | 11 patients | Normal: 74 / 6 pts; Malignant: 97 / 5 pts | 1.000 | `1.0` |
| `chest_ct` binary accuracy | `chest_ct` TEST | Scan-group-clustered slices | 133 | 25 groups | Normal: 14 / 3 grps; Cancer: 119 / 22 grps | 98.5% | `0.985` |
| Combined cross-hospital binary acc | `iqoth` (non-benign) + `chest_ct` TEST | Patient + scan-group clusters | 304 | 36 units | Normal: 88 / 9 units; Malignant: 216 / 27 units | 99.34% | `0.9934` |
| Combined cross-hospital ROC AUC | `iqoth` (non-benign) + `chest_ct` TEST | Patient + scan-group clusters | 304 | 36 units | Normal: 88 / 9 units; Malignant: 216 / 27 units | 1.000 | `1.0` |
| `chest_ct` 4-class subtype accuracy | `chest_ct` TEST | Scan-group-clustered slices | 133 | 25 groups | Adeno 61/13, Large 15/4, Normal 14/3, Squamous 43/5 | 63.16% | `0.6316` |
| `chest_ct` 4-class macro F1 | `chest_ct` TEST | Scan-group-clustered slices | 133 | 25 groups | Adeno 61/13, Large 15/4, Normal 14/3, Squamous 43/5 | 69.44% | `0.6944` |
| Per-backbone benchmarks (ConvNeXt, Swin, DINOv2) | `iqoth` / `chest_ct` TEST | Same clusters as above | 171 / 133 / 304 | 11 / 25 / 36 | Same as above | See `BENCHMARKS.md` §2 | See `manifest.json` |
| Warm inference latency (5-view TTA) | RTX 3050 CUDA | Individual warm requests | TBD (`>=200` runs) | — | — | ~285–373 ms | — |

*Clarification on `63.16%`:* The prompt speculated `12/19` (`0.631579`); the actual `chest_ct` TEST set has `133` slices (`133 = 19 × 7`), so `84/133 = 0.6315789...` (exact same simplified fraction, confirmed in reconciliation).

## 4. Legacy Comparison Provenance (NOT Paired!)
- Legacy TensorFlow `.h5` weights were removed in commit `7748e98`, so legacy numbers cannot be re-run on V2's test splits.
- **Legacy `IQ-OTH/NCCD` evaluation (README):**
  - Specificity: `52.5%` (`21/40` Normal correct; `19/40` falsely flagged as Adenocarcinoma).
  - Sensitivity: `70.0%` (`56/80` Malignant detected; `24/80` missed as Normal).
  - Overall binary accuracy: `(21 + 56) / 120 = 77 / 120 = 64.17%` (README rounds to `64.2%`).
  - Grouping unknown; **different scans and counts** from V2 (`120` legacy images vs. `171` V2 test slices from `11` held-out patients; V2 trained on `62/89` IQ-OTH patients).
- **Legacy `chest_ct` non-leaked evaluation (README):**
  - Binary: `97.8%` on `45` non-leaked images (`44/45 = 97.78%`).
  - 4-class subtype: `51.1%` on `45` non-leaked images (`23/45 = 51.11%`).
  - **Different split** from V2 (`45` legacy non-leaked images vs. `133` V2 test slices across `25` groups rebuilt by `build_splits_and_cache.py`).
- **Conclusion:** Neither "before vs. after" comparison is paired. Both UI and docs must explain plainly that legacy and V2 scores come from different scan sets.

## 5. Pre-Existing UI Honesty Gap (`BenchmarksView.tsx`)
On `main`, `frontend/src/components/BenchmarksView.tsx` still hardcodes the **legacy single-hospital 315-image** metrics (`90.16%`, `284 of 315 independent patient scans`, `99.62%`, `98.15%`, `0 (Zero)` false normal, `Macro F1: 98.87%`, and the 8-milestone legacy table). The V2 audit documented `270/315` test images leaking scan groups from train. Phase 3 replaces those hardcoded values with data loaded strictly from `frontend/src/data/benchmark_intervals_public.json`.
