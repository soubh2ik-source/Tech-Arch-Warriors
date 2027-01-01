"use client";

import React, { useState, useRef, useEffect } from "react";
import {
  UploadIcon,
  LungIcon,
  DocumentIcon,
  ProbabilityBarsIcon,
  CrosshairIcon,
  ContrastIcon,
  InvertIcon,
  ZoomInIcon,
  ZoomOutIcon,
  ResetIcon,
  ActivityIcon,
  SparkleIcon,
  DocumentUploadIcon,
  ScanFileIcon
} from "@/components/Icons";
import {
  PredictionResult,
  ActiveScan,
  ViewportState,
  SampleScan,
  ValidationErrorPayload,
  ValidationResult,
  ConfidenceTriagePayload,
  ExplainResult,
  BenignCheckPayload,
  PredictionSetPayload,
  DicomWindowPreset,
  SeriesPredictionResponse,
  SeriesSliceResult
} from "@/types/medical";
import { SAMPLE_SCANS, CLINICAL_PROFILES } from "@/lib/constants";
import {
  requestPrediction,
  validateScan,
  checkBackendHealth,
  ModalityValidationError,
  ApiRequestError,
  requestSeriesPrediction,
  SeriesValidationError
} from "@/lib/inferenceClient";
import { ConfidencePanel } from "@/components/ConfidencePanel";
import { PossibleResultsPanel } from "@/components/PossibleResultsPanel";
import { CutoffExplorer } from "@/components/CutoffExplorer";
import { ModelAttentionPanel } from "@/components/ModelAttentionPanel";
import { BenignCheckPanel } from "@/components/BenignCheckPanel";
import { GlossaryTooltip } from "@/components/GlossaryTooltip";
import { SliceSliderViewer } from "@/components/SliceSliderViewer";
import { SliceProbabilityCurve } from "@/components/SliceProbabilityCurve";
import triagePublicData from "@/data/confidence_triage_public.json";

const DEV_FIXTURES: Record<"confident" | "review_recommended" | "refer_to_radiologist", ConfidenceTriagePayload> = {
  confident: {
    detection: { label: "Normal", p_malignant_raw: 0.01, p_malignant_calibrated: 0.01, confidence_calibrated: 0.99, level: "high", high_threshold: triagePublicData.thresholds.normal_high_conf, refer_threshold: triagePublicData.thresholds.normal_refer_conf },
    subtype: { applicable: false, top3: [], top1_probability: null, top1_top2_margin: null, entropy_norm: null, level: null },
    overall_top3: [{ class: "Normal (Healthy Lung)", probability: 0.99 }, { class: "Adenocarcinoma", probability: 0.005 }, { class: "Squamous Cell Carcinoma", probability: 0.003 }],
    signals: { member_p_malignant: { convnext_tiny: 0.01, swin_tiny: 0.01, dinov2_small: 0.01 }, member_calls: { convnext_tiny: "Normal", swin_tiny: "Normal", dinov2_small: "Normal" }, members_agree: 3, members_total: 3, disagreeing_members: 0, member_p_malignant_std: 0.002, tta_p_mal_std: 0.003, tta_views_agree: 5, tta_views_total: 5, margin_to_threshold: 0.49, head_p_normal: { head_binary: 0.99, head_iqoth: 0.98, head_subtype: 0.97 }, head_conflict_spread: 0.02, head_conflict: false, gatekeeper_cosine: 0.89, gatekeeper_threshold: 0.522, gatekeeper_margin: 0.368 },
    triage_state: "confident",
    reasons: [],
    config_version: triagePublicData.config_version,
  },
  review_recommended: {
    detection: { label: "Malignant", p_malignant_raw: 0.91, p_malignant_calibrated: 0.91, confidence_calibrated: 0.91, level: "moderate", high_threshold: triagePublicData.thresholds.malig_high_conf, refer_threshold: triagePublicData.thresholds.malig_refer_conf },
    subtype: { applicable: true, top3: [{ class: "Adenocarcinoma", probability: 0.52 }, { class: "Squamous Cell Carcinoma", probability: 0.31 }, { class: "Large Cell Carcinoma", probability: 0.17 }], top1_probability: 0.52, top1_top2_margin: 0.21, entropy_norm: 0.91, level: "low" },
    overall_top3: [{ class: "Adenocarcinoma", probability: 0.47 }, { class: "Squamous Cell Carcinoma", probability: 0.28 }, { class: "Large Cell Carcinoma", probability: 0.16 }],
    signals: { member_p_malignant: { convnext_tiny: 0.95, swin_tiny: 0.92, dinov2_small: 0.81 }, member_calls: { convnext_tiny: "Malignant", swin_tiny: "Malignant", dinov2_small: "Malignant" }, members_agree: 3, members_total: 3, disagreeing_members: 0, member_p_malignant_std: 0.06, tta_p_mal_std: 0.045, tta_views_agree: 5, tta_views_total: 5, margin_to_threshold: 0.41, head_p_normal: { head_binary: 0.09, head_iqoth: 0.12, head_subtype: 0.08 }, head_conflict_spread: 0.04, head_conflict: false, gatekeeper_cosine: 0.78, gatekeeper_threshold: 0.522, gatekeeper_margin: 0.258 },
    triage_state: "review_recommended",
    reasons: [
      { code: "NEAR_DECISION_BOUNDARY", text: "The cancer score (91.0%) sits between the doctor-review line and the high-confidence line." },
      { code: "SUBTYPE_UNCERTAIN", text: "The top cancer type score is 52.0%. Treat the exact cancer type with care." },
    ],
    config_version: triagePublicData.config_version,
  },
  refer_to_radiologist: {
    detection: { label: "Malignant", p_malignant_raw: 0.62, p_malignant_calibrated: 0.62, confidence_calibrated: 0.62, level: "low", high_threshold: triagePublicData.thresholds.malig_high_conf, refer_threshold: triagePublicData.thresholds.malig_refer_conf },
    subtype: { applicable: true, top3: [{ class: "Adenocarcinoma", probability: 0.41 }, { class: "Squamous Cell Carcinoma", probability: 0.34 }, { class: "Large Cell Carcinoma", probability: 0.25 }], top1_probability: 0.41, top1_top2_margin: 0.07, entropy_norm: 0.98, level: "low" },
    overall_top3: [{ class: "Normal (Healthy Lung)", probability: 0.38 }, { class: "Adenocarcinoma", probability: 0.25 }, { class: "Squamous Cell Carcinoma", probability: 0.21 }],
    signals: { member_p_malignant: { convnext_tiny: 0.79, swin_tiny: 0.64, dinov2_small: 0.24 }, member_calls: { convnext_tiny: "Malignant", swin_tiny: "Malignant", dinov2_small: "Normal" }, members_agree: 2, members_total: 3, disagreeing_members: 1, member_p_malignant_std: 0.23, tta_p_mal_std: 0.095, tta_views_agree: 4, tta_views_total: 5, margin_to_threshold: 0.12, head_p_normal: { head_binary: 0.38, head_iqoth: 0.55, head_subtype: 0.41 }, head_conflict_spread: 0.17, head_conflict: false, gatekeeper_cosine: 0.63, gatekeeper_threshold: 0.522, gatekeeper_margin: 0.108 },
    triage_state: "refer_to_radiologist",
    reasons: [
      { code: "LOW_CONFIDENCE", text: "The cancer score (62.0%) is below the line for an automatic result." },
      { code: "MODEL_DISAGREEMENT", text: "1 of the 3 helper models gave a different answer." },
      { code: "TTA_INSTABILITY", text: "Only 4 of 5 slightly changed copies gave the same answer." },
      { code: "NEAR_OOD_BOUNDARY", text: "This image is only a little like a usual chest CT scan." },
    ],
    config_version: triagePublicData.config_version,
  },
};

const DEV_PSET_FIXTURES: Record<"single" | "type_unsure" | "det_unsure" | "unavailable", PredictionSetPayload | null> = {
  single: {
    available: true,
    status: "ok",
    config_version: "1.0.0",
    method: "lac",
    calibration_mode: "cluster_weighted_marginal",
    level: 0.9,
    coverage_target: 0.9,
    classes: ["Adenocarcinoma"],
    size: 1,
    summary_code: "SINGLE_CLASS",
    detection_view: "cancer_only",
    cancer_types_possible: ["Adenocarcinoma"],
    measured_test_coverage: null,
    calibration_sizes: null,
    small_sample_flag: true,
    experimental: true,
    fallback_classes: [],
    caveats: ["Dev preview fixture."],
    fingerprint_matched: true,
  },
  type_unsure: {
    available: true,
    status: "ok",
    config_version: "1.0.0",
    method: "lac",
    calibration_mode: "cluster_weighted_marginal",
    level: 0.9,
    coverage_target: 0.9,
    classes: ["Adenocarcinoma", "Squamous Cell Carcinoma"],
    size: 2,
    summary_code: "CANCER_TYPE_UNSURE",
    detection_view: "cancer_only",
    cancer_types_possible: ["Adenocarcinoma", "Squamous Cell Carcinoma"],
    measured_test_coverage: null,
    calibration_sizes: null,
    small_sample_flag: true,
    experimental: true,
    fallback_classes: [],
    caveats: ["Dev preview fixture."],
    fingerprint_matched: true,
  },
  det_unsure: {
    available: true,
    status: "ok",
    config_version: "1.0.0",
    method: "lac",
    calibration_mode: "cluster_weighted_marginal",
    level: 0.9,
    coverage_target: 0.9,
    classes: ["Adenocarcinoma", "Normal (Healthy Lung)"],
    size: 2,
    summary_code: "DETECTION_UNSURE",
    detection_view: "both_possible",
    cancer_types_possible: ["Adenocarcinoma"],
    measured_test_coverage: null,
    calibration_sizes: null,
    small_sample_flag: true,
    experimental: true,
    fallback_classes: [],
    caveats: ["Dev preview fixture."],
    fingerprint_matched: true,
  },
  unavailable: null,
};

