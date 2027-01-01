/**
 * PulmoVision AI - TypeScript Medical Diagnostic Domain Types
 */

export type DiagnosticClass = 
  | "Adenocarcinoma"
  | "Large Cell Carcinoma"
  | "Normal (Healthy Lung)"
  | "Squamous Cell Carcinoma";

export interface ClinicalProfile {
  subtype: string;
  location: string;
  hallmarks: string;
  risk_level: string;
  recommended_action: string;
  zero_missed_status: string;
}

export interface BackboneResult {
  name: string;
  ensemble_weight: number;
  top_class: DiagnosticClass;
  confidence: number;
  role: string;
}

export type TriageState =
  | "confident"
  | "review_recommended"
  | "refer_to_radiologist"
  | "unavailable";

export interface TriageReason {
  code: string;
  text: string;
}

export interface RankedClassProb {
  class: string;
  probability: number;
}

export interface ConfidenceDetectionInfo {
  label: "Normal" | "Malignant" | string;
  p_malignant_raw: number;
  p_malignant_calibrated: number;
  confidence_calibrated: number;
  level: "high" | "moderate" | "low";
  high_threshold: number;
  refer_threshold: number;
}

export interface ConfidenceSubtypeInfo {
  applicable: boolean;
  top3: RankedClassProb[];
  top1_probability: number | null;
  top1_top2_margin: number | null;
  entropy_norm: number | null;
  level: "high" | "moderate" | "low" | null;
}

export interface ConfidenceSignalsInfo {
  member_p_malignant: Record<string, number>;
  member_calls: Record<string, string>;
  members_agree: number;
  members_total: number;
  disagreeing_members: number;
  member_p_malignant_std: number;
  tta_p_mal_std: number;
  tta_views_agree: number;
  tta_views_total: number;
  margin_to_threshold: number;
  head_p_normal: Record<string, number>;
  head_conflict_spread: number;
  head_conflict: boolean;
  gatekeeper_cosine: number | null;
  gatekeeper_threshold: number;
  gatekeeper_margin: number | null;
}

export interface ConfidenceTriagePayload {
  detection: ConfidenceDetectionInfo | null;
  subtype: ConfidenceSubtypeInfo | null;
  overall_top3?: RankedClassProb[];
  signals: ConfidenceSignalsInfo | null;
  triage_state: TriageState;
  reasons: TriageReason[];
  config_version: string | null;
}

export interface BenignCheckPayload {
  scores: {
    normal: number;
    benign: number;
    malignant: number;
  };
  flagged: boolean;
  threshold: number;
  mode: "auto-on" | "demo" | "off";
  demo: boolean;
  experimental: boolean;
  agreement_with_main: "consistent" | "conflict" | "not_applicable";
  evidence: {
    benign_patients_validated: number;
    benign_slices_validated: number;
    val_benign_patients: number;
    val_benign_slices: number;
    test_benign_patients: number;
    test_benign_slices: number;
    hospital_count: number;
    source: string;
  };
  notes: string[];
  config_version: string;
}

export type PredictionSetSummaryCode =
  | "SINGLE_CLASS"
  | "CANCER_TYPE_UNSURE"
  | "DETECTION_UNSURE"
  | "UNAVAILABLE";

export interface PredictionSetMeasuredCoverage {
  evaluated_at_utc?: string;
  target_overall: number;
  marginal_coverage: number;
  ci_low: number;
  ci_high: number;
  ci_low_pct_outward: number;
  ci_high_pct_outward: number;
  n_test_slices: number;
  n_test_units: number;
  avg_set_size: number;
  singleton_rate: number;
  detection_unsure_rate: number;
  missed_cancer_sets_count: number;
  cancer_slices_total: number;
  below_target_point: boolean;
  below_target_beyond_error: boolean;
  below_target_classes: string[];
  below_target_classes_beyond_error: string[];
  per_class_coverage?: Record<string, {
    target: number;
    point: number;
    ci_low_pct_outward: number;
    ci_high_pct_outward: number;
    n_slices: number;
    n_units: number;
    small_cell: boolean;
    below_target_beyond_error: boolean;
  }>;
}

