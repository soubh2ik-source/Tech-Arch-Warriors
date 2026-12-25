# Confidence & Refer-to-Radiologist — Phase 0 Recon

Branch: `feature/confidence-triage` (branched cleanly from `main` @ `7748e98`).

## Verified Code Structure

- **`backend/v2_ensemble.py` (`V2EnsembleEngine`)**:
  - Loads 3 PyTorch multi-task backbones from `backend/models/ensemble_v2/`:
    - `convnext_tiny` (`288×288`, weight `0.40`, `head_subtype(4)`, `head_binary(2)`, `head_iqoth(3)`)
    - `swin_tiny` (`224×224`, weight `0.40`)
    - `dinov2_small` (`224×224`, weight `0.20`)
  - `calibration.json`: `weights={0.4, 0.4, 0.2}`, `malig_threshold=0.5`, `iq_blend=0.0`, `ood_threshold=0.522`, `gatekeeper_mode="frozen_dinov2_preprocessed"`. (Will NOT be modified.)
  - `check_ood_dinov2(image_bytes)` runs frozen pretrained `DINOv2-Small` on preprocessed `224×224` input and returns `cosine_similarity`, `ood_threshold` (`0.522`).
  - `predict(image_bytes, use_tta=True)` runs `make_tta_views(proc_288)` (`5` deterministic views: orig, hflip, 92% center crop, contrast `1.12x`, contrast `0.88x`) and computes:
    - `ls, lb, li, _ = model(x)` where `x` is `(5, 3, img_size, img_size)`
    - Currently calls `.mean(axis=0)` immediately on `_softmax_np(...)` across the 5 views, discarding per-view stability and raw per-member `p_sub`/`p_iq` outputs.
  - **Zero-extra-inference hook:** Keeping the `(5, C)` per-view probability arrays per member before `.mean(axis=0)` exposes:
    - per-member `p_bin`, `p_sub`, `p_iq`
    - per-view `(5, 4)` ensemble fused probabilities (and `(5,)` `P(Malignant)`)
    - head consistency between `head_binary`, `head_iqoth`, and `head_subtype[2]` (`Normal`)
    - exact arithmetic unchanged (`mean(axis=0)` identical).
- **`backend/api_server.py`**:
  - `run_inference(image_bytes)` runs Tier 1 (`validate_axial_ct_heuristics`), then Tier 2 (`V2_ENGINE.check_ood_dinov2`), then `V2_ENGINE.predict(image_bytes, use_tta=True)`.
  - `validation_telemetry["cosine_similarity"]` and `["ood_threshold"]` are already available right before building the `/api/predict` response — no extra gatekeeper forward pass needed!
  - `GET /api/health` returns status, version, engine, device, loaded models, benchmark strings, classes. Can add `triage_available` and `triage_config_version` additively.
  - `POST /api/predict` returns JSON directly; adding a `"confidence"` object leaves all existing fields untouched.
  - Logging: single-threaded `HTTPServer`; safe to maintain an in-memory aggregate counter of triage states (`confident`, `review_recommended`, `refer_to_radiologist`, `unavailable`) without logging image data.
- **`backend/validator.py`**:
  - Tier 1 checks: decode integrity, aspect ratio `0.75–1.35`, chroma variance `≤ 6.5`, blank guard `pixel_std ≥ 8.0`.
- **`scripts/evaluate_and_calibrate_v2.py` & `data/processed/`**:
  - Precomputed leak-free splits live in `data/processed/splits.json` (`1,934` records: `1,400` train, `208` val, `326` test) and `data/processed/ct_288_3ch.npy` (`288×288×3 uint8`).
  - Zero overlap across scan groups (`chest_ct`) and patients (`iqoth`).
  - Note: we should inspect exact `val` and `test` group/patient counts & class breakdowns when building `evaluate_confidence_triage.py`, since `val` is small (`208` slices) and errors are rare!
- **Frontend**:
  - `frontend/src/app/api/predict/route.ts`: passes `{ ...data, source: "python_backend" }` through untouched, so additive `confidence` fields propagate automatically!
  - `frontend/src/types/medical.ts`: add optional `ConfidencePayload`, `TriageState`, `TriageReason`, etc. on `PredictionResult`.
  - `frontend/src/components/DiagnosticStudio.tsx`: owns diagnosis & probability cards (`diagnosisPanel`) and viewport state. Good home for `<ConfidencePanel />` right next to/below diagnosis inside `diagnosisPanel`, plus dev-only fixture preview controls (guarded by `process.env.NODE_ENV !== "production"`).
  - `frontend/src/components/BenchmarksView.tsx`: renders KPI cards, confusion matrix, and evolution table. We will append a new `"Trust and reliability"` subsection reading from a committed JSON file generated directly from `reports/confidence_triage.json` (no hardcoded metrics!).
  - `frontend/src/components/ReportModal.tsx`: renders clinical report summary; add confidence levels, triage state, and plain-language reasons when present.
