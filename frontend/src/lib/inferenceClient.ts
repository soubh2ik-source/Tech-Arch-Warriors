/**
 * PulmoVision AI - Next.js Resilient Inference Client
 * Integrates with PulmoAI 2-Tier Modality Gatekeeper
 */

import {
  ExplainRequestOptions,
  ExplainResult,
  PredictionResult,
  SampleScan,
  ValidationErrorPayload,
  ValidationResult,
} from "@/types/medical";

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
    super(payload?.message || "Out-of-distribution image modality rejected by Gatekeeper");
    this.name = "ModalityValidationError";
    this.errorPayload = payload;
  }
}

export async function requestPrediction(imageDataUrl: string, sample?: SampleScan | null): Promise<PredictionResult> {
  const res = await fetch("/api/predict", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      image_data: imageDataUrl,
      sample_id: sample ? sample.id : undefined
    })
  });

  if (res.status === 422) {
    const errorJson = await res.json();
    throw new ModalityValidationError(errorJson.error);
  }

  if (!res.ok) {
    throw new Error(`Inference request failed with status ${res.status}`);
  }

  return await res.json();
}

export async function validateScan(imageDataUrl: string, sample?: SampleScan | null): Promise<ValidationResult> {
  try {
    const res = await fetch("/api/validate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        image_data: imageDataUrl,
        sample_id: sample ? sample.id : undefined
      })
    });

    const data = await res.json();
    if (res.status === 422 || !data.valid) {
      return { valid: false, error: data.error };
    }
    return { valid: true, telemetry: data.telemetry };
  } catch (err) {
    return {
      valid: false,
      error: {
        code: "NETWORK_ERROR",
        title: "Connection Error",
        message: "Failed to reach modality gatekeeper.",
        telemetry: {}
      }
    };
  }
}

export async function requestExplanation(
  imageDataUrl: string,
  sample?: SampleScan | null,
  options: ExplainRequestOptions = {},
  signal?: AbortSignal
): Promise<ExplainResult> {
  const res = await fetch("/api/explain", {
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
    const code = errJson?.error?.code || (res.status === 404 || res.status === 503 ? "EXPLAIN_UNAVAILABLE" : "EXPLAIN_FAILED");
    const message = errJson?.error?.message || `Explain request failed with status ${res.status}`;
    throw new ExplainError(code, message, res.status);
  }

  return await res.json();
}
