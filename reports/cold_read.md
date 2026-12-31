# Cold-Read Plain-Language Review

Branch: `chore/plain-language-ui`

## Live Browser Status
- **Blocked:** Chrome remote debugging is not enabled on this machine (`DevToolsActivePort` missing at `C:\Users\pc\AppData\Local\Google\Chrome\User Data\DevToolsActivePort`).
- **Screenshots (`reports/plain_language_screens/`):** Not captured for the same reason. To capture before/after desktop (`1440×900`) and phone (`390×844`) screenshots, enable remote debugging in Chrome at `chrome://inspect/#remote-debugging` and re-run `.agents/workflows/plain-language-review.md`.

## Source-Level Cold-Read Findings (All States Checked in Code)
Read every user-visible flow as a first-time visitor with no medical or AI background:

| Screen / State | Readability & clarity | Issues caught & fixed |
| :--- | :--- | :--- |
| **Home / Hero (`HeroSection.tsx`, `layout.tsx`, `AppNavbar.tsx`)** | Clear tagline (`"Beyond detection. Built for precision."`), plain subtitle, `"Check a scan"` & `"See past test results"` buttons. | Flagged `96.4%` vs `90.16%` vs V2 `99.34%` / `63.16%` mismatch in `docs/copy-needs-expert-review.md`. |
| **Upload & Pre-upload (`DiagnosticStudio.tsx`)** | Everyday copy: `"Upload CT Scan"`, `"Click to choose a file"`, `"Use this file"`, `"Accepts PNG or JPG images (up to 50 MB)"`. | Fixed internal `"DICOM"` wording where the file picker only accepts PNG/JPG. |
| **Scan check passed / Ready (`DiagnosticStudio.tsx`)** | Says `"Scan check passed"` / `"Ready to check"` / `"Click 'Check this scan' to start"`. | Removed `"VALID_READY"`, `"Awaiting Inference"`, `"Modality Validated"`, and `"Run Tri-Ensemble Consensus"`. |
| **Scan check stopped (`DiagnosticStudio.tsx`, `validator.py`, `api_server.py`)** | Shows friendly title + plain reason + `"Upload a chest CT scan"` button. | Removed raw error code (`OUT_OF_DISTRIBUTION_ANATOMY`, etc.), `cosine_similarity`, and `chroma_variance` jargon from normal screen text. |
| **Results & Sureness (`DiagnosticStudio.tsx`, `ConfidencePanel.tsx`)** | `"Top match (not a diagnosis)"`, `"Strong tool score"`, `"Please have a doctor review"`, `"Unclear — ask a chest scan doctor"`. Inline `GlossaryTooltip` on cancer types. | Moved model names, `TTA` std, `cosine`, and raw reason codes inside expandable `"Technical details"`. Removed `"harmless"` from `BenignCheckPanel.tsx`. |
| **Non-cancer spot check (`BenignCheckPanel.tsx`)** | `"Non-cancer spot check (trial)"`, `"Rough scores from 0 to 100"`, clear caution copy, `"DEMO — not tested enough for real use"` ribbon. | Moved `head_iqoth`, source ID, and config version inside `"Technical details"`. |
| **Highlight map (`ModelAttentionPanel.tsx`)** | `"Where the tool looked"`, `"Highlight map from the main helper model (40% of the vote, 1 of 3 models)"`, `"Color"` / `"Black & white"`, `"Strength"`, `"Rough share inside lungs"`. | Moved `Grad-CAM`/`LayerCAM`, `raw peak`, and `mask quality` into `"Technical details"`. Fixed stray `}` JSX parse error caught during build. |
| **Summary Report (`ReportModal.tsx`)** | Plain headings, voting breakdown, sureness section, spot-check card, highlight-map thumbnail, honest safety note. | Replaced `"Zero missed cancer"` / `"guarantee"` wording and legacy model jargon. |
| **Past Test Results (`BenchmarksView.tsx`, `TrustReliabilitySection.tsx`, `BenignBenchmarksSection.tsx`)** | Every KPI card & table now has a plain title and a `"What this means"` sentence. | Moved `Macro F1`, `ECE`, `AURC`, `temperature scaling`, `head_iqoth`, `OvR AUC`, and legacy model lists into `"Technical details"`. |
| **Standalone pages (`/analysis`, `/architecture`, `/pathology`, `/settings`)** | Unified brand name to **`PulmoAI`**; plain 4-step guide and lung-group cards. | Removed `PACS`, `Active Directory`, `OAuth 2.0`, `EGFR/ALK/KRAS`, `EBUS`, `PD-1/PD-L1`, `Bayesian`, `Fused-MBConv`, and `CLAHE LAB` from primary copy. |

## Remaining Items to Check Once Chrome Debugging Is Enabled
- Verify actual pixel wrapping and absence of horizontal overflow at `390×844` on: `"Unclear — ask a chest scan doctor"`, `"What the Tool Got Right and Wrong (315 Unseen Scans)"`, `"Non-Cancer Spot Check (Trial • Kept Turned Off)"`, and `GlossaryTooltip` popovers near screen edges.
- Capture before/after PNGs into `reports/plain_language_screens/`.
