# Plain-Language Copy Changelog

Every user-visible wording change on branch `chore/plain-language-ui` (created from `main` @ `931d69e`).
Baseline pre-rewrite strings are archived in [`docs/copy-inventory.csv`](copy-inventory.csv).
No API field names, machine error codes, layout structures, color schemes, or benchmark numbers were altered.

## Summary by File

| File | What changed and why |
| :--- | :--- |
| `frontend/src/app/layout.tsx` | Metadata title and description simplified; removed jargon. |
| `frontend/src/app/page.tsx` | Section badge, heading, and default doctor profile simplified. |
| `frontend/src/app/analysis/page.tsx` | Unified brand to PulmoAI; plain status tag. |
| `frontend/src/app/architecture/page.tsx` | Default doctor profile simplified. |
| `frontend/src/app/benchmarks/page.tsx` | Default doctor profile simplified. |
| `frontend/src/app/pathology/page.tsx` | Default doctor profile simplified. |
| `frontend/src/app/settings/page.tsx` | Removed PACS/DICOM/TTA/Bayesian jargon from labels; moved HU specs to Technical details; removed 'guarantee' claim. |
| `frontend/src/lib/constants.ts` | Simplified sample scan labels, clinical profiles (removed EGFR/ALK/KRAS/EBUS prescriptions), and benchmark evolution table; softened 'guarantee' phrasing. |
| `frontend/src/lib/inferenceClient.ts` | Replaced HTTP/gatekeeper/OOD errors with calm plain-language instructions. |
| `frontend/src/app/api/validate/route.ts` | Plain fallback validation messages; codes unchanged. |
| `frontend/src/app/api/predict/route.ts` | Plain fallback model/consensus strings; JSON keys unchanged. |
| `frontend/src/app/api/explain/route.ts` | Plain highlight-map error messages; EXPLAIN_FAILED/EXPLAIN_UNAVAILABLE codes unchanged. |
| `frontend/src/app/api/health/route.ts` | Unified fallback system label to PulmoAI Backup Checker. |
| `frontend/src/components/AppNavbar.tsx` | Plain navigation cards and 'Check a Scan ->' button. |
| `frontend/src/components/CardNav/CardNav.tsx` | Plain default cards and 'Main menu' aria-label. |
| `frontend/src/components/Header.tsx` | Unified brand to PulmoAI; plain status pill and button titles. |
| `frontend/src/components/NavigationDrawer.tsx` | Unified brand to PulmoAI; plain menu descriptions and Close aria-label. |
| `frontend/src/components/HeroSection.tsx` | Plain badge, subtitle, action links, and metric captions (all numbers kept verbatim). |
| `frontend/src/components/HeroOrbitalVisualizer/HeroOrbitalVisualizer.tsx` | Plain orbiting card labels and lung drawing alt text. |
| `frontend/src/components/DiagnosticStudio.tsx` | Replaced raw error code overlay, 'Run Tri-Ensemble Consensus', 'Awaiting Inference', 'Modality Gatekeeper', and 'Probability Distribution' with plain wording ('Check this scan', 'Ready to check', 'Scan check', 'Match Scores'); added inline GlossaryTooltip on result classes. |
| `frontend/src/components/ConfidencePanel.tsx` | Plain sureness banners and 'Why?' reasons; moved model names, TTA std, cosine, and reason codes into expandable Technical details. |
| `frontend/src/components/BenignCheckPanel.tsx` | Replaced jargon with 'Non-cancer spot check (trial)'; kept caution copy clear; moved head_iqoth source/version into Technical details. |
| `frontend/src/components/ModelAttentionPanel.tsx` | Replaced 'Model attention', 'Grad-CAM'/'LayerCAM', 'Opacity', 'Target', and 'Turbo' with 'Where the tool looked', 'Strength', 'Show spots for', 'Color'; moved CAM controls and raw peak into Technical details. |
| `frontend/src/components/ReportModal.tsx` | Plain report headings, model voting summary, sureness note, spot check note, highlight map note, and honest disclaimer (removed 'guarantee' phrasing). |
| `frontend/src/components/AuthModal.tsx` | Removed PACS/Active Directory/OAuth 2.0/DICOM jargon; plain role options and local-memory note. |
| `frontend/src/components/BenchmarksView.tsx` | Plain KPI labels, 'What this means' lines above both tables, plain row takeaways; legacy model names moved to Technical details; all 315-scan numbers preserved verbatim. |
| `frontend/src/components/TrustReliabilitySection.tsx` | Plain section heading, KPI cards, 'What this means' line, and chart titles; ECE/AURC/temperature scaling moved to Technical details. |
| `frontend/src/components/BenignBenchmarksSection.tsx` | Plain trial heading, 'What this means' line, and tile labels; head_iqoth/OvR AUC/Macro F1 moved to Technical details. |
| `frontend/src/components/ArchitectureView.tsx` | Plain 4-step visual guide, vote sliders, contrast and 5-copy explainers; formulas, CLAHE LAB details, and model names moved to Technical details. |
| `frontend/src/components/PathologyView.tsx` | Plain lung group descriptions (flagging medical text for expert review); softened 'guarantee' wording; removed drug/procedure jargon. |
| `backend/validator.py` | Plain Tier 1/2 title and message strings; error codes and telemetry keys unchanged. |
| `backend/api_server.py` | Plain CLINICAL_PROFILES, OUT_OF_DISTRIBUTION_ANATOMY (matching title across all 3 endpoints), BENIGN_PATTERN_CONFLICT text, consensus/metadata strings, and sample descriptions; codes/keys unchanged. |
| `backend/v2_ensemble.py` | Plain MODEL_DISPLAY names and roles. |
| `backend/confidence/triage.py` | Plain REASON_TEXTS and dynamic reason text; machine codes unchanged. |
| `backend/benign/check.py` | Plain notes strings; scores/evidence keys unchanged. |
| `backend/explain/gradcam.py` | Plain notes strings; geometry/target keys unchanged. |