export interface PredictionSetPayload {
  available: boolean;
  status: "ok" | "unavailable";
  config_version: string | null;
  method: string | null;
  calibration_mode: string | null;
  level: number | null;
  coverage_target: number | null;
  alpha_targets_per_class?: Record<string, number>;
  classes: DiagnosticClass[] | string[];
  size: number;
  raw_empty?: boolean;
  summary_code: PredictionSetSummaryCode;
  detection_view: "normal_only" | "cancer_only" | "both_possible" | "unavailable";
  cancer_types_possible: string[];
  measured_test_coverage: PredictionSetMeasuredCoverage | null;
  calibration_sizes: {
    total_slices: number;
    total_units: number;
    per_class: Record<string, { slices: number; units: number; min_n_required: number; below_min_slices: boolean; below_min_units: boolean }>;
  } | null;
  small_sample_flag: boolean;
  experimental: boolean;
  fallback_classes: Array<{ class: string; n_slices: number; n_units: number; alpha: number; fallback_used: string; reason: string }>;
  caveats: string[];
  fingerprint_matched: boolean;
  reason?: string;
}

export interface DecisionPayload {
  p_malignant: number;
  default_cutoff: number;
  label_at_default: "Malignant" | "Normal";
  class_at_default: DiagnosticClass | string;
  top_cancer_type: DiagnosticClass | string;
  fingerprint: string | null;
}

export interface PredictionResult {
  prediction: DiagnosticClass;
  confidence: number;
  probabilities: Record<DiagnosticClass, number>;
  profile: ClinicalProfile;
  backbones: {
    xception: BackboneResult;
    efficientnet: BackboneResult;
    densenet: BackboneResult;
  };
  consensus: {
    algorithm: string;
    weights: string;
    tta_applied: string;
    benchmark_accuracy: string;
    cancer_sensitivity: string;
  };
  clahe_preview?: string;
  metadata?: {
    original_dimensions: string;
    analyzed_resolution: string;
    processing_latency_ms: number;
    timestamp: string;
  };
  source?: "python_backend" | "in_browser_analytical_engine";
  confidence_triage?: ConfidenceTriagePayload;
  benign_check?: BenignCheckPayload;
  prediction_set?: PredictionSetPayload;
  decision?: DecisionPayload;
}

export interface SampleScan {
  id: string;
  title: string;
  category: string;
  patientId: string;
  path: string;
  histology: string;
  verifiedGroundTruth: DiagnosticClass;
}

export interface ActiveScan {
  name: string;
  dataUrl: string;
  isSample: boolean;
  sampleId?: string | null;
  meta?: SampleScan | null;
}

export interface ViewportState {
  zoom: number;
  panX: number;
  panY: number;
  showCrosshairs: boolean;
  claheEnhanced: boolean;
  invertGrayscale: boolean;
  windowPreset: "lung" | "mediastinal" | "standard";
}

export interface ClinicianUser {
  name: string;
  role: string;
  department: string;
  licenseId: string;
  badgeNumber: string;
  isLoggedIn: boolean;
}

export interface ValidationErrorPayload {
  code: "CORRUPT_FILE" | "INVALID_ASPECT_RATIO" | "NON_GRAYSCALE_IMAGE" | "INVALID_MODALITY_FOV" | "OUT_OF_DISTRIBUTION_ANATOMY" | "LOW_DIAGNOSTIC_CONFIDENCE" | string;
  title: string;
  message: string;
  telemetry: {
    aspect_ratio?: number;
    chroma_variance?: number;
    corner_intensity?: number;
    thoracic_contrast?: number;
    cosine_similarity?: number;
    ood_threshold?: number;
    max_confidence?: number;
    shannon_entropy?: number;
    tier1_latency_ms?: number;
    tier2_latency_ms?: number;
    total_gatekeeper_latency_ms?: number;
    [key: string]: any;
  };
}

