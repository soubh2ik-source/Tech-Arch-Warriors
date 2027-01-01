import type { PDFDocument, PDFFont, PDFImage, PDFPage, RGB } from "pdf-lib";
import type {
  BenignCheckPayload,
  DiagnosticClass,
  ExplainResult,
  PredictionResult,
  TriageReason,
  TriageState,
} from "../../types/medical";

export type PdfImageFormat = "jpeg" | "png";

export interface EmbeddedImageAsset {
  bytes: Uint8Array;
  format: PdfImageFormat;
  width: number;
  height: number;
  resized?: boolean;
  /** Original pixel dimensions before report resizing (never contains filename). */
  originalWidth?: number;
  originalHeight?: number;
}

export interface ReportAssets {
  scanImage?: EmbeddedImageAsset | null;
  heatmapImage?: EmbeddedImageAsset | null;
  logoImage?: EmbeddedImageAsset | null;
}

/**
 * Pure input payload for PDF generation.
 * Intentionally excludes original file name, clinician details, and patient identifiers.
 */
export interface ReportData {
  /** Format: PA-YYYYMMDD-XXXX (random, not derived from the image). */
  reportId: string;
  generatedAtIso: string;
  generatedAtDisplay: string;
  modelVersion: string;
  caseLabel?: string | null;
  scanCheckPassed: boolean | null;
  includeHeatmap: boolean;
  /** Defaults to true when omitted. */
  includeReviewerNotes?: boolean;
  /** Optional session-only cutoff preview value (defaults to 0.50). */
  customCutoff?: number | null;
  cutoffRatesLine?: string | null;
  result: PredictionResult;
  explainResult?: ExplainResult | null;
  benignCheckOverride?: BenignCheckPayload | null;
}

export interface DisplayProbabilityRow {
  className: DiagnosticClass | string;
  label: string;
  probability: number;
  scorePercentText: string;
  isTop: boolean;
}

export interface DisplayConfidenceSummary {
  triageState: TriageState;
  detectionLevelLabel: string | null;
  detectionLevelRaw: "high" | "moderate" | "low" | null;
  detectionPercentText: string | null;
  detectionLabel: string | null;
  subtypeApplicable: boolean;
  subtypeLevelLabel: string | null;
  subtypeTop1PercentText: string | null;
  overallTop3: Array<{ className: string; percentText: string }>;
  membersAgree: number | null;
  membersTotal: number | null;
  ttaViewsAgree: number | null;
  ttaViewsTotal: number | null;
  gatekeeperCosineText: string | null;
  reasons: TriageReason[];
}

export interface DisplayBenignSummary {
  mode: "auto-on" | "demo";
  demo: boolean;
  flagged: boolean;
  agreementWithMain: "consistent" | "conflict" | "not_applicable";
  normalPercentText: string;
  benignPercentText: string;
  malignantPercentText: string;
  benignPatientsValidated: number;
  benignSlicesValidated: number;
  hospitalCount: number;
  source: string;
}

export interface DisplayHeatmapSummary {
  methodLabel: string;
  model: string;
  targetClass: string;
  targetHead: string;
  targetProbabilityText: string;
  lungFocusQuality: "ok" | "low";
  lungFocusPercentText: string | null;
  lungAreaBaselineText: string;
  overlayDataUrl: string;
}

export interface DisplayPredictionSetSummary {
  summaryCode: "SINGLE_CLASS" | "CANCER_TYPE_UNSURE" | "DETECTION_UNSURE";
  classes: string[];
  smallSampleFlag: boolean;
  measuredPctText: string | null;
  goalPctText: string;
  belowTargetBeyondError: boolean;
  belowTargetClassesBeyondError: string[];
  rangeText: string | null;
}

export interface DisplayCutoffSummary {
  cutoffUsed: number;
  isCustom: boolean;
  standardResult: string;
  customResult: string;
  flippedToNormal: boolean;
  ratesLine: string | null;
}

export interface ReportDisplayModel {
  prediction: DiagnosticClass | string;
  isMalignant: boolean;
  topScorePercentText: string;
  probabilities: DisplayProbabilityRow[];
  confidence: DisplayConfidenceSummary | null;
  predictionSet: DisplayPredictionSetSummary | null;
  cutoffInfo: DisplayCutoffSummary | null;
  benign: DisplayBenignSummary | null;
  heatmap: DisplayHeatmapSummary | null;
  scanCheckPassed: boolean | null;
}

/**
 * Progressively tighter layout levels tried if content overflows 2 A4 pages.
 * 0 = full spacing
 * 1 = tighter vertical gaps & compact Tool details prose
 * 2 = compact Important information bullets
 * 3 = cap "Why" reasons list (with "+ N more" notice)
 * 4 = compact optional heatmap / benign metadata & fewer blank note lines (min 3)
 */
export type TrimLevel = 0 | 1 | 2 | 3 | 4;

export type PdfSectionKey =
  | "scanDetails"
  | "resultSummary"
  | "modelScores"
  | "confidenceDetails"
  | "possibleResults"
  | "cutoffView"
  | "heatmap"
  | "benignCheck"
  | "importantInfo"
  | "toolDetails"
  | "reviewerNotes";

export interface PdfPalette {
  white: RGB;
  text: RGB;
  navy: RGB;
  headerShade: RGB;
  muted: RGB;
}

export interface PdfDrawContext {
  doc: PDFDocument;
  pages: PDFPage[];
  pageIndex: number;
  y: number;
  pageWidth: number;
  pageHeight: number;
  marginX: number;
  contentWidth: number;
  topY: number;
  bottomY: number;
  fontRegular: PDFFont;
  fontBold: PDFFont;
  palette: PdfPalette;
  trimLevel: TrimLevel;
  data: ReportData;
  display: ReportDisplayModel;
  assets: ReportAssets;
  embeddedScan: PDFImage | null;
  embeddedHeatmap: PDFImage | null;
  embeddedLogo: PDFImage | null;
  /** True when the heatmap section itself is rendered (so scan isn't duplicated). */
  hasHeatmapSection: boolean;
  ensureSpace: (neededHeight: number) => void;
  startNewPage: () => void;
  overflowed: boolean;
}

export interface PdfSectionDefinition {
  key: PdfSectionKey;
  /** Return false to omit this section cleanly; remaining sections renumber automatically. */
  shouldRender: (ctx: PdfDrawContext) => boolean;
  /** Draw the section onto ctx using its assigned sequential sectionNumber. */
  render: (ctx: PdfDrawContext, sectionNumber: number) => void;
}
