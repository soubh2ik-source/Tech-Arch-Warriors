"use client";

import React from "react";
import benignData from "@/data/benign_check_public.json";

export const BenignBenchmarksSection: React.FC = () => {
  const ev = benignData.evidence;
  const ts = benignData.test_slice;
  const tr = benignData.test_rates;
  const vr = benignData.val_rates;
  const gate = benignData.gate;
  const mainAudit = benignData.main_pipeline_on_benign_test;

  const pct = (v: number | null | undefined) => (typeof v === "number" ? `${(v * 100).toFixed(1)}%` : "n/a");

  return (
    <div id="benign-class" className="benchmark-card-box">
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "10px", marginBottom: "14px" }}>
        <h3 style={{ fontSize: "19px", fontWeight: 850, color: "#000000", margin: 0 }}>
          Non-Cancer Spot Check (Trial &bull; Kept Turned Off)
        </h3>
        <span style={{ background: "#051a15", color: gate.passed ? "#02ffe0" : "#fbbf24", border: `1.5px solid ${gate.passed ? "rgba(2,255,224,0.4)" : "rgba(245,158,11,0.55)"}`, borderRadius: "9999px", padding: "5px 14px", fontSize: "12px", fontWeight: 800 }}>
          Default status: {gate.auto_resolved_mode.toUpperCase()}
        </span>
      </div>

      <p style={{ margin: "0 0 12px 0", fontSize: "12.5px", color: "#051a15", fontWeight: 600, lineHeight: 1.45 }}>
        <strong>What this means:</strong> We tested an extra check for non-cancer lung spots on unseen scans from one hospital. Only{" "}
        <strong>{ev.val_benign_patients} patients ({ev.val_benign_slices} scans)</strong> were in the tuning set and{" "}
        <strong>{ev.test_benign_patients} patients ({ev.test_benign_slices} scans)</strong> were in the final test (training had {ev.train_benign_patients} patients / {ev.train_benign_slices} scans). It did not pass our safety rule, so it stays turned off.
      </p>

      <div className="benign-bench-grid">
        <div className="benign-bench-tile">
          <span className="benign-bench-k">Sorting score (0.5 = coin flip)</span>
          <span className="benign-bench-v">{ts.benign_ovr_auc !== null ? ts.benign_ovr_auc.toFixed(3) : "n/a"}</span>
          <span className="benign-bench-sub">Needed 0.75 or higher ({ts.benign_patients} patients)</span>
        </div>
        <div className="benign-bench-tile">
          <span className="benign-bench-k">Non-cancer spots found</span>
          <span className="benign-bench-v">{pct(tr.iqoth_benign_recall_slices.rate)}</span>
          <span className="benign-bench-sub">{tr.iqoth_benign_recall_slices.flagged} of {tr.iqoth_benign_recall_slices.total} scans ({tr.iqoth_benign_recall_patients.flagged_patients}/{tr.iqoth_benign_recall_patients.total_patients} patients)</span>
        </div>
        <div className="benign-bench-tile">
          <span className="benign-bench-k">Cancer marked non-cancer</span>
          <span className="benign-bench-v" style={{ color: (tr.iqoth_malignant_flagged_benign_slices.rate ?? 1) <= 0.05 ? "#34d399" : "#fbbf24" }}>
            {pct(tr.iqoth_malignant_flagged_benign_slices.rate)}
          </span>
          <span className="benign-bench-sub">
            {tr.iqoth_malignant_flagged_benign_slices.flagged}/{tr.iqoth_malignant_flagged_benign_slices.total} test &bull; {vr.iqoth_malignant_flagged_benign_slices.flagged}/{vr.iqoth_malignant_flagged_benign_slices.total} tuning
          </span>
        </div>
        <div className="benign-bench-tile">
          <span className="benign-bench-k">Other hospital scans flagged</span>
          <span className="benign-bench-v" style={{ color: (tr.chest_ct_all_flagged_benign.rate ?? 1) <= 0.05 ? "#34d399" : "#fbbf24" }}>
            {pct(tr.chest_ct_all_flagged_benign.rate)}
          </span>
          <span className="benign-bench-sub">{tr.chest_ct_all_flagged_benign.flagged} of {tr.chest_ct_all_flagged_benign.total} unseen scans</span>
        </div>
      </div>

      <p style={{ margin: "12px 0 0 0", fontSize: "12px", color: "#051a15", fontWeight: 600, lineHeight: 1.45 }}>
        Healthy scans wrongly flagged as non-cancer spots: {tr.iqoth_normal_flagged_benign_slices.flagged} of {tr.iqoth_normal_flagged_benign_slices.total} ({pct(tr.iqoth_normal_flagged_benign_slices.rate)}).{" "}
        On those {mainAudit.benign_slices} non-cancer spot scans ({mainAudit.benign_patients} patients), the <strong>main tool</strong> predicted{" "}
        {Object.entries(mainAudit.main_4class_predictions).map(([k, v]) => `${k}: ${v}`).join(", ")}.
      </p>

      <details data-technical-details className="tech-details-box" style={{ marginTop: 10 }}>
        <summary>Technical details</summary>
        <p style={{ margin: "6px 0 0 0", fontSize: 12, color: "#051a15", fontWeight: 600, lineHeight: 1.45 }}>
          Auxiliary <code>head_iqoth</code> scores (40/40/20 weights, threshold {benignData.threshold.toFixed(2)}), source {ev.source}. Slice-level Benign OvR AUC: {ts.benign_ovr_auc !== null ? ts.benign_ovr_auc.toFixed(4) : "n/a"}, Macro F1: {ts.macro_f1.toFixed(4)}.{" "}
          {gate.failed_conditions.length > 0 && (
            <>Failed rule: {gate.failed_conditions.join("; ")}.</>
          )}
        </p>
      </details>
    </div>
  );
};