export interface ValidationResult {
  valid: boolean;
  error?: ValidationErrorPayload;
  telemetry?: Record<string, any>;
}

export type ExplainMethod = "gradcam" | "layercam";
export type ExplainPalette = "turbo" | "grayscale";
export type ExplainViewMode = "original" | "overlay" | "side-by-side";

export interface ExplainTargetInfo {
  head: "head_binary" | "head_subtype" | string;
  class: string;
  requested: string;
  probability: number;
}

export interface ExplainLungFocus {
  score: number | null;
  lung_area_fraction: number;
  quality: "ok" | "low";
  reason: string;
  num_components: number;
  approximate: boolean;
}

export interface ExplainResult {
  method: ExplainMethod;
  model: string;
  target: ExplainTargetInfo;
  heatmap_png_b64: string;
  overlay_png_b64: string;
  analysis_box: {
    x0: number;
    y0: number;
    x1: number;
    y1: number;
  };
  image_size: {
    width: number;
    height: number;
  };
  raw_peak: number;
  lung_focus: ExplainLungFocus;
  notes: string[];
  latency_ms: number;
}

export interface ExplainRequestOptions {
  target?: string;
  method?: ExplainMethod;
  predictedClass?: string;
  palette?: ExplainPalette;
  alpha?: number;
}

export type DicomWindowPreset = "lung" | "mediastinum" | "auto";

export interface SeriesSafeMeta {
  instance_number?: number | null;
  slice_location?: number | null;
  z_position?: number | null;
  slice_thickness?: number | null;
  rows?: number | null;
  columns?: number | null;
  pixel_spacing?: number[] | null;
  window_preset_applied?: string;
  window_center_applied?: number;
  window_width_applied?: number;
  phi_stripped: boolean;
  stripped_tag_count: number;
}

export interface SeriesSliceResult {
  slice_index: number;
  filename: string;
  source_type: "dicom" | "image";
  status: "valid" | "rejected";
  rejection_code?: string;
  rejection_reason?: string;
  z_position?: number | null;
  slice_location?: number | null;
  instance_number?: number | null;
  predicted_class?: DiagnosticClass;
  confidence?: number;
  probabilities?: Record<DiagnosticClass, number>;
  malignancy_prob?: number;
  gatekeeper_cosine?: number | null;
  confidence_triage?: ConfidenceTriagePayload;
  backbones?: PredictionResult["backbones"];
  profile?: ClinicalProfile;
  benign_check?: BenignCheckPayload;
  thumbnail_b64?: string | null;
  safe_meta?: SeriesSafeMeta;
}

export interface SeriesTriageSummary extends ConfidenceTriagePayload {
  slice_counts: {
    confident: number;
    review_recommended: number;
    refer_to_radiologist: number;
    unavailable: number;
  };
}

export interface SeriesPatientResult {
  predicted_class: DiagnosticClass;
  confidence: number;
  malignancy_score: number;
  probabilities: Record<DiagnosticClass, number>;
  mean_probs: Record<DiagnosticClass, number>;
  max_probs: Record<DiagnosticClass, number>;
  peak_slice_index: number;
  peak_window_indices: number[];
  aggregation_method: string;
  window_size: number;
  malig_threshold: number;
  valid_slice_count: number;
  rejected_slice_count: number;
  total_slice_count: number;
  triage_summary: SeriesTriageSummary;
  processing_latency_ms?: number;
  timestamp?: string;
  source?: string;
  benign_check_summary?: {
    mode: string;
    demo: boolean;
    flagged_slice_count: number;
    total_evaluated_slices: number;
    peak_slice_benign_check?: BenignCheckPayload;
  };
}

export interface SeriesPredictionResponse {
  series_id: string;
  phi_anonymized: boolean;
  total_stripped_tags: number;
  dicom_slice_count: number;
  image_slice_count: number;
  window_preset: DicomWindowPreset;
  sort_method: string;
  patient_result: SeriesPatientResult;
  slices: SeriesSliceResult[];
}
