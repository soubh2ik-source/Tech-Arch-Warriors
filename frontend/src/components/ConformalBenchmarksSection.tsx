"use client";

import React from "react";
import conformalData from "@/data/conformal_public.json";

export const ConformalBenchmarksSection: React.FC = () => {
  const mt = conformalData.marginal_test;
  const sz = conformalData.set_size_stats;
  const det = conformalData.detection_level_test;
  const targetPct = (conformalData.coverage_target * 100).toFixed(0);
  const measuredPct = (mt.point * 100).toFixed(1);
  const avgSize = sz.avg_size.toFixed(2);
  const singPct = (sz.singleton_rate * 100).toFixed(1);

  const sweep = conformalData.alpha_sweep;
  const W = 340;
  const H = 220;
  const padL = 42;
  const padR = 14;
  const padT = 16;
  const padB = 34;
  const pw = W - padL - padR;
  const ph = H - padT - padB;
  const xMin = 0.65;
  const xMax = 1.0;
  const yMin = 0.55;
  const yMax = 1.02;
  const sx = (v: number) => padL + ((Math.max(xMin, Math.min(xMax, v)) - xMin) / (xMax - xMin)) * pw;
  const sy = (v: number) => padT + (1 - (Math.max(yMin, Math.min(yMax, v)) - yMin) / (yMax - yMin)) * ph;

  const linePts = sweep
    .map((p) => `${sx(p.nominal).toFixed(1)},${sy(p.coverage).toFixed(1)}`)
    .join(" ");

  return (
    <section id="reliability-of-list" className="benchmark-card-box" aria-labelledby="conformal-bench-heading">
      <div className="ci-section-head">
        <h3 id="conformal-bench-heading">
          How Often the List Had the Right Answer ({mt.n_slices} Unseen Scans)
        </h3>
        <span className="ci-pill-dark">
          Goal {targetPct}% &bull; {conformalData.small_sample_flag ? "Trial list" : `v${conformalData.config_version}`}
        </span>
      </div>

      <p className="ci-section-lead">
        <strong>What this means:</strong> Instead of only one label, the tool can give a short list of possible lung groups.{" "}
        {conformalData.tradeoff_vs_single_label.plain_summary}
      </p>

      {(conformalData.below_target_summary.marginal_below_beyond_error ||
        conformalData.below_target_summary.classes_below_beyond_error.length > 0) && (
        <div className="ci-warning-box" role="note" style={{ marginBottom: 12 }}>
          <strong>Shortfall on test scans:</strong>{" "}
          Overall coverage was {measuredPct}% (likely range {mt.ci_low_pct_outward.toFixed(1)}&ndash;{mt.ci_high_pct_outward.toFixed(1)}%, goal {targetPct}%).
          {conformalData.below_target_summary.classes_below_beyond_error.length > 0 && (
            <>
              {" "}Fell below the {targetPct}% goal beyond test range:{" "}
              <strong>{conformalData.below_target_summary.classes_below_beyond_error.join(", ")}</strong>.
            </>
          )}
        </div>
      )}

      <div className="trust-metrics-row">
        <div className="trust-metric-tile">
          <span className="trust-metric-k">Right answer in list</span>
          <span className="trust-metric-v">{measuredPct}%</span>
          <span className="trust-metric-sub">
            Likely range: {mt.ci_low_pct_outward.toFixed(1)}&ndash;{mt.ci_high_pct_outward.toFixed(1)}%
          </span>
        </div>
        <div className="trust-metric-tile">
          <span className="trust-metric-k">Average list size</span>
          <span className="trust-metric-v">{avgSize}</span>
          <span className="trust-metric-sub">{singPct}% had only 1 choice</span>
        </div>
        <div className="trust-metric-tile">
          <span className="trust-metric-k">Cancer sets with no cancer</span>
          <span className="trust-metric-v">
            {det.missed_cancer_sets_count}/{det.cancer_slices_total}
          </span>
          <span className="trust-metric-sub">Across both hospitals</span>
        </div>
        <div className="trust-metric-tile">
          <span className="trust-metric-k">Test patients &amp; groups</span>
          <span className="trust-metric-v">{mt.n_units}</span>
          <span className="trust-metric-sub">{mt.n_slices} scans (2 hospitals)</span>
        </div>
      </div>

      <div className="trust-charts-grid" style={{ marginTop: 14 }}>
        <div className="trust-chart-panel">
          <h4 className="trust-chart-title">List Goal vs. Unseen Test Score</h4>
          <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label="List goal compared with measured test score">
            {[0.6, 0.7, 0.8, 0.9, 1.0].map((t) => (
              <g key={t}>
                <line x1={padL} y1={sy(t)} x2={W - padR} y2={sy(t)} stroke="#1e3a52" strokeWidth="1" />
                <text x={padL - 6} y={sy(t) + 3} textAnchor="end" fill="#94b8cc" fontSize="9.5">
                  {Math.round(t * 100)}%
                </text>
              </g>
            ))}
            {[0.7, 0.8, 0.9, 1.0].map((t) => (
              <text key={t} x={sx(t)} y={H - 16} textAnchor="middle" fill="#94b8cc" fontSize="9.5">
                {Math.round(t * 100)}%
              </text>
            ))}
            <line x1={sx(0.68)} y1={sy(0.68)} x2={sx(1.0)} y2={sy(1.0)} stroke="#64748b" strokeDasharray="4 4" strokeWidth="1.2" />
            <polyline fill="none" stroke="#02ffe0" strokeWidth="2.2" points={linePts} />
            {sweep.map((p) => (
              <g key={p.alpha}>
                <line x1={sx(p.nominal)} y1={sy(p.ci_low)} x2={sx(p.nominal)} y2={sy(p.ci_high)} stroke="#02ffe0" strokeOpacity="0.55" strokeWidth="1.8" />
                <circle cx={sx(p.nominal)} cy={sy(p.coverage)} r="3.6" fill="#02ffe0" />
              </g>
            ))}
            <text x={padL + pw / 2} y={H - 3} textAnchor="middle" fill="#cbd5e1" fontSize="9.5">
              Goal (%)
            </text>
          </svg>
        </div>

        <div className="table-responsive-scroll table-card-frosted">
          <table className="ci-table">
            <thead>
              <tr>
                <th style={{ textAlign: "left" }}>Lung group</th>
                <th>Right in list</th>
                <th>Likely range</th>
                <th>Avg size</th>
                <th>Test size</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(conformalData.per_class_test).map(([shortName, row]) => (
                <tr key={shortName}>
                  <td style={{ textAlign: "left", fontWeight: 700 }}>
                    {shortName}
                    {row.small_cell && <span className="ci-inline-flag">Small</span>}
                  </td>
                  <td>
                    <strong>{(row.coverage.point * 100).toFixed(1)}%</strong>
                  </td>
                  <td>
                    {row.coverage.ci_low_pct_outward.toFixed(1)}&ndash;{row.coverage.ci_high_pct_outward.toFixed(1)}%
                  </td>
                  <td>{row.avg_set_size.toFixed(2)}</td>
                  <td>
                    {row.coverage.n_slices} / {row.coverage.n_units}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <p style={{ margin: "10px 0 0 0", fontSize: "12px", color: "#051a15", fontWeight: 600 }}>
        This is an average over many scans, not a chance for this one scan. Only tested at two hospitals. Blurry, noisy, or dark scans can drop below the goal.
      </p>

      <details data-technical-details className="tech-details-box" style={{ marginTop: 10 }}>
        <summary>Technical details</summary>
        <p style={{ margin: "6px 0 0 0", fontSize: 12, color: "#051a15", fontWeight: 600, lineHeight: 1.45 }}>
          Loaded from <code>conformal_public.json</code> (v{conformalData.config_version}, selected on VAL only:{" "}
          <code>{conformalData.selected_name}</code>, method <code>{conformalData.method}</code>, mode{" "}
          <code>{conformalData.mode}</code>). Calibration on VAL: {conformalData.calibration_sizes.total_slices} slices /{" "}
          {conformalData.calibration_sizes.total_units} patients &amp; groups.{" "}
          IQ-OTH Benign descriptive only ({det.iqoth_benign_descriptive_only.n_slices} slices /{" "}
          {det.iqoth_benign_descriptive_only.n_units} patients): {det.iqoth_benign_descriptive_only.normal_only} normal-only,{" "}
          {det.iqoth_benign_descriptive_only.cancer_only} cancer-only, {det.iqoth_benign_descriptive_only.both_possible} both possible.
        </p>
      </details>
    </section>
  );
};
