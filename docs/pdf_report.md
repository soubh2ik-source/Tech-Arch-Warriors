# Client-Side PDF Report Export

PulmoAI lets you download a **formal, white-page A4 Automated Lung CT Analysis Report (at most 2 pages)** directly from **ReportModal**. It uses a single 5-color palette (`#FFFFFF`, `#111111`, `#1F3A5F`, `#F3F4F6`, `#6B7280`) with `20 mm` margins, pure white backgrounds, thin black vector bars, and zero dark panels or decorative graphics. The PDF is built entirely inside your browser — nothing is uploaded, logged, or stored on any server.

## What the Report Contains

Every page includes a mandatory **letterhead** and **footer** that cannot be turned off:
- **Letterhead (every page):** PulmoAI logo and name with `Automated Lung CT Analysis` on the left; a small bordered details table on the right (`Report No.` in random `PA-YYYYMMDD-XXXX` format, `Generated` date/time with UTC offset, `Report type: Automated research analysis`, and `Tool version`), underlined by a thin navy (`#1F3A5F`) rule.
- **Title block (page 1):** `AUTOMATED LUNG CT ANALYSIS REPORT` and subtitle `Research use only. Not a clinical diagnosis.` (For `review_recommended` or `refer_to_radiologist`, a thicker-bordered uppercase banner appears at the very top of page 1, above the title block.)
- **Footer (every page):** `Automated research output. Not a medical diagnosis, prescription or clinical report. It must be reviewed by a qualified doctor or radiologist.` plus `Report No. PA-YYYYMMDD-XXXX | Page X of Y`.

### Auto-Numbered Sections (`1`–`9`)
Sections whose data does not exist (or are toggled off) are omitted and remaining sections renumber sequentially:
1. **Scan details:** ruled two-column table (optional `Case label`, `Image type: Axial chest CT image`, `Image size` in pixels, `Scan check result`). **Never prints the original file name.** When no heatmap is included, `Figure 1. Uploaded axial chest CT image.` sits cleanly beneath in a thin gray frame.
2. **Result summary:** bordered box showing result (or `Leading model guess (not conclusive)`), how sure the tool is, and what to do next. Thicker `#111111` border for `review_recommended` / `refer_to_radiologist`.
3. **Model scores:** ruled table with `#F3F4F6` header shading and a thin `#111111` vector bar beside each `model score`.
4. **Confidence and reliability** *(omitted if `confidence_triage` absent)*: ruled details plus plain-language `"Why this status was shown"` bullets.
5. **Model attention heatmap** *(omitted if unavailable or unchecked)*: `Figure 1` and `Figure 2` side-by-side inside thin gray frames, with attribution and `"It does not mark a tumor."`
6. **Benign nodule check, experimental** *(omitted if absent or `mode === "off"`)*: bordered box with demo preview notice when in demo mode, thicker conflict warning when checks disagree, ruled uncalibrated score table with thin black vector bars, `"Tested on ..."` evidence line, and caution text.
7. **Important information:** `"How to read this report"` and `"What this report cannot tell you"`.
8. **Tool details:** plain description, tool version, report type, and date generated.
9. **Reviewer notes (blank)** *(toggleable via `"Include blank reviewer notes area"`, on by default)*: bordered white area with blank ruled lines and the fixed sentence `"This area is blank. The tool does not review or approve its own results. A qualified person may add notes here."` — no pre-filled names, titles, license numbers, signatures, or dates.

### Overflow Protection (Always `<= 2` Pages)
If long text or many reasons would exceed 2 pages, `buildReportPdf` automatically retries with tighter layout levels (`0` → `4`): tighter spacing, compact `About this tool` prose, compact reading-notes/limitations bullets, capping displayed `"Why"` reason bullets (showing `+ N more reasons not shown`), and compacting optional metadata notes. Disclaimers, headers, footers, page numbers, status banners, summary, and score tables are never dropped.

## Optional Feature Availability on `main`
- **Confidence & Triage (`confidence_triage`):** Included when returned by `/api/predict`.
- **Highlight Map / Grad-CAM (`explainResult`):** Included when available and `"Include highlight map"` is checked (default on).
- **Benign Nodule Check (`benign_check`):** Included only when active (`mode === "auto-on"` or `"demo"`). On `main`, backend `auto` resolves to `off`, so this section is omitted during normal live inference and appears only in demo mode or dev preview.

## Privacy Design
- **Browser-only generation:** Uses `pdf-lib` (`1.17.1`, MIT) loaded lazily via dynamic `import()` inside `frontend/src/lib/pdf/browserExport.ts`. No backend endpoint is called to create or download the PDF.
- **Image metadata stripping:** Scan, heatmap overlay, and `/logo.png` (`928×928`, `675,931 B`) are redrawn onto an offscreen HTML `<canvas>` before embedding, stripping EXIF and embedded metadata. Scans/heatmaps are capped at `1200 px` on the long side (`JPEG q=0.85` or `PNG` if smaller) with no contrast changes. The logo is resized to `160×160 px` PNG flattened onto white.
- **Optional Case label:** Capped at `40` characters, control characters stripped, cleared automatically whenever `ReportModal` closes, never persisted in storage, and never placed in PDF metadata or the filename.
- **Clean PDF metadata & filename:** Sets only `Title` (`PulmoAI Lung CT analysis report`), `Language` (`en`), and `Producer` (`PulmoAI`). `Author`, `Creator`, `Subject`, and `Keywords` are blank. Filename format: `PulmoAI_Report_YYYYMMDD-HHmm_<shortID>.pdf`.
- **Mobile fallback:** Uses standard blob download, with an open-in-new-tab fallback for iOS Safari / browsers that block programmatic downloads.

