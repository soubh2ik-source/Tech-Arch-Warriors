"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import rocDataRaw from "@/data/roc_data_public.json";
import { applyCutoffDecision, computeExamplePer1000, DEFAULT_CUTOFF, probsRecordToTuple } from "@/lib/decision";
import { GlossaryTooltip } from "@/components/GlossaryTooltip";
import type { PredictionResult } from "@/types/medical";

type ViewKey = "combined" | "chest_ct" | "iqoth";
type PresetId = "standard" | "balanced" | "catch_more" | "fewer_false_alarms";

interface PropCi {
  point: number;
  ci_low: number;
  ci_high: number;
  ci_low_pct_outward: number;
  ci_high_pct_outward: number;
  degenerate: boolean;
  unit_exact_cp: {
    k_units: number;
    n_units: number;
    ci_low: number;
    ci_high: number;
    ci_low_pct_outward: number;
    ci_high_pct_outward: number;
  };
}

interface CutoffEntry {
  cutoff: number;
  tp: number;
  fp: number;
  tn: number;
  fn: number;
  sensitivity: PropCi;
  specificity: PropCi;
  fpr: number;
  n_boot: number;
  near_scores_count: number;
}

interface RocViewData {
  id: ViewKey;
  label: string;
  sizes: {
    total_slices: number;
    total_units: number;
    cancer_slices: number;
    cancer_units: number;
    healthy_slices: number;
    healthy_units: number;
  };
  small_test: boolean;
  small_test_reasons: string[];
  auc: {
    point: number;
    ci_low: number;
    ci_high: number;
    degenerate: boolean;
    note: string;
  };
  roc_curve: Array<{ fpr: number; tpr: number; threshold: number | null }>;
  roc_band: Array<{ fpr: number; tpr_point: number; tpr_low: number; tpr_high: number }>;
  histogram: Array<{ bin_low: number; bin_high: number; healthy_count: number; cancer_count: number }>;
  cutoffs: CutoffEntry[];
}

interface PresetInfo {
  id: PresetId;
  label: string;
  cutoff: number | null;
  available: boolean;
  target_met?: boolean;
  val_tpr?: number;
  val_tnr?: number;
  how_chosen?: string;
  plain_desc?: string;
  reason?: string;
}

const rocData = rocDataRaw as unknown as {
  version: string;
  metadata: {
    generated_at_utc: string;
    git_commit: string;
    fingerprint: string;
    default_cutoff: number;
    n_boot_grid: number;
    n_boot_key_and_auc: number;
    caveat: string;
  };
  val_presets: {
    val_sizes: { n_slices: number; cancer_slices: number; healthy_slices: number; cancer_units: number; healthy_units: number; total_units: number };
    val_flat_warning?: boolean;
    presets: Record<PresetId, PresetInfo>;
  };
  views: Record<ViewKey, RocViewData>;
};

function fmtRange(ci: PropCi): { pointText: string; rangeText: string; isExact: boolean } {
  const pt = Math.round(ci.point * 100);
  if (ci.degenerate) {
    const cp = ci.unit_exact_cp;
    return {
      pointText: `${pt}`,
      rangeText: `${cp.ci_low_pct_outward.toFixed(1)} to ${cp.ci_high_pct_outward.toFixed(1)} (${cp.k_units}/${cp.n_units} patients or groups)`,
      isExact: true,
    };
  }
  return {
    pointText: `${pt}`,
    rangeText: `${ci.ci_low_pct_outward.toFixed(1)} to ${ci.ci_high_pct_outward.toFixed(1)}`,
    isExact: false,
  };
}

