"use client";

import React, { useState } from "react";
import { ConfidenceTriagePayload } from "@/types/medical";

function CheckCircleIcon({ size = 16 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <circle cx="12" cy="12" r="10" />
      <path d="M9 12l2 2 4-4" />
    </svg>
  );
}

function AlertTriangleIcon({ size = 16 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z" />
      <line x1="12" y1="9" x2="12" y2="13" />
      <line x1="12" y1="17" x2="12.01" y2="17" />
    </svg>
  );
}

function StethoscopeReferIcon({ size = 16 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.1" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M4 4v5a6 6 0 0 0 12 0V4" />
      <path d="M10 15v2a4 4 0 0 0 8 0v-4" />
      <circle cx="18" cy="11" r="2" />
    </svg>
  );
}

function ChevronIcon({ open }: { open: boolean }) {
  return (
    <svg
      width={14}
      height={14}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      style={{ transform: open ? "rotate(180deg)" : "rotate(0deg)", transition: "transform 160ms ease" }}
    >
      <polyline points="6 9 12 15 18 9" />
    </svg>
  );
}

const MEMBER_LABELS: Record<string, string> = {
  convnext_tiny: "Main model (ConvNeXt-Tiny, 40%)",
  swin_tiny: "Second model (Swin-Tiny, 40%)",
  dinov2_small: "Third model (DINOv2-Small, 20%)",
};

function capLevel(level: string | null | undefined): string {
  if (!level) return "Unavailable";
  return level.charAt(0).toUpperCase() + level.slice(1);
}

export interface ConfidencePanelProps {
  triage?: ConfidenceTriagePayload | null;
  leadingClass?: string;
  heldOutConfidentAccPct?: number | null;
  heldOutSubtypeHighAccPct?: number | null;
  heldOutSubtypeHighN?: number | null;
}