## File Map
- `frontend/src/content/reportCopy.ts` — single source of truth for report wording, disclaimers, and `BANNED_REPORT_TERMS`.
- `frontend/src/lib/pdf/types.ts` — `ReportData`, `ReportAssets`, `ReportDisplayModel`, and section interfaces.
- `frontend/src/lib/pdf/sanitize.ts` — WinAnsi sanitizer, Case label cleaner, timestamp/filename helpers, text wrapper.
- `frontend/src/lib/pdf/displayModel.ts` — shared UI/PDF display projection (`getReportDisplayModel`).
- `frontend/src/lib/pdf/sections.ts` — modular `REPORT_SECTIONS` array plus header/footer painters.
- `frontend/src/lib/pdf/buildReportPdf.ts` — pure `buildReportPdf(data, assets)` runnable in browser and Node.
- `frontend/src/lib/pdf/browserExport.ts` — dynamic import loader, canvas re-encoder, download/fallback handler.
- `frontend/src/components/ReportModal.tsx` — `"Download PDF"` controls, optional Case label & heatmap toggle, privacy text.

## How to Add a New Section
1. Add your wording to `frontend/src/content/reportCopy.ts` (short plain sentences, avoid `BANNED_REPORT_TERMS`).
2. Add any derived display fields to `ReportDisplayModel` in `types.ts` and `getReportDisplayModel` in `displayModel.ts`.
3. Add a `PdfSectionDefinition` entry to `REPORT_SECTIONS` in `frontend/src/lib/pdf/sections.ts`:
   - `key`: unique identifier added to `PdfSectionKey`.
   - `preferredPage`: `1` or `2`.
   - `shouldRender(ctx)`: return `false` when the optional data is missing so older states skip cleanly.
   - `render(ctx)`: call `ctx.ensureSpace(...)`, draw using `ctx.palette` and `wrapTextToWidth`, and decrement `ctx.y`.
4. Add a fixture covering the new section in `frontend/tests/pdfReport.test.mjs` and inspect the rendered PNG.

## How to Test
```bash
# 1. Run pure Node unit tests (10 fixtures + UI/PDF parity) and write sample PDFs
node --test frontend/tests/pdfReport.test.mjs

# 2. Extract text, check disclaimers/metadata/banned words, and render PNG pages
python scripts/verify_pdf_samples.py
```

Generated sample PDFs and rendered 150 DPI page PNGs are stored in `reports/pdf_report_samples/`.
- **Measured sample sizes (with 160×160 logo, matching browser export):** `36.0 KB` to `357.9 KB` (all far below the `3 MB` budget).
- **Measured pure generation times:** `21 ms` to `294 ms` per PDF (all far below the `2,000 ms` budget).
- **Bundle impact (`next build`, `.next/static/chunks`):**
  - Prior baseline total: `1,117,310 B`.
  - Current total on disk: `1,630,099 B` (`1,520,398 B` JS + `109,701 B` CSS).
  - Lazy PDF chunks (`pdf-lib` + `buildReportPdf`, loaded only on **Download PDF** click via dynamic `import()`): `516,294 B` (`17-6bqsaz-ozr.js`: `443,015 B`, `0d_zg_ltmyj5_.js`: `73,279 B`; 1 async reference).
  - Non-lazy static assets (`JS + CSS`): `1,004,104 B + 109,701 B = 1,113,805 B` (no initial bundle bloat).

## Manual Browser Verification Steps
If automated browser inspection is unavailable, verify manually on desktop and a phone-sized viewport (`375 px` width):
1. Start backend (`python -u backend/api_server.py`) and frontend (`npm run dev` in `frontend/`).
2. Open `http://localhost:3000`, upload a sample CT scan from `frontend/public/samples/`, and run analysis.
3. Open **Clinical Report**, optionally type a short **Case label** (e.g. `Case 12`), and confirm the privacy warning shows below it.
4. Click **Download PDF**. Confirm the button briefly reads `Making PDF...`, the download completes as `PulmoAI_Report_YYYYMMDD-HHmm_<shortID>.pdf`, and the browser Network tab shows zero new upload requests containing your scan or label.
5. Open the downloaded PDF in a viewer: confirm light theme, readable B&W contrast, 2 pages max, selectable text, footer disclaimer and `Page X of Y` on every page, and matching score numbers.
6. Close and reopen the modal: confirm the **Case label** field is empty (not remembered).
7. On a phone-width viewport (`375 px`), confirm buttons and inputs wrap cleanly with no horizontal overflow.
