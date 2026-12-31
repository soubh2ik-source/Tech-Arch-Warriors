"use client";

import React, { useState } from "react";
import { NetworkIcon, ScanIcon, ChevronRightIcon, SlidersIcon, LayersIcon, ChartIcon, ContrastIcon } from "@/components/Icons";

export const ArchitectureView: React.FC = () => {
  const [densenet, setDensenet] = useState(60);
  const [effnet, setEffnet] = useState(30);
  const [xception, setXception] = useState(10);

  return (
    <div className="benchmark-layout">
      {/* Visual Pipeline Flow */}
      <div className="arch-diagram-card">
        <div className="panel-header">
          <span className="panel-title">
            <NetworkIcon size={16} />
            <span>How PulmoAI Checks a Scan</span>
          </span>
          <span style={{ fontFamily: "var(--font-mono)", fontSize: 11, color: "var(--accent-cyan)" }}>
            Earlier 350×350 pixel setup
          </span>
        </div>

        <div className="pipeline-flow">
          <div className="pipeline-node">
            <span className="pipeline-node-title">
              <ScanIcon size={16} />
              <span>1. Chest CT picture</span>
            </span>
            <span className="pipeline-node-sub">
              The uploaded image is resized to 350×350 pixels so small spots and hazy patches stay clear.
            </span>
          </div>

          <div className="pipeline-arrow"><ChevronRightIcon size={20} /></div>

          <div className="pipeline-node">
            <span className="pipeline-node-title">
              <SlidersIcon size={16} />
              <span>2. Five quick copies</span>
            </span>
            <span className="pipeline-node-sub">
              The tool makes 5 copies with small changes: original, mirror flip, slight zoom, brighter contrast, and softer contrast.
            </span>
          </div>

          <div className="pipeline-arrow"><ChevronRightIcon size={20} /></div>

          <div className="pipeline-node" style={{ borderColor: "var(--accent-cyan)", background: "rgba(56, 189, 248, 0.05)" }}>
            <span className="pipeline-node-title" style={{ color: "var(--accent-cyan)" }}>
              <LayersIcon size={16} />
              <span>3. Three helper models</span>
            </span>
            <span className="pipeline-node-sub">
              &bull; <strong>Model 1 (60%)</strong>: Faint gray details<br/>
              &bull; <strong>Model 2 (30%)</strong>: Different spot sizes<br/>
              &bull; <strong>Model 3 (10%)</strong>: Fine spot edges
            </span>
          </div>

          <div className="pipeline-arrow"><ChevronRightIcon size={20} /></div>

          <div className="pipeline-node">
            <span className="pipeline-node-title">
              <ChartIcon size={16} />
              <span>4. Combined answer</span>
            </span>
            <span className="pipeline-node-sub">
              All scores are combined. In the earlier 315-scan test, it got 90.16% right with 0 cancers called normal.
            </span>
          </div>
        </div>
      </div>

      {/* Interactive Weight Sandbox */}
      <div className="studio-panel">
        <div className="panel-header">
          <span className="panel-title">
            <SlidersIcon size={16} />
            <span>Try Changing Each Model&apos;s Vote</span>
          </span>
          <span style={{ fontFamily: "var(--font-mono)", fontSize: 11, color: "var(--text-muted)" }}>
            Mix: {densenet}% + {effnet}% + {xception}%
          </span>
        </div>

        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))", gap: 20, padding: "12px 0" }}>
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12 }}>
              <span style={{ fontWeight: 600 }}>Model 1 share (faint gray tones)</span>
              <span className="mono-cell">{densenet}%</span>
            </div>
            <input 
              type="range" 
              min={10} 
              max={80} 
              value={densenet} 
              aria-label="Model 1 vote share"
              onChange={(e) => setDensenet(Number(e.target.value))} 
              style={{ accentColor: "var(--adeno-color)" }} 
            />
            <span style={{ fontSize: 11, color: "var(--text-muted)" }}>
              Helps spot soft tissue changes and fine edges.
            </span>
          </div>

          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12 }}>
              <span style={{ fontWeight: 600 }}>Model 2 share (mixed sizes)</span>
              <span className="mono-cell">{effnet}%</span>
            </div>
            <input 
              type="range" 
              min={10} 
              max={80} 
              value={effnet} 
              aria-label="Model 2 vote share"
              onChange={(e) => setEffnet(Number(e.target.value))} 
              style={{ accentColor: "var(--squamous-color)" }} 
            />
            <span style={{ fontSize: 11, color: "var(--text-muted)" }}>
              Looks at small and large areas across the lung.
            </span>
          </div>

          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12 }}>
              <span style={{ fontWeight: 600 }}>Model 3 share (outer edges)</span>
              <span className="mono-cell">{xception}%</span>
            </div>
            <input 
              type="range" 
              min={5} 
              max={50} 
              value={xception} 
              aria-label="Model 3 vote share"
              onChange={(e) => setXception(Number(e.target.value))} 
              style={{ accentColor: "var(--large-cell-color)" }} 
            />
            <span style={{ fontSize: 11, color: "var(--text-muted)" }}>
              Focuses on uneven outlines around lung spots.
            </span>
          </div>
        </div>

        <details data-technical-details className="tech-details-box">
          <summary>Technical details</summary>
          <p style={{ margin: "6px 0 0 0", fontFamily: "var(--font-mono)", fontSize: 12, color: "var(--accent-cyan)", wordBreak: "break-all" }}>
            P_final = ({(densenet/100).toFixed(2)} &times; P_dense) + ({(effnet/100).toFixed(2)} &times; P_eff) + ({(xception/100).toFixed(2)} &times; P_xc)
          </p>
        </details>
      </div>

      {/* Contrast & Multi-copy explanations */}
      <div className="arch-dual-grid">
        <div className="studio-panel">
          <div className="panel-header">
            <span className="panel-title">
              <ContrastIcon size={16} />
              <span>Making Faint Spots Easier to See</span>
            </span>
          </div>
          <p style={{ fontSize: 12, color: "var(--text-secondary)", lineHeight: 1.6 }}>
            Saved CT pictures sometimes wash out light gray details. PulmoAI boosts local contrast so faint hazy spots and uneven borders stand out better.
          </p>
          <ul style={{ fontSize: 12, color: "var(--text-muted)", paddingLeft: 18, lineHeight: 1.6 }}>
            <li>Helps reveal hazy lung patches seen in adenocarcinoma.</li>
            <li>Makes rough spot borders easier to compare.</li>
          </ul>
          <details data-technical-details className="tech-details-box" style={{ marginTop: 8 }}>
            <summary>Technical details</summary>
            <p style={{ margin: "4px 0 0 0", fontSize: 11.5, color: "var(--text-secondary)" }}>
              LAB color-space conversion with CLAHE (clip limit 2.0, 8×8 tile grid) on luminance before DenseNet121.
            </p>
          </details>
        </div>

        <div className="studio-panel">
          <div className="panel-header">
            <span className="panel-title">
              <SlidersIcon size={16} />
              <span>Why Check Five Copies?</span>
            </span>
          </div>
          <p style={{ fontSize: 12, color: "var(--text-secondary)", lineHeight: 1.6 }}>
            Each scan is checked five ways so one odd camera angle or brightness setting does not steer the result:
          </p>
          <ul style={{ fontSize: 12, color: "var(--text-muted)", paddingLeft: 18, lineHeight: 1.6 }}>
            <li><strong>Original</strong>: the scan as uploaded.</li>
            <li><strong>Mirror flip</strong>: left and right swapped.</li>
            <li><strong>5% zoom</strong>: closer look at the center of the chest.</li>
            <li><strong>Higher contrast (+15%)</strong>: highlights denser bright areas.</li>
            <li><strong>Lower contrast (-15%)</strong>: reveals faint outer patches.</li>
          </ul>
          <details data-technical-details className="tech-details-box" style={{ marginTop: 8 }}>
            <summary>Technical details</summary>
            <p style={{ margin: "4px 0 0 0", fontSize: 11.5, color: "var(--text-secondary)" }}>
              5-view Test-Time Augmentation (TTA). Legacy page describes DenseNet121 (60%) + EfficientNetV2-S (30%) + Xception (10%). Active V2 backend runs ConvNeXt-Tiny (40%) + Swin-Tiny (40%) + DINOv2-Small (20%).
            </p>
          </details>
        </div>
      </div>
    </div>
  );
};