## Unchanged Strings That Were Already Plain

| Location | Text kept as-is | Why |
| :--- | :--- | :--- |
| `HeroSection.tsx` | `"Beyond detection. Built for precision."` | Short (5 words), calm, clear brand headline. |
| `CardNav.tsx` | `"Menu"` / `"Close"` | Universal everyday button labels. |
| `DiagnosticStudio.tsx` | `"Upload CT Scan"`, `"Cancel"`, `"Zoom in"`, `"Zoom out"`, `"Reset view"` | Already clear action labels. |
| `ModelAttentionPanel.tsx` | `"Original"`, `"Side by side"`, `"Try again"` | Already short and everyday. |
| `ReportModal.tsx` | `"Close"` | Clear button label. |
| `Constants / Diagnosis` | `"Adenocarcinoma"`, `"Squamous cell carcinoma"`, `"Large cell carcinoma"`, `"Normal (Healthy Lung)"` | Proper names retained and paired with plain descriptions / `GlossaryTooltip` per Rule 2. |

## Detailed Before → After Diff (Key Strings)

| Location | Old text | New text | Reason |
| :--- | :--- | :--- | :--- |
| `DiagnosticStudio.tsx` | `"Run Tri-Ensemble Consensus"` | `"Check this scan"` | Button says what it does, not how it works. |
| `DiagnosticStudio.tsx` | `"Attach files"` | `"Use this file"` | Plain action verb. |
| `DiagnosticStudio.tsx` | `"Awaiting Inference"` | `"Ready to check"` | Remove internal state jargon. |
| `DiagnosticStudio.tsx` | `"GATEKEEPER REJECTION • {code}"` | `"Scan check stopped this image"` | Remove jargon and machine code from screen. |
| `DiagnosticStudio.tsx` | `"Probability Distribution"` | `"Match Scores"` | Everyday words. |
| `DiagnosticStudio.tsx` | `"Clinical Report"` | `"Summary Report"` | Everyday words. |
| `DiagnosticStudio.tsx` | `"Inference Blocked"` / `"Gated"` | `"Scan not checked"` / `"Stopped"` | Clear user-facing state. |
| `ConfidencePanel.tsx` | `"High model confidence"` / `"This is not a clearance..."` | `"Strong tool score"` / `"This is not a clean bill of health. A doctor must always check the scan."` | Simpler and preserves disclaimer strength. |
| `ConfidencePanel.tsx` | `"Inconclusive — refer to radiologist"` | `"Unclear — ask a chest scan doctor"` | Calm, clear next step. |
| `BenignCheckPanel.tsx` | `"Benign nodule check (experimental)"` | `"Non-cancer spot check (trial)"` | Everyday wording; keeps caution copy visible. |
| `BenignCheckPanel.tsx` | `"DEMO - not validated"` | `"DEMO — not tested enough for real use"` | Plain meaning. |
| `ModelAttentionPanel.tsx` | `"Model attention"` / `"Heatmap from ConvNeXt-Tiny..."` | `"Where the tool looked"` / `"Highlight map from the main helper model (40% of the vote, 1 of 3 models)"` | Everyday words; model name moved to Technical details. |
| `ModelAttentionPanel.tsx` | `"Approx. lung focus"` | `"Rough share inside lungs"` | Plain meaning of metric. |
| `ModelAttentionPanel.tsx` | `"Opacity"` / `"Turbo"` / `"Grayscale"` | `"Strength"` / `"Color"` / `"Black & white"` | Everyday words. |
| `BenchmarksView.tsx` | `"HOLDOUT TEST ACCURACY"` | `"OVERALL RIGHT ANSWERS"` | Plain meaning of accuracy. |
| `BenchmarksView.tsx` | `"MALIGNANCY SENSITIVITY"` | `"CANCERS FOUND"` | Plain meaning of sensitivity. |
| `BenchmarksView.tsx` | `"HEALTHY SPECIFICITY"` | `"HEALTHY SCANS RECOGNIZED"` | Plain meaning of specificity. |
| `BenchmarksView.tsx` | `"Multi-Class Holdout Confusion Matrix"` | `"What the Tool Got Right and Wrong (315 Unseen Scans)"` | Everyday words + What this means line. |
| `validator.py` | `"Non-Grayscale Image Detected"` / `"Input exhibits high chromatic variance..."` | `"Color image uploaded"` / `"This image is in color. Chest CT scans are black and white..."` | What happened, why, and what to do next. |
| `validator.py` & `api_server.py` | `"Non-Lung Anatomical Structure"` / `"Extracted anatomical features deviate..."` | `"Not a chest CT scan"` / `"This does not look like a chest CT scan. Please upload a black-and-white CT image of the chest."` | Plain message; error code unchanged. |
| `constants.ts` | `"Zero missed cancer guarantee (99.62% Malignancy Recall benchmark)"` | `"In the earlier 315-scan test, 99.62% of cancer scans were found. This is not a promise for new scans."` | Removes overstated guarantee; preserves number. |
| `Header.tsx`, `NavigationDrawer.tsx` | `"PulmoVision AI"` / `"PulmoVision"` | `"PulmoAI"` | One product name everywhere. |


