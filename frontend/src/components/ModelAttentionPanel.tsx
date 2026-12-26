"use client";

import React, { useEffect, useRef, useState, useCallback } from "react";
import {
  ActiveScan,
  ExplainMethod,
  ExplainPalette,
  ExplainResult,
  ExplainViewMode,
  PredictionResult,
} from "@/types/medical";
import { ExplainError, requestExplanation } from "@/lib/inferenceClient";

/**
 * 256-entry RGB lookup table matching Google's Turbo colormap polynomial
 * (Anton Mikhailov, 2019), matching OpenCV's COLORMAP_TURBO closely.
 */
function buildTurboLut(): Uint8ClampedArray {
  const lut = new Uint8ClampedArray(256 * 3);
  for (let i = 0; i < 256; i++) {
    const x = i / 255;
    const r = Math.min(1, Math.max(0, 0.13572138 + x * (4.6153926 + x * (-42.66032258 + x * (132.13108234 + x * (-152.94239396 + x * 59.28637943))))));
    const g = Math.min(1, Math.max(0, 0.09140261 + x * (2.19418839 + x * (4.84296658 + x * (-14.18503333 + x * (4.27729857 + x * 2.82956604))))));
    const b = Math.min(1, Math.max(0, 0.1066733 + x * (12.64194608 + x * (-60.58204836 + x * (110.36276771 + x * (-89.90310912 + x * 27.34824973))))));
    lut[i * 3] = Math.round(r * 255);
    lut[i * 3 + 1] = Math.round(g * 255);
    lut[i * 3 + 2] = Math.round(b * 255);
  }
  return lut;
}

const TURBO_LUT = buildTurboLut();

function HeatmapCanvasIcon({ size = 18 }: { size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <circle cx="12" cy="12" r="9" />
      <circle cx="12" cy="12" r="5" />
      <circle cx="12" cy="12" r="1.5" fill="currentColor" />
    </svg>
  );
}

function InfoOutlineIcon({ size = 14 }: { size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <circle cx="12" cy="12" r="10" />
      <line x1="12" y1="16" x2="12" y2="12" />
      <line x1="12" y1="8" x2="12.01" y2="8" />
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
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      style={{
        transform: open ? "rotate(180deg)" : "rotate(0deg)",
        transition: "transform 160ms ease",
      }}
    >
      <polyline points="6 9 12 15 18 9" />
    </svg>
  );
}

export interface ModelAttentionPanelProps {
  activeScan: ActiveScan | null;
  result: PredictionResult | null;
  explainResult: ExplainResult | null;
  setExplainResult: (val: ExplainResult | null) => void;
  visible: boolean;
}

