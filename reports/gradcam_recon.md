# Grad-CAM / LayerCAM Reconnaissance Report

Date: 2026-12-25  
Branch: `feature/gradcam-heatmap` (from clean `main` @ `7748e98`)

## 1. Environment & Installed Libraries
- Python (CUDA runtime): `C:\Python314\python.exe`
- Hardware: NVIDIA GeForce RTX 3050 Laptop GPU (4 GB VRAM, CUDA active)
- Installed packages verified: `torch 2.13.0+cu126`, `transformers 5.13.0`, `cv2 5.0.0`, `scipy 1.18.0`, `numpy 2.4.6`, `PIL 11.3.0`, `matplotlib 3.11.2`, `pytest 9.1.1`.
- Missing: `skimage` (not needed — Wang et al. SSIM will be implemented with `scipy.ndimage.gaussian_filter`).
- Held-out test cache exists: `data/processed/splits.json` (`1,934` records) and `data/processed/ct_288_3ch.npy`.

## 2. Backend Model Architecture (`backend/v2_ensemble.py`)
- `V2EnsembleEngine` loads 3 `MultiTaskCTModel` instances from `backend/models/ensemble_v2/`:
  - `convnext_tiny`: `facebook/convnext-tiny-224`, input `288×288`, ensemble weight `0.40`, `fp16` state dict cast to `fp32` on load (`53.14 MiB`).
  - `swin_tiny`: `microsoft/swin-tiny-patch4-window7-224`, input `224×224`, ensemble weight `0.40`.
  - `dinov2_small`: `facebook/dinov2-small`, input `224×224`, ensemble weight `0.20`.
- Frozen gatekeeper: `self.gatekeeper_backbone` (`facebook/dinov2-small`) + `dinov2_frozen_centroid.npy` (`384-dim`, `threshold = 0.522`).
- `MultiTaskCTModel` heads (all `nn.Linear(768, C)` after `self.norm = nn.LayerNorm(768)` and `self.drop = nn.Dropout(0.0)`):
  - `head_subtype` (`4` logits): `["Adenocarcinoma", "Large Cell Carcinoma", "Normal (Healthy Lung)", "Squamous Cell Carcinoma"]`
  - `head_binary` (`2` logits): `[Normal, Malignant]`
  - `head_iqoth` (`3` logits): `[Normal, Benign, Malignant]`
- Verified ConvNeXt-Tiny encoder stage outputs at `288×288`:
  - `backbone.encoder.stages[0]`: `(1, 96, 72, 72)` (3 layers)
  - `backbone.encoder.stages[1]`: `(1, 192, 36, 36)` (3 layers)
  - `backbone.encoder.stages[2]` (**Stage 3 — LayerCAM target**): `(1, 384, 18, 18)` (9 layers, `11,112,960` params)
  - `backbone.encoder.stages[3]` (**Final stage — Grad-CAM target**): `(1, 768, 9, 9)` (3 layers, `15,470,592` params)
  - `backbone.layernorm`: `LayerNorm((768,), eps=1e-12)`
- Normalization: `IMAGENET_MEAN = [0.485, 0.456, 0.406]`, `IMAGENET_STD = [0.229, 0.224, 0.225]`, RGB uint8 `/ 255.0`.
- Canonical (non-TTA) prediction view: `preprocess_ct_3ch(image_bytes, target_size=288)` (index `0` of `make_tta_views`).

## 3. Preprocessing & Geometry (`backend/ct_preprocess.py`)
Pipeline steps applied to grayscale `uint8` array `(H_orig, W_orig)`:
1. `strip_uniform_borders(gray)` -> crops `[y0:y1, x0:x1]` (`strip_box`). Returns `(cropped, bg_val)`.
2. `extract_filled_body_mask(stripped, bg_val)` -> boolean body mask `(H_s, W_s)` filling interior lung airspaces.
3. `crop_to_mask(stripped, mask, margin_frac=0.03)` -> crops `[cy0:cy1, cx0:cx1]` relative to stripped image (`crop_box`).
   - Combined crop box in ORIGINAL coordinates: `analysis_box = (strip_x0 + cx0, strip_y0 + cy0, strip_x0 + cx1, strip_y0 + cy1)` (i.e. `[x0, y0, x1, y1]`, width `cw = x1 - x0`, height `ch = y1 - y0`).
