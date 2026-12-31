"use client";

import React from "react";
import { DocumentIcon, ScanIcon, ShieldCheckIcon } from "@/components/Icons";

export const PathologyView: React.FC = () => {
  return (
    <div className="benchmark-layout">
      {/* Overview */}
      <div className="studio-panel">
        <div className="panel-header">
          <span className="panel-title">
            <DocumentIcon size={16} />
            <span>Why Telling Cancer Types Apart Matters</span>
          </span>
        </div>
        <p style={{ fontSize: 13, color: "var(--text-secondary)", lineHeight: 1.6 }}>
          Lung cancer causes about 1.8 million deaths each year worldwide. Many simple tools only answer &quot;cancer or not.&quot; PulmoAI sorts chest CT scans into four groups to support further medical review. A doctor and tissue test (biopsy) are always needed to confirm the type.
        </p>
      </div>

      {/* 4 Lung Group Cards */}
      <div className="pathology-cards-grid">
        {/* Adenocarcinoma */}
        <div className="studio-panel" style={{ borderLeft: "3px solid var(--adeno-color)" }}>
          <div className="panel-header">
            <span className="panel-title" style={{ color: "var(--adeno-color)" }}>
              <ScanIcon size={16} />
              <span>Adenocarcinoma</span>
            </span>
            <span className="mono-cell" style={{ fontSize: 11, color: "var(--text-muted)" }}>Outer lung type</span>
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: 8, fontSize: 12, color: "var(--text-secondary)" }}>
            <p><strong>What it is:</strong> A common lung cancer that starts near the outer edges of the lungs (about 40% of lung cancers).</p>
            <p><strong>On a CT scan:</strong> Often looks like a faint hazy patch with uneven edges.</p>
            <p><strong>Next steps:</strong> Doctors decide which follow-up scans, lab checks, or treatments fit best.</p>
          </div>
        </div>

        {/* Squamous Cell */}
        <div className="studio-panel" style={{ borderLeft: "3px solid var(--squamous-color)" }}>
          <div className="panel-header">
            <span className="panel-title" style={{ color: "var(--squamous-color)" }}>
              <ScanIcon size={16} />
              <span>Squamous Cell Carcinoma</span>
            </span>
            <span className="mono-cell" style={{ fontSize: 11, color: "var(--text-muted)" }}>Airway type</span>
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: 8, fontSize: 12, color: "var(--text-secondary)" }}>
            <p><strong>What it is:</strong> A lung cancer that starts in the lining of larger breathing tubes. It is strongly linked to smoking.</p>
            <p><strong>On a CT scan:</strong> Often appears near the center chest airways and can narrow air flow.</p>
            <p><strong>Next steps:</strong> Doctors decide if an airway check, surgery, or other care is needed.</p>
          </div>
        </div>

        {/* Large Cell */}
        <div className="studio-panel" style={{ borderLeft: "3px solid var(--large-cell-color)" }}>
          <div className="panel-header">
            <span className="panel-title" style={{ color: "var(--large-cell-color)" }}>
              <ScanIcon size={16} />
              <span>Large Cell Carcinoma</span>
            </span>
            <span className="mono-cell" style={{ fontSize: 11, color: "var(--text-muted)" }}>Fast-growing type</span>
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: 8, fontSize: 12, color: "var(--text-secondary)" }}>
            <p><strong>What it is:</strong> A fast-growing cancer that does not look like the other two main types under a microscope.</p>
            <p><strong>On a CT scan:</strong> Often shows as a large lump with a darker center.</p>
            <p><strong>Next steps:</strong> A cancer care team reviews the scan promptly to plan care.</p>
          </div>
        </div>

        {/* Normal Lung */}
        <div className="studio-panel" style={{ borderLeft: "3px solid var(--normal-color)" }}>
          <div className="panel-header">
            <span className="panel-title" style={{ color: "var(--normal-color)" }}>
              <ShieldCheckIcon size={16} />
              <span>Normal (Healthy Lung)</span>
            </span>
            <span className="mono-cell" style={{ fontSize: 11, color: "var(--text-muted)" }}>No cancer seen</span>
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: 8, fontSize: 12, color: "var(--text-secondary)" }}>
            <p><strong>What it is:</strong> Lungs with no unusual spots seen in this scan picture.</p>
            <p><strong>On a CT scan:</strong> Both lungs look open with normal lines and sharp edges.</p>
            <p><strong>Past test result:</strong> In the earlier 315-scan test, healthy scans scored 100.00% precision. A doctor must still review every scan.</p>
          </div>
        </div>
      </div>

      {/* Safety Note */}
      <div className="studio-panel" style={{ background: "rgba(16, 185, 129, 0.05)", borderColor: "rgba(16, 185, 129, 0.2)" }}>
        <div className="panel-header">
          <span className="panel-title" style={{ color: "var(--normal-color)" }}>
            <ShieldCheckIcon size={16} />
            <span>Why Missing Cancer Is the Biggest Risk</span>
          </span>
        </div>
        <p style={{ fontSize: 13, color: "var(--text-secondary)", lineHeight: 1.6 }}>
          The most serious mistake is calling a cancer scan &quot;Normal.&quot; In the earlier 315-scan test, PulmoAI caught <strong>99.62% of cancer scans (260 of 261)</strong> with <strong>0 cancers called normal</strong>. That past result does not guarantee future scans will never be missed. Always have a doctor check every scan.
        </p>
      </div>
    </div>
  );
};
