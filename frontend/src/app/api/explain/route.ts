import { NextRequest, NextResponse } from "next/server";

export async function POST(req: NextRequest) {
  try {
    const body = await req.json();
    const imageData = body.image_data || body.image;
    const sampleId = body.sample_id;

    if (!imageData && !sampleId) {
      return NextResponse.json(
        { error: { code: "EXPLAIN_FAILED", message: "Missing image data" } },
        { status: 400 }
      );
    }

    const payload: Record<string, unknown> = {
      image_data: imageData,
      sample_id: sampleId,
    };
    if (body.target !== undefined) payload.target = body.target;
    if (body.method !== undefined) payload.method = body.method;
    if (body.predicted_class !== undefined) payload.predicted_class = body.predicted_class;
    if (body.palette !== undefined) payload.palette = body.palette;
    if (body.alpha !== undefined) payload.alpha = body.alpha;

    const configuredUrl = (process.env.PYTHON_API_URL || "").trim().replace(/\/+$/, "");
    const candidateUrls = Array.from(
      new Set([
        configuredUrl,
        "http://127.0.0.1:8001",
        "http://localhost:8001",
        "http://127.0.0.1:8000",
        "http://localhost:8000",
        "https://stellar-merge-pulmovision-api.hf.space",
      ])
    ).filter(Boolean);

    let sawNotFound = false;

    for (const pythonBase of candidateUrls) {
      try {
        const controller = new AbortController();
        const timeout = setTimeout(() => controller.abort(), 25000);
        const res = await fetch(`${pythonBase}/api/explain`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
          signal: controller.signal,
        });
        clearTimeout(timeout);

        // Pass Gatekeeper 422 payload through unchanged
        if (res.status === 422) {
          const errorJson = await res.json();
          return NextResponse.json(errorJson, { status: 422 });
        }

        if (res.status === 404) {
          sawNotFound = true;
          continue;
        }

        if (res.ok) {
          const data = await res.json();
          return NextResponse.json(data);
        }

        // Preserve machine-readable EXPLAIN_FAILED errors from active backend
        if (res.status >= 500) {
          const errJson = await res.json().catch(() => null);
          const msg = errJson?.error?.message || errJson?.error || `Explain endpoint returned HTTP ${res.status}`;
          return NextResponse.json(
            {
              error: {
                code: errJson?.error?.code || "EXPLAIN_FAILED",
                message: typeof msg === "string" ? msg : "Explainability pass failed.",
              },
            },
            { status: 500 }
          );
        }
      } catch {
        // Candidate unreachable; try next URL
      }
    }

    // Never synthesize a fake heatmap when the backend is unavailable or lacks /api/explain
    return NextResponse.json(
      {
        error: {
          code: "EXPLAIN_UNAVAILABLE",
          message: sawNotFound
            ? "The active backend does not expose /api/explain."
            : "Explainability backend is unreachable.",
        },
      },
      { status: 503 }
    );
  } catch (err: unknown) {
    const message = err instanceof Error ? err.message : "Explain proxy error";
    return NextResponse.json(
      { error: { code: "EXPLAIN_FAILED", message } },
      { status: 500 }
    );
  }
}
