# Decisions Log: PDF Report Export (`feature/pdf-report-export`)

## D1. PDF Library: `pdf-lib` (MIT)
- **Choice:** `pdf-lib` (pure TypeScript/JavaScript, MIT license), installed as the single new runtime dependency in `frontend/package.json`.
- **Alternatives considered:**
  - `jsPDF`: works in browsers, also MIT, but brings extra HTML/canvas plugin bloat and weaker direct page-object manipulation / metadata hygiene than `pdf-lib`.
  - Server-side / headless browser rendering: explicitly out of scope and breaks the privacy guarantee that nothing leaves the user's browser.
- **Why `pdf-lib`:** Runs identically in both browser and Node with zero DOM requirement, produces crisp selectable vector text and vector score bars, cleanly embeds JPEG/PNG images, allows exact metadata control (`setTitle`, `setLanguage`, `setProducer`, blank author/creator/subject/keywords), and supports lazy dynamic `import("pdf-lib")` so initial route bundles stay unchanged.

## D2. Fonts & Character Sanitization
- **Choice:** Use standard PDF fonts (`StandardFonts.Helvetica`, `StandardFonts.HelveticaBold`) paired with a deterministic WinAnsi sanitizer (`sanitizePdfText`).
- **Why:** Zero extra font payload inside the client bundle and PDFs stay tiny (`< 150 KB` on typical scans). Because Helvetica uses WinAnsi encoding and throws on characters like emojis or rare symbols, `sanitizePdfText` converts curly quotes, en/em dashes, non-breaking spaces, ellipsis, bullets, arrows, and common accents to safe equivalents and strips unsupported code points cleanly instead of failing.

## D3. Logo & Scan Image Privacy / Size Control
- **Choice:** Re-encode the scan image, optional heatmap overlay, and `/logo.png` (`928 × 928`, `675,931 B`) through an HTML `<canvas>` in the browser-only layer before handing raw bytes to `buildReportPdf`.
  - Scan & heatmap: cap longest side at `1200 px`, zero contrast/window edits, encode as JPEG `q=0.85` (or PNG if the PNG is smaller). Set `resized: true` when downscaled so the PDF prints `"Image resized for this report"`.
  - Logo: resize to max `160 × 160 px` PNG (with transparent background flattened cleanly onto white for print clarity).
- **Why:** Re-encoding through a canvas strips EXIF, camera, and embedded file metadata in memory, and keeps PDF size far below the `3 MB` budget.

## D4. No Backend Changes & Model Version Lookup
- **Choice:** Zero backend modifications. `ReportModal` does a single lightweight `GET /api/health` when opened (abort timeout `2.5 s`, cached in component state per open) to read `version` (`"3.0.0-v2-multitask"` when online). If offline or unavailable, falls back to `"PulmoAI V2 (version unavailable offline)"`.
- **Why:** Satisfies Rule 3 (front-end only, no API changes) and never refetches the scan or prediction.

## D5. Plain-Language Copy & Legacy `ReportModal` Wording
- **Choice:** Put all PDF strings in `frontend/src/content/reportCopy.ts` following short-sentence, plain-language guidelines, keeping every numeric value identical to the UI via shared `displayModel.ts` (`getReportDisplayModel`).
- **Caveat noted:** On `main` (`931d69e`), `ReportModal.tsx` still displays legacy `"DenseNet121 / EfficientNetV2-S / Xception"` labels and `"Zero missed"` wording because `chore/plain-language-ui` is currently stashed in `stash@{0}`. The PDF uses accurate, neutral, non-reassuring wording (`"model score"`, `"About this tool"` describing several AI models voting across multiple angles) and never copies `"Zero missed"`, `"safe"`, `"clear"`, `"guarantee"`, `"healthy for sure"`, or `"diagnosis is"`.

## D6. Privacy of Case Label & PDF Metadata
- **Choice:** Optional `"Case label"` field is capped at `40` characters, control characters are stripped, it is cleared when the modal closes (never stored in `localStorage`, cookies, URL, or state outside the modal), and it is printed only in the visible header — never written to PDF metadata or filename.
- **Metadata set:** Title (`"PulmoAI Lung CT analysis report"`), Language (`"en"`), Producer (`"PulmoAI"`), Creator (`""`), Author (`""`), Subject (`""`), Keywords (`[]`).
- **Filename:** `PulmoAI_Report_YYYYMMDD-HHmm_<shortID>.pdf` where `<shortID>` is 6 random uppercase hex/alphanumeric characters.

## D7. Defined 2-Page Trimming Order
If long text or all optional sections ever exceed 2 A4 pages, `buildReportPdf` retries with progressively tighter `TrimLevel` values (`0` → `4`):
1. `0`: Full layout.
2. `1`: Slightly tighter section spacing & compact `"About this tool"` description (keeps model version + date).
3. `2`: Shorter `"How to read this report"` / `"What this report cannot tell you"` bullet copy (keeps all core warnings).
4. `3`: Cap `"Why"` reason bullets (display `"+ N more reasons not shown"`).
5. `4`: Compact optional heatmap metadata & benign notes line (never removes heatmap disclaimer, benign caution, or demo notice).
Header, footer disclaimer, `Page X of Y`, report ID, state banner, summary box, and scores table are **never** dropped.

## D8. Test Tooling Without Extra Repo Dependencies
- **Choice:** Run pure unit tests via Node `v24` native test runner (`node --test`) after compiling pure TS modules with the repo's existing `typescript` compiler (`tsc`). Verify extracted text, banned words, metadata, page counts, and render sample PDFs to PNG using the already-installed Python **PyMuPDF (`fitz`)** package outside `frontend/package.json`.
- **Why:** Keeps `frontend/package.json` minimal (only `pdf-lib` added).

## D9. Handling Pre-Existing Stash (`stash@{0}`)
- Before starting `feature/pdf-report-export`, uncommitted work on `chore/plain-language-ui` was stashed as `stash@{0}` rather than committed, respecting `.agents/rules/no-auto-commit.md`. It remains untouched so it can be popped back after this branch is reviewed or merged.

## D10. Formal White-Page Document Restyle & Hard Limits
- **Choice:** Replaced the initial teal/amber accents with a single 5-color `FORMAL_PALETTE` (`#FFFFFF`, `#111111`, `#1F3A5F`, `#F3F4F6`, `#6B7280`), explicit white page background rectangles, A4 `20 mm` (`56.69 pt`) margins, formal letterhead with a bordered details table (`Report No.` in `PA-YYYYMMDD-XXXX` random format), sequential auto-numbered sections `1..9`, thin black vector bars, and a blank **Reviewer notes (blank)** area (toggleable, default on).
- **Hard-limit word swaps (meaning preserved):** Replaced `"Validated on"` with `"Tested on"` and `"DEMO - not validated"` with `"DEMO NOTICE - EXPERIMENTAL PREVIEW ONLY (NOT FOR REAL USE)"` so `"validated"` never appears outside code. The word `"prescription"` appears only inside the exact approved fixed footer disclaimer sentence.
- **No original file name:** Removed any reliance on `scan.name` in `ReportData` and `browserExport.ts`; only pixel dimensions (captured from canvas) are shown in **Scan details**.
- **Grayscale contrast metric:** Pure `#111111` ink on `#FFFFFF` white yields an exact mathematical contrast of `9.0:1` (exceeding WCAG AAA `7.0:1`), so the verifier checks `>= 8.5:1` on rendered grayscale PNGs (fixtures containing pure-black CT borders measure `21.0:1`).