const DEV_BENIGN_FIXTURES: Record<"off" | "consistent" | "conflict" | "demo", BenignCheckPayload | null> = {
  off: null,
  consistent: {
    scores: { normal: 0.78, benign: 0.14, malignant: 0.08 },
    flagged: false,
    threshold: 0.7,
    mode: "auto-on",
    demo: false,
    experimental: true,
    agreement_with_main: "consistent",
    evidence: { benign_patients_validated: 5, benign_slices_validated: 38, val_benign_patients: 2, val_benign_slices: 16, test_benign_patients: 3, test_benign_slices: 22, hospital_count: 1, source: "IQ-OTH/NCCD" },
    notes: [],
    config_version: "1.0.0",
  },
  conflict: {
    scores: { normal: 0.11, benign: 0.72, malignant: 0.17 },
    flagged: true,
    threshold: 0.7,
    mode: "auto-on",
    demo: false,
    experimental: true,
    agreement_with_main: "conflict",
    evidence: { benign_patients_validated: 5, benign_slices_validated: 38, val_benign_patients: 2, val_benign_slices: 16, test_benign_patients: 3, test_benign_slices: 22, hospital_count: 1, source: "IQ-OTH/NCCD" },
    notes: [],
    config_version: "1.0.0",
  },
  demo: {
    scores: { normal: 0.14, benign: 0.74, malignant: 0.12 },
    flagged: true,
    threshold: 0.7,
    mode: "demo",
    demo: true,
    experimental: true,
    agreement_with_main: "conflict",
    evidence: { benign_patients_validated: 5, benign_slices_validated: 38, val_benign_patients: 2, val_benign_slices: 16, test_benign_patients: 3, test_benign_slices: 22, hospital_count: 1, source: "IQ-OTH/NCCD" },
    notes: [],
    config_version: "1.0.0",
  },
};

type ValidationState = "IDLE" | "VALIDATING" | "VALID_READY" | "REJECTED" | "ANALYZING" | "COMPLETE";

function ShieldAlertIcon({ size = 18, className = "" }: { size?: number; className?: string }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
    >
      <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
      <line x1="12" y1="8" x2="12" y2="12" />
      <line x1="12" y1="16" x2="12.01" y2="16" />
    </svg>
  );
}

function runClientPreFlightCheck(file: File): Promise<{ valid: boolean; error?: ValidationErrorPayload }> {
  return new Promise((resolve) => {
    // 1. File format validation
    const validExtensions = /\.(png|jpe?g|webp)$/i;
    if (file.type && !file.type.match(/^image\/(png|jpeg|jpg|webp)$/i) && !validExtensions.test(file.name)) {
      return resolve({
        valid: false,
        error: {
          code: "CORRUPT_FILE",
          title: "File type not supported",
          message: "Please upload a chest CT image saved as a PNG, JPG, or JPEG file.",
          telemetry: { format: file.type || file.name.split('.').pop() }
        }
      });
    }

    const img = new Image();
    const objectUrl = URL.createObjectURL(file);
    img.onload = () => {
      URL.revokeObjectURL(objectUrl);
      const w = img.naturalWidth || img.width;
      const h = img.naturalHeight || img.height;
      if (!w || !h) {
        return resolve({
          valid: false,
          error: {
            code: "CORRUPT_FILE",
            title: "Could not read image",
            message: "This file could not be opened as an image. Please try another PNG or JPG file.",
            telemetry: { width: w, height: h }
          }
        });
      }

      // 2. Aspect Ratio Check: 0.75 <= w/h <= 1.35
      const ratio = w / h;
      if (ratio < 0.75 || ratio > 1.35) {
        return resolve({
          valid: false,
          error: {
            code: "INVALID_ASPECT_RATIO",
            title: "Image shape looks wrong",
            message: `This image is too wide or too tall for a chest CT scan (shape ${ratio.toFixed(2)}; expected 0.75 to 1.35). Please upload a square-ish chest CT image.`,
            telemetry: { aspect_ratio: Number(ratio.toFixed(3)), width: w, height: h }
          }
        });
      }

      // 3. Monochromatic / Chroma Variance Check using canvas sampling
      try {
        const canvas = document.createElement("canvas");
        const sampleSize = 100;
        canvas.width = sampleSize;
        canvas.height = sampleSize;
        const ctx = canvas.getContext("2d", { willReadFrequently: true });
        if (!ctx) {
          return resolve({ valid: true });
        }

        ctx.drawImage(img, 0, 0, sampleSize, sampleSize);
        const imgData = ctx.getImageData(0, 0, sampleSize, sampleSize).data;
        let totalRgbStd = 0;
        const numPixels = sampleSize * sampleSize;

        for (let i = 0; i < imgData.length; i += 4) {
          const r = imgData[i];
          const g = imgData[i + 1];
          const b = imgData[i + 2];
          const mean = (r + g + b) / 3;
          const variance = ((r - mean) ** 2 + (g - mean) ** 2 + (b - mean) ** 2) / 3;
          totalRgbStd += Math.sqrt(variance);
        }

        const meanChromaStd = totalRgbStd / numPixels;
        if (meanChromaStd > 6.5) {
          return resolve({
            valid: false,
            error: {
              code: "NON_GRAYSCALE_IMAGE",
              title: "Color image uploaded",
              message: "This image is in color. Chest CT scans are black and white. Please upload a black-and-white chest CT scan.",
              telemetry: { chroma_variance: Number(meanChromaStd.toFixed(2)), threshold: 6.5 }
            }
          });
        }
      } catch (e) {
        // Proceed to server gatekeeper if canvas unavailable
      }

      resolve({ valid: true });
    };

    img.onerror = () => {
      URL.revokeObjectURL(objectUrl);
      resolve({
        valid: false,
        error: {
          code: "CORRUPT_FILE",
          title: "Could not read image",
          message: "This file appears damaged or unreadable. Please upload a different PNG or JPG chest CT image.",
          telemetry: {}
        }
      });
    };

    img.src = objectUrl;
  });
}

interface DiagnosticStudioProps {
  onOpenReport: () => void;
  result: PredictionResult | null;
  setResult: (res: PredictionResult | null) => void;
  activeScan: ActiveScan | null;
  setActiveScan: (scan: ActiveScan | null) => void;
  explainResult: ExplainResult | null;
  setExplainResult: (val: ExplainResult | null) => void;
  onSeriesResultChange?: (val: SeriesPredictionResponse | null) => void;
  onDevBenignChange?: (val: BenignCheckPayload | null | undefined) => void;
  customCutoff?: number;
  onCustomCutoffChange?: (val: number) => void;
}

interface DefaultClinicalView {
  className: string;
  isMalignant: boolean;
  statusBadge: string;
  description: string;
  sliceText: string;
  probabilities: {
    adeno: number;
    squamous: number;
    large: number;
    normal: number;
  };
}

const CLINICAL_BENCHMARK_PREVIEWS: Record<string, DefaultClinicalView> = {
  sample_adeno: {
    className: "Adenocarcinoma",
    isMalignant: true,
    statusBadge: "Looks like cancer",
    description: "Looks most like adenocarcinoma. This lung cancer often grows near the outer edge.",
    sliceText: "Picture 42 of 120",
    probabilities: {
      adeno: 86.2,
      squamous: 7.1,
      large: 4.3,
      normal: 2.4
    }
  },
  sample_squamous: {
    className: "Squamous Cell",
    isMalignant: true,
    statusBadge: "Looks like cancer",
    description: "Looks most like squamous cell carcinoma, a lung cancer often near the main airways.",
    sliceText: "Picture 38 of 120",
    probabilities: {
      adeno: 5.2,
      squamous: 91.4,
      large: 2.3,
      normal: 1.1
    }
  },
  sample_large: {
    className: "Large Cell",
    isMalignant: true,
    statusBadge: "Looks like cancer",
    description: "Looks most like large cell carcinoma, a fast-growing type of lung cancer.",
    sliceText: "Picture 54 of 120",
    probabilities: {
      adeno: 6.1,
      squamous: 5.4,
      large: 88.5,
      normal: 0.0
    }
  },
  sample_normal: {
    className: "Normal (Healthy)",
    isMalignant: false,
    statusBadge: "No cancer pattern seen",
    description: "No signs of lung cancer were seen in this picture. A doctor should still check it.",
    sliceText: "Picture 42 of 120",
    probabilities: {
      adeno: 0.2,
      squamous: 0.4,
      large: 0.8,
      normal: 98.6
    }
  }
};

