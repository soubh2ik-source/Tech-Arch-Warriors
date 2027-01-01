/**
 * Single source of truth for all user-visible text in the downloadable
 * Automated Lung CT Analysis Report (PDF) and the PDF export controls inside ReportModal.
 *
 * Style & safety rules:
 * - Formal, neutral, plain-language wording.
 * - Never implies a medical diagnosis, prescription, clearance, or guarantee.
 * - Uses "model score" (never "chance") and avoids HARD LIMITS banned words
 *   (except "prescription" inside the exact approved footer sentence).
 */

export const REPORT_COPY = {
  // Letterhead & Title (page 1 title block; letterhead on every page)
  brandName: "PulmoAI",
  letterheadSubtitle: "Automated Lung CT Analysis",
  reportTitle: "AUTOMATED LUNG CT ANALYSIS REPORT",
  reportSubtitle: "Research use only. Not a clinical diagnosis.",
  reportTypeLabel: "Report type",
  reportTypeValue: "Automated research analysis",
  reportNoLabel: "Report No.",
  generatedLabel: "Generated",
  toolVersionLabel: "Tool version",

  // Fixed footer on EVERY page (cannot be disabled)
  footerDisclaimer:
    "Automated research output. Not a medical diagnosis, prescription or clinical report. It must be reviewed by a qualified doctor or radiologist.",

  // Export controls inside ReportModal
  controls: {
    downloadButton: "Download PDF",
    downloadingButton: "Making PDF...",
    downloadSuccess: "PDF saved to your device.",
    downloadOpenedTab: "PDF opened in a new tab. Use Share or Save to keep a copy.",
    downloadError:
      "Could not make the PDF right now. You can try again or use Print.",
    includeHeatmapLabel: "Include highlight map",
    includeReviewerNotesLabel: "Include blank reviewer notes area",
    caseLabelTitle: "Case label (optional)",
    caseLabelPlaceholder: "Example: Case 12",
    caseLabelWarning:
      "Do not enter names or personal details. This label is only printed on the report and is not saved.",
    privacyNote:
      "The PDF is made in your browser. Making it does not send your scan anywhere else.",
  },

  // Numbered section titles (renumbered automatically when optional sections are omitted)
  sectionTitles: {
    scanDetails: "Scan details",
    resultSummary: "Result summary",
    modelScores: "Model scores",
    confidence: "Confidence and reliability",
    possibleResults: "Possible results list",
    cutoffView: "Cutoff setting used",
    heatmap: "Model attention heatmap",
    benign: "Benign nodule check, experimental",
    importantInfo: "Important information",
    toolDetails: "Tool details",
    reviewerNotes: "Reviewer notes (blank)",
  },

  // Top-of-page-1 status banners (shown above title for review/refer; plain bordered style)
  triageBanners: {
    confident: {
      label: "HIGH MODEL CONFIDENCE",
      title: "High model confidence",
      body: "This is not a clearance. A qualified doctor or radiologist must still review the scan.",
    },
    review_recommended: {
      label: "REVIEW RECOMMENDED",
      title: "REVIEW RECOMMENDED",
      body: "Some checks showed uncertainty. A qualified doctor or radiologist should review this scan closely before acting on this result.",
    },
    refer_to_radiologist: {
      label: "INCONCLUSIVE - REFER TO A RADIOLOGIST",
      title: "INCONCLUSIVE - REFER TO A RADIOLOGIST",
      body: "The tool is not confident enough on this scan. Do not rely on the leading label alone.",
    },
    unavailable: {
      label: "CONFIDENCE CHECK UNAVAILABLE",
      title: "Confidence check unavailable",
      body: "Confidence checks could not run for this report. Treat this output as unreviewed and ask a qualified doctor or radiologist to inspect the scan.",
    },
  },

  // Section 1: Scan details (never includes original file name)
  scanDetails: {
    caseLabelRow: "Case label",
    imageTypeRow: "Image type",
    imageTypeValue: "Axial chest CT image",
    imageSizeRow: "Image size",
    imageSizeUnknown: "Not recorded",
    resizedSuffix: " (resized for this report)",
    scanCheckRow: "Scan check result",
    scanCheckPassed: "Passed (image looks like a chest CT slice)",
    scanCheckFlagged: "Scan check flagged an issue",
    scanCheckUnavailable: "Scan check status not recorded",
  },

  // Section 2: Result summary
  summary: {
    foundLabel: "Result",
    leadingLabel: "Leading model guess (not conclusive)",
    sureLabel: "How sure the tool is",
    nextStepLabel: "What to do next",
    normalFindingNote:
      "The tool did not flag cancer patterns on this single image. A normal result cannot prove lungs are healthy; a radiologist must review the scan.",
    malignantFindingNote:
      "The tool flagged a pattern similar to lung cancer. Only a doctor and further medical tests can confirm what this is.",
    nextStepConfident:
      "Share this scan with a doctor or radiologist to confirm the finding.",
    nextStepReview:
      "Have a doctor or radiologist review this scan and compare with other health details.",
    nextStepRefer:
      "Treat this result as inconclusive. Ask a radiologist to read the original scan directly.",
    nextStepFallback:
      "Ask a doctor or radiologist to review the original chest CT scan.",
    confidenceUnavailableValue: "Confidence check unavailable",
    modelScoreSuffix: "top model score",
  },

  // Section: Possible results list (conformal prediction set)
  possibleResults: {
    headingSingle: "Only one result looks likely:",
    headingTypeUnsure: "The tool cannot tell these cancer types apart:",
    headingDetUnsure: "Both normal lungs and cancer are still possible:",
    statusSingle: "One choice",
    statusTypeUnsure: "Cancer type unsure",
    statusDetUnsure: "Normal and cancer both possible",
    caveat:
      "This is an average over many scans, not a score for this one scan. Only tested on scans from two hospitals. Not a diagnosis.",
    smallSampleNote:
      "Trial list: some lung groups had very few scans during setup, so misses can happen more often.",
    measuredTemplate: (measuredPct: string, goalPct: string) =>
      `When tested on unseen scans, the right answer was in the list ${measuredPct}% of the time (goal: ${goalPct}%).`,
  },

  // Section: Cutoff setting used
  cutoffView: {
    cutoffRow: "Cutoff used",
    standardCutoffRow: "Result at standard cutoff (0.50)",
    customResultRow: "Result at custom cutoff",
    ratesRow: "Unseen test rates at this cutoff",
    flipCaution:
      "At the standard cutoff (0.50) this scan would be flagged as a possible cancer-like pattern. A higher cutoff misses more cancers.",
    customNote:
      "Custom cutoff preview only. Standard server default (0.50) was not changed. Checks were tested at the standard cutoff.",
  },

  // Figures & Section 5: Model attention heatmap
  scan: {
    figure1Caption: "Figure 1. Uploaded axial chest CT image.",
    figure1ResizedNote: "Image resized for this report.",
    figure2Caption: "Figure 2. Model attention heatmap (one model).",
    heatmapNote:
      "The highlight map shows where one model paid most attention. It does not mark a tumor.",
    heatmapAttributionPrefix: "Model shown:",
    heatmapAttributionBody: "ConvNeXt-Tiny (1 of 3 models, 40% of the vote).",
    heatmapTargetLabel: "Target checked",
    heatmapLungFocusLabel: "Approx. lung overlap",
    scanMissingFallback: "Scan image could not be embedded in this report.",
  },

  // Section 3: Model scores
  scores: {
    subtitle:
      "These are relative model scores that add up to about 100%. They are not a personal risk or medical test result.",
    columnClass: "Group",
    columnScore: "Model score",
    columnBar: "Relative level",
    leadingMarker: "(top)",
  },

  // Section 4: Confidence and reliability
  confidence: {
    unavailableNote:
      "Confidence details are unavailable because the check settings were missing or the check failed.",
    detectionLabel: "Detection check",
    subtypeLabel: "Cancer type check",
    subtypeNotApplicable: "Not used when the leading result is Normal.",
    agreementLabel: "Model agreement",
    viewsLabel: "Multi-angle check",
    scanMatchLabel: "Chest CT match score",
    reasonsHeading: "Why this status was shown",
    noReasonsText:
      "No extra caution flags were raised. Doctor review is still required.",
    moreReasonsTemplate: (count: number) => `+ ${count} more reason${count === 1 ? "" : "s"} not shown`,
    modelsAgreeTemplate: (agree: number, total: number) => `${agree} of ${total} models agreed`,
    viewsAgreeTemplate: (agree: number, total: number) => `${agree} of ${total} image views agreed`,
  },

  // Section 6: Benign nodule check, experimental
  benign: {
    demoRibbon: "DEMO NOTICE - EXPERIMENTAL PREVIEW ONLY (NOT FOR REAL USE)",
    statusLabel: "Status",
    flaggedText: "Possible benign pattern",
    notFlaggedText: "Not flagged as benign pattern",
    scoresHeading: "Uncalibrated scores from this separate check",
    columnLabel: "Pattern",
    columnScore: "Score",
    columnBar: "Relative level",
    agreementLabel: "Match with main result",
    agreementConsistent: "Consistent",
    agreementConflict: "Conflict",
    agreementNotApplicable: "Not applicable",
    conflictWarning:
      "THE TWO CHECKS DISAGREE. Treat this scan as inconclusive and refer to a radiologist.",
    caution:
      "A benign-looking pattern does not rule out cancer. Benign nodules still need follow-up. Radiologist review is required.",
  },

  // Section 7: Important information
  importantInfo: {
    howToReadHeading: "How to read this report",
    howToReadFull: [
      "A model score shows how strongly the tool leaned toward a label on this image. It is not a diagnosis.",
      "A Normal label means this tool did not flag cancer patterns on this slice. It cannot confirm healthy lungs.",
      "The cancer type score is less reliable than the Normal vs cancer check. Always confirm with a specialist.",
      "If a highlight map is shown, shaded areas show what moved one model's score, not a tumor border.",
    ],
    howToReadCompact: [
      "Model scores show how strongly the tool leaned toward each label, not a diagnosis.",
      "A Normal label means no cancer pattern was flagged; it cannot confirm healthy lungs.",
      "Highlight maps show where one model focused, not a tumor border.",
    ],
    cannotTellHeading: "What this report cannot tell you",
    cannotTellFull: [
      "It cannot diagnose or exclude lung cancer or any other lung condition.",
      "It checks one 2D image slice, not the full chest scan or your health history.",
      "It cannot reliably separate benign nodules from cancer on a single slice.",
      "Image quality, unusual scanners, or cropped views can cause wrong or unstable results.",
    ],
    cannotTellCompact: [
      "Cannot diagnose or exclude lung cancer or other conditions.",
      "Checks only one 2D slice, not the full scan or health history.",
      "Image quality or scanner differences can cause mistakes.",
    ],
  },

  // Section 8: Tool details
  toolDetails: {
    bodyFull:
      "PulmoAI combines votes from several AI image models to inspect one axial chest CT slice. Each scan is checked from several angles, and an image check confirms it looks like a chest CT before scoring.",
    bodyCompact:
      "Several AI models vote on one chest CT slice after checking it from multiple angles.",
    modelVersionLabel: "Tool version",
    modelVersionFallback: "PulmoAI V2",
    reportDateLabel: "Date generated",
    reportTypeLabel: "Report type",
  },

  // Section 9: Reviewer notes (blank)
  reviewerNotes: {
    fixedText:
      "This area is blank. The tool does not review or approve its own results. A qualified person may add notes here.",
    lineCount: 5,
  },
} as const;

/**
 * Terms that must never appear in generated report PDF text outside the exact
 * approved footer disclaimer sentence.
 * Word-boundary matched case-insensitively in verification tests.
 */
export const BANNED_REPORT_TERMS: ReadonlyArray<string> = [
  // Reassurance / accuracy overclaims
  "safe",
  "clear",
  "guarantee",
  "guaranteed",
  "harmless",
  "cancer-free",
  "healthy for sure",
  "diagnosis is",
  "zero missed",
  "chance",
  // HARD LIMITS: formal authority / prescription / clinical-report terms
  "Rx",
  "authorised",
  "authorized",
  "certified",
  "approved",
  "verified",
  "validated",
  "signed",
  "prescription",
  "medical report",
  "radiology report",
  "official",
];

/**
 * Plain display labels for the 4 diagnostic classes.
 */
export const CLASS_SHORT_LABELS: Record<string, string> = {
  "Normal (Healthy Lung)": "Normal (no cancer pattern flagged)",
  Adenocarcinoma: "Adenocarcinoma",
  "Squamous Cell Carcinoma": "Squamous Cell Carcinoma",
  "Large Cell Carcinoma": "Large Cell Carcinoma",
};
