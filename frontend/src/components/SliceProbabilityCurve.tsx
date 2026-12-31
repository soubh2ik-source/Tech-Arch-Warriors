"use client";

import React, { useState, useRef } from "react";
import { DiagnosticClass, SeriesSliceResult } from "@/types/medical";

interface SliceProbabilityCurveProps {
  slices: SeriesSliceResult[];
  activeIndex: number;
  onSelectIndex: (idx: number) => void;
  peakSliceIndex: number;
  maligThreshold?: number;
  compact?: boolean;
}

const SUBTYPE_SERIES: Array<{ key: DiagnosticClass; label: string; color: string }> = [
  { key: "Adenocarcinoma", label: "Adeno", color: "#38bdf8" },
  { key: "Squamous Cell Carcinoma", label: "Squamous", color: "#f97316" },
  { key: "Large Cell Carcinoma", label: "Large Cell", color: "#a78bfa" },
  { key: "Normal (Healthy Lung)", label: "Normal", color: "#34d399" },
];

export const SliceProbabilityCurve: React.FC<SliceProbabilityCurveProps> = ({
  slices,
  activeIndex,
  onSelectIndex,
  peakSliceIndex,
  maligThreshold = 0.5,
  compact = false,
}) => {
  const [visibleSubtypes, setVisibleSubtypes] = useState<Record<string, boolean>>({});
  const svgRef = useRef<SVGSVGElement | null>(null);
  const draggingRef = useRef(false);

  if (!slices || slices.length === 0) return null;

  const W = 720;
  const H = compact ? 150 : 210;
  const padL = 44;
  const padR = 18;
  const padT = 18;
  const padB = 30;
  const pw = W - padL - padR;
  const ph = H - padT - padB;
  const n = slices.length;
  const sx = (i: number) => (n <= 1 ? padL + pw / 2 : padL + (i / (n - 1)) * pw);
  const sy = (p: number) => padT + (1 - Math.max(0, Math.min(1, p))) * ph;

  const pickIndexFromClientX = (clientX: number) => {
    const svg = svgRef.current;
    if (!svg || n <= 1) return;
    const rect = svg.getBoundingClientRect();
    const relX = ((clientX - rect.left) / rect.width) * W;
    const frac = Math.max(0, Math.min(1, (relX - padL) / pw));
    onSelectIndex(Math.round(frac * (n - 1)));
  };

  const buildPath = (getter: (s: SeriesSliceResult) => number | undefined) => {
    let d = "";
    let penDown = false;
    slices.forEach((s, i) => {
      const val = s.status === "valid" ? getter(s) : undefined;
      if (val === undefined || val === null) {
        penDown = false;
        return;
      }
      d += `${penDown ? " L" : "M"} ${sx(i).toFixed(1)} ${sy(val).toFixed(1)}`;
      penDown = true;
    });
    return d.trim();
  };

  const malPath = buildPath((s) => s.malignancy_prob);
  const peakPos = slices.findIndex((s) => s.slice_index === peakSliceIndex);
  const peakSlice = peakPos >= 0 ? slices[peakPos] : null;
  const clampedActive = Math.max(0, Math.min(n - 1, activeIndex));

  const toggleSubtype = (k: string) => {
    setVisibleSubtypes((prev) => ({ ...prev, [k]: !prev[k] }));
  };

  return (
    <div className="clean-card series-curve-card">
      <div className="series-curve-head">
        <div>
          <h3 className="card-heading-text" style={{ margin: 0, fontSize: compact ? "14px" : "16px" }}>
            Per-Slice Probability Curve
          </h3>
          {!compact && (
            <p className="series-curve-sub">
              Click or drag along the chart to jump directly to any slice. Peak slice marked with diamond pin.
            </p>
          )}
        </div>
        {!compact && (
          <div className="series-curve-toggles" role="group" aria-label="Optional class curves">
            {SUBTYPE_SERIES.map((st) => (
              <button
                key={st.key}
                type="button"
                className={`series-curve-toggle ${visibleSubtypes[st.key] ? "is-on" : ""}`}
                aria-pressed={Boolean(visibleSubtypes[st.key])}
                onClick={() => toggleSubtype(st.key)}
              >
                <span className="series-curve-dot" style={{ background: st.color }} />
                {st.label}
              </button>
            ))}
          </div>
        )}
      </div>

      <svg
        ref={svgRef}
        viewBox={`0 0 ${W} ${H}`}
        width="100%"
        className="series-curve-svg"
        role="img"
        aria-label={`Per-slice malignancy probability curve across ${n} slices. Active slice ${clampedActive + 1}.`}
        onPointerDown={(e) => {
          draggingRef.current = true;
          pickIndexFromClientX(e.clientX);
        }}
        onPointerMove={(e) => {
          if (draggingRef.current) pickIndexFromClientX(e.clientX);
        }}
        onPointerUp={() => {
          draggingRef.current = false;
        }}
        onPointerLeave={() => {
          draggingRef.current = false;
        }}
      >
        {/* Y Grid */}
        {[0, 0.25, 0.5, 0.75, 1].map((v) => (
          <g key={v}>
            <line
              x1={padL}
              y1={sy(v)}
              x2={W - padR}
              y2={sy(v)}
              stroke={v === maligThreshold ? "#f59e0b" : "#1e3a52"}
              strokeWidth={v === maligThreshold ? "1.3" : "1"}
              strokeDasharray={v === maligThreshold ? "5 4" : undefined}
            />
            <text x={padL - 7} y={sy(v) + 3} textAnchor="end" fill="#94b8cc" fontSize="10">
              {Math.round(v * 100)}%
            </text>
          </g>
        ))}

        {/* Optional subtype lines */}
        {SUBTYPE_SERIES.map((st) => {
          if (!visibleSubtypes[st.key]) return null;
          const p = buildPath((s) => s.probabilities?.[st.key]);
          if (!p) return null;
          return (
            <path key={st.key} d={p} fill="none" stroke={st.color} strokeWidth="1.6" strokeOpacity="0.85" />
          );
        })}

        {/* Primary Malignancy Probability Curve */}
        {malPath && <path d={malPath} fill="none" stroke="#02ffe0" strokeWidth="2.4" />}

        {/* Valid slice points */}
        {slices.map((s, i) =>
          s.status === "valid" && typeof s.malignancy_prob === "number" ? (
            <circle
              key={`pt-${s.slice_index}`}
              cx={sx(i)}
              cy={sy(s.malignancy_prob)}
              r={i === clampedActive ? 5 : 2.8}
              fill={i === clampedActive ? "#ffffff" : "#02ffe0"}
              stroke="#051a15"
              strokeWidth="1"
            />
          ) : (
            <rect
              key={`rj-${s.slice_index}`}
              x={sx(i) - 2.5}
              y={H - padB - 4}
              width="5"
              height="8"
              fill="#f87171"
              rx="1"
            />
          )
        )}

        {/* Active slice vertical cursor */}
        <line
          x1={sx(clampedActive)}
          y1={padT}
          x2={sx(clampedActive)}
          y2={H - padB}
          stroke="#ffffff"
          strokeWidth="1.2"
          strokeDasharray="3 3"
          strokeOpacity="0.75"
        />

        {/* Peak slice diamond marker */}
        {peakSlice && peakSlice.status === "valid" && typeof peakSlice.malignancy_prob === "number" && (
          <g transform={`translate(${sx(peakPos)}, ${sy(peakSlice.malignancy_prob)})`}>
            <polygon points="0,-7 7,0 0,7 -7,0" fill="#fbbf24" stroke="#051a15" strokeWidth="1.2" />
          </g>
        )}

        {/* X axis label */}
        <text x={padL} y={H - 8} fill="#94b8cc" fontSize="10">Slice 1</text>
        <text x={padL + pw / 2} y={H - 8} textAnchor="middle" fill="#cbd5e1" fontSize="10">
          Ordered slices ({n}) &bull; dashed amber = {Math.round(maligThreshold * 100)}% threshold
        </text>
        <text x={W - padR} y={H - 8} textAnchor="end" fill="#94b8cc" fontSize="10">Slice {n}</text>
      </svg>
    </div>
  );
};
