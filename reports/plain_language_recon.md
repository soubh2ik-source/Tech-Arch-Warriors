# Plain-Language UI — Phase 0 Recon

Branch: `chore/plain-language-ui` (created from `main` @ `931d69e`).

## 1. Existing `.agents/` Configuration
- Repo uses **`.agents/`** (not `.agent/`). Antigravity auto-discovers `.agents/` at the repo root.
- Existing rule: [`.agents/rules/no-auto-commit.md`](../.agents/rules/no-auto-commit.md) — plain Markdown, forbids automatic `git commit` or `git push` until explicitly requested.
- Existing skills: `.agents/skills/` (`ui-ux-pro-max`, `design-system`, `ui-styling`, `brand`, `banner-design`, `design`, `slides`).
- No existing `.agents/workflows/` directory; we will create `.agents/workflows/plain-language-review.md`.
- Root [`GEMINI.md`](../GEMINI.md) sets frontend UI/UX standards (WCAG 2.1 AA contrast `>= 4.5:1`, `>= 16px` body guidance, keyboard navigability, `ui-ux-pro-max` skill, no emoji interface icons).

## 2. Where User-Visible Strings Live

### Frontend (`frontend/src/`)
1. **Metadata & Entry Pages:**
   - `app/layout.tsx` (`metadata.title`, `metadata.description`)
   - `app/page.tsx` (section badges, headings, `WarpText` text, clinician mock profile labels)
   - `app/analysis/page.tsx`, `app/architecture/page.tsx`, `app/benchmarks/page.tsx`, `app/pathology/page.tsx`, `app/settings/page.tsx`
2. **Navigation & Chrome:**
   - `components/AppNavbar.tsx` (nav cards, CTA, `logoAlt`)
   - `components/CardNav/CardNav.tsx` (`DEFAULT_ITEMS`, `Menu`/`Close` aria labels, `Main Navigation`)
   - `components/Header.tsx` (brand name `"PulmoVision AI v1.0"` — inconsistent with `"PulmoAI"`, connection pill, button titles)
   - `components/NavigationDrawer.tsx` (drawer links, descriptions, `"PulmoVision v1.0 Workstation"`)
3. **Core Diagnostic Workflow:**
   - `components/HeroSection.tsx` (headline, badge, subtitle, CTA links, 3 metric cards)
   - `components/HeroOrbitalVisualizer/HeroOrbitalVisualizer.tsx` (5 orbiting cards, image `alt`)
   - `components/DiagnosticStudio.tsx` (client pre-flight errors, `CLINICAL_BENCHMARK_PREVIEWS`, upload card, viewer toolbar titles, **raw error code displayed on rejection card**, `"Run Tri-Ensemble Consensus"`, `"Awaiting Inference"`, `"Modality Gatekeeper"`, `"Inference Blocked"`, `"OOD Modality Intercepted"`, `"Probability Distribution"`, dev preview bars)
   - `components/ConfidencePanel.tsx` (triage banners, detection/subtype meters, `"Why?"` drawer with raw reason codes, `TTA`, `Gatekeeper CT similarity`, `P(Malignant)`)
   - `components/BenignCheckPanel.tsx` (experimental banner, score bars, conflict banner, caution copy, `head_iqoth`)
   - `components/ModelAttentionPanel.tsx` (controls, `Grad-CAM`/`LayerCAM`, `CAM Method`, `raw peak`, `approx. lung focus`, disclaimer)
   - `components/ReportModal.tsx` (printable report, legacy backbone names `DenseNet121`/`EfficientNetV2-S`/`Xception`, `"Zero missed cancer"` phrasing, triage/benign/attention cards)
   - `components/AuthModal.tsx` (profile modal, `"PACS"`, `"Active Directory"`, `"OAuth 2.0"`, `"DICOM"`)
4. **Standalone Informational Views & Benchmarks:**
   - `components/BenchmarksView.tsx` (KPI cards, confusion matrix table, legacy 8-milestone table)
   - `components/TrustReliabilitySection.tsx` (`ECE`, `AURC`, `cluster bootstrap`, `temperature scaling`, `reports/confidence_triage.json`)
   - `components/BenignBenchmarksSection.tsx` (`head_iqoth`, `OvR AUC`, `Macro F1`, `VAL`/`TEST`, `chest_ct`)
   - `components/ArchitectureView.tsx` (`350x350`, `5-View TTA`, `Bayesian`, `Fused-MBConv`, `CLAHE`, `LAB color space`)
   - `components/PathologyView.tsx` (clinical descriptions, `NSCLC`, `GGOs`, `EGFR/ALK/KRAS`, `PD-1/PD-L1`, `"Zero Missed Cancer Safety Threshold"`)