export const ModelAttentionPanel: React.FC<ModelAttentionPanelProps> = ({
  activeScan,
  result,
  explainResult,
  setExplainResult,
  visible,
}) => {
  const [viewMode, setViewMode] = useState<ExplainViewMode>("overlay");
  const [opacity, setOpacity] = useState<number>(45);
  const [palette, setPalette] = useState<ExplainPalette>("turbo");
  const [target, setTarget] = useState<string>("auto");
  const [methodOverride, setMethodOverride] = useState<ExplainMethod | undefined>(undefined);
  const [advancedOpen, setAdvancedOpen] = useState<boolean>(false);
  const [tooltipOpen, setTooltipOpen] = useState<boolean>(false);
  const [retryToken, setRetryToken] = useState<number>(0);

  const [fetchState, setFetchState] = useState<{
    key: string;
    status: "ready" | "error" | "unavailable";
    errorMessage: string;
  } | null>(null);
  const [decodeState, setDecodeState] = useState<{
    key: string;
    fallback: boolean;
  } | null>(null);

  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const baseImageRef = useRef<HTMLImageElement | null>(null);
  const heatValuesRef = useRef<{ width: number; height: number; data: Uint8ClampedArray } | null>(null);

  const isMalignant = Boolean(result && !result.prediction.toLowerCase().includes("normal"));
  const effectiveTarget = !isMalignant && target.startsWith("subtype:") ? "auto" : target;
  const scanKey = activeScan ? `${activeScan.name}::${activeScan.dataUrl.slice(0, 80)}::${activeScan.dataUrl.length}` : "";
  const predKey = result ? `${result.prediction}::${result.confidence.toFixed(6)}` : "";
  const requestKey = `${scanKey}|${predKey}|${effectiveTarget}|${methodOverride ?? "default"}|${retryToken}`;
  const explainKey = explainResult
    ? `${explainResult.method}:${explainResult.target.class}:${explainResult.target.probability}:${explainResult.raw_peak}:${explainResult.latency_ms}:${scanKey}`
    : "";

  const status: "idle" | "loading" | "ready" | "error" | "unavailable" =
    !visible || !activeScan || !result
      ? "idle"
      : fetchState?.key === requestKey
        ? fetchState.status
        : "loading";
  const errorMessage = fetchState?.key === requestKey ? fetchState.errorMessage : "";
  const canvasFallback = Boolean(decodeState?.key === explainKey && decodeState.fallback);

  // Fetch /api/explain asynchronously in the background after diagnosis is shown
  useEffect(() => {
    if (!visible || !activeScan || !result) {
      return;
    }

    const controller = new AbortController();

    requestExplanation(
      activeScan.dataUrl,
      activeScan.isSample ? activeScan.meta : null,
      {
        target: effectiveTarget,
        method: methodOverride,
        predictedClass: result.prediction,
        palette,
        alpha: opacity / 100,
      },
      controller.signal
    )
      .then((data) => {
        if (controller.signal.aborted) return;
        setExplainResult(data);
        setFetchState({ key: requestKey, status: "ready", errorMessage: "" });
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setExplainResult(null);
        if (err instanceof ExplainError && err.code === "EXPLAIN_UNAVAILABLE") {
          setFetchState({ key: requestKey, status: "unavailable", errorMessage: err.message });
        } else {
          setFetchState({
            key: requestKey,
            status: "error",
            errorMessage: err instanceof Error ? err.message : "Failed to generate model attention map.",
          });
        }
      });

    return () => {
      controller.abort();
    };
    // Intentionally exclude palette/opacity so client-side canvas handles them instantly with zero backend calls
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [visible, requestKey]);

  // Decode original scan & grayscale heatmap once per explain payload
  useEffect(() => {
    if (!explainResult || !activeScan) {
      baseImageRef.current = null;
      heatValuesRef.current = null;
      return;
    }

    let cancelled = false;
    const origImg = new Image();
    origImg.crossOrigin = "anonymous";
    const heatImg = new Image();

    let origLoaded = false;
    let heatLoaded = false;

    const finalize = () => {
      if (cancelled || !origLoaded || !heatLoaded) return;
      try {
        const w = origImg.naturalWidth || explainResult.image_size.width || 288;
        const h = origImg.naturalHeight || explainResult.image_size.height || 288;

        const off = document.createElement("canvas");
        off.width = w;
        off.height = h;
        const octx = off.getContext("2d", { willReadFrequently: true });
        if (!octx) {
          setDecodeState({ key: explainKey, fallback: true });
          return;
        }
        octx.drawImage(heatImg, 0, 0, w, h);
        const rgba = octx.getImageData(0, 0, w, h).data;
        const gray = new Uint8ClampedArray(w * h);
        for (let i = 0; i < w * h; i++) {
          gray[i] = rgba[i * 4];
        }
        baseImageRef.current = origImg;
        heatValuesRef.current = { width: w, height: h, data: gray };
        setDecodeState({ key: explainKey, fallback: false });
      } catch {
        setDecodeState({ key: explainKey, fallback: true });
      }
    };

    origImg.onload = () => {
      origLoaded = true;
      finalize();
    };
    origImg.onerror = () => {
      if (!cancelled) setDecodeState({ key: explainKey, fallback: true });
    };

    heatImg.onload = () => {
      heatLoaded = true;
      finalize();
    };
    heatImg.onerror = () => {
      if (!cancelled) setDecodeState({ key: explainKey, fallback: true });
    };

    origImg.src = activeScan.dataUrl;
    heatImg.src = explainResult.heatmap_png_b64;

    return () => {
      cancelled = true;
    };
  }, [explainResult, activeScan, explainKey]);

  // Client-side colorize & alpha-blend instantly on opacity/palette/viewMode changes
  const drawOverlayCanvas = useCallback(() => {
    const canvas = canvasRef.current;
    const orig = baseImageRef.current;
    const heat = heatValuesRef.current;
    if (!canvas || !orig || !heat || canvasFallback) return;

    const { width: w, height: h, data: gray } = heat;
    if (canvas.width !== w) canvas.width = w;
    if (canvas.height !== h) canvas.height = h;
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    if (!ctx) return;

    ctx.drawImage(orig, 0, 0, w, h);
    if (viewMode === "original" || opacity <= 0) return;

    const imgData = ctx.getImageData(0, 0, w, h);
    const px = imgData.data;
    const alphaScale = opacity / 100;
    const useGray = palette === "grayscale";

    for (let i = 0; i < w * h; i++) {
      const hv = gray[i];
      if (hv === 0) continue;
      const wBlend = alphaScale * (hv / 255);
      const inv = 1 - wBlend;
      const pIdx = i * 4;
      if (useGray) {
        px[pIdx] = px[pIdx] * inv + hv * wBlend;
        px[pIdx + 1] = px[pIdx + 1] * inv + hv * wBlend;
        px[pIdx + 2] = px[pIdx + 2] * inv + hv * wBlend;
      } else {
        const lIdx = hv * 3;
        px[pIdx] = px[pIdx] * inv + TURBO_LUT[lIdx] * wBlend;
        px[pIdx + 1] = px[pIdx + 1] * inv + TURBO_LUT[lIdx + 1] * wBlend;
        px[pIdx + 2] = px[pIdx + 2] * inv + TURBO_LUT[lIdx + 2] * wBlend;
      }
    }
    ctx.putImageData(imgData, 0, 0);
  }, [opacity, palette, viewMode, canvasFallback]);

  useEffect(() => {
    if (decodeState?.key === explainKey && !decodeState.fallback && status === "ready") {
      try {
        drawOverlayCanvas();
      } catch {
        queueMicrotask(() => setDecodeState({ key: explainKey, fallback: true }));
      }
    }
  }, [decodeState, explainKey, status, drawOverlayCanvas]);

  if (!visible || !activeScan || !result) {
    return null;
  }

  const activeMethod: ExplainMethod = methodOverride || explainResult?.method || "gradcam";
  const lf = explainResult?.lung_focus;
  const showLungFocus = Boolean(lf && lf.quality === "ok" && lf.score !== null);

  return (
    <section
      className="clean-card attention-panel-card"
      aria-labelledby="model-attention-heading"
    >
      <div className="attention-header-row">
        <div className="card-header-brand">
          <div className="header-vector-badge">
            <HeatmapCanvasIcon size={18} />
          </div>
          <div>
            <h3 id="model-attention-heading" className="card-heading-text">
              Model attention
            </h3>
            <p className="attention-attribution">
              Heatmap from ConvNeXt-Tiny, one of three ensemble members (40% of the vote)
            </p>
          </div>
        </div>

        {status === "ready" && showLungFocus && lf && lf.score !== null && (
          <div className="attention-lung-badge-wrap">
            <div className="attention-lung-badge">
              <span className="attention-lung-badge-label">Approx. lung focus:</span>
              <strong className="attention-lung-badge-val">
                {(lf.score * 100).toFixed(1)}%
              </strong>
              <span className="attention-lung-baseline">
                (area {(lf.lung_area_fraction * 100).toFixed(1)}%)
              </span>
              <button
                type="button"
                className="attention-info-btn"
                aria-label="About approximate lung-focus score"
                aria-expanded={tooltipOpen}
                onClick={() => setTooltipOpen((o) => !o)}
                onBlur={() => setTooltipOpen(false)}
                onMouseEnter={() => setTooltipOpen(true)}
                onMouseLeave={() => setTooltipOpen(false)}
              >
                <InfoOutlineIcon size={14} />
              </button>
            </div>
            {tooltipOpen && (
              <div role="tooltip" className="attention-tooltip">
                Uses an <strong>approximate</strong> classical threshold mask inside the body contour (not a segmentation model).
                Baseline lung area is {(lf.lung_area_fraction * 100).toFixed(1)}% of the body. Focus near baseline means attention is no more lung-concentrated than chance.
              </div>
            )}
          </div>
        )}
      </div>

      {/* Controls Toolbar */}
      <div className="attention-controls-bar" role="region" aria-label="Model attention controls">
        <div className="attention-control-group" role="group" aria-label="View mode">
          {(
            [
              ["original", "Original"],
              ["overlay", "Heatmap overlay"],
              ["side-by-side", "Side by side"],
            ] as Array<[ExplainViewMode, string]>
          ).map(([mode, label]) => (
            <button
              key={mode}
              type="button"
              className={`attention-seg-btn ${viewMode === mode ? "is-active" : ""}`}
              aria-pressed={viewMode === mode}
              onClick={() => setViewMode(mode)}
            >
              {label}
            </button>
          ))}
        </div>

        <label className="attention-control-field">
          <span className="attention-field-label">
            Target
          </span>
          <select
            className="attention-select"
            value={effectiveTarget}
            aria-label="Explanation target class"
            onChange={(e) => setTarget(e.target.value)}
          >
            <option value="auto">Evidence for predicted result</option>
            <option value="malignant">Malignancy evidence</option>
            {isMalignant && (
              <>
                <option value="subtype:Adenocarcinoma">Subtype: Adenocarcinoma</option>
                <option value="subtype:Large Cell Carcinoma">Subtype: Large Cell Carcinoma</option>
                <option value="subtype:Squamous Cell Carcinoma">Subtype: Squamous Cell Carcinoma</option>
              </>
            )}
          </select>
        </label>

        <div className="attention-control-group" role="group" aria-label="Color palette">
          {(
            [
              ["turbo", "Turbo"],
              ["grayscale", "Grayscale"],
            ] as Array<[ExplainPalette, string]>
          ).map(([pal, label]) => (
            <button
              key={pal}
              type="button"
              className={`attention-seg-btn ${palette === pal ? "is-active" : ""}`}
              aria-pressed={palette === pal}
              onClick={() => setPalette(pal)}
            >
              {label}
            </button>
          ))}
        </div>

        <label className="attention-opacity-field">
          <span className="attention-field-label">
            Opacity <strong className="attention-opacity-val">{opacity}%</strong>
          </span>
          <input
            type="range"
            min={0}
            max={100}
            step={1}
            value={opacity}
            aria-label="Heatmap overlay opacity"
            className="attention-slider"
            onChange={(e) => setOpacity(Number(e.target.value))}
          />
        </label>

        <button
          type="button"
          className="attention-advanced-toggle"
          aria-expanded={advancedOpen}
          aria-controls="attention-advanced-panel"
          onClick={() => setAdvancedOpen((o) => !o)}
        >
          <span>Advanced</span>
          <ChevronIcon open={advancedOpen} />
        </button>
      </div>

      {advancedOpen && (
        <div id="attention-advanced-panel" className="attention-advanced-drawer">
          <div className="attention-advanced-row">
            <span className="attention-field-label">CAM Method:</span>
            <div className="attention-control-group" role="group" aria-label="CAM attribution method">
              {(
                [
                  ["gradcam", "Grad-CAM (stage 4, 9×9)"],
                  ["layercam", "LayerCAM (stage 3, 18×18)"],
                ] as Array<[ExplainMethod, string]>
              ).map(([m, label]) => (
                <button
                  key={m}
                  type="button"
                  className={`attention-seg-btn ${activeMethod === m ? "is-active" : ""}`}
                  aria-pressed={activeMethod === m}
                  onClick={() => setMethodOverride(m)}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>

          {explainResult && (
            <div className="attention-meta-grid">
              <span><strong>Target head:</strong> {explainResult.target.head} ({explainResult.target.class})</span>
              <span><strong>ConvNeXt prob:</strong> {(explainResult.target.probability * 100).toFixed(1)}%</span>
              <span><strong>Raw peak:</strong> {explainResult.raw_peak.toFixed(4)}</span>
              <span><strong>Latency:</strong> {explainResult.latency_ms} ms</span>
              <span>
                <strong>Mask quality:</strong> {explainResult.lung_focus.quality}
                {explainResult.lung_focus.quality === "low" ? " (focus score hidden)" : ""}
              </span>
            </div>
          )}
        </div>
      )}

      {/* Main Content Stage */}
      <div className="attention-body">
        {status === "loading" && (
          <div className="attention-skeleton" role="status" aria-live="polite" aria-label="Generating model attention heatmap">
            <div className="attention-skeleton-box" />
            <span className="attention-skeleton-text">Computing ConvNeXt-Tiny attention map...</span>
          </div>
        )}

        {status === "unavailable" && (
          <div className="attention-status-box" role="status">
            <p className="attention-status-title">Model attention not available</p>
            <p className="attention-status-desc">
              {errorMessage || "The active inference backend does not provide /api/explain."}
            </p>
            <button
              type="button"
              className="attention-retry-btn"
              onClick={() => setRetryToken((t) => t + 1)}
            >
              Check again
            </button>
          </div>
        )}

        {status === "error" && (
          <div className="attention-status-box is-error" role="alert">
            <p className="attention-status-title">Could not generate heatmap</p>
            <p className="attention-status-desc">{errorMessage}</p>
            <button
              type="button"
              className="attention-retry-btn"
              onClick={() => setRetryToken((t) => t + 1)}
            >
              Retry
            </button>
          </div>
        )}

        {status === "ready" && explainResult && (
          <>
            <div className={`attention-stage-grid ${viewMode === "side-by-side" ? "is-split" : ""}`}>
              {(viewMode === "original" || viewMode === "side-by-side") && (
                <figure className="attention-figure">
                  <div className="attention-frame">
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img
                      src={activeScan.dataUrl}
                      alt={`Original CT scan: ${activeScan.name}`}
                      className="attention-media"
                    />
                  </div>
                  <figcaption className="attention-caption">Original CT scan</figcaption>
                </figure>
              )}

              {(viewMode === "overlay" || viewMode === "side-by-side") && (
                <figure className="attention-figure">
                  <div className="attention-frame">
                    {canvasFallback ? (
                      /* eslint-disable-next-line @next/next/no-img-element */
                      <img
                        src={explainResult.overlay_png_b64}
                        alt={`ConvNeXt-Tiny ${explainResult.method} attention overlay`}
                        className="attention-media"
                      />
                    ) : (
                      <canvas
                        ref={canvasRef}
                        className="attention-media"
                        role="img"
                        aria-label={`ConvNeXt-Tiny ${explainResult.method} attention overlay for ${explainResult.target.class}`}
                      />
                    )}
                  </div>
                  <figcaption className="attention-caption">
                    {explainResult.method === "layercam" ? "LayerCAM" : "Grad-CAM"} overlay &bull;{" "}
                    {explainResult.target.class} ({(explainResult.target.probability * 100).toFixed(1)}% ConvNeXt-Tiny)
                  </figcaption>
                </figure>
              )}
            </div>

            {/* Color Legend */}
            <div className="attention-legend-row">
              <div
                className={`attention-legend-bar ${palette === "grayscale" ? "is-gray" : "is-turbo"}`}
                aria-hidden="true"
              />
              <span className="attention-legend-label">
                lower to higher model attention (relative within this scan)
              </span>
            </div>
          </>
        )}
      </div>

      {/* Mandatory Honest Disclaimer */}
      <p className="attention-disclaimer">
        Not a lesion segmentation and not diagnostic evidence. It shows where this model&apos;s score is most sensitive. Research use only.
      </p>
    </section>
  );
};
