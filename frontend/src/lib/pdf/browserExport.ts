"use client";

import { buildReportFilename, createShortReportId, formatReportTimestamp, sanitizeCaseLabel } from "./sanitize";
import type { EmbeddedImageAsset, ReportAssets, ReportData } from "./types";
import type { ActiveScan, BenignCheckPayload, ExplainResult, PredictionResult } from "@/types/medical";

const MAX_SCAN_LONG_SIDE = 1200;
const MAX_LOGO_LONG_SIDE = 160;
const JPEG_QUALITY = 0.85;

function dataUrlToBytes(dataUrl: string): Uint8Array {
  const commaIdx = dataUrl.indexOf(",");
  const b64 = commaIdx >= 0 ? dataUrl.slice(commaIdx + 1) : dataUrl;
  const binary = atob(b64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) {
    bytes[i] = binary.charCodeAt(i);
  }
  return bytes;
}

async function loadImageElement(src: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.crossOrigin = "anonymous";
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error("Could not decode image"));
    img.src = src;
  });
}

/**
 * Re-encodes any image through a fresh canvas to strip EXIF/metadata,
 * downscale long side to maxLongSide with no contrast changes, and pick
 * the smaller of JPEG (q=0.85) or PNG. Original file name is never read or forwarded.
 */
async function reencodeImageToAsset(
  src: string | null | undefined,
  options: { maxLongSide: number; flattenWhite?: boolean; preferPng?: boolean }
): Promise<EmbeddedImageAsset | null> {
  if (!src) return null;
  try {
    const img = await loadImageElement(src);
    const naturalW = img.naturalWidth || img.width;
    const naturalH = img.naturalHeight || img.height;
    if (!naturalW || !naturalH) return null;

    const longSide = Math.max(naturalW, naturalH);
    const scale = longSide > options.maxLongSide ? options.maxLongSide / longSide : 1;
    const resized = scale < 1;
    const targetW = Math.max(1, Math.round(naturalW * scale));
    const targetH = Math.max(1, Math.round(naturalH * scale));

    const canvas = document.createElement("canvas");
    canvas.width = targetW;
    canvas.height = targetH;
    const ctx = canvas.getContext("2d");
    if (!ctx) return null;

    if (options.flattenWhite) {
      ctx.fillStyle = "#ffffff";
      ctx.fillRect(0, 0, targetW, targetH);
    }
    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = "high";
    ctx.drawImage(img, 0, 0, targetW, targetH);

    const pngBytes = dataUrlToBytes(canvas.toDataURL("image/png"));
    if (options.preferPng) {
      return {
        bytes: pngBytes,
        format: "png",
        width: targetW,
        height: targetH,
        resized,
        originalWidth: naturalW,
        originalHeight: naturalH,
      };
    }

    const jpegBytes = dataUrlToBytes(canvas.toDataURL("image/jpeg", JPEG_QUALITY));
    if (pngBytes.byteLength < jpegBytes.byteLength) {
      return {
        bytes: pngBytes,
        format: "png",
        width: targetW,
        height: targetH,
        resized,
        originalWidth: naturalW,
        originalHeight: naturalH,
      };
    }
    return {
      bytes: jpegBytes,
      format: "jpeg",
      width: targetW,
      height: targetH,
      resized,
      originalWidth: naturalW,
      originalHeight: naturalH,
    };
  } catch {
    return null;
  }
}

export interface BrowserPdfExportOptions {
  result: PredictionResult;
  scan: ActiveScan | null;
  explainResult?: ExplainResult | null;
  benignCheckOverride?: BenignCheckPayload | null;
  includeHeatmap: boolean;
  includeReviewerNotes?: boolean;
  caseLabel?: string;
  modelVersion: string;
  scanCheckPassed?: boolean | null;
  /** Optional values reused from the on-screen preview so preview, print, and PDF match 1:1. */
  reportId?: string;
  generatedAt?: Date;
  customCutoff?: number | null;
  cutoffRatesLine?: string | null;
}

export interface BrowserPdfExportOutcome {
  filename: string;
  mode: "downloaded" | "opened_tab";
  sizeBytes: number;
}

/**
 * Generates the formal PDF completely in the browser (lazy-loading pdf-lib so initial
 * page bundle size does not grow) and triggers a blob download or mobile fallback.
 * Original scan file name is intentionally never passed into the PDF builder.
 */
export async function exportReportPdfInBrowser(
  options: BrowserPdfExportOptions
): Promise<BrowserPdfExportOutcome> {
  const { buildReportPdf } = await import("./buildReportPdf");

  const now = options.generatedAt ?? new Date();
  const reportId = options.reportId || createShortReportId(now);
  const filename = buildReportFilename(reportId, now);

  const [scanImage, heatmapImage, logoImage] = await Promise.all([
    reencodeImageToAsset(options.scan?.dataUrl, {
      maxLongSide: MAX_SCAN_LONG_SIDE,
      flattenWhite: true,
    }),
    options.includeHeatmap && options.explainResult?.overlay_png_b64
      ? reencodeImageToAsset(options.explainResult.overlay_png_b64, {
          maxLongSide: MAX_SCAN_LONG_SIDE,
          flattenWhite: true,
        })
      : Promise.resolve(null),
    reencodeImageToAsset("/logo.png", {
      maxLongSide: MAX_LOGO_LONG_SIDE,
      flattenWhite: true,
      preferPng: true,
    }),
  ]);

  const assets: ReportAssets = { scanImage, heatmapImage, logoImage };
  const data: ReportData = {
    reportId,
    generatedAtIso: now.toISOString(),
    generatedAtDisplay: formatReportTimestamp(now),
    modelVersion: options.modelVersion,
    caseLabel: sanitizeCaseLabel(options.caseLabel) || null,
    scanCheckPassed: options.scanCheckPassed ?? true,
    includeHeatmap: options.includeHeatmap,
    includeReviewerNotes: options.includeReviewerNotes ?? true,
    result: options.result,
    explainResult: options.explainResult ?? null,
    benignCheckOverride: options.benignCheckOverride,
    customCutoff: options.customCutoff ?? null,
    cutoffRatesLine: options.cutoffRatesLine ?? null,
  };

  const pdfBytes = await buildReportPdf(data, assets);
  const pdfBuffer = new Uint8Array(pdfBytes);
  const blob = new Blob([pdfBuffer], { type: "application/pdf" });
  const blobUrl = URL.createObjectURL(blob);

  const isIosSafari =
    typeof navigator !== "undefined" &&
    /iPad|iPhone|iPod/.test(navigator.userAgent) &&
    !("MSStream" in window);

  if (isIosSafari) {
    const opened = window.open(blobUrl, "_blank", "noopener,noreferrer");
    window.setTimeout(() => URL.revokeObjectURL(blobUrl), 60_000);
    if (opened) {
      return { filename, mode: "opened_tab", sizeBytes: pdfBytes.byteLength };
    }
  }

  try {
    const link = document.createElement("a");
    link.href = blobUrl;
    link.download = filename;
    link.rel = "noopener";
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    window.setTimeout(() => URL.revokeObjectURL(blobUrl), 30_000);
    return { filename, mode: "downloaded", sizeBytes: pdfBytes.byteLength };
  } catch {
    window.open(blobUrl, "_blank", "noopener,noreferrer");
    window.setTimeout(() => URL.revokeObjectURL(blobUrl), 60_000);
    return { filename, mode: "opened_tab", sizeBytes: pdfBytes.byteLength };
  }
}
