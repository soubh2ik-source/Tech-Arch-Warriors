"use client";

import React from "react";
import publicData from "@/data/confidence_triage_public.json";

interface RelBin {
  bin_center: number;
  count: number;
  mean_confidence: number | null;
  empirical_accuracy: number | null;
}

interface RcPoint {
  coverage: number;
  risk: number;
  accuracy: number;
}

function ReliabilitySvg({
  title,
  beforeBins,
  afterBins,
  eceBefore,
  eceAfter,
}: {
  title: string;
  beforeBins: RelBin[];
  afterBins: RelBin[];
  eceBefore: number | null;
  eceAfter: number | null;
}) {
  const W = 340;
  const H = 220;
  const padL = 42;
  const padR = 14;
  const padT = 16;
  const padB = 34;
  const pw = W - padL - padR;
  const ph = H - padT - padB;
  const sx = (v: number) => padL + Math.max(0, Math.min(1, v)) * pw;
  const sy = (v: number) => padT + (1 - Math.max(0, Math.min(1, v))) * ph;

  const toPoints = (bins: RelBin[]) =>
    bins
      .filter((b) => b.count > 0 && b.mean_confidence !== null && b.empirical_accuracy !== null)
      .map((b) => `${sx(b.mean_confidence as number).toFixed(1)},${sy(b.empirical_accuracy as number).toFixed(1)}`)
      .join(" ");

  const bPts = toPoints(beforeBins);
  const aPts = toPoints(afterBins);

  return (
    <div className="trust-chart-panel">
      <h4 className="trust-chart-title">{title}</h4>
      <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label={title}>
        {/* Grid */}
        {[0, 0.25, 0.5, 0.75, 1].map((t) => (
          <g key={t}>
            <line x1={padL} y1={sy(t)} x2={W - padR} y2={sy(t)} stroke="#1e3a52" strokeWidth="1" />
            <text x={padL - 6} y={sy(t) + 3} textAnchor="end" fill="#94b8cc" fontSize="9.5">
              {Math.round(t * 100)}%
            </text>
            <text x={sx(t)} y={H - 16} textAnchor="middle" fill="#94b8cc" fontSize="9.5">
              {Math.round(t * 100)}%
            </text>
          </g>
        ))}
        {/* Ideal diagonal */}
        <line x1={sx(0)} y1={sy(0)} x2={sx(1)} y2={sy(1)} stroke="#64748b" strokeDasharray="4 4" strokeWidth="1.2" />
        {/* Before */}
        {bPts && <polyline fill="none" stroke="#94a3b8" strokeWidth="2" points={bPts} />}
        {/* After */}
        {aPts && <polyline fill="none" stroke="#02ffe0" strokeWidth="2.2" points={aPts} />}
        {afterBins
          .filter((b) => b.count > 0 && b.mean_confidence !== null && b.empirical_accuracy !== null)
          .map((b, i) => (
            <circle
              key={i}
              cx={sx(b.mean_confidence as number)}
              cy={sy(b.empirical_accuracy as number)}
              r={Math.min(7, 2.5 + Math.sqrt(b.count) * 0.35)}
              fill="#02ffe0"
              fillOpacity="0.88"
            />
          ))}
        <text x={padL + pw / 2} y={H - 3} textAnchor="middle" fill="#cbd5e1" fontSize="9.5">
          Predicted confidence
        </text>
      </svg>
      <p style={{ margin: "4px 0 0 0", fontSize: "11px", color: "#94b8cc", fontFamily: "var(--font-mono)" }}>
        ECE before: {eceBefore !== null ? eceBefore.toFixed(3) : "n/a"} &bull; ECE used:{" "}
        <span style={{ color: "#02ffe0" }}>{eceAfter !== null ? eceAfter.toFixed(3) : "n/a"}</span>
      </p>
    </div>
  );
}

function RiskCoverageSvg({
  title,
  series,
}: {
  title: string;
  series: Array<{ label: string; color: string; dashed?: boolean; aurc: number; points: RcPoint[] }>;
}) {
  const W = 340;
  const H = 220;
  const padL = 42;
  const padR = 14;
  const padT = 16;
  const padB = 34;
  const pw = W - padL - padR;
  const ph = H - padT - padB;
  const maxRisk = Math.max(0.05, ...series.flatMap((s) => s.points.map((p) => p.risk)));
  const yCap = Math.min(1, maxRisk * 1.15);
  const sx = (v: number) => padL + Math.max(0, Math.min(1, v)) * pw;
  const sy = (v: number) => padT + (1 - Math.max(0, Math.min(yCap, v)) / yCap) * ph;

  return (
    <div className="trust-chart-panel">
      <h4 className="trust-chart-title">{title}</h4>
      <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label={title}>
        {[0, 0.25, 0.5, 0.75, 1].map((f) => {
          const yVal = f * yCap;
          return (
            <g key={f}>
              <line x1={padL} y1={sy(yVal)} x2={W - padR} y2={sy(yVal)} stroke="#1e3a52" strokeWidth="1" />
              <text x={padL - 6} y={sy(yVal) + 3} textAnchor="end" fill="#94b8cc" fontSize="9.5">
                {(yVal * 100).toFixed(0)}%
              </text>
            </g>
          );
        })}
        {[0.2, 0.4, 0.6, 0.8, 1.0].map((c) => (
          <text key={c} x={sx(c)} y={H - 16} textAnchor="middle" fill="#94b8cc" fontSize="9.5">
            {Math.round(c * 100)}%
          </text>
        ))}
        {series.map((s) => (
          <polyline
            key={s.label}
            fill="none"
            stroke={s.color}
            strokeWidth="2.1"
            strokeDasharray={s.dashed ? "4 4" : undefined}
            points={s.points.map((p) => `${sx(p.coverage).toFixed(1)},${sy(p.risk).toFixed(1)}`).join(" ")}
          />
        ))}
        <text x={padL + pw / 2} y={H - 3} textAnchor="middle" fill="#cbd5e1" fontSize="9.5">
          Coverage retained
        </text>
      </svg>
      <div style={{ display: "flex", flexWrap: "wrap", gap: "6px 12px", marginTop: "4px", fontSize: "10.5px", fontFamily: "var(--font-mono)", color: "#cbd5e1" }}>
        {series.map((s) => (
          <span key={s.label}>
            <span style={{ display: "inline-block", width: 8, height: 8, borderRadius: 2, background: s.color, marginRight: 4 }} />
            {s.label} (AURC {s.aurc.toFixed(3)})
          </span>
        ))}
      </div>
    </div>
  );
}

