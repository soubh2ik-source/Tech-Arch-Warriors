"use client";

import React, { useState } from "react";
import { BenignCheckPayload } from "@/types/medical";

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

function WarningIcon({ size = 15 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z" />
      <line x1="12" y1="9" x2="12" y2="13" />
      <line x1="12" y1="17" x2="12.01" y2="17" />
    </svg>
  );
}

function InfoCircleIcon({ size = 15 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.1" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <circle cx="12" cy="12" r="10" />
      <line x1="12" y1="16" x2="12" y2="12" />
      <line x1="12" y1="8" x2="12.01" y2="8" />
    </svg>
  );
}

export interface BenignCheckPanelProps {
  benignCheck?: BenignCheckPayload | null;
  loading?: boolean;
}

export const BenignCheckPanel: React.FC<BenignCheckPanelProps> = ({ benignCheck, loading = false }) => {
  const [open, setOpen] = useState(true);

  if (loading) {
    return (
      <div className="benign-panel-card benign-loading" role="status" aria-live="polite">
        <span className="benign-loading-text">Checking auxiliary benign nodule scores...</span>
      </div>
    );
  }

  // Off mode or older backend missing benign_check -> hide panel cleanly
  if (!benignCheck || benignCheck.mode === "off") {
    return null;
  }

  const { scores, flagged, demo, agreement_with_main: agreement, evidence, threshold } = benignCheck;
  const rows = [
    { key: "normal", label: "Normal score", val: scores.normal, cls: "is-normal" },
    { key: "benign", label: "Benign score", val: scores.benign, cls: "is-benign" },
    { key: "malignant", label: "Malignant score", val: scores.malignant, cls: "is-malignant" },
  ];

  const hospitalWord = evidence.hospital_count === 1 ? "one hospital" : `${evidence.hospital_count} hospitals`;

  return (
    <section className="benign-panel-card" aria-labelledby="benign-check-heading">
      {demo && (
        <div className="benign-demo-ribbon" role="note">
          <WarningIcon size={14} />
          <span>DEMO - not validated</span>
        </div>
      )}

      <button
        type="button"
        className="benign-toggle-header"
        aria-expanded={open}
        aria-controls="benign-check-body"
        onClick={() => setOpen((o) => !o)}
      >
        <div className="benign-header-left">
          <InfoCircleIcon size={15} />
          <span id="benign-check-heading" className="benign-title">
            Benign nodule check (experimental)
          </span>
        </div>
        <div className="benign-header-right">
          {flagged && (
            <span className="benign-flagged-chip">
              <InfoCircleIcon size={12} />
              <span>Possible benign pattern</span>
            </span>
          )}
          <ChevronIcon open={open} />
        </div>
      </button>

      {open && (
        <div id="benign-check-body" className="benign-body">
          {agreement === "conflict" && (
            <div className="benign-conflict-banner" role="alert">
              <WarningIcon size={15} />
              <span>
                The two checks disagree. Treat this scan as inconclusive and refer to a radiologist.
              </span>
            </div>
          )}

          <div className="benign-scores-list" aria-label="Auxiliary head_iqoth scores">
            {rows.map((r) => (
              <div key={r.key} className="benign-score-row">
                <div className="benign-score-meta">
                  <span className="benign-score-label">{r.label}</span>
                  <strong className="benign-score-val">{(r.val * 100).toFixed(1)}</strong>
                </div>
                <div className="benign-bar-track">
                  <div
                    className={`benign-bar-fill ${r.cls}`}
                    style={{ width: `${Math.max(1, Math.min(100, r.val * 100))}%` }}
                  />
                  {r.key === "benign" && (
                    <span
                      className="benign-thr-marker"
                      style={{ left: `${Math.max(0, Math.min(100, threshold * 100))}%` }}
                      title={`Flag threshold score: ${(threshold * 100).toFixed(0)}`}
                    />
                  )}
                </div>
              </div>
            ))}
          </div>

          <p className="benign-score-note">
            Uncalibrated auxiliary head scores (0&ndash;100 scale), not probability of benign. Flag threshold: {(threshold * 100).toFixed(0)}.
          </p>

          <p className="benign-evidence-line">
            Validated on <strong>{evidence.benign_patients_validated}</strong> benign patients ({evidence.benign_slices_validated} slices) from {hospitalWord} ({evidence.source}).
          </p>

          <p className="benign-caution-copy">
            A benign-looking pattern does not rule out cancer. Benign nodules still need clinical follow-up. Radiologist review is required.
          </p>
        </div>
      )}
    </section>
  );
};