export const ConfidencePanel: React.FC<ConfidencePanelProps> = ({
  triage,
  leadingClass,
  heldOutConfidentAccPct,
  heldOutSubtypeHighAccPct,
  heldOutSubtypeHighN,
}) => {
  const [whyOpen, setWhyOpen] = useState(false);

  if (!triage || triage.triage_state === "unavailable" || !triage.detection || !triage.signals) {
    return (
      <div className="conf-unavailable-note" role="status">
        <span>Sureness check not available</span>
        {triage?.reasons?.[0]?.text ? (
          <span className="conf-unavailable-sub"> &mdash; {triage.reasons[0].text}</span>
        ) : null}
      </div>
    );
  }

  const { detection, subtype, signals, triage_state: state, reasons } = triage;
  const confPct = Math.max(0, Math.min(100, detection.confidence_calibrated * 100));
  const referMarker = Math.max(0, Math.min(100, detection.refer_threshold * 100));
  const highMarker = Math.max(0, Math.min(100, detection.high_threshold * 100));
  const top3 = (triage.overall_top3 && triage.overall_top3.length > 0)
    ? triage.overall_top3
    : (subtype?.top3 || []);

  const bannerConfig =
    state === "confident"
      ? {
          cls: "is-confident",
          icon: <CheckCircleIcon size={16} />,
          title: "Strong tool score",
          body: "This is not a clean bill of health. A doctor must always check the scan.",
        }
      : state === "review_recommended"
        ? {
            cls: "is-review",
            icon: <AlertTriangleIcon size={16} />,
            title: "Please have a doctor review",
            body: "Some checks showed mixed signs. Ask a chest scan doctor to look at this scan.",
          }
        : {
            cls: "is-refer",
            icon: <StethoscopeReferIcon size={16} />,
            title: "Unclear — ask a chest scan doctor",
            body: "The tool was not sure enough about this scan. Do not rely on its guess alone.",
          };

  return (
    <div className="conf-panel-wrap" aria-label="How sure the tool is and next step">
      {/* State Banner (Icon + Text, never color alone) */}
      <div className={`conf-banner ${bannerConfig.cls}`} role={state === "refer_to_radiologist" ? "alert" : "status"}>
        <div className="conf-banner-head">
          <span className="conf-banner-icon">{bannerConfig.icon}</span>
          <strong className="conf-banner-title">{bannerConfig.title}</strong>
        </div>
        <p className="conf-banner-body">{bannerConfig.body}</p>

        {state === "refer_to_radiologist" && (
          <div className="conf-refer-hypothesis">
            {leadingClass && (
              <p className="conf-leading-note">
                Closest guess (low certainty): <strong>{leadingClass}</strong>
              </p>
            )}
            {top3.length > 0 && (
              <ul className="conf-top3-list" aria-label="Top 3 match scores">
                {top3.slice(0, 3).map((item) => (
                  <li key={item.class} className="conf-top3-row">
                    <span>{item.class}</span>
                    <strong className="conf-mono">{(item.probability * 100).toFixed(1)}%</strong>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </div>

      {/* Detection Confidence Meter */}
      <div className="conf-meter-card">
        <div className="conf-meter-row">
          <span className="conf-meter-label">
            How sure (cancer vs normal)
          </span>
          <span className={`conf-level-pill level-${detection.level}`}>
            {capLevel(detection.level)} &bull; {confPct.toFixed(1)}%
          </span>
        </div>

        <div className="conf-bar-track" role="img" aria-label={`Tool sureness ${confPct.toFixed(1)} percent; doctor check mark at ${referMarker.toFixed(0)} percent, strong score mark at ${highMarker.toFixed(0)} percent`}>
          <div
            className={`conf-bar-fill level-${detection.level}`}
            style={{ width: `${confPct}%` }}
          />
          <span
            className="conf-bar-marker is-refer-m"
            style={{ left: `${referMarker}%` }}
            title={`Ask a doctor below ${referMarker.toFixed(0)}%`}
          />
          <span
            className="conf-bar-marker is-high-m"
            style={{ left: `${highMarker}%` }}
            title={`Strong score at or above ${highMarker.toFixed(0)}%`}
          />
        </div>
        <div className="conf-bar-legend">
          <span>Ask doctor &lt; {referMarker.toFixed(0)}%</span>
          <span>Strong &ge; {highMarker.toFixed(0)}%</span>
        </div>

        {state === "confident" && typeof heldOutConfidentAccPct === "number" && (
          <p className="conf-empirical-note">
            In past tests on unseen scans, results at this level were right {heldOutConfidentAccPct.toFixed(1)}% of the time.
          </p>
        )}

        {/* Separate Cancer Type Sureness Line */}
        {subtype?.applicable && (
          <div className="conf-subtype-row">
            <span className="conf-meter-label">Cancer type sureness</span>
            <span className={`conf-level-pill level-${subtype.level || "low"}`}>
              {capLevel(subtype.level)}
              {subtype.top1_probability !== null ? ` • ${(subtype.top1_probability * 100).toFixed(1)}%` : ""}
            </span>
            {subtype.level !== "high" && (
              <p className="conf-subtype-warn">
                The scores for each cancer type are close. Treat the exact cancer type as uncertain.
              </p>
            )}
            {subtype.level === "high" && typeof heldOutSubtypeHighAccPct === "number" && (
              <p className="conf-empirical-note">
                In past tests, strong cancer-type scores were right {heldOutSubtypeHighAccPct.toFixed(1)}% of the time
                {heldOutSubtypeHighN ? ` (${heldOutSubtypeHighN} scans)` : ""}.
              </p>
            )}
          </div>
        )}

        {/* Why? Expander */}
        <button
          type="button"
          className="conf-why-btn"
          aria-expanded={whyOpen}
          aria-controls="conf-why-details"
          onClick={() => setWhyOpen((o) => !o)}
        >
          <span>Why?</span>
          <ChevronIcon open={whyOpen} />
        </button>

        {whyOpen && (
          <div id="conf-why-details" className="conf-why-drawer">
            <div className="conf-why-section">
              <span className="conf-why-heading">Reasons</span>
              {reasons.length === 0 ? (
                <p className="conf-why-empty">
                  All three helper models and all five image copies agreed on this result.
                </p>
              ) : (
                <ul className="conf-reasons-list">
                  {reasons.map((r) => (
                    <li key={r.code}>{r.text}</li>
                  ))}
                </ul>
              )}
            </div>

            <div className="conf-why-section">
              <p className="conf-why-meta">
                Models agreeing: <strong>{signals.members_agree} of {signals.members_total}</strong>
                {" "}&bull;{" "}
                Slightly changed copies agreeing: <strong>{signals.tta_views_agree} of {signals.tta_views_total}</strong>
              </p>
            </div>

            <details data-technical-details className="tech-details-box">
              <summary>Technical details</summary>
              <div className="conf-member-grid" style={{ marginTop: 6 }}>
                {Object.entries(signals.member_p_malignant).map(([tag, pm]) => (
                  <div key={tag} className="conf-member-row">
                    <span>{MEMBER_LABELS[tag] || tag}</span>
                    <span className="conf-mono">
                      {(pm * 100).toFixed(1)}% ({signals.member_calls[tag]})
                    </span>
                  </div>
                ))}
              </div>
              <p className="conf-why-meta" style={{ marginTop: 6 }}>
                5-view TTA P(Malignant) spread (std): <span className="conf-mono">{signals.tta_p_mal_std.toFixed(3)}</span>
                {" "}&bull;{" "}
                CT similarity (cosine):{" "}
                <strong className="conf-mono">
                  {signals.gatekeeper_cosine !== null ? signals.gatekeeper_cosine.toFixed(3) : "n/a"}
                </strong>
                {" "}vs cutoff{" "}
                <span className="conf-mono">{signals.gatekeeper_threshold.toFixed(3)}</span>
                {signals.gatekeeper_margin !== null
                  ? ` (margin +${signals.gatekeeper_margin.toFixed(3)})`
                  : ""}
              </p>
              {reasons.length > 0 && (
                <p className="conf-why-meta" style={{ marginTop: 4 }}>
                  Codes: {reasons.map((r) => r.code).join(", ")}
                </p>
              )}
            </details>
          </div>
        )}
      </div>
    </div>
  );
};
