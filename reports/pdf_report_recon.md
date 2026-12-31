# Phase 0 Recon: PDF Report Export

**Branch:** `feature/pdf-report-export` (created from `main` at `931d69e`)  
**Unrelated stash kept untouched:** `stash@{0}` (`chore/plain-language-ui` uncommitted work)

## 1. Repository & Frontend Stack
- **Frontend:** Next.js `16.3.8` (Turbopack), React `19.2.8`, TypeScript `5` (`frontend/package.json`).
- **Node / npm:** Node `v24.15.0`, npm `11.8.0`.
- **Existing frontend test setup:** None in `frontend/package.json` (`dev`, `build`, `start`, `lint` only). Node `v24` native test runner (`node --test`) can run pure unit tests with zero extra packages.
- **Dev-only PDF inspection tools available outside repo dependencies:** Python `C:\Python314\python.exe` has **PyMuPDF (`fitz`)** and **Pillow (`PIL`)** installed. (`pypdfium2` and `pdf2image` are not installed.)
- **Baseline production build chunk size (`.next/static/chunks` on `main`):** `1,117,310` bytes.
- **Plain-language rules on `main`:** `.agents/rules/` currently contains only `no-auto-commit.md`. `plain-language-ui.md` is not on `main` (it lives in `stash@{0}`), so we apply plain-language rules directly in `frontend/src/content/reportCopy.ts` without creating conflicting rule files.

## 2. Data Available to `ReportModal`
Inspected files:
- `frontend/src/components/ReportModal.tsx`
- `frontend/src/app/page.tsx`
- `frontend/src/app/analysis/page.tsx`
- `frontend/src/types/medical.ts`
- `frontend/src/app/api/health/route.ts`

### Props Passed to `ReportModal`
- `isOpen: boolean`
- `onClose: () => void`
- `result: PredictionResult | null`
- `scan: ActiveScan | null` (`name`, `dataUrl`, `isSample`, `sampleId`, `meta`)
- `user: ClinicianUser` (note: **not** included in PDF metadata or printed as personal info; PDF stays privacy-minimal with no names/licenses required)
- `explainResult?: ExplainResult | null`
- `benignCheckOverride?: BenignCheckPayload | null` (passed on `page.tsx` only when `NODE_ENV !== "production"` for dev preview)

### Optional Features Present on `main` (`931d69e`)
1. **Grad-CAM / LayerCAM heatmap (`explainResult`)** — **PRESENT**
   - Fields: `method` (`"gradcam" | "layercam"`), `model` (`"convnext_tiny"`), `target` (`head`, `class`, `requested`, `probability`), `heatmap_png_b64`, `overlay_png_b64`, `analysis_box`, `image_size`, `raw_peak`, `lung_focus` (`score`, `lung_area_fraction`, `quality`, `reason`, `num_components`, `approximate`), `notes`, `latency_ms`.
   - Proxy route: `frontend/src/app/api/explain/route.ts` exists.
2. **Confidence & Triage (`result.confidence_triage`)** — **PRESENT**
   - Fields: `triage_state` (`"confident" | "review_recommended" | "refer_to_radiologist" | "unavailable"`), `detection` (`label`, `p_malignant_raw`, `p_malignant_calibrated`, `confidence_calibrated`, `level`, `high_threshold`, `refer_threshold`), `subtype` (`applicable`, `top3`, `top1_probability`, `top1_top2_margin`, `entropy_norm`, `level`), `overall_top3`, `signals` (`member_p_malignant`, `member_calls`, `members_agree`, `members_total`, `disagreeing_members`, `tta_p_mal_std`, `tta_views_agree`, `tta_views_total`, `margin_to_threshold`, `head_conflict`, `gatekeeper_cosine`, `gatekeeper_threshold`, `gatekeeper_margin`), `reasons` (`[{code, text}]`), `config_version`.
3. **Benign Nodule Check (`result.benign_check` / `benignCheckOverride`)** — **PRESENT (backend `auto` resolves to `off`)**
   - Fields: `scores` (`normal`, `benign`, `malignant`), `flagged`, `threshold`, `mode` (`"auto-on" | "demo" | "off"`), `demo`, `experimental`, `agreement_with_main` (`"consistent" | "conflict" | "not_applicable"`), `evidence` (`benign_patients_validated`, `benign_slices_validated`, `val_benign_patients`, `val_benign_slices`, `test_benign_patients`, `test_benign_slices`, `hospital_count`, `source`), `notes`, `config_version`.
   - On live `/api/predict`, `benign_check` is omitted unless `BENIGN_CHECK_MODE=demo`; in dev builds, `page.tsx` can pass `benignCheckOverride`.

### Model Version Source
- `GET /api/health` returns `version` (online: `"3.0.0-v2-multitask"`, offline fallback: `"1.0.0"`), `active_engine`, `triage_config_version`, `benign_mode`, `benign_config_version`.
- `ReportModal` does not currently receive `modelVersion`. Reading `/api/health` once when the modal opens (with `"PulmoAI V2"` offline fallback and a short timeout) gets the version string without refetching the scan or prediction.

### Assets & Sample Scans
- `frontend/public/logo.png`: **`928 × 928` RGBA, `675,931` bytes** — MUST be downscaled/re-encoded via canvas before embedding so the PDF stays compact and well below 3 MB.
- `frontend/public/samples/`: `adenocarcinoma.png` (`98,244 B`), `large_cell.png` (`87,439 B`), `normal_lung.png` (`71,741 B`), `squamous_cell.png` (`82,035 B`).

## 3. Existing On-Screen Report Observations
- `ReportModal.tsx` displays: header logo/title/date, patient/case metadata, consensus primary finding card (`result.prediction`, `(result.confidence * 100).toFixed(2)%`, subtype/location/hallmarks), 4-class probability distribution (`(prob * 100).toFixed(2)%`), ensemble breakdown (note: still prints legacy `DenseNet121 / EfficientNetV2-S / Xception` labels in `ReportModal.tsx` on `main`), optional `confidence_triage`, optional `effectiveBenign`, optional `explainResult`, verification row, and `"Print / Save PDF"` (`window.print()`).
- For PDF export, we keep the **exact numeric values and rounding** (`toFixed(2)` for main/class scores, `toFixed(1)` for confidence/benign/lung-focus percentages) while using accurate, plain-language descriptions (`"model score"`, not `"chance"`; no `"safe"`, `"clear"`, `"guarantee"`, `"healthy for sure"`, `"diagnosis is"`; no legacy wrong model names; no `"Zero missed"` reassurance wording).
- Existing pre-existing repo TypeScript errors (unrelated, do not touch): `DarkVeil` `dpr` prop, `WarpText` `fontSize={109}`, `GlassSurface` SVG filter element types, `TechText` implicit `any`.

## 4. What Exists vs What Needs Building
- Existing: `ReportModal.tsx` with `window.print()`, `globals.css` `.report-*` styles, `/api/health`, `/api/explain`, all 3 optional result payloads.
- To build: `pdf-lib` dependency, `reportCopy.ts`, `frontend/src/lib/pdf/*` modular pure builder + browser exporter, `"Download PDF"` controls in `ReportModal.tsx`, Node test suite + PyMuPDF verifier + sample renders, and docs.
