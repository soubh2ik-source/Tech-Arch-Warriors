/**
 * Single source of truth (TypeScript mirror of backend/decision.py) for the
 * PulmoAI V2 Normal-vs-Malignant cutoff decision rule and 1,000-scan calculator.
 * Verified against tests/fixtures/decision_vectors.json.
 */

export const DIAGNOSTIC_CLASSES = [
  "Adenocarcinoma",
  "Large Cell Carcinoma",
  "Normal (Healthy Lung)",
  "Squamous Cell Carcinoma",
] as const;

export const NORMAL_CLASS_INDEX = 2;
export const CANCER_CLASS_INDICES = [0, 1, 3] as const;
export const DEFAULT_CUTOFF = 0.5;

export interface DecisionOutput {
  p_malignant: number;
  cutoff: number;
  binary_label: "Malignant" | "Normal";
  predicted_class: string;
  top_cancer_type: string;
  is_malignant: boolean;
}

export function applyCutoffDecision(
  probabilities: readonly [number, number, number, number] | number[],
  cutoff: number = DEFAULT_CUTOFF,
  pMalignantOverride?: number | null,
  classes: readonly string[] = DIAGNOSTIC_CLASSES
): DecisionOutput {
  if (probabilities.length !== 4) {
    throw new Error(`Expected 4 probabilities, got ${probabilities.length}`);
  }
  if (!(cutoff >= 0 && cutoff <= 1)) {
    throw new Error(`cutoff must be in [0, 1], got ${cutoff}`);
  }

  const pNorm = Number(probabilities[NORMAL_CLASS_INDEX]);
  const rawMal =
    pMalignantOverride !== undefined && pMalignantOverride !== null
      ? Number(pMalignantOverride)
      : 1 - pNorm;
  const pMal = Math.min(1, Math.max(0, rawMal));

  let bestIdx: number = CANCER_CLASS_INDICES[0];
  let bestVal = Number(probabilities[bestIdx]);
  for (let i = 1; i < CANCER_CLASS_INDICES.length; i += 1) {
    const idx = CANCER_CLASS_INDICES[i];
    const val = Number(probabilities[idx]);
    if (val > bestVal) {
      bestVal = val;
      bestIdx = idx;
    }
  }

  const topCancerType = String(classes[bestIdx]);
  const isMalignant = pMal >= cutoff;

  return {
    p_malignant: pMal,
    cutoff,
    binary_label: isMalignant ? "Malignant" : "Normal",
    predicted_class: isMalignant ? topCancerType : String(classes[NORMAL_CLASS_INDEX]),
    top_cancer_type: topCancerType,
    is_malignant: isMalignant,
  };
}

export function probsRecordToTuple(
  probs: Record<string, number>
): [number, number, number, number] {
  return [
    Number(probs["Adenocarcinoma"] ?? 0),
    Number(probs["Large Cell Carcinoma"] ?? 0),
    Number(probs["Normal (Healthy Lung)"] ?? 0),
    Number(probs["Squamous Cell Carcinoma"] ?? 0),
  ];
}

export interface Example1000Result {
  cancer_total: number;
  healthy_total: number;
  cancers_caught: number;
  cancers_missed: number;
  healthy_correct: number;
  false_alarms: number;
  total_flagged: number;
  flagged_truly_cancer_share: number;
}

export function computeExamplePer1000(
  cancerPer1000: number,
  tpr: number,
  tnr: number
): Example1000Result {
  const c = Math.min(1000, Math.max(0, cancerPer1000));
  const h = 1000 - c;
  const caught = c * Math.min(1, Math.max(0, tpr));
  const missed = c - caught;
  const healthyCorrect = h * Math.min(1, Math.max(0, tnr));
  const falseAlarms = h - healthyCorrect;
  const totalFlagged = caught + falseAlarms;
  const ppv = totalFlagged > 0 ? caught / totalFlagged : 0;
  return {
    cancer_total: c,
    healthy_total: h,
    cancers_caught: caught,
    cancers_missed: missed,
    healthy_correct: healthyCorrect,
    false_alarms: falseAlarms,
    total_flagged: totalFlagged,
    flagged_truly_cancer_share: ppv,
  };
}
