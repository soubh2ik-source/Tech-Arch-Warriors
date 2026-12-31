import rawData from "@/data/benchmark_intervals_public.json";

export interface IntervalBounds {
  method: string;
  low: number;
  high: number;
  degenerate?: boolean;
  n_boot?: number;
  seed?: number;
}

export interface UnitLevelExact {
  aggregation_rule: string;
  method: string;
  k_units: number;
  n_units: number;
  point: number;
  ci_low: number;
  ci_high: number;
  ci_low_pct_outward: number;
  ci_high_pct_outward: number;
}

export interface BenchmarkEntry {
  id: string;
  label: string;
  short_label: string;
  dataset_label: string;
  metric_type: "proportion" | "auc" | "macro_f1";
  point: number;
  n_slices: number;
  n_correct_slices?: number;
  n_units: number;
  unit_noun: string;
  class_unit_counts: Record<string, number>;
  cluster_ci: IntervalBounds;
  naive_wilson_ci: IntervalBounds;
  width_ratio_cluster_vs_naive: number | null;
  unit_level_exact: UnitLevelExact | null;
  small_test: boolean;
  small_test_reasons: string[];
  display: {
    point_text: string;
    ci_low_pct: number;
    ci_high_pct: number;
    exact_unit_lower_pct?: number;
    plain_range: string;
    size_text: string;
    summary_text: string;
  };
}

export interface SubtypePerClassEntry {
  class_idx: number;
  class_name: string;
  short_name: string;
  support_slices: number;
  predicted_slices: number;
  support_groups: number;
  small_class_flag: boolean;
  precision: {
    point: number;
    ci_low_pct_outward: number;
    ci_high_pct_outward: number;
    zero_pred_resamples: number;
    degenerate: boolean;
  };
  recall: {
    point: number;
    ci_low_pct_outward: number;
    ci_high_pct_outward: number;
    degenerate: boolean;
  };
}

export interface BackboneEntry {
  tag: string;
  name: string;
  input_px: number;
  weight: number;
  metrics: {
    iq_bin_acc: BenchmarkEntry;
    iq_roc_auc: BenchmarkEntry;
    ch_bin_acc: BenchmarkEntry;
    all_bin_acc: BenchmarkEntry;
    ch_sub_acc: { point: number; ci_low: number; ci_high: number };
    ch_sub_macro_f1: { point: number; ci_low: number; ci_high: number };
  };
}

export interface LegacyMetricEntry {
  id: string;
  label: string;
  k: number;
  n: number;
  point: number;
  ci_low_pct_outward: number;
  ci_high_pct_outward: number;
  method: string;
  provenance_note: string;
}

export interface SimulationScenario {
  scenario: string;
  true_accuracy: number;
  within_cluster_icc: number;
  n_clusters: number;
  n_trials: number;
  cluster_bootstrap_coverage: number;
  cluster_bootstrap_mc_se: number;
  naive_wilson_coverage: number;
  naive_wilson_mc_se: number;
  width_ratio: number;
}

export interface LatencyStats {
  n_runs: number;
  min_ms: number;
  max_ms: number;
  mean_ms: number;
  p50_ms: number;
  p50_ci_low_ms: number;
  p50_ci_high_ms: number;
  p95_ms: number;
  p95_ci_low_ms: number;
  p95_ci_high_ms: number;
  device_name: string;
  tta_views: number;
}

export interface BenchmarkIntervalsPayload {
  metadata: {
    generated_at_utc: string;
    git_commit: string;
    weights_sha256: Record<string, string>;
    weights_sha256_bundle: string;
    calibration_config: {
      weights: Record<string, number>;
      malig_threshold: number;
      iq_blend: number;
      ood_threshold: number;
    };
    confidence_level: number;
    n_boot: number;
    seed: number;
    small_test_thresholds: { min_units_total: number; min_units_minor_class: number };
    limitations_note: string;
  };
  split_summary: {
    iqoth_binary_slices: number;
    iqoth_binary_patients: number;
    iqoth_normal_patients: number;
    iqoth_malignant_patients: number;
    iqoth_benign_excluded_slices: number;
    iqoth_benign_excluded_patients: number;
    chest_ct_test_slices: number;
    chest_ct_test_groups: number;
    combined_binary_slices: number;
    combined_binary_units: number;
    combined_normal_units: number;
    combined_malignant_units: number;
    exclusions_note: string;
  };
  headline_benchmarks: BenchmarkEntry[];
  chest_ct_confusion_matrix: {
    classes: string[];
    full_classes: string[];
    matrix: number[][];
    n_slices: number;
    n_groups: number;
  };
  subtype_per_class: SubtypePerClassEntry[];
  per_backbone: BackboneEntry[];
  legacy_comparison: {
    paired_with_v2: boolean;
    plain_note: string;
    metrics: LegacyMetricEntry[];
  };
  reconciliation: {
    has_large_discrepancy: boolean;
    entries: Array<{
      metric: string;
      source: string;
      published_pct: number;
      recomputed_pct: number;
      diff_pp: number;
      flagged: boolean;
    }>;
  };
  latency: LatencyStats | null;
  coverage_simulation: {
    nominal_level: number;
    scenarios: SimulationScenario[];
  };
}

export const benchmarkData = rawData as unknown as BenchmarkIntervalsPayload;

export function fmtPct(v: number, digits = 1): string {
  return `${(v * 100).toFixed(digits)}%`;
}

export function fmtMs(v: number): string {
  return `${v.toFixed(1)} ms`;
}

export function findBenchmark(id: string): BenchmarkEntry | undefined {
  return benchmarkData.headline_benchmarks.find((b) => b.id === id);
}