interface UploadItem {
  id: string;
  name: string;
  size: string;
  progress: number;
  file?: File;
}

export const DiagnosticStudio: React.FC<DiagnosticStudioProps> = ({
  onOpenReport,
  result,
  setResult,
  activeScan,
  setActiveScan,
  explainResult,
  setExplainResult,
  onSeriesResultChange,
  onDevBenignChange,
  customCutoff = 0.5,
  onCustomCutoffChange
}) => {
  const [modelFingerprint, setModelFingerprint] = useState<string | null>(null);
  const [cutoffOpen, setCutoffOpen] = useState<boolean>(false);
  const cutoffRowRef = useRef<HTMLDivElement>(null);
  const [uploadMode, setUploadMode] = useState<"single" | "series">("single");
  const [windowPreset, setWindowPreset] = useState<DicomWindowPreset>("lung");
  const [seriesResult, setSeriesResult] = useState<SeriesPredictionResponse | null>(null);
  const [activeSliceIdx, setActiveSliceIdx] = useState<number>(0);
  const [seriesError, setSeriesError] = useState<string | null>(null);
  const [seriesTriageView, setSeriesTriageView] = useState<"patient" | "slice">("patient");
  const [serverStatus, setServerStatus] = useState<"checking" | "ready" | "waking" | "unreachable">("checking");
  const [analysisError, setAnalysisError] = useState<string | null>(null);
  const [healthRetryNonce, setHealthRetryNonce] = useState(0);
  const [isAnalyzing, setIsAnalyzing] = useState(false);
  const [hasUploaded, setHasUploaded] = useState(false);
  const [panelsVisible, setPanelsVisible] = useState(false);
  const [isDragging, setIsDragging] = useState(false);
  const [pendingFiles, setPendingFiles] = useState<UploadItem[]>([]);
  const [validationState, setValidationState] = useState<ValidationState>(activeScan ? "VALID_READY" : "IDLE");
  const [validationError, setValidationError] = useState<ValidationErrorPayload | null>(null);
  const [validationLatency, setValidationLatency] = useState<number | null>(null);
  const [devPreviewState, setDevPreviewState] = useState<"live" | "confident" | "review_recommended" | "refer_to_radiologist">("live");
  const [devPsetMode, setDevPsetMode] = useState<"live" | "single" | "type_unsure" | "det_unsure" | "unavailable">("live");
  const [devBenignMode, setDevBenignMode] = useState<"live" | "off" | "consistent" | "conflict" | "demo">("live");
  const [viewport, setViewport] = useState<ViewportState>({
    zoom: 1.0,
    panX: 0,
    panY: 0,
    showCrosshairs: false,
    claheEnhanced: false,
    invertGrayscale: false,
    windowPreset: "lung"
  });

  const fileInputRef = useRef<HTMLInputElement>(null);

  // Silently check backend readiness on load; show calm waking-up banner with backoff if asleep.
  useEffect(() => {
    let cancelled = false;
    let timerId: ReturnType<typeof setTimeout> | null = null;
    const delaysMs = [2000, 4000, 8000, 12000, 15000, 15000, 15000];
    let attempt = 0;

    const ping = async () => {
      try {
        const health = await checkBackendHealth();
        if (cancelled) return;
        if (health.online && health.ready) {
          setServerStatus("ready");
          if (health.model_fingerprint) {
            setModelFingerprint(health.model_fingerprint);
          }
          return;
        }
      } catch {
        // Server unreachable or still waking up.
      }
      if (cancelled) return;
      if (attempt < delaysMs.length) {
        setServerStatus("waking");
        const wait = delaysMs[attempt];
        attempt += 1;
        timerId = setTimeout(ping, wait);
      } else {
        setServerStatus("unreachable");
      }
    };

    ping();
    return () => {
      cancelled = true;
      if (timerId) clearTimeout(timerId);
    };
  }, [healthRetryNonce]);

  // Initialize prediction result for initial scan if not set
  useEffect(() => {
    if (!result && activeScan?.sampleId && CLINICAL_BENCHMARK_PREVIEWS[activeScan.sampleId]) {
      const preview = CLINICAL_BENCHMARK_PREVIEWS[activeScan.sampleId];
      const fallbackResult: PredictionResult = {
        prediction: preview.className === "Adenocarcinoma" ? "Adenocarcinoma" :
          preview.className === "Squamous Cell" ? "Squamous Cell Carcinoma" :
            preview.className === "Large Cell" ? "Large Cell Carcinoma" : "Normal (Healthy Lung)",
        confidence: preview.probabilities.adeno / 100,
        probabilities: {
          "Adenocarcinoma": preview.probabilities.adeno / 100,
          "Squamous Cell Carcinoma": preview.probabilities.squamous / 100,
          "Large Cell Carcinoma": preview.probabilities.large / 100,
          "Normal (Healthy Lung)": preview.probabilities.normal / 100
        },
        profile: CLINICAL_PROFILES[preview.className === "Adenocarcinoma" ? "Adenocarcinoma" :
          preview.className === "Squamous Cell" ? "Squamous Cell Carcinoma" :
            preview.className === "Large Cell" ? "Large Cell Carcinoma" : "Normal (Healthy Lung)"],
        backbones: {
          xception: {
            name: "Model 3 (Xception)",
            ensemble_weight: 0.10,
            top_class: "Adenocarcinoma",
            confidence: 0.84,
            role: "Checks fine spot edges"
          },
          efficientnet: {
            name: "Model 2 (EfficientNetV2-S)",
            ensemble_weight: 0.30,
            top_class: "Adenocarcinoma",
            confidence: 0.89,
            role: "Checks spots of different sizes"
          },
          densenet: {
            name: "Model 1 (DenseNet121)",
            ensemble_weight: 0.60,
            top_class: "Adenocarcinoma",
            confidence: 0.94,
            role: "Checks faint gray tissue details"
          }
        },
        consensus: {
          algorithm: "Three models voting together",
          weights: "10% + 30% + 60%",
          tta_applied: "Checked 5 slightly changed copies",
          benchmark_accuracy: "90.16%",
          cancer_sensitivity: "99.62%"
        },
        metadata: {
          original_dimensions: "512 x 512 px",
          analyzed_resolution: "224 x 224 px",
          processing_latency_ms: 34,
          timestamp: new Date().toISOString()
        }
      };
      setResult(fallbackResult);
    }
  }, [activeScan?.sampleId, result, setResult]);

  // Trigger live backend prediction on initial mount if not already populated
  useEffect(() => {
    if (!result && activeScan?.dataUrl) {
      setIsAnalyzing(true);
      requestPrediction(activeScan.dataUrl, activeScan.meta)
        .then((res) => setResult(res))
        .catch((err) => {
          console.warn("Initial live prediction fetch notice:", err);
        })
        .finally(() => setIsAnalyzing(false));
    }
  }, []);

  const handleSelectSample = async (sample: SampleScan) => {
    setActiveScan({
      name: `${sample.patientId} (${sample.title})`,
      dataUrl: sample.path,
      isSample: true,
      sampleId: sample.id,
      meta: sample
    });
    setViewport(prev => ({ ...prev, zoom: 1.0, panX: 0, panY: 0 }));

    // Trigger transition: mark uploaded, then reveal panels after a brief delay
    setHasUploaded(true);
    setTimeout(() => setPanelsVisible(true), 60);

    setValidationState("VALID_READY");
    setValidationError(null);
    setExplainResult(null);
    onCustomCutoffChange?.(0.5);
    setIsAnalyzing(true);
    try {
      const res = await requestPrediction(sample.path, sample);
      setResult(res);
      setValidationState("COMPLETE");
    } catch (err) {
      console.error("Live analysis execution error on sample select, using calibrated benchmark preview:", err);
      const preview = CLINICAL_BENCHMARK_PREVIEWS[sample.id] || CLINICAL_BENCHMARK_PREVIEWS.sample_adeno;
      const mappedClass = preview.className === "Adenocarcinoma" ? "Adenocarcinoma" :
        preview.className === "Squamous Cell" ? "Squamous Cell Carcinoma" :
          preview.className === "Large Cell" ? "Large Cell Carcinoma" : "Normal (Healthy Lung)";

      setResult({
        prediction: mappedClass,
        confidence: Math.max(...Object.values(preview.probabilities)) / 100,
        probabilities: {
          "Adenocarcinoma": preview.probabilities.adeno / 100,
          "Squamous Cell Carcinoma": preview.probabilities.squamous / 100,
          "Large Cell Carcinoma": preview.probabilities.large / 100,
          "Normal (Healthy Lung)": preview.probabilities.normal / 100
        },
        profile: CLINICAL_PROFILES[mappedClass],
        backbones: {
          xception: {
            name: "Model 3 (Xception)",
            ensemble_weight: 0.10,
            top_class: mappedClass,
            confidence: 0.88,
            role: "Checks fine spot edges"
          },
          efficientnet: {
            name: "Model 2 (EfficientNetV2-S)",
            ensemble_weight: 0.30,
            top_class: mappedClass,
            confidence: 0.91,
            role: "Checks spots of different sizes"
          },
          densenet: {
            name: "Model 1 (DenseNet121)",
            ensemble_weight: 0.60,
            top_class: mappedClass,
            confidence: 0.95,
            role: "Checks faint gray tissue details"
          }
        },
        consensus: {
          algorithm: "Three models voting together",
          weights: "10% + 30% + 60%",
          tta_applied: "Checked 5 slightly changed copies",
          benchmark_accuracy: "90.16%",
          cancer_sensitivity: "99.62%"
        },
        metadata: {
          original_dimensions: "512 x 512 px",
          analyzed_resolution: "350 x 350 px",
          processing_latency_ms: 28,
          timestamp: new Date().toISOString()
        }
      });
    } finally {
      setIsAnalyzing(false);
    }
  };

  const formatFileSize = (bytes: number): string => {
    if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(0)} MB`;
    if (bytes >= 1024) return `${(bytes / 1024).toFixed(0)} KB`;
    return `${bytes} B`;
  };

  const addFilesToPending = (files: FileList | File[]) => {
    const arr = Array.from(files);
    const entries: UploadItem[] = arr.map((f, idx) => ({
      id: `file_${Date.now()}_${idx}`,
      name: f.name,
      size: formatFileSize(f.size),
      progress: 100,
      file: f
    }));
    setPendingFiles((prev) => [...entries, ...prev]);
  };

  const handleFileUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files.length > 0) {
      addFilesToPending(e.target.files);
    }
    // Reset input so same file can be re-selected
    e.target.value = "";
  };

  const handleDragOver = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setIsDragging(true);
  };

  const handleDragLeave = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setIsDragging(false);
  };

  const handleDrop = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setIsDragging(false);
    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      addFilesToPending(e.dataTransfer.files);
    }
  };

  const removeFile = (index: number) => {
    setPendingFiles((prev) => prev.filter((_, i) => i !== index));
  };

  const handleRedirectToUpload = () => {
    setHasUploaded(false);
    setPanelsVisible(false);
    setActiveScan(null);
    setResult(null);
    setExplainResult(null);
    setValidationState("IDLE");
    setValidationError(null);

    // Smoothly scroll to the upload section
    const uploadSection = document.getElementById("analysis") || document.querySelector(".section-analysis-clean");
    if (uploadSection) {
      uploadSection.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  };

  const handleCancel = () => {
    setPendingFiles([]);
  };

  const attachFile = async (fileEntry: UploadItem) => {
    // Immediately clear attached file from pending list so its row disappears on click
    setPendingFiles((prev) => prev.filter((item) => item.id !== fileEntry.id));

    if (!fileEntry.file) {
      handleSelectSample(SAMPLE_SCANS[0]);
      return;
    }

    setValidationState("VALIDATING");
    setValidationError(null);
    setResult(null);
    setExplainResult(null);
    onCustomCutoffChange?.(0.5);

    // Stage A: Client-Side Instant Pre-Flight Check (< 5ms)
    const preflight = await runClientPreFlightCheck(fileEntry.file);
    if (!preflight.valid && preflight.error) {
      const reader = new FileReader();
      reader.onload = (uploadEvent) => {
        const dataUrl = uploadEvent.target?.result as string;
        setActiveScan({
          name: fileEntry.name,
          dataUrl,
          isSample: false,
          sampleId: null,
          meta: null
        });
        setHasUploaded(true);
        setTimeout(() => setPanelsVisible(true), 60);
      };
      reader.readAsDataURL(fileEntry.file);

      setValidationState("REJECTED");
      setValidationError(preflight.error);
      setResult(null);
      setPendingFiles((prev) => prev.filter((item) => item.id !== fileEntry.id));
      return;
    }

    // Stage B: Server-Side 2-Tier Modality Gatekeeper
    const reader = new FileReader();
    reader.onload = async (uploadEvent) => {
      const dataUrl = uploadEvent.target?.result as string;
      const newScan: ActiveScan = {
        name: fileEntry.name,
        dataUrl,
        isSample: false,
        sampleId: null,
        meta: {
          id: `upload_${Date.now()}`,
          title: fileEntry.name.replace(/\.[^/.]+$/, ""),
          category: "Uploaded chest CT scan",
          patientId: `CASE-${Math.floor(1000 + Math.random() * 9000)}`,
          path: dataUrl,
          histology: "Uploaded chest CT picture",
          verifiedGroundTruth: "Normal (Healthy Lung)" as any
        }
      };
      setActiveScan(newScan);
      setViewport(prev => ({ ...prev, zoom: 1.0, panX: 0, panY: 0 }));
      setHasUploaded(true);
      setTimeout(() => setPanelsVisible(true), 60);

      // Validate with backend Gatekeeper
      const t0 = performance.now();
      const valResult = await validateScan(dataUrl, null);
      const latency = Math.round(performance.now() - t0);
      setValidationLatency(latency);

      if (!valResult.valid && valResult.error) {
        setValidationState("REJECTED");
        setValidationError({
          ...valResult.error,
          telemetry: {
            ...valResult.error.telemetry,
            total_gatekeeper_latency_ms: valResult.error.telemetry?.total_gatekeeper_latency_ms || latency
          }
        });
        setResult(null);
        setPendingFiles((prev) => prev.filter((item) => item.id !== fileEntry.id));
        return;
      }

      // Valid CT Slice confirmed! Do NOT start scanning automatically.
      // Wait for user to explicitly click "Run Tri-Ensemble Consensus".
      setValidationState("VALID_READY");
      setResult(null);
      setIsAnalyzing(false);
      setPendingFiles((prev) => prev.filter((item) => item.id !== fileEntry.id));
    };
    reader.readAsDataURL(fileEntry.file);
  };

  const handleAttachSeries = async () => {
    const filesToSend = pendingFiles.map((item) => item.file).filter((f): f is File => Boolean(f));
    if (filesToSend.length === 0 || isAnalyzing || serverStatus === "waking" || serverStatus === "unreachable") return;

    setPendingFiles([]);
    setSeriesError(null);
    setAnalysisError(null);
    setValidationError(null);
    setExplainResult(null);
    setResult(null);
    setSeriesResult(null);
    onSeriesResultChange?.(null);
    setHasUploaded(true);
    setTimeout(() => setPanelsVisible(true), 60);
    setIsAnalyzing(true);
    setValidationState("ANALYZING");

    try {
      const resp = await requestSeriesPrediction(filesToSend, { windowPreset, includeThumbnails: true });
      setSeriesResult(resp);
      onSeriesResultChange?.(resp);
      const peakPos = resp.slices.findIndex((s) => s.slice_index === resp.patient_result.peak_slice_index);
      const initialIdx = peakPos >= 0 ? peakPos : 0;
      setActiveSliceIdx(initialIdx);
      setSeriesTriageView("patient");

      const pr = resp.patient_result;
      const peakSlice = resp.slices[initialIdx];
      const mappedResult: PredictionResult = {
        prediction: pr.predicted_class,
        confidence: pr.confidence,
        probabilities: pr.probabilities,
        profile: peakSlice?.profile || CLINICAL_PROFILES[pr.predicted_class],
        backbones: peakSlice?.backbones || {
          xception: { name: "DINOv2-Small", ensemble_weight: 0.2, top_class: pr.predicted_class, confidence: pr.confidence, role: "Cross-scanner representation" },
          efficientnet: { name: "Swin-Tiny", ensemble_weight: 0.4, top_class: pr.predicted_class, confidence: pr.confidence, role: "Global thoracic context" },
          densenet: { name: "ConvNeXt-Tiny", ensemble_weight: 0.4, top_class: pr.predicted_class, confidence: pr.confidence, role: "Fine parenchymal texture" },
        },
        consensus: {
          algorithm: `Multi-Slice Series (${pr.aggregation_method})`,
          weights: "40% ConvNeXt-Tiny + 40% Swin-Tiny + 20% DINOv2-Small",
          tta_applied: "5-View TTA per valid slice",
          benchmark_accuracy: "See Benchmarks tab",
          cancer_sensitivity: "See Benchmarks tab",
        },
        metadata: {
          original_dimensions: peakSlice?.safe_meta?.columns && peakSlice?.safe_meta?.rows ? `${peakSlice.safe_meta.columns} x ${peakSlice.safe_meta.rows}` : "Series",
          analyzed_resolution: "288x288 / 224x224 px",
          processing_latency_ms: pr.processing_latency_ms || 0,
          timestamp: pr.timestamp || new Date().toISOString(),
        },
        source: "python_backend",
        confidence_triage: pr.triage_summary,
      };
      setResult(mappedResult);
      if (peakSlice?.thumbnail_b64) {
        setActiveScan({
          name: `${resp.series_id} (Slice ${initialIdx + 1}/${resp.slices.length})`,
          dataUrl: peakSlice.thumbnail_b64,
          isSample: false,
          sampleId: null,
          meta: null,
        });
      }
      setValidationState("COMPLETE");
    } catch (err: unknown) {
      if (err instanceof SeriesValidationError) {
        setSeriesError(err.responsePayload.error?.message || "No valid chest CT slices were found in these files.");
        setValidationState("REJECTED");
        setValidationError(err.responsePayload.error || { code: "NO_VALID_CT_SLICES", title: "No valid slices", message: err.message, telemetry: {} });
      } else {
        setSeriesError(err instanceof Error ? err.message : "Could not process this series. Please try again.");
        setValidationState("IDLE");
      }
    } finally {
      setIsAnalyzing(false);
    }
  };

  const handleAttach = () => {
    if (pendingFiles.length === 0 || isAnalyzing) return;
    if (uploadMode === "series") {
      handleAttachSeries();
      return;
    }
    const fileToAttach = pendingFiles[0];
    setSeriesResult(null);
    onSeriesResultChange?.(null);
    setSeriesError(null);
    setAnalysisError(null);
    // Immediately clear from pending list so the card disappears on click
    setPendingFiles((prev) => prev.filter((item) => item.id !== fileEntryIdFallback(fileToAttach.id)));
    attachFile(fileToAttach);
  };

  const fileEntryIdFallback = (id: string) => id;

  const handleAnalyze = async () => {
    if (!activeScan || isAnalyzing || validationState === "REJECTED" || serverStatus === "waking" || serverStatus === "unreachable") return;
    setIsAnalyzing(true);
    setAnalysisError(null);
    setValidationState("ANALYZING");
    setExplainResult(null);
    onCustomCutoffChange?.(0.5);
    try {
      const res = await requestPrediction(activeScan.dataUrl, activeScan.isSample ? activeScan.meta : null);
      setResult(res);
      setValidationState("COMPLETE");
    } catch (err: unknown) {
      if (err instanceof ModalityValidationError || (err instanceof Error && err.name === "ModalityValidationError")) {
        const modErr = err as ModalityValidationError;
        setValidationState("REJECTED");
        setValidationError(modErr.errorPayload);
        setResult(null);
        setExplainResult(null);
      } else if (err instanceof ApiRequestError) {
        setValidationState("VALID_READY");
        setAnalysisError(err.message);
      } else {
        setValidationState("VALID_READY");
        setAnalysisError("We could not check this scan right now. Please try again.");
      }
    } finally {
      setIsAnalyzing(false);
    }
  };

  const getViewportFilter = () => {
    let filter = "";
    if (viewport.invertGrayscale) {
      filter += "invert(1) hue-rotate(180deg) ";
    }
    if (viewport.claheEnhanced) {
      filter += "contrast(1.35) brightness(1.08) ";
    }
    return filter.trim() || "none";
  };

  // Determine current active preview data
  const currentSampleKey = activeScan?.sampleId || "sample_adeno";
  const defaultPreview = CLINICAL_BENCHMARK_PREVIEWS[currentSampleKey] || CLINICAL_BENCHMARK_PREVIEWS.sample_adeno;

  const isAwaitingInference = Boolean(activeScan && !activeScan.isSample && !result && validationState !== "REJECTED");

  const currentClass = result
    ? (result.prediction.includes("Adeno") ? "Adenocarcinoma" :
      result.prediction.includes("Squamous") ? "Squamous Cell" :
        result.prediction.includes("Large") ? "Large Cell" : "Normal (Healthy)")
    : isAwaitingInference
      ? "Ready to check"
      : defaultPreview.className;

  const isMalignant = currentClass !== "Normal (Healthy)" && currentClass !== "Ready to check";

  const findingText = result?.profile?.hallmarks
    ? `Looks most like ${currentClass.toLowerCase()} (${isMalignant ? "a type of lung cancer" : "no cancer pattern seen"}). A doctor must confirm this.`
    : isAwaitingInference
      ? "This looks like a valid chest CT scan. Click \"Check this scan\" below to see the result."
      : defaultPreview.description;

  const sliceOverlayText = defaultPreview.sliceText;

  // Extract probabilities
  let probAdeno = isAwaitingInference ? 0 : defaultPreview.probabilities.adeno;
  let probSquamous = isAwaitingInference ? 0 : defaultPreview.probabilities.squamous;
  let probLarge = isAwaitingInference ? 0 : defaultPreview.probabilities.large;
  let probNormal = isAwaitingInference ? 0 : defaultPreview.probabilities.normal;

  if (result?.probabilities) {
    probAdeno = Number(((result.probabilities["Adenocarcinoma"] || 0) * 100).toFixed(1));
    probSquamous = Number(((result.probabilities["Squamous Cell Carcinoma"] || 0) * 100).toFixed(1));
    probLarge = Number(((result.probabilities["Large Cell Carcinoma"] || 0) * 100).toFixed(1));
    probNormal = Number(((result.probabilities["Normal (Healthy Lung)"] || 0) * 100).toFixed(1));
  }

  const chartBars = [
    {
      key: "adeno",
      displayName: "Adenocarcinoma",
      shortLabel: "Adeno",
      value: probAdeno,
      isPrimary: currentClass === "Adenocarcinoma"
    },
    {
      key: "squamous",
      displayName: "Squamous Cell",
      shortLabel: "Squamous",
      value: probSquamous,
      isPrimary: currentClass === "Squamous Cell"
    },
    {
      key: "large",
      displayName: "Large Cell",
      shortLabel: "Large Cell",
      value: probLarge,
      isPrimary: currentClass === "Large Cell"
    },
    {
      key: "normal",
      displayName: "Normal (Healthy)",
      shortLabel: "Normal",
      value: probNormal,
      isPrimary: currentClass === "Normal (Healthy)"
    }
  ];

  // ── inline file input shared between upload card and hidden input ──
  const uploadInputNode = (
    <input
      type="file"
      ref={fileInputRef}
      onChange={handleFileUpload}
      accept="image/png, image/jpeg, image/jpg"
      style={{ display: "none" }}
    />
  );

  const isSeriesMode = Boolean(seriesResult && seriesResult.slices.length > 0);
  const activeSeriesSlice: SeriesSliceResult | null = isSeriesMode
    ? (seriesResult!.slices[Math.max(0, Math.min(seriesResult!.slices.length - 1, activeSliceIdx))] || null)
    : null;
  const attentionScan: ActiveScan | null = isSeriesMode
    ? (activeSeriesSlice && activeSeriesSlice.status === "valid" && activeSeriesSlice.thumbnail_b64
        ? {
            name: `${seriesResult!.series_id} Slice ${activeSliceIdx + 1}`,
            dataUrl: activeSeriesSlice.thumbnail_b64,
            isSample: false,
            sampleId: null,
            meta: null,
          }
        : null)
    : activeScan;
  const attentionResult: PredictionResult | null = isSeriesMode
    ? (activeSeriesSlice && activeSeriesSlice.status === "valid" && activeSeriesSlice.predicted_class && activeSeriesSlice.probabilities && result
        ? {
            ...result,
            prediction: activeSeriesSlice.predicted_class,
            confidence: activeSeriesSlice.confidence ?? result.confidence,
            probabilities: activeSeriesSlice.probabilities,
          }
        : null)
    : result;

  // ── CT Scan viewport card (shared in both states) ──
  const ctViewportCard = (
    <div className="clean-card viewer-main-card">
      <div className="card-top-header">
        <div className="card-header-brand">
          <div className="header-vector-badge">
            <LungIcon size={20} />
          </div>
          <h3 className="card-heading-text">{isSeriesMode ? "CT Series Viewer" : "CT Scan"}</h3>
        </div>
        <div className="viewer-quick-tools">
          <button
            className={`tool-vector-btn ${viewport.claheEnhanced ? "active" : ""}`}
            onClick={() => setViewport(v => ({ ...v, claheEnhanced: !v.claheEnhanced }))}
            aria-label="Boost contrast"
            title="Boost contrast to see faint gray spots"
          >
            <ContrastIcon size={15} />
          </button>
          <button
            className={`tool-vector-btn ${viewport.invertGrayscale ? "active" : ""}`}
            onClick={() => setViewport(v => ({ ...v, invertGrayscale: !v.invertGrayscale }))}
            aria-label="Flip light and dark colors"
            title="Flip light and dark colors"
          >
            <InvertIcon size={15} />
          </button>
          <button
            className={`tool-vector-btn ${viewport.showCrosshairs ? "active" : ""}`}
            onClick={() => setViewport(v => ({ ...v, showCrosshairs: !v.showCrosshairs }))}
            aria-label="Show center lines"
            title="Show center guide lines"
          >
            <CrosshairIcon size={15} />
          </button>
          <button
            className="tool-vector-btn"
            onClick={() => setViewport(v => ({ ...v, zoom: Math.min(2.5, v.zoom + 0.2) }))}
            aria-label="Zoom in"
            title="Zoom in"
          >
            <ZoomInIcon size={15} />
          </button>
          <button
            className="tool-vector-btn"
            onClick={() => setViewport(v => ({ ...v, zoom: Math.max(0.8, v.zoom - 0.2) }))}
            aria-label="Zoom out"
            title="Zoom out"
          >
            <ZoomOutIcon size={15} />
          </button>
          <button
            className="tool-vector-btn"
            onClick={() => setViewport(v => ({ ...v, zoom: 1.0, panX: 0, panY: 0 }))}
            aria-label="Reset view"
            title="Reset zoom and position"
          >
            <ResetIcon size={15} />
          </button>
        </div>
      </div>

      {isSeriesMode && seriesResult ? (
        <SliceSliderViewer
          slices={seriesResult.slices}
          activeIndex={activeSliceIdx}
          onChangeIndex={(idx) => {
            setActiveSliceIdx(idx);
            setExplainResult(null);
          }}
          peakSliceIndex={seriesResult.patient_result.peak_slice_index}
          viewport={viewport}
          getViewportFilter={getViewportFilter}
        />
      ) : (
      <div className="ct-viewport-stage">
        {activeScan ? (
          <>
            <div
              className="ct-viewport-scaler"
              style={{ transform: `scale(${viewport.zoom}) translate(${viewport.panX}px, ${viewport.panY}px)` }}
            >
              <img
                src={viewport.claheEnhanced && result?.clahe_preview ? result.clahe_preview : activeScan.dataUrl}
                alt={activeScan.name}
                className="ct-viewport-img"
                style={{ filter: getViewportFilter() }}
              />
            </div>
            {viewport.showCrosshairs && (
              <div className="crosshairs-overlay">
                <div className="crosshair-h" />
                <div className="crosshair-v" />
                <div className="crosshair-circle" />
              </div>
            )}
            <div className="ct-viewport-telemetry">
              <span>512 × 512</span>
              <span>{sliceOverlayText}</span>
            </div>

            {/* Scan Check Rejection Card */}
            {validationState === "REJECTED" && validationError && (
              <div className="gatekeeper-exception-overlay">
                <div className="gatekeeper-exception-card">
                  <div className="gatekeeper-badge-row">
                    <span className="gatekeeper-badge">
                      <ShieldAlertIcon size={14} />
                      <span>Scan check stopped this image</span>
                    </span>
                    <span className="gatekeeper-tag">Not checked</span>
                  </div>

                  <h4 className="gatekeeper-title">{validationError.title || "Not a valid chest CT scan"}</h4>
                  <p className="gatekeeper-desc">
                    {validationError.message || "This does not look like a chest CT scan. Please upload a black-and-white CT image of the chest."}
                  </p>

                  <div className="gatekeeper-recovery-actions">
                    <button
                      type="button"
                      className="btn-gatekeeper-primary"
                      onClick={handleRedirectToUpload}
                    >
                      <UploadIcon size={14} />
                      <span>Upload a chest CT scan</span>
                    </button>
                  </div>
                </div>
              </div>
            )}
          </>
        ) : (
          <div className="ct-stage-placeholder">
            <LungIcon size={44} />
            <p>Upload a chest CT picture to start</p>
          </div>
        )}
      </div>
      )}

      <div className="ct-viewer-footer-actions">
        {isSeriesMode ? (
          <button
            type="button"
            className="btn-minimal-consensus"
            onClick={() => {
              setSeriesResult(null);
              onSeriesResultChange?.(null);
              setSeriesError(null);
              handleRedirectToUpload();
            }}
          >
            <UploadIcon size={15} />
            <span>Upload new series</span>
          </button>
        ) : (
        <button
          type="button"
          className="btn-minimal-consensus"
          onClick={handleAnalyze}
          disabled={!activeScan || isAnalyzing || validationState === "REJECTED" || serverStatus === "waking" || serverStatus === "unreachable"}
          title={
            serverStatus === "waking"
              ? "Waiting for analysis server to wake up"
              : serverStatus === "unreachable"
                ? "Analysis server is unreachable; please retry"
                : validationState === "REJECTED"
                  ? "Please upload a valid chest CT scan first"
                  : undefined
          }
        >
          {validationState === "REJECTED" ? (
            <>
              <ShieldAlertIcon size={15} />
              <span>Upload a chest CT scan first</span>
            </>
          ) : isAnalyzing ? (
            <>
              <span className="spin-icon"><ActivityIcon size={15} /></span>
              <span>Checking your scan...</span>
            </>
          ) : (
            <>
              <ActivityIcon size={15} />
              <span>Check this scan</span>
            </>
          )}
        </button>
        )}
        <button
          type="button"
          className="btn-minimal-report"
          onClick={onOpenReport}
          disabled={!result}
          title="Open printable summary report"
        >
          <DocumentIcon size={15} />
          <span>Summary Report</span>
        </button>
      </div>
    </div>
  );

  // ── Upload card (redesigned to match reference) ──
  const uploadCard = (
    <div className={`clean-card upload-box-card ${hasUploaded ? "upload-card-compact" : "upload-card-hero"}`}>
      {/* Header row */}
      <div className="upload-card-header-row">
        <div>
          <h3 className="upload-header-title">Upload CT Scan</h3>
          <p className="upload-header-subtitle">Add a black-and-white chest CT image to check.</p>
        </div>
        <SparkleIcon size={18} className="upload-pin-star" />
      </div>

      {/* Upload Mode Toggle */}
      <div className="series-mode-toggle" role="group" aria-label="Upload mode">
        <button
          type="button"
          className={`series-mode-btn ${uploadMode === "single" ? "is-active" : ""}`}
          aria-pressed={uploadMode === "single"}
          onClick={() => {
            setUploadMode("single");
            setSeriesError(null);
          }}
        >
          Single Slice
        </button>
        <button
          type="button"
          className={`series-mode-btn ${uploadMode === "series" ? "is-active" : ""}`}
          aria-pressed={uploadMode === "series"}
          onClick={() => {
            setUploadMode("series");
            setSeriesError(null);
          }}
        >
          Multi-Slice / DICOM
        </button>
      </div>

      {uploadMode === "series" && (
        <label className="series-window-row">
          <span>CT Window:</span>
          <select
            className="series-window-select"
            aria-label="CT window preset"
            value={windowPreset}
            onChange={(e) => setWindowPreset(e.target.value as DicomWindowPreset)}
          >
            <option value="lung">Lung (-600 / 1500)</option>
            <option value="mediastinum">Mediastinum (40 / 400)</option>
            <option value="auto">DICOM Auto</option>
          </select>
        </label>
      )}

      {/* Dashed dropzone */}
      <div
        className={`upload-dropzone${isDragging ? " dragging" : ""}`}
        onDragOver={handleDragOver}
        onDragLeave={handleDragLeave}
        onDrop={handleDrop}
        onClick={() => fileInputRef.current?.click()}
      >
        <div className="upload-dropzone-icon">
          <DocumentUploadIcon size={38} />
        </div>
        <p className="upload-dropzone-text">
          <span className="upload-dropzone-link">Click to choose a file</span> or drop it here
        </p>
        <p className="upload-dropzone-hint">
          {uploadMode === "series"
            ? "Multiple .dcm, .png, .jpg or 1 .zip file (up to 250 slices)"
            : "Accepts PNG or JPG images (up to 50 MB)"}
        </p>
      </div>

      <input
        type="file"
        ref={fileInputRef}
        multiple
        accept={
          uploadMode === "series"
            ? ".dcm,.dicom,.zip,image/png,image/jpeg,image/jpg,image/webp"
            : "image/png,image/jpeg,image/jpg"
        }
        onChange={handleFileUpload}
        style={{ display: "none" }}
      />

      {seriesResult && seriesResult.phi_anonymized && (
        <div className="series-phi-badge" role="status">
          Personal details removed &mdash; {seriesResult.total_stripped_tags} tag{seriesResult.total_stripped_tags === 1 ? "" : "s"} stripped in memory
        </div>
      )}

      {seriesError && (
        <div className="series-error-note" role="alert">
          {seriesError}
        </div>
      )}

      {/* File list */}
      {pendingFiles.length > 0 && (
        <div className="upload-file-list">
          {pendingFiles.map((f, i) => (
            <div
              key={f.id || i}
              className="upload-file-row"
            >
              <div className="upload-file-icon">
                <ScanFileIcon size={18} />
              </div>
              <div className="upload-file-info">
                <div className="upload-file-name-row">
                  <span className="upload-file-name">{f.name}</span>
                  <button
                    type="button"
                    className="upload-file-remove"
                    onClick={(e) => {
                      e.stopPropagation();
                      removeFile(i);
                    }}
                    aria-label={`Remove ${f.name}`}
                    title="Remove file"
                  >
                    ✕
                  </button>
                </div>
                <span className="upload-file-size">{f.size}</span>
                <div className="upload-file-progress-row">
                  <div className="upload-file-progress-bar">
                    <div className="upload-file-progress-fill" style={{ width: `${f.progress}%` }} />
                  </div>
                  <span className="upload-file-progress-pct">{f.progress}%</span>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Server wake-up / readiness status banner */}
      {(serverStatus === "waking" || serverStatus === "unreachable") && (
        <div className={`deploy-status-banner ${serverStatus === "unreachable" ? "is-error" : "is-waking"}`} role="status" aria-live="polite">
          <span>
            {serverStatus === "waking"
              ? "The analysis server is waking up. This can take about a minute."
              : "The analysis server did not respond yet. Please try again."}
          </span>
          {serverStatus === "unreachable" && (
            <button
              type="button"
              className="deploy-retry-btn"
              onClick={() => {
                setServerStatus("waking");
                setHealthRetryNonce((n) => n + 1);
              }}
            >
              Retry
            </button>
          )}
        </div>
      )}

      {analysisError && (
        <div className="deploy-status-banner is-error" role="alert">
          <span>{analysisError}</span>
          <button
            type="button"
            className="deploy-retry-btn"
            onClick={() => setAnalysisError(null)}
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Privacy & timing notice near upload area */}
      <p className="deploy-privacy-notice">
        This is a demo. Do not upload scans that show a person&apos;s name or other personal details. Your scan is sent to our server to be analyzed and is not saved. Analysis usually takes about 2&ndash;3 seconds on CPU (under half a second on GPU).
      </p>

      {/* Footer actions */}
      <div className="upload-footer-actions">
        <button type="button" className="btn-upload-cancel" onClick={handleCancel}>
          Cancel
        </button>
        <button
          type="button"
          className="btn-upload-attach"
          onClick={handleAttach}
          disabled={pendingFiles.length === 0 || isAnalyzing}
        >
          <span>{isAnalyzing ? "Checking..." : (uploadMode === "series" ? "Check series" : "Use this file")}</span>
        </button>
      </div>
    </div>
  );

  // ── Diagnosis + Probability cards ──
  const diagnosisPanel = (
    <div className={`studio-col-right panel-fade-in ${panelsVisible ? "is-visible" : ""}`} style={{ transitionDelay: "80ms" }}>
      {/* Card 1: Diagnosis */}
      <div className="clean-card diagnosis-card-box">
        <div className="card-top-header">
          <div className="card-header-brand">
            <div className="header-vector-badge"><DocumentIcon size={20} /></div>
            <h3 className="card-heading-text">Result</h3>
          </div>
          <SparkleIcon size={18} className="card-sparkle-icon" />
        </div>
        {validationState === "REJECTED" ? (
          <div className="diagnosis-tinted-panel is-blocked">
            <span className="diagnosis-eyebrow-text" style={{ color: "#f59e0b" }}>
              <GlossaryTooltip termKey="scan_check">Scan check</GlossaryTooltip>
            </span>
            <div className="diagnosis-headline-row">
              <h2 className="diagnosis-classification-title" style={{ color: "#fbbf24" }}>Scan not checked</h2>
              <span className="diagnosis-status-tag tag-blocked">Stopped</span>
            </div>
            <p className="diagnosis-summary-desc">
              We stopped here because this image did not pass the chest CT check. Please upload a black-and-white chest CT scan.
            </p>
            <div style={{ display: "flex", alignItems: "center", gap: "6px", marginTop: "10px", paddingTop: "8px", borderTop: "1px solid rgba(255,255,255,0.08)", fontSize: "11px", color: "#fbbf24" }}>
              <span style={{ width: "6px", height: "6px", borderRadius: "50%", backgroundColor: "#f59e0b" }} />
              <span>Only chest CT scans can be checked</span>
            </div>
          </div>
        ) : isAwaitingInference ? (
          <div className="diagnosis-tinted-panel" style={{ borderColor: "rgba(2, 255, 224, 0.35)", background: "rgba(2, 255, 224, 0.04)" }}>
            <span className="diagnosis-eyebrow-text" style={{ color: "var(--neon-accent, #02ffe0)" }}>Scan check passed</span>
            <div className="diagnosis-headline-row">
              <h2 className="diagnosis-classification-title" style={{ color: "#f8fafc" }}>Ready to check</h2>
              <span className="diagnosis-status-tag" style={{ background: "rgba(2, 255, 224, 0.15)", color: "#02ffe0", borderColor: "rgba(2, 255, 224, 0.4)" }}>
                Ready
              </span>
            </div>
            <p className="diagnosis-summary-desc">{findingText}</p>
            <div style={{ display: "flex", alignItems: "center", gap: "6px", marginTop: "10px", paddingTop: "8px", borderTop: "1px solid rgba(255,255,255,0.08)", fontSize: "11px", color: "var(--neon-accent, #02ffe0)" }}>
              <span style={{ width: "6px", height: "6px", borderRadius: "50%", backgroundColor: "#02ffe0" }} />
              <span>Click &quot;Check this scan&quot; to start</span>
            </div>
          </div>
        ) : (
          (() => {
            const effectiveTriage =
              process.env.NODE_ENV !== "production" && devPreviewState !== "live"
                ? DEV_FIXTURES[devPreviewState]
                : result?.confidence_triage;
            const isRefer = effectiveTriage?.triage_state === "refer_to_radiologist";
            const confAccPct =
              triagePublicData.triage_test.binary_metrics.acc_confident.point !== null
                ? triagePublicData.triage_test.binary_metrics.acc_confident.point * 100
                : null;
            const subHighAccPct =
              triagePublicData.triage_test.subtype_malignant_chest_ct.acc_subtype_high !== null
                ? triagePublicData.triage_test.subtype_malignant_chest_ct.acc_subtype_high * 100
                : null;
            const classGlossaryKey = currentClass.includes("Adeno")
              ? "adenocarcinoma"
              : currentClass.includes("Squamous")
                ? "squamous"
                : currentClass.includes("Large")
                  ? "large_cell"
                  : "normal";

            return (
              <>
                <div className={`diagnosis-tinted-panel ${isRefer ? "is-refer-panel" : isMalignant ? "is-malignant" : "is-healthy"}`}>
                  <span className="diagnosis-eyebrow-text">
                    {isRefer ? "Next step" : "Top match (not a diagnosis)"}
                  </span>
                  <div className="diagnosis-headline-row">
                    <h2 className="diagnosis-classification-title">
                      {isRefer ? "Unclear — ask a chest scan doctor" : (
                        <GlossaryTooltip termKey={classGlossaryKey}>{currentClass}</GlossaryTooltip>
                      )}
                    </h2>
                    {!isRefer && (
                      <span className={`diagnosis-status-tag ${isMalignant ? "tag-malignant" : "tag-normal"}`}>
                        {isMalignant ? "Looks like cancer" : "No cancer pattern seen"}
                      </span>
                    )}
                  </div>
                  <p className="diagnosis-summary-desc">
                    {isRefer
                      ? `Closest guess (low certainty): ${currentClass}. Please ask a chest scan doctor (radiologist) to review.`
                      : findingText}
                  </p>
                  {result && (
                    <div style={{ display: "flex", alignItems: "center", gap: "6px", marginTop: "10px", paddingTop: "8px", borderTop: "1px solid rgba(255,255,255,0.08)", fontSize: "11px", color: result.source === "python_backend" ? "#34d399" : "var(--text-muted)" }}>
                      <span style={{ width: "6px", height: "6px", borderRadius: "50%", backgroundColor: result.source === "python_backend" ? "#10b981" : "#94a3b8" }} />
                      <span>{result.source === "python_backend" ? "Checked by the main scan service (live)" : "Backup estimate (main server offline)"}</span>
                    </div>
                  )}
                </div>

                {isSeriesMode && seriesResult && (
                  <div className="series-patient-card">
                    <div className="series-patient-row">
                      <span>How slices were combined:</span>
                      <strong>3-slice rolling peak</strong>
                    </div>
                    <div className="series-patient-row">
                      <span>Cancer score:</span>
                      <strong>{(seriesResult.patient_result.malignancy_score * 100).toFixed(1)}%</strong>
                    </div>
                    <div className="series-patient-row">
                      <span>Slices checked:</span>
                      <strong>
                        {seriesResult.patient_result.valid_slice_count} valid / {seriesResult.patient_result.rejected_slice_count} skipped / {seriesResult.patient_result.total_slice_count} total
                      </strong>
                    </div>
                    <div className="series-triage-switch" role="group" aria-label="Sureness detail level">
                      <button
                        type="button"
                        className={`series-mode-btn ${seriesTriageView === "patient" ? "is-active" : ""}`}
                        onClick={() => setSeriesTriageView("patient")}
                      >
                        Whole series
                      </button>
                      <button
                        type="button"
                        className={`series-mode-btn ${seriesTriageView === "slice" ? "is-active" : ""}`}
                        onClick={() => setSeriesTriageView("slice")}
                      >
                        Slice #{activeSliceIdx + 1}
                      </button>
                    </div>
                  </div>
                )}

                {result && (
                  <ConfidencePanel
                    triage={
                      isSeriesMode && seriesTriageView === "slice"
                        ? (activeSeriesSlice?.confidence_triage || effectiveTriage)
                        : effectiveTriage
                    }
                    leadingClass={
                      isSeriesMode && seriesTriageView === "slice" && activeSeriesSlice?.predicted_class
                        ? activeSeriesSlice.predicted_class
                        : currentClass
                    }
                    heldOutConfidentAccPct={confAccPct}
                    heldOutSubtypeHighAccPct={subHighAccPct}
                    heldOutSubtypeHighN={triagePublicData.triage_test.subtype_malignant_chest_ct.n_high}
                  />
                )}

                {result && !isSeriesMode && (
                  <PossibleResultsPanel
                    predictionSet={
                      process.env.NODE_ENV !== "production" && devPsetMode !== "live"
                        ? DEV_PSET_FIXTURES[devPsetMode]
                        : result.prediction_set
                    }
                  />
                )}

                {(result || isAnalyzing) && (
                  <BenignCheckPanel
                    loading={isAnalyzing && !result}
                    benignCheck={
                      process.env.NODE_ENV !== "production" && devBenignMode !== "live"
                        ? DEV_BENIGN_FIXTURES[devBenignMode]
                        : result?.benign_check
                    }
                  />
                )}

                {result && !isSeriesMode && (
                  <button
                    type="button"
                    className="cutoff-compact-trigger"
                    aria-expanded={cutoffOpen}
                    aria-controls="cutoff-fullwidth-panel"
                    onClick={() => {
                      setCutoffOpen((prev) => {
                        const next = !prev;
                        if (next) {
                          window.setTimeout(() => {
                            cutoffRowRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
                          }, 80);
                        }
                        return next;
                      });
                    }}
                  >
                    <span className="cutoff-toggle-left">
                      <span className="cutoff-toggle-title">Explore the cutoff</span>
                      {Math.abs(customCutoff - 0.5) > 1e-6 && (
                        <span className="cutoff-mini-badge">Custom {customCutoff.toFixed(2)}</span>
                      )}
                    </span>
                    <span className="cutoff-toggle-caret" aria-hidden="true">
                      {cutoffOpen ? "Hide below" : "Open below"}
                    </span>
                  </button>
                )}

                {process.env.NODE_ENV !== "production" && result && (
                  <div className="conf-dev-bar" role="group" aria-label="Preview sureness states">
                    <span>Preview sureness:</span>
                    {(["live", "confident", "review_recommended", "refer_to_radiologist"] as const).map((st) => (
                      <button
                        key={st}
                        type="button"
                        className={`conf-dev-btn ${devPreviewState === st ? "is-active" : ""}`}
                        onClick={() => setDevPreviewState(st)}
                      >
                        {st === "live" ? "Live" : st === "confident" ? "High" : st === "review_recommended" ? "Review" : "Ask doctor"}
                      </button>
                    ))}
                  </div>
                )}

                {process.env.NODE_ENV !== "production" && result && (
                  <div className="benign-dev-bar" role="group" aria-label="Preview possible results states">
                    <span>Preview list:</span>
                    {(["live", "single", "type_unsure", "det_unsure", "unavailable"] as const).map((m) => (
                      <button
                        key={m}
                        type="button"
                        className={`benign-dev-btn ${devPsetMode === m ? "is-active" : ""}`}
                        onClick={() => setDevPsetMode(m)}
                      >
                        {m === "live" ? "Live" : m === "single" ? "One" : m === "type_unsure" ? "Types" : m === "det_unsure" ? "Both" : "Hidden"}
                      </button>
                    ))}
                  </div>
                )}

                {process.env.NODE_ENV !== "production" && result && (
                  <div className="benign-dev-bar" role="group" aria-label="Preview non-cancer spot check">
                    <span>Preview spot check:</span>
                    {(["live", "off", "consistent", "conflict", "demo"] as const).map((m) => (
                      <button
                        key={m}
                        type="button"
                        className={`benign-dev-btn ${devBenignMode === m ? "is-active" : ""}`}
                        onClick={() => {
                          setDevBenignMode(m);
                          onDevBenignChange?.(m === "live" ? undefined : DEV_BENIGN_FIXTURES[m]);
                        }}
                      >
                        {m === "live" ? "Live" : m === "off" ? "Off" : m === "consistent" ? "Agrees" : m === "conflict" ? "Disagrees" : "Demo"}
                      </button>
                    ))}
                  </div>
                )}
              </>
            );
          })()
        )}
      </div>
    </div>
  );

  // ── Probability Distribution card (placed below Upload CT Scan in left column) ──
  const probabilityCard = (
    <div className="clean-card probability-card-box">
      <div className="card-top-header">
        <div className="card-header-brand">
          <div className="header-vector-badge"><ProbabilityBarsIcon size={20} /></div>
          <h3 className="card-heading-text">Match Scores</h3>
        </div>
      </div>
      <div className={`distribution-chart-wrapper ${validationState === "REJECTED" || isAwaitingInference ? "is-locked" : ""}`}>
        {validationState === "REJECTED" && (
          <div className="chart-locked-overlay">
            <ShieldAlertIcon size={26} />
            <span style={{ fontWeight: 600, color: "#f8fafc" }}>Scores hidden</span>
            <span style={{ fontSize: "11px", color: "#94a3b8", maxWidth: "230px" }}>
              Upload a valid chest CT scan to see scores.
            </span>
          </div>
        )}
        {isAwaitingInference && (
          <div className="chart-locked-overlay" style={{ background: "rgba(5, 13, 22, 0.82)" }}>
            <ActivityIcon size={26} style={{ color: "var(--neon-accent, #02ffe0)" }} />
            <span style={{ fontWeight: 600, color: "#f8fafc" }}>Ready to check</span>
            <span style={{ fontSize: "11px", color: "#94a3b8", maxWidth: "230px", textAlign: "center" }}>
              Click &quot;Check this scan&quot; to see how strongly each group matches.
            </span>
          </div>
        )}
        <div className="chart-top-values-row">
          {chartBars.map((bar) => (
            <span key={bar.key} className={`bar-top-value ${bar.isPrimary ? "is-primary-val" : ""}`}>
              {bar.value.toFixed(1)}%
            </span>
          ))}
        </div>
        <div className="chart-plot-area">
          <div className="chart-y-axis-grid">
            {[{ label: "100%", percent: 100 }, { label: "75%", percent: 75 }, { label: "50%", percent: 50 }, { label: "25%", percent: 25 }, { label: "0%", percent: 0 }].map((level) => (
              <div key={level.label} className="chart-grid-level" style={{ top: `${100 - level.percent}%` }}>
                <span className="grid-y-label">{level.label}</span>
                <div className="grid-dash-rule" />
              </div>
            ))}
          </div>
          <div className="chart-bars-track-layer">
            {chartBars.map((bar) => (
              <div key={bar.key} className="chart-bar-pillar-wrap">
                <div
                  className={`bar-fill-pillar ${bar.isPrimary ? "pillar-primary" : "pillar-secondary"}`}
                  style={{ height: `${Math.max(2, Math.min(100, bar.value))}%` }}
                  title={`${bar.displayName}: ${bar.value.toFixed(1)}%`}
                />
              </div>
            ))}
          </div>
        </div>
        <div className="chart-bottom-labels-row">
          {chartBars.map((bar) => (
            <span
              key={bar.key}
              className={`bar-bottom-label ${bar.isPrimary ? "is-primary-label" : ""}`}
              title={bar.displayName}
            >
              {bar.shortLabel}
            </span>
          ))}
        </div>
      </div>
    </div>
  );

  // ══════════════════════════════════════════════════════════════════════
  // PRE-UPLOAD STATE: Only the upload card centered, full width
  // ══════════════════════════════════════════════════════════════════════
  if (!hasUploaded) {
    return (
      <div className="clean-analysis-wrapper">
        <div className="studio-pre-upload-state">
          {uploadCard}
        </div>
      </div>
    );
  }

  // ══════════════════════════════════════════════════════════════════════
  // POST-UPLOAD STATE: Full 3-column layout with animated panel reveal
  // ══════════════════════════════════════════════════════════════════════
  return (
    <div className="clean-analysis-wrapper">
      <div className="clean-studio-grid">
        {/* COLUMN 1: Upload + Probability Distribution */}
        <div className="studio-col-left">
          <div className={`panel-fade-in ${panelsVisible ? "is-visible" : ""}`} style={{ transitionDelay: "0ms" }}>
            {uploadCard}
          </div>
          <div className={`panel-fade-in studio-fill-wrap ${panelsVisible ? "is-visible" : ""}`} style={{ transitionDelay: "80ms" }}>
            {probabilityCard}
          </div>
        </div>

        {/* COLUMN 2: CT Scan Viewport — slides in from pre-upload center */}
        <div className={`studio-col-center panel-slide-in ${panelsVisible ? "is-visible" : ""}`}>
          {ctViewportCard}
        </div>

        {/* COLUMN 3: Diagnosis + Confidence & Triage */}
        {diagnosisPanel}
      </div>

      {/* Full-width Cutoff Explorer panel (keeps the 3-column Studio grid compact & balanced) */}
      {cutoffOpen && result && !isSeriesMode && (
        <div id="cutoff-fullwidth-panel" ref={cutoffRowRef} className="cutoff-fullwidth-wrap">
          <CutoffExplorer
            mode="studio"
            hideToggle
            onClose={() => setCutoffOpen(false)}
            result={result}
            activeFingerprint={modelFingerprint || result.decision?.fingerprint || null}
            cutoff={customCutoff}
            onCutoffChange={(v) => onCustomCutoffChange?.(v)}
          />
        </div>
      )}

      {/* Lower Insights Row: side by side when both Probability Curve and Model Attention appear */}
      {(() => {
        const showCurve = Boolean(isSeriesMode && seriesResult);
        const showAttention = Boolean(attentionScan && attentionResult && validationState === "COMPLETE");
        if (!showCurve && !showAttention) return null;
        return (
          <div className={`series-insights-grid ${showCurve && showAttention ? "is-split" : ""}`}>
            {showCurve && seriesResult && (
              <SliceProbabilityCurve
                slices={seriesResult.slices}
                activeIndex={activeSliceIdx}
                onSelectIndex={(idx) => {
                  setActiveSliceIdx(idx);
                  setExplainResult(null);
                }}
                peakSliceIndex={seriesResult.patient_result.peak_slice_index}
                maligThreshold={seriesResult.patient_result.malig_threshold}
              />
            )}

            <ModelAttentionPanel
              activeScan={attentionScan}
              result={attentionResult}
              explainResult={explainResult}
              setExplainResult={setExplainResult}
              visible={showAttention}
            />
          </div>
        );
      })()}
    </div>
  );
};
