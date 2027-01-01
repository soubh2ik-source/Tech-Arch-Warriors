/**
 * PulmoVision AI - Next.js Resilient Inference Client
 * Combines:
 *   - Direct browser -> backend calls when NEXT_PUBLIC_API_BASE_URL is set (bypassing Vercel 4.5 MB limit)
 *   - Plain-language errors & waking-up health check
 *   - Multi-Slice & DICOM Series upload (/api/predict_series)
 */

import {
  DicomWindowPreset,
  ExplainRequestOptions,
  ExplainResult,
  PredictionResult,
  SampleScan,
  SeriesPredictionResponse,
  ValidationErrorPayload,
  ValidationResult,
} from "@/types/medical";

export function getApiUrl(
  path: "/api/health" | "/api/validate" | "/api/predict" | "/api/explain" | "/api/predict_series"
): string {
  const rawBase = (process.env.NEXT_PUBLIC_API_BASE_URL || "").trim().replace(/\/+$/, "");
  return rawBase ? `${rawBase}${path}` : path;
}

export class ApiRequestError extends Error {
  status: number;
  code: string;
  retryAfterSec?: number;

  constructor(status: number, code: string, message: string, retryAfterSec?: number) {
    super(message);
    this.name = "ApiRequestError";
    this.status = status;
    this.code = code;
    this.retryAfterSec = retryAfterSec;
  }
}

export class ExplainError extends Error {
  code: string;
  status: number;

  constructor(code: string, message: string, status: number) {
    super(message);
    this.name = "ExplainError";
    this.code = code;
    this.status = status;
  }
}

export class ModalityValidationError extends Error {
  errorPayload: ValidationErrorPayload;

  constructor(payload: ValidationErrorPayload) {
    super(payload?.message || "This does not look like a chest CT scan. Please upload a valid axial chest CT image.");
    this.name = "ModalityValidationError";
    this.errorPayload = payload;
  }
}

export class SeriesValidationError extends Error {
  responsePayload: Partial<SeriesPredictionResponse> & { error?: ValidationErrorPayload };

  constructor(payload: Partial<SeriesPredictionResponse> & { error?: ValidationErrorPayload }) {
    super(payload?.error?.message || "No valid chest CT slices were found in the uploaded series.");
    this.name = "SeriesValidationError";
    this.responsePayload = payload;
  }
}

function parseRetryAfter(res: Response): number | undefined {
  const raw = res.headers.get("Retry-After");
  if (!raw) return undefined;
  const n = Number(raw);
  return Number.isFinite(n) && n > 0 ? Math.ceil(n) : undefined;
}

function friendlyHttpMessage(status: number, serverMsg?: string, retryAfter?: number): string {
  if (status === 413) {
    return "This image is too large to upload (limit is 10 MB). Please choose a smaller PNG or JPG chest CT scan.";
  }
  if (status === 415) {
    return "This upload format is not supported. Please upload a PNG or JPG chest CT scan.";
  }
  if (status === 429) {
    return retryAfter
      ? `Too many requests right now. Please wait ${retryAfter} seconds and try again.`
      : "Too many requests right now. Please wait a moment and try again.";
  }
  if (status === 503) {
    return serverMsg || "The analysis server is busy or still waking up. Please try again in a few seconds.";
  }
  if (status >= 500) {
    return "We could not check this scan right now. Please try again in a moment.";
  }
  return serverMsg || "We could not complete this request. Please try again.";
}

export interface HealthStatus {
  online: boolean;
  ready: boolean;
  version?: string;
  device?: string;
  tta_views?: number;
  status?: string;
  dicom_supported?: boolean;
  multi_slice_supported?: boolean;
  conformal_available?: boolean;
  conformal_config_version?: string;
  model_fingerprint?: string;
  default_cutoff?: number;
}

export async function checkBackendHealth(signal?: AbortSignal): Promise<HealthStatus> {
  const res = await fetch(getApiUrl("/api/health"), {
    method: "GET",
    cache: "no-store",
    signal,
  });
  if (!res.ok) {
    return { online: false, ready: false };
  }
  const data = await res.json();
  const isOnline = data?.status === "online" || data?.status === "starting" || Boolean(data?.version);
  const isReady = data?.ready === undefined ? data?.status === "online" : Boolean(data.ready);
  return {
    online: isOnline,
    ready: isReady,
    version: typeof data?.version === "string" ? data.version : undefined,
    device: typeof data?.device === "string" ? data.device : undefined,
    tta_views: typeof data?.tta_views === "number" ? data.tta_views : undefined,
    status: typeof data?.status === "string" ? data.status : undefined,
    dicom_supported: Boolean(data?.dicom_supported),
    multi_slice_supported: Boolean(data?.multi_slice_supported),
    conformal_available: Boolean(data?.conformal_available),
    conformal_config_version: typeof data?.conformal_config_version === "string" ? data.conformal_config_version : undefined,
    model_fingerprint: typeof data?.model_fingerprint === "string" ? data.model_fingerprint : undefined,
    default_cutoff: typeof data?.default_cutoff === "number" ? data.default_cutoff : undefined,
  };
}

