# Medical & Accuracy Copy Needing Expert Review

Per Operating Rule 4, no medical facts were invented and uncertain claims/discrepancies are flagged here for review by a qualified clinician (radiologist / pulmonologist / oncologist) and the project ML lead.

## 1. Conflicting Numbers Across Pages (Needs ML Lead Verification)
- **Hero metric vs. Test Results table vs. V2 backend:**
  - `HeroSection.tsx` displays **`96.4%`** ("Right answers (earlier figure*)").
  - `BenchmarksView.tsx`, `layout.tsx`, `constants.ts`, and `settings/page.tsx` display **`90.16%`** (`284/315`) and **`99.62%`** (`260/261`, `0` cancers called normal) from the **earlier** legacy 315-scan test.
  - Meanwhile, the active V2 backend (`BENCHMARKS.md`, `calibration.json`) reports **`99.34%`** combined binary (`Normal` vs `Malignant`) and **`63.16%`** non-leaked 4-class subtype accuracy (`Macro F1 69.44%`).
  - **Action taken:** Kept every existing figure unchanged on screen (Rule 4) and clearly labeled `90.16%` / `99.62%` as *"earlier 315-scan test"* rather than current V2 performance. Clinician/ML lead should decide whether to unify the UI onto V2 zero-leakage metrics.
- **Overstated `"guarantee"` phrasing removed:**
  - Previously `constants.ts`, `settings/page.tsx`, `PathologyView.tsx`, and `ReportModal.tsx` used phrases like `"Zero missed cancer guarantee"` and `"100.00% Precision"` without caveat.
  - **Action taken:** Softened to describe the earlier 315-scan test only, explicitly adding *"This is not a guarantee for new scans."* Expert review recommended to confirm final disclaimer wording.

## 2. Diagnostic Category Descriptions (Needs Clinician Review)
The short plain descriptions below were derived strictly from the repo's existing text — please verify clinical accuracy and patient-safe tone:

| Term | Plain description currently shown | Source in repo | Review question |
| :--- | :--- | :--- | :--- |
| **Adenocarcinoma** | "A common type of lung cancer that often grows near the outer edges of the lungs." / "Faint hazy patches, uneven edges, or pulling near the lung lining." | `constants.ts`, `PathologyView.tsx` | Verify "~40% of lung cancers" figure in `PathologyView.tsx` and confirm wording for non-specialists. |
| **Squamous cell carcinoma** | "A type of lung cancer that often starts in the larger breathing tubes inside the chest." / "Hollow spot near the center airway that can narrow or block air flow." | `constants.ts`, `PathologyView.tsx` | Verify smoking-link sentence and whether "hollow spot" accurately simplifies "cavitating lesion" without misleading patients. |
| **Large cell carcinoma** | "A fast-growing type of lung cancer whose cells do not look like the other two main types." / "Large mass with a darker center." | `constants.ts`, `PathologyView.tsx` | Confirm "darker center" accurately reflects central necrosis on CT without sounding imprecise. |
| **Normal (healthy lung)** | "No signs of lung cancer were seen in this image by the tool. A doctor must still review the scan." | `constants.ts`, `PathologyView.tsx` | Confirm this does not imply false reassurance if a patient reads `"Normal (Healthy Lung)"` on the badge. |
| **Global lung cancer deaths** | `"about 1.8 million deaths each year worldwide"` (`PathologyView.tsx`) | Existing `PathologyView.tsx` | Confirm source and year for this statistic. |

## 3. Clinical Next-Step & Risk-Level Wording (Needs Clinician Review)
- `CLINICAL_PROFILES[*].recommended_action` (in `constants.ts` and `api_server.py`) previously named specific tests/drugs (`EGFR / ALK / KRAS`, `PET-CT`, `EBUS`, `PD-1 / PD-L1`, `lobectomy`, `platinum-based chemotherapy`). We simplified these to *"A chest doctor should review this scan and decide..."* so the tool does not prescribe tests or treatments without a clinician. Please confirm this wording matches the intended research-only scope.
- `CLINICAL_PROFILES[*].risk_level` for cancer classes (`"Looks like cancer - ask a doctor"`, `"Looks like cancer - ask a doctor soon"`). Verify calm tone and urgency distinction between Large Cell vs. Adenocarcinoma/Squamous.
- **Benign nodule check caveat:** *"Even if a spot looks non-cancerous, it does not rule out cancer. A doctor must still check and follow up."* Confirm clinical appropriateness (feature remains **`off`** in default `auto` mode).
- **Confidence banner:** *"Strong tool score — This is not a clean bill of health. A doctor must always check the scan."* Verify phrasing avoids false reassurance.
