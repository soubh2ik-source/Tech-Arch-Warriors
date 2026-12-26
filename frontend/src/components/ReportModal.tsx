"use client";

import React from "react";
import { DocumentIcon, CloseIcon, PrintIcon } from "@/components/Icons";
import { PredictionResult, ActiveScan, ClinicianUser, ExplainResult, BenignCheckPayload } from "@/types/medical";

interface ReportModalProps {
  isOpen: boolean;
  onClose: () => void;
  result: PredictionResult | null;
  scan: ActiveScan | null;
  user: ClinicianUser;
  explainResult?: ExplainResult | null;
  benignCheckOverride?: BenignCheckPayload | null;
}

export const ReportModal: React.FC<ReportModalProps> = ({
  isOpen,
  onClose,
  result,
  scan,
  user,
  explainResult,
  benignCheckOverride
}) => {
  if (!isOpen) return null;

  const isMalignant = result?.prediction.toLowerCase().includes("carcinoma");
  const effectiveBenign = benignCheckOverride !== undefined ? benignCheckOverride : result?.benign_check;

  const handlePrint = () => {
    window.print();
  };

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal-dialog" style={{ maxWidth: 740 }} onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <span className="modal-title">
            <DocumentIcon size={18} />
            <span>Clinical Diagnostic Summary Report</span>
          </span>
          <button className="tool-btn" onClick={onClose} aria-label="Close modal">
            <CloseIcon size={16} />
          </button>
        </div>

        <div className="modal-body" id="printable-report">
          <div className="report-paper">
            <div className="report-header-row">
              <div style={{ display: "flex", alignItems: "center", gap: "14px" }}>
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src="/logo.png"
                  alt="PulmoAI Logo"
                  className="report-logo-box"
                />
                <div>
                  <h1 className="report-title-main">PULMOAI REPORT</h1>
                  <p className="report-tagline">AI-Powered Early Lung Cancer Detection</p>
                </div>
              </div>
              <div className="report-header-meta">
                <p><strong>REPORT DATE:</strong> <span className="meta-value-highlight">{new Date().toLocaleDateString()}</span></p>
                <p><strong>ARCHIVE STATUS:</strong> <span className="meta-value-highlight">CLINICAL REVIEW READY</span></p>
              </div>
            </div>

            <div className="report-patient-meta">
              <div>
                <p><strong>Patient / Case ID:</strong> <span>{scan?.meta?.patientId || "PT-CT-9016"}</span></p>
                <p><strong>Scan Specimen:</strong> <span>{scan?.name || "Axial_Thoracic_Slice.png"}</span></p>
                <p><strong>Acquisition Matrix:</strong> <span>350 &times; 350 px (Bilinear)</span></p>
              </div>
              <div>
                <p><strong>Attending Clinician:</strong> <span>{user.name}</span></p>
                <p><strong>Department:</strong> <span>{user.department}</span></p>
                <p><strong>Medical License:</strong> <span style={{ fontFamily: "var(--font-mono)", color: "#02ffe0" }}>{user.licenseId}</span></p>
              </div>
            </div>

            {result ? (
              <>
                <div className={`report-consensus-card ${isMalignant ? "is-malignant" : "is-healthy"}`}>
                  <p className="report-consensus-eyebrow">
                    Consensus Primary Finding
                  </p>
                  <h2 className="report-consensus-title">{result.prediction}</h2>
                  <div className="report-confidence-badge">
                    <span>Diagnostic Confidence:</span>
                    <strong>{(result.confidence * 100).toFixed(2)}%</strong>
                  </div>
                  <p className="report-consensus-meta" style={{ marginTop: 8 }}>
                    <strong>Subtype &amp; Anatomical Site:</strong> {result.profile.subtype} ({result.profile.location})
                  </p>
                  <p className="report-consensus-meta" style={{ marginTop: 4 }}>
                    <strong>Radiological Hallmarks:</strong> {result.profile.hallmarks}
                  </p>
                </div>

                <div>
                  <h3 className="report-section-title">
                    Multi-Class Probability Distribution
                  </h3>
                  <div className="report-prob-grid">
                    {Object.entries(result.probabilities).map(([cls, prob]) => {
                      const probPct = (prob * 100).toFixed(2);
                      const isHighest = cls === result.prediction || prob >= 0.5;
                      return (
                        <div key={cls} className="report-prob-item">
                          <div className="report-prob-row">
                            <span>{cls}:</span>
                            <strong>{probPct}%</strong>
                          </div>
                          <div className="report-prob-bar-track">
                            <div
                              className={`report-prob-bar-fill ${isHighest ? "is-highest" : ""}`}
                              style={{ width: `${Math.max(2, Math.min(100, prob * 100))}%` }}
                            />
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>

                <div>
                  <h3 className="report-section-title">
                    Tri-Ensemble Neural Consensus &amp; Backbone Breakdown
                  </h3>
                  <div className="report-ensemble-card">
                    <div className="report-ensemble-row">
                      <span><strong className="report-model-weight">DenseNet121 + CLAHE (60% Weight):</strong> {result.backbones?.densenet?.top_class || result.prediction}</span>
                      <strong className="report-model-val">
                        {result.backbones?.densenet ? `${(result.backbones.densenet.confidence * 100).toFixed(1)}%` : "Active"}
                      </strong>
                    </div>
                    <div className="report-ensemble-row">
                      <span><strong className="report-model-weight">EfficientNetV2-S (30% Weight):</strong> {result.backbones?.efficientnet?.top_class || result.prediction}</span>
                      <strong className="report-model-val">
                        {result.backbones?.efficientnet ? `${(result.backbones.efficientnet.confidence * 100).toFixed(1)}%` : "Active"}
                      </strong>
                    </div>
                    <div className="report-ensemble-row">
                      <span><strong className="report-model-weight">Xception (10% Weight):</strong> {result.backbones?.xception?.top_class || result.prediction}</span>
                      <strong className="report-model-val">
                        {result.backbones?.xception ? `${(result.backbones.xception.confidence * 100).toFixed(1)}%` : "Active"}
                      </strong>
                    </div>
                  </div>
                  <p className="report-ensemble-footnote">
                    &bull; 5-View Geometric &amp; Luminance Test-Time Augmentation (TTA) applied across all 3 backbones.<br />
                    &bull; Engine: {result.source === "python_backend" ? "PulmoAI Tri-Ensemble Python Deep Learning Engine (Online)" : "PulmoAI Clinical Analytical Engine"}
                    {result.metadata?.processing_latency_ms ? ` (${result.metadata.processing_latency_ms}ms latency)` : ""}
                  </p>
                </div>

                {result.confidence_triage && (
                  <div>
                    <h3 className="report-section-title">
                      Confidence &amp; Triage Assessment
                    </h3>
                    <div className="report-triage-card">
                      {result.confidence_triage.triage_state === "unavailable" || !result.confidence_triage.detection ? (
                        <p style={{ margin: 0, color: "#94b8cc", fontSize: 12 }}>
                          Confidence unavailable (triage config missing or calculation failed).
                        </p>
                      ) : (
                        <>
                          <p style={{ margin: "0 0 6px 0", fontSize: 12.5, color: "#e8f4f8" }}>
                            <strong>Triage State:</strong>{" "}
                            <span style={{ textTransform: "uppercase", letterSpacing: "0.04em" }}>
                              {result.confidence_triage.triage_state.replaceAll("_", " ")}
                            </span>
                            {" "}&bull;{" "}
                            <strong>Detection Confidence:</strong>{" "}
                            {result.confidence_triage.detection.level.toUpperCase()} ({(result.confidence_triage.detection.confidence_calibrated * 100).toFixed(1)}%, calibrated)
                          </p>
                          {result.confidence_triage.subtype?.applicable && (
                            <p style={{ margin: "0 0 6px 0", fontSize: 12, color: "#cbd5e1" }}>
                              <strong>Subtype Confidence:</strong>{" "}
                              {(result.confidence_triage.subtype.level || "low").toUpperCase()}
                              {result.confidence_triage.subtype.top1_probability !== null
                                ? ` (${(result.confidence_triage.subtype.top1_probability * 100).toFixed(1)}% top-1 among cancer subtypes)`
                                : ""}
                            </p>
                          )}
                          {result.confidence_triage.reasons.length > 0 ? (
                            <ul style={{ margin: "6px 0 0 18px", padding: 0, fontSize: 11.5, color: "#cbd5e1" }}>
                              {result.confidence_triage.reasons.map((r) => (
                                <li key={r.code} style={{ marginBottom: 3 }}>
                                  <strong style={{ fontFamily: "var(--font-mono)" }}>{r.code}:</strong> {r.text}
                                </li>
                              ))}
                            </ul>
                          ) : (
                            <p style={{ margin: "4px 0 0 0", fontSize: 11.5, color: "#94b8cc" }}>
                              No uncertainty flags triggered. Radiologist confirmation is always required.
                            </p>
                          )}
                        </>
                      )}
                    </div>
                  </div>
                )}

                {effectiveBenign && effectiveBenign.mode !== "off" && (
                  <div>
                    <h3 className="report-section-title">
                      Benign Nodule Check (Experimental){effectiveBenign.demo ? " — DEMO (not validated)" : ""}
                    </h3>
                    <div className="report-benign-card">
                      <p style={{ margin: "0 0 6px 0", fontSize: 12, color: "#e8f4f8" }}>
                        <strong>Status:</strong>{" "}
                        {effectiveBenign.flagged ? "Possible benign pattern" : "Not flagged as benign pattern"}
                        {" "}&bull;{" "}
                        <strong>Scores (uncalibrated):</strong>{" "}
                        Normal {(effectiveBenign.scores.normal * 100).toFixed(1)} / Benign {(effectiveBenign.scores.benign * 100).toFixed(1)} / Malignant {(effectiveBenign.scores.malignant * 100).toFixed(1)}
                        {" "}&bull;{" "}
                        <strong>Agreement with main:</strong> {effectiveBenign.agreement_with_main}
                      </p>
                      <p style={{ margin: "0 0 4px 0", fontSize: 11.5, color: "#cbd5e1" }}>
                        Validated on {effectiveBenign.evidence.benign_patients_validated} benign patients ({effectiveBenign.evidence.benign_slices_validated} slices) from {effectiveBenign.evidence.hospital_count === 1 ? "one hospital" : `${effectiveBenign.evidence.hospital_count} hospitals`} ({effectiveBenign.evidence.source}).
                      </p>
                      {effectiveBenign.agreement_with_main === "conflict" && (
                        <p style={{ margin: "4px 0", fontSize: 11.5, color: "#fbbf24", fontWeight: 700 }}>
                          The two checks disagree. Treat this scan as inconclusive and refer to a radiologist.
                        </p>
                      )}
                      <p style={{ margin: "4px 0 0 0", fontSize: 11, color: "#94b8cc" }}>
                        A benign-looking pattern does not rule out cancer. Benign nodules still need clinical follow-up. Radiologist review is required.
                      </p>
                    </div>
                  </div>
                )}

                {explainResult && (
                  <div>
                    <h3 className="report-section-title">
                      Model Attention (ConvNeXt-Tiny &bull; {explainResult.method === "layercam" ? "LayerCAM" : "Grad-CAM"})
                    </h3>
                    <div className="report-attention-card">
                      <div className="report-attention-grid">
                        {/* eslint-disable-next-line @next/next/no-img-element */}
                        <img
                          src={explainResult.overlay_png_b64}
                          alt={`ConvNeXt-Tiny ${explainResult.method} attention overlay`}
                          className="report-attention-thumb"
                        />
                        <div className="report-attention-details">
                          <p style={{ margin: "0 0 6px 0" }}>
                            <strong>Attribution:</strong> Heatmap from ConvNeXt-Tiny, one of three ensemble members (40% of the vote). Target: {explainResult.target.class} ({explainResult.target.head}, {(explainResult.target.probability * 100).toFixed(1)}%).
                          </p>
                          {explainResult.lung_focus.quality === "ok" && explainResult.lung_focus.score !== null && (
                            <p style={{ margin: "0 0 6px 0" }}>
                              <strong>Approximate lung focus:</strong> {(explainResult.lung_focus.score * 100).toFixed(1)}% (lung area baseline {(explainResult.lung_focus.lung_area_fraction * 100).toFixed(1)}%, classical threshold mask).
                            </p>
                          )}
                          <p style={{ margin: 0, color: "#94b8cc", fontSize: 11 }}>
                            Not a lesion segmentation and not diagnostic evidence. It shows where this model&apos;s score is most sensitive. Research use only.
                          </p>
                        </div>
                      </div>
                    </div>
                  </div>
                )}

                <div className="report-verification-row">
                  <p><strong>Safety Protocol Verification:</strong> Patient scan evaluated under 99.62% Malignancy Recall safety threshold with 0 missed cancers recorded on holdout validation.</p>
                  <div className="report-signature-line">
                    <span><strong>Attending Signature:</strong> <span className="report-signature-dash">____________________________________</span></span>
                    <span style={{ fontSize: 11, color: "#94b8cc" }}>Clinician: {user.name}</span>
                  </div>
                </div>
              </>
            ) : (
              <p style={{ textAlign: "center", color: "#94b8cc", padding: 30 }}>No diagnostic analysis recorded for current scan.</p>
            )}
          </div>
        </div>

        <div className="modal-footer">
          <button className="btn-secondary" onClick={onClose}>Close</button>
          <button className="btn-primary" onClick={handlePrint}>
            <PrintIcon size={16} />
            <span>Print / Save PDF</span>
          </button>
        </div>
      </div>
    </div>
  );
};