5. **Shared Constants & API Clients:**
   - `lib/constants.ts` (`SAMPLE_SCANS`, `CLINICAL_PROFILES`, `BENCHMARK_EVOLUTION`)
   - `lib/inferenceClient.ts` (error messages returned to UI)
   - `app/api/validate/route.ts`, `app/api/predict/route.ts`, `app/api/explain/route.ts`, `app/api/health/route.ts` (fallback messages/descriptions)

### Backend (`backend/` — User-Visible Messages Only)
- `backend/validator.py`: `ScanValidationError` `title` & `message` for `CORRUPT_FILE`, `INVALID_ASPECT_RATIO`, `NON_GRAYSCALE_IMAGE`, `INVALID_MODALITY_FOV`, `OUT_OF_DISTRIBUTION_ANATOMY`, `LOW_DIAGNOSTIC_CONFIDENCE`.
- `backend/api_server.py`: `CLINICAL_PROFILES`, `OUT_OF_DISTRIBUTION_ANATOMY` `title`/`message` (shared across `/api/validate`, `/api/predict`, `/api/explain` — `tests/test_gradcam.py` asserts identical `code` and `title` between `/api/predict` and `/api/explain`), `BENIGN_PATTERN_CONFLICT` reason text, `consensus` strings, `metadata.analyzed_resolution`, `/api/samples` `indication`, legacy `backbones` `name`/`role`.
- `backend/v2_ensemble.py`: `MODEL_DISPLAY` (`name`, `role`).
- `backend/confidence/triage.py`: `REASON_TEXTS` and dynamic reason strings.
- `backend/benign/check.py`: `notes` array.
- `backend/explain/gradcam.py`: `notes` array.

## 3. Notable Safety, Consistency & Accuracy Findings
1. **Product name drift:** Home page uses **`PulmoAI`**, while `Header.tsx`, `NavigationDrawer.tsx`, `ArchitectureView.tsx`, `PathologyView.tsx`, and `api_server.py` still mix in **`PulmoVision AI` / `PulmoVision`**. We unify user-visible brand copy to **`PulmoAI`**.
2. **Legacy vs V2 accuracy numbers & overstatements:**
   - `HeroSection.tsx` displays `96.4% Test accuracy`, while `BenchmarksView.tsx` and `constants.ts` display `90.16%` (`284/315`) and `99.62%` (`260/261`).
   - `constants.ts`, `settings/page.tsx`, `PathologyView.tsx`, and `ReportModal.tsx` contain phrasing like `"Zero missed cancer guarantee"` and `"100.00% Precision"` — which overstate what any model can guarantee on new scans.
   - `ReportModal.tsx` and `ArchitectureView.tsx` still reference legacy `.h5` models (`DenseNet121+CLAHE 60%`, `EfficientNetV2-S 30%`, `Xception 10%`) whereas the active V2 backend runs `ConvNeXt-Tiny 40%`, `Swin-Tiny 40%`, `DINOv2-Small 20%`.
   - Per Operating Rules 4 & 6, we **keep every numeric figure intact**, soften `"guarantee"` claims so they accurately describe past test results only, and flag all discrepancies in [`docs/copy-needs-expert-review.md`](../docs/copy-needs-expert-review.md).
3. **Raw error codes on screen:** `DiagnosticStudio.tsx` shows `GATEKEEPER REJECTION • {validationError.code}`, and `ConfidencePanel.tsx` / `ReportModal.tsx` show raw codes (`LOW_CONFIDENCE`, `TTA_INSTABILITY`, etc.). Under the new rule, machine codes stay in JSON/API payloads and are removed from normal user-facing text (optionally inside expandable `"Technical details"` only when helpful).
4. **Tests referencing strings:** `tests/test_gradcam.py` asserts `err_e["error"]["code"] == err_p["error"]["code"]` and `err_e["error"]["title"] == err_p["error"]["title"]`, so `api_server.py`'s `OUT_OF_DISTRIBUTION_ANATOMY` `title` must match identically across all 3 endpoints.
