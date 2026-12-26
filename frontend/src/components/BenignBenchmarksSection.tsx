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
          Benign Class Check (Experimental &bull; Single Hospital)
        </h3>
        <span style={{ background: "#051a15", color: gate.passed ? "#02ffe0" : "#fbbf24", border: `1.5px solid ${gate.passed ? "rgba(2,255,224,0.4)" : "rgba(245,158,11,0.55)"}`, borderRadius: "9999px", padding: "5px 14px", fontSize: "12px", fontWeight: 800 }}>
          Auto gate: {gate.auto_resolved_mode.toUpperCase()}
        </span>
      </div>

      <p style={{ margin: "0 0 12px 0", fontSize: "12.5px", color: "#051a15", fontWeight: 600, lineHeight: 1.45 }}>
        Auxiliary <code>head_iqoth</code> scores (<code>40/40/20</code> weights, threshold <strong>{benignData.threshold.toFixed(2)}</strong>) evaluated on held-out <strong>{ev.source}</strong>:
        {" "}<strong>{ev.val_benign_patients} benign patients ({ev.val_benign_slices} slices) in VAL</strong> and{" "}
        <strong>{ev.test_benign_patients} benign patients ({ev.test_benign_slices} slices) in TEST</strong> (one hospital only; train had {ev.train_benign_patients} patients / {ev.train_benign_slices} slices).
      </p>

      <div className="benign-bench-grid">
        <div className="benign-bench-tile">
          <span className="benign-bench-k">Benign OvR AUC (TEST)</span>
          <span className="benign-bench-v">{ts.benign_ovr_auc !== null ? ts.benign_ovr_auc.toFixed(3) : "n/a"}</span>
          <span className="benign-bench-sub">Macro F1: {ts.macro_f1.toFixed(3)} ({ts.benign_patients} benign pts)</span>
        </div>
        <div className="benign-bench-tile">
          <span className="benign-bench-k">Benign Recall (TEST)</span>
          <span className="benign-bench-v">{pct(tr.iqoth_benign_recall_slices.rate)}</span>
          <span className="benign-bench-sub">{tr.iqoth_benign_recall_slices.flagged}/{tr.iqoth_benign_recall_slices.total} slices ({tr.iqoth_benign_recall_patients.flagged_patients}/{tr.iqoth_benign_recall_patients.total_patients} pts)</span>
        </div>
        <div className="benign-bench-tile">
          <span className="benign-bench-k">Malignant &rarr; Benign (TEST)</span>
          <span className="benign-bench-v" style={{ color: (tr.iqoth_malignant_flagged_benign_slices.rate ?? 1) <= 0.05 ? "#34d399" : "#fbbf24" }}>
            {pct(tr.iqoth_malignant_flagged_benign_slices.rate)}
          </span>
          <span className="benign-bench-sub">
            {tr.iqoth_malignant_flagged_benign_slices.flagged}/{tr.iqoth_malignant_flagged_benign_slices.total} TEST &bull; {vr.iqoth_malignant_flagged_benign_slices.flagged}/{vr.iqoth_malignant_flagged_benign_slices.total} VAL
          </span>
        </div>
        <div className="benign-bench-tile">
          <span className="benign-bench-k">Other-Domain chest_ct &rarr; Benign</span>
          <span className="benign-bench-v" style={{ color: (tr.chest_ct_all_flagged_benign.rate ?? 1) <= 0.05 ? "#34d399" : "#fbbf24" }}>
            {pct(tr.chest_ct_all_flagged_benign.rate)}
          </span>
          <span className="benign-bench-sub">{tr.chest_ct_all_flagged_benign.flagged}/{tr.chest_ct_all_flagged_benign.total} held-out TEST slices</span>
        </div>
      </div>

      <p style={{ margin: "12px 0 0 0", fontSize: "12px", color: "#051a15", fontWeight: 600, lineHeight: 1.45 }}>
        Dangerous errors (TEST Normal &rarr; Benign): {tr.iqoth_normal_flagged_benign_slices.flagged}/{tr.iqoth_normal_flagged_benign_slices.total} ({pct(tr.iqoth_normal_flagged_benign_slices.rate)}).{" "}
        On held-out benign TEST slices ({mainAudit.benign_slices} slices, {mainAudit.benign_patients} pts), the <strong>main 4-class pipeline</strong> called{" "}
        {Object.entries(mainAudit.main_4class_predictions).map(([k, v]) => `${k}: ${v}`).join(", ")}.{" "}
        {gate.failed_conditions.length > 0 && (
          <>Auto gate failed: {gate.failed_conditions.join("; ")}.</>
        )}
      </p>
    </div>
  );
};