export async function requestPrediction(imageDataUrl: string, sample?: SampleScan | null): Promise<PredictionResult> {
  let res: Response;
  try {
    res = await fetch(getApiUrl("/api/predict"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        image_data: imageDataUrl,
        sample_id: sample ? sample.id : undefined,
      }),
    });
  } catch {
    throw new ApiRequestError(
      0,
      "NETWORK_ERROR",
      "We could not reach the analysis server. Please check your connection and try again."
    );
  }

  if (res.status === 422) {
    const errorJson = await res.json();
    throw new ModalityValidationError(errorJson.error);
  }

  if (!res.ok) {
    const errJson = await res.json().catch(() => null);
    const serverMsg = errJson?.error?.message;
    const code = errJson?.error?.code || `HTTP_${res.status}`;
    const retryAfter = parseRetryAfter(res);
    throw new ApiRequestError(res.status, code, friendlyHttpMessage(res.status, serverMsg, retryAfter), retryAfter);
  }

  return await res.json();
}

export async function validateScan(imageDataUrl: string, sample?: SampleScan | null): Promise<ValidationResult> {
  try {
    const res = await fetch(getApiUrl("/api/validate"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        image_data: imageDataUrl,
        sample_id: sample ? sample.id : undefined,
      }),
    });

    const data = await res.json().catch(() => null);
    if (res.status === 422 && data?.error) {
      return { valid: false, error: data.error };
    }
    if (!res.ok) {
      const retryAfter = parseRetryAfter(res);
      return {
        valid: false,
        error: {
          code: data?.error?.code || `HTTP_${res.status}`,
          title:
            res.status === 413
              ? "Image too large"
              : res.status === 415
                ? "Unsupported format"
                : res.status === 429
                  ? "Too many requests"
                  : res.status === 503
                    ? "Server busy"
                    : "Scan check failed",
          message: friendlyHttpMessage(res.status, data?.error?.message, retryAfter),
          telemetry: {},
        },
      };
    }
    if (!data?.valid) {
      return { valid: false, error: data?.error };
    }
    return { valid: true, telemetry: data.telemetry };
  } catch {
    return {
      valid: false,
      error: {
        code: "NETWORK_ERROR",
        title: "Could not reach scan check",
        message: "We could not connect to the analysis server. Please wait a moment and try again.",
        telemetry: {},
      },
    };
  }
}

export async function requestExplanation(
  imageDataUrl: string,
  sample?: SampleScan | null,
  options: ExplainRequestOptions = {},
  signal?: AbortSignal
): Promise<ExplainResult> {
  const res = await fetch(getApiUrl("/api/explain"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      image_data: imageDataUrl,
      sample_id: sample ? sample.id : undefined,
      target: options.target ?? "auto",
      method: options.method,
      predicted_class: options.predictedClass,
      palette: options.palette ?? "turbo",
      alpha: options.alpha ?? 0.45,
    }),
    signal,
  });

  if (res.status === 422) {
    const errorJson = await res.json();
    throw new ModalityValidationError(errorJson.error);
  }

  if (!res.ok) {
    const errJson = await res.json().catch(() => null);
    const retryAfter = parseRetryAfter(res);
    const code =
      errJson?.error?.code ||
      (res.status === 404 || res.status === 503 ? "EXPLAIN_UNAVAILABLE" : "EXPLAIN_FAILED");
    const message = friendlyHttpMessage(res.status, errJson?.error?.message, retryAfter);
    throw new ExplainError(code, message, res.status);
  }

  return await res.json();
}

export async function requestSeriesPrediction(
  files: File[],
  options: { windowPreset?: DicomWindowPreset; includeThumbnails?: boolean } = {},
  signal?: AbortSignal
): Promise<SeriesPredictionResponse> {
  const form = new FormData();
  for (const file of files) {
    form.append("files", file, file.name);
  }
  form.append("window_preset", options.windowPreset ?? "lung");
  form.append("include_thumbnails", String(options.includeThumbnails ?? true));

  const res = await fetch(getApiUrl("/api/predict_series"), {
    method: "POST",
    body: form,
    signal,
  });

  const data = await res.json().catch(() => null);
  if (res.status === 422 && data) {
    throw new SeriesValidationError(data);
  }
  if (!res.ok) {
    const retryAfter = parseRetryAfter(res);
    throw new ApiRequestError(
      res.status,
      data?.error?.code || `HTTP_${res.status}`,
      friendlyHttpMessage(res.status, data?.error?.message || data?.error, retryAfter),
      retryAfter
    );
  }
  return data as SeriesPredictionResponse;
}
