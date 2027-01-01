import { CLASS_SHORT_LABELS } from "../../content/reportCopy";
import { applyCutoffDecision, DEFAULT_CUTOFF, probsRecordToTuple } from "../decision";
import type {
  BenignCheckPayload,
  ExplainResult,
  PredictionResult,
} from "../../types/medical";
import type {
  DisplayBenignSummary,
  DisplayConfidenceSummary,
  DisplayCutoffSummary,
  DisplayHeatmapSummary,
  DisplayProbabilityRow,
  ReportDisplayModel,
} from "./types";

function capitalizeLevel(level: string | null | undefined): string | null {
  if (!level) return null;
  return level.charAt(0).toUpperCase() + level.slice(1);
}

/**
 * Shared pure projection used by BOTH ReportModal.tsx and buildReportPdf.ts
 * so every displayed percentage, level, and status matches 1:1.
 */
export function getReportDisplayModel(params: {
  result: PredictionResult;
  explainResult?: ExplainResult | null;
  benignCheckOverride?: BenignCheckPayload | null;
  includeHeatmap?: boolean;
  scanCheckPassed?: boolean | null;
  customCutoff?: number | null;
  cutoffRatesLine?: string | null;
}): ReportDisplayModel {
  const {
    result,
    explainResult = null,
    benignCheckOverride,
    includeHeatmap = true,
    scanCheckPassed = true,
    customCutoff = null,
    cutoffRatesLine = null,
  } = params;

  const isMalignant = result.prediction.toLowerCase().includes("carcinoma");
  const topScorePercentText = `${(result.confidence * 100).toFixed(2)}%`;

  const probabilities: DisplayProbabilityRow[] = Object.entries(result.probabilities).map(
    ([className, prob]) => ({
      className,
      label: CLASS_SHORT_LABELS[className] ?? className,
      probability: prob,
      scorePercentText: `${(prob * 100).toFixed(2)}%`,
      isTop: className === result.prediction || prob >= 0.5,
    })
  );

  let confidence: DisplayConfidenceSummary | null = null;
  if (result.confidence_triage) {
    const ct = result.confidence_triage;
    const det = ct.detection;
    const sub = ct.subtype;
    const sig = ct.signals;
    const rawTop3 =
      ct.overall_top3 && ct.overall_top3.length > 0
        ? ct.overall_top3
        : sub?.top3 || [];

    confidence = {
      triageState: ct.triage_state,
      detectionLevelLabel: det ? capitalizeLevel(det.level) : null,
      detectionLevelRaw: det ? det.level : null,
      detectionPercentText: det
        ? `${(det.confidence_calibrated * 100).toFixed(1)}%`
        : null,
      detectionLabel: det ? det.label : null,
      subtypeApplicable: Boolean(sub?.applicable),
      subtypeLevelLabel: sub?.applicable
        ? capitalizeLevel(sub.level || "low")
        : null,
      subtypeTop1PercentText:
        sub?.applicable && sub.top1_probability !== null
          ? `${(sub.top1_probability * 100).toFixed(1)}%`
          : null,
      overallTop3: rawTop3.slice(0, 3).map((item) => ({
        className: item.class,
        percentText: `${(item.probability * 100).toFixed(1)}%`,
      })),
      membersAgree: sig ? sig.members_agree : null,
      membersTotal: sig ? sig.members_total : null,
      ttaViewsAgree: sig ? sig.tta_views_agree : null,
      ttaViewsTotal: sig ? sig.tta_views_total : null,
      gatekeeperCosineText:
        sig && sig.gatekeeper_cosine !== null
          ? sig.gatekeeper_cosine.toFixed(3)
          : null,
      reasons: ct.reasons || [],
    };
  }

  const effectiveBenign =
    benignCheckOverride !== undefined ? benignCheckOverride : result.benign_check;
  let benign: DisplayBenignSummary | null = null;
  if (effectiveBenign && effectiveBenign.mode !== "off") {
    benign = {
      mode: effectiveBenign.mode,
      demo: Boolean(effectiveBenign.demo),
      flagged: Boolean(effectiveBenign.flagged),
      agreementWithMain: effectiveBenign.agreement_with_main,
      normalPercentText: `${(effectiveBenign.scores.normal * 100).toFixed(1)}%`,
      benignPercentText: `${(effectiveBenign.scores.benign * 100).toFixed(1)}%`,
      malignantPercentText: `${(effectiveBenign.scores.malignant * 100).toFixed(1)}%`,
      benignPatientsValidated: effectiveBenign.evidence.benign_patients_validated,
      benignSlicesValidated: effectiveBenign.evidence.benign_slices_validated,
      hospitalCount: effectiveBenign.evidence.hospital_count,
      source: effectiveBenign.evidence.source,
    };
  }

  let heatmap: DisplayHeatmapSummary | null = null;
  if (includeHeatmap && explainResult) {
    const lf = explainResult.lung_focus;
    heatmap = {
      methodLabel: explainResult.method === "layercam" ? "LayerCAM" : "Grad-CAM",
      model: explainResult.model,
      targetClass: explainResult.target.class,
      targetHead: explainResult.target.head,
      targetProbabilityText: `${(explainResult.target.probability * 100).toFixed(1)}%`,
      lungFocusQuality: lf.quality,
      lungFocusPercentText:
        lf.quality === "ok" && lf.score !== null
          ? `${(lf.score * 100).toFixed(1)}%`
          : null,
      lungAreaBaselineText: `${(lf.lung_area_fraction * 100).toFixed(1)}%`,
      overlayDataUrl: explainResult.overlay_png_b64,
    };
  }

  let cutoffInfo: DisplayCutoffSummary | null = null;
  if (customCutoff !== null && customCutoff !== undefined && Math.abs(customCutoff - DEFAULT_CUTOFF) > 1e-6) {
    const pMal = result.decision?.p_malignant ?? null;
    const tuple = probsRecordToTuple(result.probabilities);
    const stdDec = applyCutoffDecision(tuple, DEFAULT_CUTOFF, pMal);
    const cusDec = applyCutoffDecision(tuple, customCutoff, pMal);
    cutoffInfo = {
      cutoffUsed: customCutoff,
      isCustom: true,
      standardResult: stdDec.predicted_class,
      customResult: cusDec.predicted_class,
      flippedToNormal: stdDec.is_malignant && !cusDec.is_malignant,
      ratesLine: cutoffRatesLine,
    };
  }

  return {
    prediction: result.prediction,
    isMalignant,
    topScorePercentText,
    probabilities,
    confidence,
    cutoffInfo,
    benign,
    heatmap,
    scanCheckPassed,
  };
}
