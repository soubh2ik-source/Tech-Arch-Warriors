"use client";

import React, { useEffect, useState } from "react";
import { SeriesSliceResult, ViewportState } from "@/types/medical";
import { LungIcon } from "@/components/Icons";

interface SliceSliderViewerProps {
  slices: SeriesSliceResult[];
  activeIndex: number;
  onChangeIndex: (idx: number) => void;
  peakSliceIndex: number;
  viewport: ViewportState;
  getViewportFilter: () => string;
}

export const SliceSliderViewer: React.FC<SliceSliderViewerProps> = ({
  slices,
  activeIndex,
  onChangeIndex,
  peakSliceIndex,
  viewport,
  getViewportFilter,
}) => {
  const [isPlaying, setIsPlaying] = useState(false);
  const total = slices.length;
  const clampedIdx = Math.max(0, Math.min(total - 1, activeIndex));
  const current = slices[clampedIdx];

  useEffect(() => {
    if (!isPlaying || total <= 1) return;
    const timer = window.setInterval(() => {
      onChangeIndex((clampedIdx + 1) % total);
    }, 200); // 5 fps cine loop
    return () => window.clearInterval(timer);
  }, [isPlaying, total, clampedIdx, onChangeIndex]);

  const handleKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (total <= 1) return;
    if (e.key === "ArrowLeft") {
      e.preventDefault();
      setIsPlaying(false);
      onChangeIndex(Math.max(0, clampedIdx - 1));
    } else if (e.key === "ArrowRight") {
      e.preventDefault();
      setIsPlaying(false);
      onChangeIndex(Math.min(total - 1, clampedIdx + 1));
    } else if (e.key === " ") {
      e.preventDefault();
      setIsPlaying((p) => !p);
    }
  };

  if (!current) return null;

  const isRejected = current.status === "rejected";
  const isPeak = current.slice_index === peakSliceIndex;
  const zText = current.z_position !== null && current.z_position !== undefined
    ? `z ${current.z_position.toFixed(1)} mm`
    : current.slice_location !== null && current.slice_location !== undefined
      ? `Loc ${current.slice_location.toFixed(1)}`
      : null;

  return (
    <div
      className="series-slider-root"
      tabIndex={0}
      onKeyDown={handleKeyDown}
      aria-label="Multi-slice CT viewer. Use Left and Right arrow keys to step slices or Space to play."
    >
      <div className="ct-viewport-stage">
        {current.thumbnail_b64 ? (
          <div
            className="ct-viewport-scaler"
            style={{ transform: `scale(${viewport.zoom}) translate(${viewport.panX}px, ${viewport.panY}px)` }}
          >
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={current.thumbnail_b64}
              alt={`CT slice ${clampedIdx + 1} of ${total}: ${current.filename}`}
              className="ct-viewport-img"
              style={{ filter: getViewportFilter() }}
            />
          </div>
        ) : (
          <div className="ct-stage-placeholder">
            <LungIcon size={40} />
            <p>Preview unavailable for this slice</p>
          </div>
        )}

        {viewport.showCrosshairs && (
          <div className="crosshairs-overlay">
            <div className="crosshair-h" />
            <div className="crosshair-v" />
            <div className="crosshair-circle" />
          </div>
        )}

        <div className="ct-viewport-telemetry">
          <span>
            Slice {clampedIdx + 1} / {total}
            {isPeak ? " • PEAK" : ""}
          </span>
          <span>
            {[zText, current.instance_number !== null && current.instance_number !== undefined ? `#${current.instance_number}` : null]
              .filter(Boolean)
              .join(" • ") || current.filename}
          </span>
        </div>

        <div className="series-slice-chip-bar">
          {isRejected ? (
            <span className="series-chip is-rejected">
              Rejected • {current.rejection_code || "OOD"}
            </span>
          ) : (
            <>
              <span className={`series-chip ${current.predicted_class?.includes("Normal") ? "is-normal" : "is-malig"}`}>
                {current.predicted_class} ({((current.confidence ?? 0) * 100).toFixed(1)}%)
              </span>
              {typeof current.gatekeeper_cosine === "number" && (
                <span className="series-chip is-meta">
                  Gate cos {current.gatekeeper_cosine.toFixed(3)}
                </span>
              )}
            </>
          )}
        </div>

        {isRejected && (
          <div className="gatekeeper-exception-overlay">
            <div className="gatekeeper-exception-card">
              <div className="gatekeeper-badge-row">
                <span className="gatekeeper-badge">
                  <span>GATEKEEPER • {current.rejection_code || "REJECTED"}</span>
                </span>
                <span className="gatekeeper-tag">Excluded from patient score</span>
              </div>
              <h4 className="gatekeeper-title">Slice {clampedIdx + 1} Rejected</h4>
              <p className="gatekeeper-desc">
                {current.rejection_reason || "This slice did not pass axial chest CT checks."}
              </p>
            </div>
          </div>
        )}
      </div>

      {/* Slider Controls */}
      <div className="series-controls-bar">
        <div className="series-step-btns">
          <button
            type="button"
            className="tool-vector-btn"
            aria-label="Previous slice"
            disabled={clampedIdx <= 0}
            onClick={() => {
              setIsPlaying(false);
              onChangeIndex(Math.max(0, clampedIdx - 1));
            }}
          >
            &lsaquo;
          </button>
          <button
            type="button"
            className={`tool-vector-btn series-play-btn ${isPlaying ? "active" : ""}`}
            aria-label={isPlaying ? "Pause cine playback" : "Play cine loop"}
            aria-pressed={isPlaying}
            disabled={total <= 1}
            onClick={() => setIsPlaying((p) => !p)}
          >
            {isPlaying ? "Pause" : "Play"}
          </button>
          <button
            type="button"
            className="tool-vector-btn"
            aria-label="Next slice"
            disabled={clampedIdx >= total - 1}
            onClick={() => {
              setIsPlaying(false);
              onChangeIndex(Math.min(total - 1, clampedIdx + 1));
            }}
          >
            &rsaquo;
          </button>
        </div>

        <div className="series-range-wrap">
          <input
            type="range"
            min={0}
            max={Math.max(0, total - 1)}
            step={1}
            value={clampedIdx}
            aria-label={`Select CT slice (${clampedIdx + 1} of ${total})`}
            className="series-range-input"
            onChange={(e) => {
              setIsPlaying(false);
              onChangeIndex(Number(e.target.value));
            }}
          />
          {total > 1 && (
            <div className="series-tick-track" aria-hidden="true">
              {slices.map((s, i) => {
                const leftPct = (i / (total - 1)) * 100;
                if (s.status === "rejected") {
                  return <span key={s.slice_index} className="series-tick is-rejected" style={{ left: `${leftPct}%` }} />;
                }
                if (s.slice_index === peakSliceIndex) {
                  return <span key={s.slice_index} className="series-tick is-peak" style={{ left: `${leftPct}%` }} />;
                }
                return null;
              })}
            </div>
          )}
        </div>

        <span className="series-idx-readout">
          {clampedIdx + 1}/{total}
        </span>
      </div>
    </div>
  );
};
