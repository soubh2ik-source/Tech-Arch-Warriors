"use client";

import React from "react";
import { PredictionSetPayload } from "@/types/medical";
import { GlossaryTooltip } from "@/components/GlossaryTooltip";

function ListIcon({ size = 15 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.1" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <line x1="8" y1="6" x2="21" y2="6" />
      <line x1="8" y1="12" x2="21" y2="12" />
      <line x1="8" y1="18" x2="21" y2="18" />
      <circle cx="4" cy="6" r="1.3" fill="currentColor" />
      <circle cx="4" cy="12" r="1.3" fill="currentColor" />
      <circle cx="4" cy="18" r="1.3" fill="currentColor" />
    </svg>
  );
}

function WarningIcon({ size = 14 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z" />
      <line x1="12" y1="9" x2="12" y2="13" />
      <line x1="12" y1="17" x2="12.01" y2="17" />
    </svg>
  );
}

function shortClassLabel(cls: string): string {
  if (cls.includes("Normal")) return "Normal (healthy lung)";
  if (cls.includes("Large")) return "Large cell carcinoma";
  if (cls.includes("Squamous")) return "Squamous cell carcinoma";
  if (cls.includes("Adeno")) return "Adenocarcinoma";
  return cls;
}

export interface PossibleResultsPanelProps {
  predictionSet?: PredictionSetPayload | null;
}

export const PossibleResultsPanel: React.FC<PossibleResultsPanelProps> = ({ predictionSet }) => {
  // Hide cleanly when missing, unavailable, or fingerprint mismatched.
  if (
    !predictionSet ||
    !predictionSet.available ||
    predictionSet.status === "unavailable" ||
    predictionSet.summary_code === "UNAVAILABLE" ||
    !predictionSet.classes ||
    predictionSet.classes.length === 0
  ) {
    return null;
  }

  const code = predictionSet.summary_code;
  const displayClasses = predictionSet.classes.map(shortClassLabel);
  const mc = predictionSet.measured_test_coverage;
  const goalPct = mc
    ? (mc.target_overall * 100).toFixed(0)
    : predictionSet.level !== null
      ? (predictionSet.level * 100).toFixed(0)
      : "90";
  const measuredPct = mc ? (mc.marginal_coverage * 100).toFixed(1) : null;

  const isDetUnsure = code === "DETECTION_UNSURE";
  const isTypeUnsure = code === "CANCER_TYPE_UNSURE";

  const statusTag = isDetUnsure
    ? "Both normal & cancer"
    : isTypeUnsure
      ? "Type unsure"
      : "One choice";

  const headline = isDetUnsure
    ? "Normal lungs and cancer are both still possible:"
    : isTypeUnsure
      ? "The tool cannot tell these cancer types apart:"
      : "Only one result looks likely:";

  return (
    <section
      className={`pset-panel-card ${isDetUnsure ? "is-det-unsure" : isTypeUnsure ? "is-type-unsure" : "is-single"}`}
      aria-labelledby="pset-heading"
    >
      <div className="pset-header">
        <div className="pset-header-left">
          <ListIcon size={15} />
          <h4 id="pset-heading" className="pset-title">
            <GlossaryTooltip termKey="prediction_set">Possible results</GlossaryTooltip>
          </h4>
        </div>
        <span className={`pset-status-chip ${isDetUnsure ? "is-det" : isTypeUnsure ? "is-type" : "is-one"}`}>
          {isDetUnsure && <WarningIcon size={12} />}
          <span>{statusTag}</span>
        </span>
      </div>

      <p className="pset-lead">{headline}</p>

      <ul className="pset-chip-list" aria-label="Possible lung groups for this scan">
        {displayClasses.map((label, idx) => (
          <li key={label} className={`pset-class-pill ${idx === 0 ? "is-top" : ""}`}>
            <span className="pset-pill-dot" aria-hidden="true" />
            <span>{label}</span>
          </li>
        ))}
      </ul>

      {isDetUnsure && (
        <p className="pset-alert-line" role="alert">
          Please ask a chest scan doctor (radiologist) to review this scan directly.
        </p>
      )}

      {predictionSet.small_sample_flag && (
        <p className="pset-small-warn" role="note">
          <WarningIcon size={13} />
          <span>Trial list: some lung groups had very few test scans, so misses can happen more often.</span>
        </p>
      )}

      {measuredPct !== null && (
        <p className="pset-measured-line">
          When we tested this on scans it had never seen, the right answer was in the list{" "}
          <strong>{measuredPct}%</strong> of the time (our goal was <strong>{goalPct}%</strong>).
        </p>
      )}

      {mc?.below_target_beyond_error && (
        <p className="pset-shortfall-line" role="note">
          This fell short of our {goalPct}% goal on unseen test scans ({mc.ci_low_pct_outward.toFixed(1)}% to {mc.ci_high_pct_outward.toFixed(1)}%).
        </p>
      )}

      {mc?.below_target_classes_beyond_error && mc.below_target_classes_beyond_error.length > 0 && (
        <p className="pset-shortfall-line" role="note">
          Below goal on unseen test scans:{" "}
          {mc.below_target_classes_beyond_error.join(", ")}.
        </p>
      )}

      <p className="pset-caveat-line">
        This is an average over many scans, not a chance for this one scan. Only tested on scans from two hospitals. Not a diagnosis.
      </p>

      <details data-technical-details className="tech-details-box">
        <summary>Technical details</summary>
        <div className="pset-tech-body">
          <p>
            Method: <code>{predictionSet.method?.toUpperCase()}</code> ({predictionSet.calibration_mode}) &bull;{" "}
            Goal (1&minus;&alpha;): <code>{goalPct}%</code> &bull;{" "}
            Config: <code>v{predictionSet.config_version}</code>
          </p>
          {predictionSet.calibration_sizes && (
            <p>
              VAL calibration: <code>{predictionSet.calibration_sizes.total_slices}</code> slices /{" "}
              <code>{predictionSet.calibration_sizes.total_units}</code> patients &amp; groups (
              {Object.entries(predictionSet.calibration_sizes.per_class)
                .map(([k, v]) => `${k.split(" ")[0]}: ${v.slices}/${v.units}`)
                .join(", ")}
              ).
            </p>
          )}
          {mc && (
            <p>
              TEST cluster-bootstrap 95% CI: <code>{mc.ci_low_pct_outward.toFixed(1)}–{mc.ci_high_pct_outward.toFixed(1)}%</code>{" "}
              ({mc.n_test_slices} slices, {mc.n_test_units} units, avg size {mc.avg_set_size.toFixed(2)}, missed cancer sets: {mc.missed_cancer_sets_count}/{mc.cancer_slices_total}).
            </p>
          )}
          <p>
            Summary code: <code>{predictionSet.summary_code}</code> &bull; View: <code>{predictionSet.detection_view}</code>
          </p>
        </div>
      </details>
    </section>
  );
};
