import { NextRequest, NextResponse } from "next/server";

export async function POST(req: NextRequest) {
  try {
    const incomingForm = await req.formData();
    const configuredUrl = (process.env.PYTHON_API_URL || "").trim().replace(/\/+$/, "");
    const candidateUrls = Array.from(
      new Set([
        configuredUrl,
        "http://127.0.0.1:8001",
        "http://localhost:8001",
        "http://127.0.0.1:8000",
        "http://localhost:8000",
      ])
    ).filter(Boolean);

    let lastErr: unknown = null;
    for (const pythonBase of candidateUrls) {
      try {
        const controller = new AbortController();
        const timeout = setTimeout(() => controller.abort(), 180000); // 180s for multi-slice series
        const res = await fetch(`${pythonBase}/api/predict_series`, {
          method: "POST",
          body: incomingForm,
          signal: controller.signal,
        });
        clearTimeout(timeout);

        const text = await res.text();
        let parsed: unknown;
        try {
          parsed = JSON.parse(text);
        } catch {
          parsed = { error: { code: "BAD_GATEWAY", message: text || "Non-JSON response from backend" } };
        }
        return NextResponse.json(parsed, { status: res.status });
      } catch (err) {
        lastErr = err;
      }
    }

    return NextResponse.json(
      {
        error: {
          code: "BACKEND_UNREACHABLE",
          message: lastErr instanceof Error ? lastErr.message : "Could not reach Python inference server.",
        },
      },
      { status: 503 }
    );
  } catch (err: unknown) {
    const message = err instanceof Error ? err.message : "Failed to forward series upload.";
    return NextResponse.json({ error: { code: "SERIES_PROXY_ERROR", message } }, { status: 500 });
  }
}
