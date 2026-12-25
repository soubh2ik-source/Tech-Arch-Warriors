# PulmoVision AI — V2 Clinical Multi-Task Backend

Scanner-invariant PyTorch/Transformers Tri-Ensemble inference API (`ConvNeXt-Tiny` + `Swin-Tiny` + `DINOv2-Small`) paired with a 2-Tier Modality Gatekeeper (Tier 1 pixel/geometry/blank checks + Tier 2 frozen `DINOv2-Small` multi-hospital CT manifold centroid).

- Weights & calibration: `backend/models/ensemble_v2/` (`~148 MiB` total, fp16 checkpoints)
- Preprocessing: `backend/ct_preprocess.py` (border strip, thoracic body mask, `p2→0` / `p90→210`, `[NormCT, CLAHE, GammaLungWindow]`)
- Engine: `backend/v2_ensemble.py` (auto CUDA / CPU)

### Endpoints (Port `8001`)
- `GET  /api/health` (`active_engine: "v2_multitask_scanner_invariant"`)
- `GET  /api/samples`
- `POST /api/validate` (returns HTTP `200` or `422` with `ScanValidationError` telemetry)
- `POST /api/predict` / `POST /predict` (5-view TTA + cross-hospital binary & 4-class subtype fusion)
