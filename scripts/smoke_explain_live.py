"""
Live smoke test against running PulmoAI V2 backend (http://127.0.0.1:8001).
Calls POST /api/explain on every sample CT scan in frontend/public/samples/,
prints warm latencies, and saves rendered overlays to reports/gradcam_samples/.
"""

import base64
import json
import sys
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SAMPLES_DIR = REPO_ROOT / "frontend" / "public" / "samples"
OUT_DIR = REPO_ROOT / "reports" / "gradcam_samples"
BASE_URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8001"


def post_json(url: str, payload: dict) -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def save_data_url_png(data_url: str, path: Path):
    b64 = data_url.split(",", 1)[1] if "," in data_url else data_url
    path.write_bytes(base64.b64decode(b64))


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(f"{BASE_URL}/api/health", timeout=10) as r:
        health = json.loads(r.read().decode("utf-8"))
    print("Health:", json.dumps({k: health.get(k) for k in ("status", "device", "explain_available", "version")}))
    assert health.get("explain_available") is True, "Backend /api/health reports explain_available != True"

    sample_files = sorted(p for p in SAMPLES_DIR.iterdir() if p.suffix.lower() in (".png", ".jpg", ".jpeg"))
    summary = []
    for sp in sample_files:
        b64 = "data:image/png;base64," + base64.b64encode(sp.read_bytes()).decode("ascii")
        pred = post_json(f"{BASE_URL}/api/predict", {"image_data": b64})
        exp = post_json(
            f"{BASE_URL}/api/explain",
            {
                "image_data": b64,
                "target": "auto",
                "predicted_class": pred["prediction"],
            },
        )
        out_ov = OUT_DIR / f"{sp.stem}_overlay_{exp['method']}.png"
        out_hm = OUT_DIR / f"{sp.stem}_heatmap_{exp['method']}.png"
        save_data_url_png(exp["overlay_png_b64"], out_ov)
        save_data_url_png(exp["heatmap_png_b64"], out_hm)
        lf = exp["lung_focus"]
        rec = {
            "sample": sp.name,
            "prediction": pred["prediction"],
            "method": exp["method"],
            "target": exp["target"],
            "raw_peak": exp["raw_peak"],
            "lung_focus": lf,
            "latency_ms": exp["latency_ms"],
            "overlay_saved": str(out_ov.relative_to(REPO_ROOT)),
        }
        summary.append(rec)
        lf_str = f"{lf['score']:.3f}" if lf["score"] is not None else "low-q"
        print(
            f"  {sp.name:20s} | pred={pred['prediction']:24s} | method={exp['method']:8s} | "
            f"tgt={exp['target']['class']:9s} ({exp['target']['probability']:.3f}) | "
            f"LF={lf_str} (area {lf['lung_area_fraction']:.3f}, q={lf['quality']}) | {exp['latency_ms']} ms"
        )

    (OUT_DIR / "smoke_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"Saved {len(summary)} overlays and summary to {OUT_DIR}")


if __name__ == "__main__":
    main()