## Conformal Prediction Sets (`feature/conformal-sets`, 2027-01-01)

| File | What changed and why |
| :--- | :--- |
| `frontend/src/content/glossary.ts` & `docs/plain-language-glossary.md` | Added `prediction_set` ("Possible results list (prediction set)"). |
| `frontend/src/components/PossibleResultsPanel.tsx` | Added plain-language list, measured coverage sentence, shortfall warning, two-hospital / average-over-many-scans caveat, and `<details data-technical-details>`. |
| `frontend/src/components/ConformalBenchmarksSection.tsx` | Added "How Often the List Had the Right Answer" subsection with plain-language lead, shortfall callout, goal-vs-test chart, and per-class table. |
| `frontend/src/content/reportCopy.ts` & `frontend/src/lib/pdf/` | Added auto-numbered "Possible results list" PDF/preview section using banned-term-safe wording ("score for this one scan", never "chance" or "guarantee"). |
| `backend/conformal/runtime.py` & `backend/api_server.py` | Plain caveats and triage reason texts (`CONFORMAL_DETECTION_UNSURE`, `SUBTYPE_UNCERTAIN`). |

## Cutoff Explorer (`feature/cutoff-explorer`, 2027-01-01)

| File | What changed and why |
| :--- | :--- |
| `frontend/src/content/glossary.ts` & `docs/plain-language-glossary.md` | Added `cutoff`, `roc_curve` ("Trade-off chart (ROC curve)"), and `false_alarm`. |
| `frontend/src/components/CutoffExplorer.tsx` | Added plain-language slider, presets, view selector, trade-off chart & score spread SVGs, 1,000-scan example, and all 6 safety notices (`ROC curve` / AUC / TP-FP-TN-FN placed inside `<details data-technical-details>`). |
| `frontend/src/content/reportCopy.ts` & `frontend/src/lib/pdf/` | Added optional `Cutoff setting used` section for custom cutoffs using plain banned-term-safe copy. |