function fmtFprRange(specCi: PropCi): string {
  if (specCi.degenerate && specCi.point === 1) {
    const cp = specCi.unit_exact_cp;
    const hiFpr = Math.max(0, 100 - cp.ci_low_pct_outward);
    return `0.0 to ${hiFpr.toFixed(1)} (${cp.n_units - cp.k_units}/${cp.n_units} patients or groups)`;
  }
  const loFpr = Math.max(0, 100 - specCi.ci_high_pct_outward);
  const hiFpr = Math.min(100, 100 - specCi.ci_low_pct_outward);
  return `${loFpr.toFixed(1)} to ${hiFpr.toFixed(1)}`;
}

export interface CutoffExplorerProps {
  mode: "studio" | "benchmarks";
  result?: PredictionResult | null;
  activeFingerprint?: string | null;
  cutoff?: number;
  onCutoffChange?: (value: number) => void;
  defaultExpanded?: boolean;
  /** Render the panel directly expanded with no inner toggle button (used in full-width lower row). */
  hideToggle?: boolean;
  /** Optional controlled expanded callback for external toggle buttons. */
  onClose?: () => void;
  /** Dev-only testing flag for unavailable fallback preview. */
  forceUnavailable?: boolean;
}

export const CutoffExplorer: React.FC<CutoffExplorerProps> = ({
  mode,
  result = null,
  activeFingerprint = null,
  cutoff: controlledCutoff,
  onCutoffChange,
  defaultExpanded = false,
  hideToggle = false,
  onClose,
  forceUnavailable = false,
}) => {
  const [internalCutoff, setInternalCutoff] = useState<number>(DEFAULT_CUTOFF);
  const [expanded, setExpanded] = useState<boolean>(mode === "benchmarks" || hideToggle ? true : defaultExpanded);
  const [viewKey, setViewKey] = useState<ViewKey>("combined");
  const [cancerPer1000, setCancerPer1000] = useState<number>(50);
  const [liveMsg, setLiveMsg] = useState<string>("");
  const liveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const cutoff = controlledCutoff !== undefined ? controlledCutoff : internalCutoff;
  const setCutoff = (val: number) => {
    const clamped = Math.min(0.95, Math.max(0.05, Math.round(val * 100) / 100));
    if (controlledCutoff === undefined) {
      setInternalCutoff(clamped);
    }
    onCutoffChange?.(clamped);
  };

  // Availability & fingerprint check
  const effectiveFp = activeFingerprint || result?.decision?.fingerprint || null;
  const fpMismatch = Boolean(effectiveFp && effectiveFp !== rocData.metadata.fingerprint);
  const missingStudioDecision = mode === "studio" && (!result?.decision || !Number.isFinite(result.decision.p_malignant));
  const isUnavailable = forceUnavailable || fpMismatch || missingStudioDecision;

  const view = rocData.views[viewKey];
  const entry = useMemo(
    () => view.cutoffs.find((c) => Math.abs(c.cutoff - cutoff) < 1e-6) || view.cutoffs[49],
    [view, cutoff]
  );
  const stdEntry = useMemo(
    () => view.cutoffs.find((c) => Math.abs(c.cutoff - DEFAULT_CUTOFF) < 1e-6) || view.cutoffs[49],
    [view]
  );

  // Preset matching check (exploratory warning if user chose any non-preset cutoff)
  const matchingPreset = useMemo(() => {
    return (Object.values(rocData.val_presets.presets) as PresetInfo[]).find(
      (p) => p.available && p.cutoff !== null && Math.abs(p.cutoff - cutoff) < 1e-6
    ) || null;
  }, [cutoff]);

  const isCustom = Math.abs(cutoff - DEFAULT_CUTOFF) > 1e-6;
  const isExtreme = cutoff <= 0.10 || cutoff >= 0.90 || entry.near_scores_count < 5;
  const extraMissedVsStd = Math.max(0, entry.fn - stdEntry.fn);

  // Client-side decision preview for the current scan (never changes server default)
  const scanDecisionAtStd = useMemo(() => {
    if (mode !== "studio" || !result?.probabilities || !result.decision) return null;
    return applyCutoffDecision(probsRecordToTuple(result.probabilities), DEFAULT_CUTOFF, result.decision.p_malignant);
  }, [mode, result]);

  const scanDecisionAtCustom = useMemo(() => {
    if (mode !== "studio" || !result?.probabilities || !result.decision) return null;
    return applyCutoffDecision(probsRecordToTuple(result.probabilities), cutoff, result.decision.p_malignant);
  }, [mode, result, cutoff]);

  const flippedToNormal = Boolean(
    scanDecisionAtStd &&
    scanDecisionAtCustom &&
    scanDecisionAtStd.is_malignant &&
    !scanDecisionAtCustom.is_malignant
  );

  const sensText = fmtRange(entry.sensitivity);
  const fprPct = Math.round((1 - entry.specificity.point) * 100);
  const fprRange = fmtFprRange(entry.specificity);
  const ex1000 = computeExamplePer1000(cancerPer1000, entry.sensitivity.point, entry.specificity.point);

  // Throttled live region announcement for screen readers
  useEffect(() => {
    if (isUnavailable || !expanded) return;
    if (liveTimerRef.current) clearTimeout(liveTimerRef.current);
    liveTimerRef.current = setTimeout(() => {
      setLiveMsg(
        `Cutoff ${cutoff.toFixed(2)}: about ${sensText.pointText} of 100 cancer scans caught and about ${fprPct} of 100 healthy scans wrongly flagged in the test.`
      );
    }, 220);
    return () => {
      if (liveTimerRef.current) clearTimeout(liveTimerRef.current);
    };
  }, [cutoff, sensText.pointText, fprPct, isUnavailable, expanded]);

  const handleSliderKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Home") {
      e.preventDefault();
      setCutoff(0.05);
    } else if (e.key === "End") {
      e.preventDefault();
      setCutoff(0.95);
    } else if (e.shiftKey && (e.key === "ArrowRight" || e.key === "ArrowUp")) {
      e.preventDefault();
      setCutoff(cutoff + 0.05);
    } else if (e.shiftKey && (e.key === "ArrowLeft" || e.key === "ArrowDown")) {
      e.preventDefault();
      setCutoff(cutoff - 0.05);
    }
  };

  if (isUnavailable) {
    return (
      <div className="cutoff-unavailable-note" role="status">
        {fpMismatch
          ? "The cutoff explorer is paused because the scan model changed since the test chart was built."
          : "The cutoff explorer is not available for this scan result right now."}
      </div>
    );
  }

  // SVG Chart 1: Trade-off chart (ROC curve)
  const W = 320;
  const H = 220;
  const padL = 44;
  const padR = 14;
  const padT = 16;
  const padB = 36;
  const pw = W - padL - padR;
  const ph = H - padT - padB;
  const sx = (v: number) => padL + Math.max(0, Math.min(1, v)) * pw;
  const sy = (v: number) => padT + (1 - Math.max(0, Math.min(1, v))) * ph;

  const rocLinePts = view.roc_curve.map((p) => `${sx(p.fpr).toFixed(1)},${sy(p.tpr).toFixed(1)}`).join(" ");
  const bandUpper = view.roc_band.map((p) => `${sx(p.fpr).toFixed(1)},${sy(p.tpr_high).toFixed(1)}`);
  const bandLower = [...view.roc_band].reverse().map((p) => `${sx(p.fpr).toFixed(1)},${sy(p.tpr_low).toFixed(1)}`);
  const bandPoly = [...bandUpper, ...bandLower].join(" ");

  // SVG Chart 2: Score distribution strip (20 bins 0.00..1.00)
  const HW = 320;
  const HH = 190;
  const hpL = 34;
  const hpR = 14;
  const hpT = 18;
  const hpB = 34;
  const hpw = HW - hpL - hpR;
  const hph = HH - hpT - hpB;
  const maxBin = Math.max(1, ...view.histogram.flatMap((b) => [b.healthy_count, b.cancer_count]));
  const binW = hpw / view.histogram.length;
  const midY = hpT + hph / 2;

  const contentBody = (
    <div className="cutoff-body">
      {/* Persistent custom-cutoff banner */}
      {isCustom && (
        <div className="cutoff-custom-banner" role="alert">
          <strong>Custom cutoff active ({cutoff.toFixed(2)}) &mdash; preview only</strong>
          <span>This does not change the tool&apos;s saved default (0.50).</span>
        </div>
      )}

      {/* Studio comparison: standard ALWAYS visible beside custom */}
      {mode === "studio" && scanDecisionAtStd && scanDecisionAtCustom && (
        <div className="cutoff-compare-grid">
          <div className="cutoff-compare-box is-std">
            <span className="cutoff-compare-k">Standard cutoff (0.50)</span>
            <strong className="cutoff-compare-v">{scanDecisionAtStd.predicted_class}</strong>
            <span className="cutoff-compare-sub">
              Cancer score: {(scanDecisionAtStd.p_malignant * 100).toFixed(1)}%
            </span>
          </div>
          <div className={`cutoff-compare-box ${flippedToNormal ? "is-flip" : "is-custom"}`}>
            <span className="cutoff-compare-k">At cutoff {cutoff.toFixed(2)}</span>
            <strong className="cutoff-compare-v">
              {flippedToNormal ? "Flips to Normal (caution)" : scanDecisionAtCustom.predicted_class}
            </strong>
            <span className="cutoff-compare-sub">
              {isCustom ? "Preview only" : "Matches standard"}
            </span>
          </div>
        </div>
      )}

      {/* Flip-to-Normal safety caution */}
      {flippedToNormal && (
        <div className="cutoff-flip-caution" role="alert">
          At the standard cutoff this scan would be flagged as a possible cancer-like pattern. A higher cutoff misses more cancers.
        </div>
      )}

      {/* View selector */}
      <div className="cutoff-toolbar">
        <div className="cutoff-view-switch" role="group" aria-label="Choose which test scans to view">
          {(["combined", "chest_ct", "iqoth"] as ViewKey[]).map((vk) => (
            <button
              key={vk}
              type="button"
              className={`cutoff-view-btn ${viewKey === vk ? "is-active" : ""}`}
              aria-pressed={viewKey === vk}
              onClick={() => setViewKey(vk)}
            >
              {vk === "combined" ? "All scans" : vk === "chest_ct" ? "Hospital 1" : "Hospital 2"}
            </button>
          ))}
        </div>

        <button
          type="button"
          className="cutoff-reset-btn"
          onClick={() => setCutoff(DEFAULT_CUTOFF)}
          disabled={!isCustom}
        >
          Reset to standard
        </button>
      </div>

      {/* Presets (chosen on VAL only) */}
      <div className="cutoff-presets-row" role="group" aria-label="Setup cutoff presets">
        {(["standard", "balanced", "catch_more", "fewer_false_alarms"] as PresetId[]).map((pid) => {
          const p = rocData.val_presets.presets[pid];
          const active = Boolean(p.available && p.cutoff !== null && Math.abs(p.cutoff - cutoff) < 1e-6);
          return (
            <button
              key={pid}
              type="button"
              className={`cutoff-preset-btn ${active ? "is-active" : ""}`}
              disabled={!p.available || p.cutoff === null}
              title={p.how_chosen || p.reason}
              onClick={() => {
                if (p.cutoff !== null) setCutoff(p.cutoff);
              }}
            >
              <strong>{p.label}</strong>
              <span className="cutoff-preset-val">
                {p.available && p.cutoff !== null ? p.cutoff.toFixed(2) : "n/a"}
              </span>
              {p.plain_desc && <span className="cutoff-preset-desc">{p.plain_desc}</span>}
            </button>
          );
        })}
      </div>

      {rocData.val_presets.val_flat_warning && (
        <p className="cutoff-chart-note" role="note" style={{ color: "#94a3b8" }}>
          Setup scans had zero errors across a wide gap (0.19 to 0.63), so 45 cutoffs tied on balance. That is why &ldquo;Catch more cancers&rdquo; (highest cutoff keeping 99% caught on setup scans) sits above 0.50 and &ldquo;Fewer false alarms&rdquo; (lowest keeping 99% healthy quiet) sits below 0.50.
        </p>
      )}

      {/* Slider */}
      <div className="cutoff-slider-wrap">
        <div className="cutoff-slider-head">
          <label htmlFor={`cutoff-slider-${mode}`} className="cutoff-slider-label">
            <GlossaryTooltip termKey="cutoff">Cutoff</GlossaryTooltip>: <strong>{cutoff.toFixed(2)}</strong>
          </label>
          <span className={`cutoff-mode-chip ${matchingPreset ? "is-preset" : "is-exp"}`}>
            {matchingPreset ? `Preset: ${matchingPreset.label}` : "Exploratory (not a preset)"}
          </span>
        </div>
        <input
          id={`cutoff-slider-${mode}`}
          type="range"
          min={0.05}
          max={0.95}
          step={0.01}
          value={cutoff}
          className="cutoff-slider-input"
          onChange={(e) => setCutoff(parseFloat(e.target.value))}
          onKeyDown={handleSliderKeyDown}
          aria-valuetext={`Cutoff ${cutoff.toFixed(2)}: about ${sensText.pointText} of 100 cancer scans caught in the test`}
        />
        <div className="cutoff-slider-scale" aria-hidden="true">
          <span>0.05 (catch more)</span>
          <span>0.50 (standard)</span>
          <span>0.95 (fewer flags)</span>
        </div>
        <div className="sr-only" aria-live="polite">{liveMsg}</div>
      </div>

      {/* Live plain-language summary */}
      <p className="cutoff-live-summary">
        In our test, this cutoff caught about <strong>{sensText.pointText} of 100</strong> cancer scans{" "}
        (range {sensText.rangeText}) and wrongly flagged about <strong>{fprPct} of 100</strong> healthy scans{" "}
        (range {fprRange}). Tested on <strong>{view.sizes.total_slices}</strong> scans from{" "}
        <strong>{view.sizes.total_units}</strong> patients and groups.
      </p>

      {/* Safeguard warnings */}
      <div className="cutoff-flags-row">
        {view.small_test && (
          <span className="cutoff-warn-chip">Small test ({view.sizes.total_units} patients/groups)</span>
        )}
        {!matchingPreset && (
          <span className="cutoff-warn-chip is-exp">Exploratory &mdash; chosen on test view</span>
        )}
        {cutoff > DEFAULT_CUTOFF && (
          <span className="cutoff-warn-chip is-danger">
            Higher cutoff: {extraMissedVsStd === 0 ? "0 more" : `${extraMissedVsStd} more`} cancer scan{extraMissedVsStd === 1 ? "" : "s"} missed in test vs 0.50
          </span>
        )}
        {isExtreme && (
          <span className="cutoff-warn-chip is-danger">
            Very few scans sit near this edge, so these numbers are rough guesses.
          </span>
        )}
      </div>

      {/* Charts (stacked cleanly on mobile) */}
      <div className="cutoff-charts-grid">
        <div className="cutoff-chart-card">
          <h5 className="cutoff-chart-title">
            <GlossaryTooltip termKey="roc_curve">Trade-off chart</GlossaryTooltip>
          </h5>
          <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label={`Trade-off chart showing ${sensText.pointText}% of cancer scans caught and ${fprPct}% of healthy scans wrongly flagged at cutoff ${cutoff.toFixed(2)}.`}>
            {[0, 0.25, 0.5, 0.75, 1].map((t) => (
              <g key={t}>
                <line x1={padL} y1={sy(t)} x2={W - padR} y2={sy(t)} stroke="#1e3a52" strokeWidth="1" />
                <text x={padL - 6} y={sy(t) + 3} textAnchor="end" fill="#94b8cc" fontSize="9">
                  {Math.round(t * 100)}%
                </text>
                <text x={sx(t)} y={H - 18} textAnchor="middle" fill="#94b8cc" fontSize="9">
                  {Math.round(t * 100)}%
                </text>
              </g>
            ))}
            <line x1={sx(0)} y1={sy(0)} x2={sx(1)} y2={sy(1)} stroke="#64748b" strokeDasharray="4 4" strokeWidth="1" />
            <polygon points={bandPoly} fill="#02ffe0" fillOpacity="0.16" />
            <polyline fill="none" stroke="#02ffe0" strokeWidth="2.1" points={rocLinePts} />
            {/* Standard 0.50 circle marker */}
            <circle cx={sx(stdEntry.fpr)} cy={sy(stdEntry.sensitivity.point)} r="4.2" fill="none" stroke="#f8fafc" strokeWidth="1.8" />
            {/* Current cutoff diamond marker */}
            <polygon
              points={`${sx(entry.fpr)},${sy(entry.sensitivity.point) - 6} ${sx(entry.fpr) + 6},${sy(entry.sensitivity.point)} ${sx(entry.fpr)},${sy(entry.sensitivity.point) + 6} ${sx(entry.fpr) - 6},${sy(entry.sensitivity.point)}`}
              fill="#f59e0b"
              stroke="#0f172a"
              strokeWidth="1.2"
            />
            <text x={padL + pw / 2} y={H - 4} textAnchor="middle" fill="#cbd5e1" fontSize="9.2">
              Healthy scans wrongly flagged
            </text>
            <text x={11} y={padT + ph / 2} textAnchor="middle" fill="#cbd5e1" fontSize="9.2" transform={`rotate(-90 11 ${padT + ph / 2})`}>
              Cancer scans caught
            </text>
          </svg>
          <p className="cutoff-chart-note">
            Diamond = chosen cutoff ({cutoff.toFixed(2)}). Ring = standard (0.50). Shaded band = 95% likely range.
          </p>
        </div>

        <div className="cutoff-chart-card">
          <h5 className="cutoff-chart-title">Test score spread (healthy vs cancer)</h5>
          <svg viewBox={`0 0 ${HW} ${HH}`} width="100%" role="img" aria-label={`Score spread of ${view.sizes.healthy_slices} healthy scans above the line and ${view.sizes.cancer_slices} cancer scans below the line, with cutoff line at ${cutoff.toFixed(2)}.`}>
            <line x1={hpL} y1={midY} x2={HW - hpR} y2={midY} stroke="#475569" strokeWidth="1" />
            <text x={hpL + 2} y={hpT - 5} fill="#7dd3fc" fontSize="8.8">Healthy scans ({view.sizes.healthy_slices})</text>
            <text x={hpL + 2} y={HH - 22} fill="#fcd34d" fontSize="8.8">Cancer scans ({view.sizes.cancer_slices})</text>
            {view.histogram.map((b, i) => {
              const x = hpL + i * binW + 0.5;
              const hH = (b.healthy_count / maxBin) * (hph / 2 - 4);
              const cH = (b.cancer_count / maxBin) * (hph / 2 - 4);
              return (
                <g key={i}>
                  {b.healthy_count > 0 && (
                    <rect x={x} y={midY - hH} width={Math.max(1, binW - 1)} height={hH} fill="#38bdf8" fillOpacity="0.82" />
                  )}
                  {b.cancer_count > 0 && (
                    <rect x={x} y={midY} width={Math.max(1, binW - 1)} height={cH} fill="#fbbf24" fillOpacity="0.82" />
                  )}
                </g>
              );
            })}
            {/* Standard 0.50 hairline */}
            <line x1={hpL + 0.5 * hpw} y1={hpT} x2={hpL + 0.5 * hpw} y2={hpT + hph} stroke="#cbd5e1" strokeWidth="1" strokeDasharray="2 3" />
            {/* Moving cutoff line */}
            <line x1={hpL + cutoff * hpw} y1={hpT} x2={hpL + cutoff * hpw} y2={hpT + hph} stroke="#02ffe0" strokeWidth="2.2" />
            {/* Current scan score marker */}
            {mode === "studio" && scanDecisionAtStd && (
              <g>
                <polygon
                  points={`${hpL + scanDecisionAtStd.p_malignant * hpw},${midY - 6} ${hpL + scanDecisionAtStd.p_malignant * hpw + 5},${midY} ${hpL + scanDecisionAtStd.p_malignant * hpw},${midY + 6} ${hpL + scanDecisionAtStd.p_malignant * hpw - 5},${midY}`}
                  fill="#ffffff"
                  stroke="#0f172a"
                  strokeWidth="1.2"
                />
                <text x={Math.min(HW - 36, Math.max(hpL + 22, hpL + scanDecisionAtStd.p_malignant * hpw))} y={hpT - 5} textAnchor="middle" fill="#ffffff" fontSize="8.5" fontWeight="bold">
                  This scan
                </text>
              </g>
            )}
            {[0, 0.25, 0.5, 0.75, 1].map((t) => (
              <text key={t} x={hpL + t * hpw} y={HH - 6} textAnchor="middle" fill="#94b8cc" fontSize="8.8">
                {t.toFixed(2)}
              </text>
            ))}
          </svg>
          <p className="cutoff-chart-note">
            Top bars = healthy. Bottom bars = cancer. Solid line = cutoff ({cutoff.toFixed(2)}).
          </p>
        </div>
      </div>

      {/* Example of 1,000 scans calculator */}
      <div className="cutoff-ex1000-card">
        <div className="cutoff-ex1000-head">
          <h5>Example of 1,000 scans (estimate)</h5>
          <label className="cutoff-ex1000-input-label">
            Example cancer scans in 1,000:
            <input
              type="number"
              min={1}
              max={999}
              step={1}
              value={cancerPer1000}
              onChange={(e) => {
                const v = Number(e.target.value);
                if (Number.isFinite(v)) setCancerPer1000(Math.min(999, Math.max(1, Math.round(v))));
              }}
              aria-label="Example cancer scans per 1000"
            />
          </label>
        </div>
        <p className="cutoff-ex1000-disclaimer">
          This input is an example only, not a real rate. Uses test-based estimates from two hospitals.
        </p>
        <div className="cutoff-ex1000-grid">
          <div className="cutoff-ex-tile"><span>Caught</span><strong>{Math.round(ex1000.cancers_caught)}</strong></div>
          <div className="cutoff-ex-tile"><span>Missed</span><strong>{Math.round(ex1000.cancers_missed)}</strong></div>
          <div className="cutoff-ex-tile"><span><GlossaryTooltip termKey="false_alarm">False alarms</GlossaryTooltip></span><strong>{Math.round(ex1000.false_alarms)}</strong></div>
          <div className="cutoff-ex-tile"><span>Healthy quiet</span><strong>{Math.round(ex1000.healthy_correct)}</strong></div>
          <div className="cutoff-ex-tile is-wide">
            <span>Flags that are truly cancer</span>
            <strong>{(ex1000.flagged_truly_cancer_share * 100).toFixed(1)}%</strong>
          </div>
        </div>
        <p className="cutoff-ex1000-note">
          When cancer is rare, there are far more healthy scans than cancer scans, so even a small false-alarm rate can make most flags false alarms.
        </p>
      </div>

      {/* Required always-visible overfitting & two-hospital reminders */}
      <p className="cutoff-overfit-note">
        Picking the cutoff that looks best on these test scans will make results look better than they will on new scans. Tested on scans from only two hospitals.
      </p>
      {mode === "studio" && result?.confidence_triage && (
        <p className="cutoff-triage-tie-note">
          Checks like this were tested at the standard cutoff.
        </p>
      )}

      {/* Expandable Technical Details */}
      <details data-technical-details className="tech-details-box">
        <summary>Technical details</summary>
        <div className="cutoff-tech-body">
          <p>
            ROC curve AUC ({view.label}): <code>{view.auc.point.toFixed(4)}</code>{" "}
            ({view.auc.note}) &bull; Confusion counts at <code>{cutoff.toFixed(2)}</code>:{" "}
            <code>TP={entry.tp}, FP={entry.fp}, TN={entry.tn}, FN={entry.fn}</code> &bull;{" "}
            Bootstrap resamples: <code>{entry.n_boot.toLocaleString()}</code>.
          </p>
          <p>
            Setup presets chosen on VAL only ({rocData.val_presets.val_sizes.n_slices} slices /{" "}
            {rocData.val_presets.val_sizes.total_units} units: {rocData.val_presets.val_sizes.cancer_units} cancer,{" "}
            {rocData.val_presets.val_sizes.healthy_units} healthy).
            {rocData.val_presets.val_flat_warning ? " Note: VAL scores separated cleanly, so multiple cutoffs tied on Youden's J." : ""}
          </p>
          <p>
            Fingerprint: <code>{rocData.metadata.fingerprint.slice(0, 16)}...</code> &bull; Data v{rocData.version}
          </p>
        </div>
      </details>
    </div>
  );

  if (mode === "benchmarks") {
    return (
      <section id="cutoff-explorer" className="benchmark-card-box" aria-labelledby="cutoff-bench-heading">
        <div className="ci-section-head">
          <h3 id="cutoff-bench-heading">Explore the Cutoff (Trade-Off Chart)</h3>
          <span className="ci-pill-dark">2 hospitals &bull; {view.sizes.total_slices} unseen test scans</span>
        </div>
        <p className="ci-section-lead">
          Move the slider to see how changing the cutoff trades off cancer scans caught against false alarms. Presets were picked only on setup scans.
        </p>
        {contentBody}
      </section>
    );
  }

  if (hideToggle) {
    return (
      <section className="clean-card cutoff-studio-card is-fullwidth" aria-label="Explore the cutoff">
        <div className="cutoff-fullwidth-head">
          <div className="cutoff-toggle-left">
            <h3 className="cutoff-fullwidth-title">Explore the cutoff</h3>
            {isCustom && <span className="cutoff-mini-badge">Custom {cutoff.toFixed(2)}</span>}
            {!matchingPreset && isCustom && (
              <span className="cutoff-mode-chip is-exp">Exploratory</span>
            )}
          </div>
          {onClose && (
            <button type="button" className="cutoff-reset-btn" onClick={onClose}>
              Hide
            </button>
          )}
        </div>
        <div id="cutoff-explorer-studio-body">{contentBody}</div>
      </section>
    );
  }

  return (
    <section className="cutoff-studio-card" aria-label="Explore the cutoff">
      <button
        type="button"
        className="cutoff-toggle-header"
        aria-expanded={expanded}
        aria-controls="cutoff-explorer-studio-body"
        onClick={() => setExpanded((o) => !o)}
      >
        <div className="cutoff-toggle-left">
          <span className="cutoff-toggle-title">Explore the cutoff</span>
          {isCustom && <span className="cutoff-mini-badge">Custom {cutoff.toFixed(2)}</span>}
        </div>
        <span className="cutoff-toggle-caret" aria-hidden="true">{expanded ? "Hide" : "Open"}</span>
      </button>
      {expanded && <div id="cutoff-explorer-studio-body">{contentBody}</div>}
    </section>
  );
};