4. Robust intensity normalization inside `cropped_mask` (`p2 -> 0`, `p90 -> 210`, clipped `[0, 255]`, exterior zeroed) -> 3 channels `[NormCT, CLAHE, GammaLungWindow]`.
5. `pad_and_resize_square(stacked, size=288)`:
   - `scale = 288 / max(ch, cw)`
   - `nh = max(1, round(ch * scale))`, `nw = max(1, round(cw * scale))`
   - `pad_y0 = (288 - nh) // 2`, `pad_x0 = (288 - nw) // 2`
   - Inverse mapping from `288×288` canvas back to original image:
     1. Slice valid inner rectangle `canvas[pad_y0:pad_y0 + nh, pad_x0:pad_x0 + nw]`
     2. Resize `(nw, nh) -> (cw, ch)` using `cv2.INTER_LINEAR` (or `INTER_CUBIC` / `INTER_AREA`)
     3. Paste into zero-initialized `(H_orig, W_orig)` array at `[y0:y1, x0:x1]`.
- Minimal non-breaking refactor: add optional `return_transform: bool = False` parameter to `preprocess_ct_3ch` (and optional `return_box` on `strip_uniform_borders` / `crop_to_mask` / `pad_and_resize_square`). Default calls keep identical return values and bit-exact outputs.

## 4. API Contract (`backend/api_server.py`)
- Server: `http.server.HTTPServer` (single-threaded currently; we still guard `ConvNeXtCAMExplainer` with a `threading.Lock` for safety).
- `GET /api/health` returns JSON with `status`, `version`, `active_engine`, `device`, `models_loaded`, `total_backbones_active`, `benchmark_accuracy`, `cancer_sensitivity`, `classes`. We will add `explain_available: bool`.
- `POST /api/validate` & `POST /api/predict` accept `{ image_data | image | sample_id }`:
  - Base64 decoded in memory via `_extract_image_bytes(data)`.
  - Tier 1: `validate_axial_ct_heuristics(img_bytes)` -> raises `ScanValidationError` (HTTP `422`).
  - Tier 2: `V2_ENGINE.check_ood_dinov2(img_bytes)` -> raises `ScanValidationError("OUT_OF_DISTRIBUTION_ANATOMY", ...)` (HTTP `422`).
- `/api/predict` response keys: `prediction`, `confidence`, `probabilities`, `profile`, `backbones` (`densenet`->`convnext_tiny`, `efficientnet`->`swin_tiny`, `xception`->`dinov2_small`), `validation_telemetry`, `consensus`, `clahe_preview`, `metadata`, `source`.
- **Golden regression baseline** recorded in `tests/fixtures/golden_predict.json`:
  - `adenocarcinoma.png`: `Adenocarcinoma` (`0.912938`)
  - `large_cell.png`: `Large Cell Carcinoma` (`0.934500`)
  - `normal_lung.png`: `Normal (Healthy Lung)` (`0.991769`)
  - `squamous_cell.png`: `Squamous Cell Carcinoma` (`0.916857`)

## 5. Frontend Integration (`frontend/`)
- Next.js 16 (App Router, Turbopack), React 19, TypeScript 5, custom CSS in `frontend/src/app/globals.css`.
- Design language: dark cyber-clinical cards (`background: #050d16`, `border: 2px solid rgba(2, 255, 224, 0.48)`, accent `#02ffe0`, text `#e8f4f8` / `#94b8cc`, fonts `--font-display`, `--font-sans`, `--font-mono`).
- Existing API proxy routes: `frontend/src/app/api/health/route.ts`, `validate/route.ts`, `predict/route.ts`.
  - Note: `predict/route.ts` and `validate/route.ts` check `PYTHON_API_URL`, `127.0.0.1:8001`, `localhost:8001`, `127.0.0.1:8000`, `localhost:8000`, then HF Space. Our new `explain/route.ts` will follow the same convention (passing HTTP `422` unchanged and returning `503`/`500` cleanly when unavailable instead of fabricating a fake heatmap).
- `page.tsx` holds `activeScan`, `result`, `reportOpen` and passes them to `DiagnosticStudio` and `ReportModal`. We will lift `explainState` (or `explainResult`) into `page.tsx` so `ReportModal` receives the latest heatmap overlay, lung-focus score, and disclaimer cleanly without re-fetching.
- `DiagnosticStudio.tsx` renders a 3-column post-upload grid (`upload | CT viewport | Diagnosis + Probability`). Adding the **Model Attention** card full-width right beneath the 3-column grid (or cleanly integrated inside the results section) keeps desktop layout balanced, spacious, and mobile-responsive with zero crowding.
- Note on `ReportModal.tsx`: the modal currently includes legacy backbone labels (`DenseNet121`, `EfficientNetV2-S`, `Xception`) in its JSX; we will NOT touch unrelated lines unnecessarily beyond adding the optional **Model Attention** section (overlay thumbnail, lung-focus value when `quality === "ok"`, attribution, disclaimer) when a heatmap is available, and will not add or alter PDF export.