export const TrustReliabilitySection: React.FC = () => {
  const tm = publicData.triage_test.binary_metrics;
  const sub = publicData.triage_test.subtype_malignant_chest_ct;
  const cal = publicData.calibration;
  const sigSub = publicData.signal_analysis_val.subtype;

  const cov = tm.coverage_confident.point !== null ? (tm.coverage_confident.point * 100).toFixed(1) : "n/a";
  const accConf = tm.acc_confident.point !== null ? (tm.acc_confident.point * 100).toFixed(1) : "n/a";
  const errCaught = tm.errors_caught_share.point !== null ? (tm.errors_caught_share.point * 100).toFixed(0) : "n/a";
  const subHighAcc = sub.acc_subtype_high !== null ? (sub.acc_subtype_high * 100).toFixed(1) : "n/a";

  return (
    <div id="trust-and-reliability" className="benchmark-card-box">
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "10px", marginBottom: "14px" }}>
        <h3 style={{ fontSize: "19px", fontWeight: 850, color: "#000000", margin: 0 }}>
          Trust and Reliability (Held-Out TEST, n={publicData.triage_test.binary_n_slices} binary / {publicData.triage_test.binary_n_groups} groups)
        </h3>
        <span style={{ background: "#051a15", color: "#02ffe0", border: "1.5px solid rgba(2,255,224,0.4)", borderRadius: "9999px", padding: "5px 14px", fontSize: "12px", fontWeight: 800 }}>
          Triage config v{publicData.config_version}
        </span>
      </div>

      <div className="trust-metrics-row">
        <div className="trust-metric-tile">
          <span className="trust-metric-k">Confident Coverage</span>
          <span className="trust-metric-v">{cov}%</span>
          <span className="trust-metric-sub">
            {tm.coverage_confident.ci95_low !== null ? `95% CI ${(tm.coverage_confident.ci95_low * 100).toFixed(1)}–${((tm.coverage_confident.ci95_high ?? 0) * 100).toFixed(1)}%` : "cluster bootstrap"}
          </span>
        </div>
        <div className="trust-metric-tile">
          <span className="trust-metric-k">Accuracy (Confident)</span>
          <span className="trust-metric-v">{accConf}%</span>
          <span className="trust-metric-sub">Binary TEST errors: {publicData.triage_test.binary_n_errors}</span>
        </div>
        <div className="trust-metric-tile">
          <span className="trust-metric-k">Errors Flagged</span>
          <span className="trust-metric-v">{errCaught}%</span>
          <span className="trust-metric-sub">Caught by review/refer</span>
        </div>
        <div className="trust-metric-tile">
          <span className="trust-metric-k">Subtype High-Conf Acc</span>
          <span className="trust-metric-v">{subHighAcc}%</span>
          <span className="trust-metric-sub">n={sub.n_high}/{sub.n_slices} malignant TEST</span>
        </div>
      </div>

      <div className="trust-charts-grid">
        <ReliabilitySvg
          title="Binary Detection Reliability Diagram (TEST)"
          beforeBins={cal.binary_test.before.reliability_bins}
          afterBins={cal.binary_test.after.reliability_bins}
          eceBefore={cal.binary_test.before.ece.point}
          eceAfter={cal.binary_test.after.ece.point}
        />
        <RiskCoverageSvg
          title={`Subtype Risk-Coverage (VAL, ${sigSub.n_errors}/${sigSub.n_slices} errors)`}
          series={[
            {
              label: "Max-prob",
              color: "#94a3b8",
              dashed: true,
              aurc: sigSub.signals.max_prob_baseline.aurc,
              points: sigSub.signals.max_prob_baseline.risk_coverage,
            },
            {
              label: "Entropy",
              color: "#ff9f43",
              aurc: sigSub.signals.subtype_entropy.aurc,
              points: sigSub.signals.subtype_entropy.risk_coverage,
            },
            {
              label: "Combined",
              color: "#02ffe0",
              aurc: sigSub.signals.combined_score.aurc,
              points: sigSub.signals.combined_score.risk_coverage,
            },
          ]}
        />
      </div>

      <p style={{ margin: "12px 0 0 0", fontSize: "12px", color: "#051a15", fontWeight: 600, lineHeight: 1.45 }}>
        Loaded directly from <code>reports/confidence_triage.json</code> (no hardcoded metrics). Binary temperature scaling:{" "}
        {cal.binary_temperature_adopted ? `T=${cal.binary_temperature_used}` : "rejected (kept T=1.0)"} &bull; Subtype temperature scaling:{" "}
        {cal.subtype_temperature_adopted ? `T=${cal.subtype_temperature_used}` : "rejected (kept T=1.0)"}.
        {" "}Note: very few held-out binary errors ({publicData.triage_test.binary_n_errors}) limit statistical power for binary error-catching CIs.
      </p>
    </div>
  );
};
