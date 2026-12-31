/**
 * Unit tests for the formal white-page PDF report builder (11 fixtures + UI parity).
 *
 * Run via:
 *   node --test frontend/tests/pdfReport.test.mjs
 */
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { test, before } from "node:test";
import { createRequire } from "node:module";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FRONTEND_DIR = path.resolve(__dirname, "..");
const REPO_ROOT = path.resolve(FRONTEND_DIR, "..");
const SAMPLES_DIR = path.join(REPO_ROOT, "reports", "pdf_report_samples");
const BUILD_DIR = path.join(FRONTEND_DIR, ".pdf-test-build");

const require = createRequire(import.meta.url);

let buildReportPdf;
let getReportDisplayModel;
let sanitizeCaseLabel;
let sanitizePdfText;
let createShortReportId;
let buildReportFilename;
let formatReportTimestamp;
let REPORT_COPY;
let BANNED_REPORT_TERMS;
let FORMAL_HEX;

function loadPngBytes(relPath) {
  return new Uint8Array(fs.readFileSync(path.join(REPO_ROOT, relPath)));
}

function makeBaseResult(overrides = {}) {
  const probabilities = overrides.probabilities ?? {
    Adenocarcinoma: 0.042,
    "Large Cell Carcinoma": 0.015,
    "Normal (Healthy Lung)": 0.928,
    "Squamous Cell Carcinoma": 0.015,
  };
  const prediction = overrides.prediction ?? "Normal (Healthy Lung)";
  const confidence = overrides.confidence ?? probabilities[prediction] ?? 0.928;
  return {
    prediction,
    confidence,
    probabilities,
    profile: {
      subtype: "Placeholder subtype",
      location: "Placeholder location",
      hallmarks: "Clear bilateral lung fields (must NOT appear in PDF).",
      risk_level: "Low",
      recommended_action: "Placeholder action",
      zero_missed_status: "Zero missed cancer guarantee (must NOT appear in PDF).",
    },
    backbones: {
      xception: { name: "DINOv2-Small", ensemble_weight: 0.2, top_class: prediction, confidence, role: "global" },
      efficientnet: { name: "Swin-Tiny", ensemble_weight: 0.4, top_class: prediction, confidence, role: "windowed" },
      densenet: { name: "ConvNeXt-Tiny", ensemble_weight: 0.4, top_class: prediction, confidence, role: "conv" },
    },
    consensus: {
      algorithm: "Multi-Task Tri-Ensemble",
      weights: "40/40/20",
      tta_applied: "5-view",
      benchmark_accuracy: "99.34%",
      cancer_sensitivity: "99.2%",
    },
    source: "python_backend",
    metadata: {
      original_dimensions: "512x512",
      analyzed_resolution: "288x288",
      processing_latency_ms: 210,
      timestamp: "2026-12-31T08:40:00Z",
    },
    ...overrides,
  };
}

function makeConfidentTriage(label = "Normal", pMal = 0.04) {
  const conf = label === "Normal" ? 1 - pMal : pMal;
  return {
    detection: {
      label,
      p_malignant_raw: pMal,
      p_malignant_calibrated: pMal,
      confidence_calibrated: conf,
      level: "high",
      high_threshold: 0.85,
      refer_threshold: 0.75,
    },
    subtype: {
      applicable: label !== "Normal",
      top3: [
        { class: "Adenocarcinoma", probability: 0.712 },
        { class: "Squamous Cell Carcinoma", probability: 0.198 },
        { class: "Large Cell Carcinoma", probability: 0.09 },
      ],
      top1_probability: label !== "Normal" ? 0.712 : null,
      top1_top2_margin: label !== "Normal" ? 0.514 : null,
      entropy_norm: label !== "Normal" ? 0.42 : null,
      level: label !== "Normal" ? "moderate" : null,
    },
    overall_top3: [
      { class: label === "Normal" ? "Normal (Healthy Lung)" : "Adenocarcinoma", probability: conf },
      { class: "Squamous Cell Carcinoma", probability: (1 - conf) * 0.6 },
      { class: "Large Cell Carcinoma", probability: (1 - conf) * 0.4 },
    ],
    signals: {
      member_p_malignant: { convnext_tiny: pMal, swin_tiny: pMal, dinov2_small: pMal },
      member_calls: { convnext_tiny: label, swin_tiny: label, dinov2_small: label },
      members_agree: 3,
      members_total: 3,
      disagreeing_members: 0,
      member_p_malignant_std: 0.01,
      tta_p_mal_std: 0.008,
      tta_views_agree: 5,
      tta_views_total: 5,
      margin_to_threshold: Math.abs(pMal - 0.5),
      head_p_normal: { binary: 1 - pMal, subtype: 1 - pMal, iqoth: 1 - pMal },
      head_conflict_spread: 0.02,
      head_conflict: false,
      gatekeeper_cosine: 0.884,
      gatekeeper_threshold: 0.522,
      gatekeeper_margin: 0.362,
    },
    triage_state: "confident",
    reasons: [],
    config_version: "1.0.0",
  };
}

function makeExplainFixture() {
  const imgBytes = loadPngBytes("frontend/public/samples/adenocarcinoma.png");
  const b64 = `data:image/png;base64,${Buffer.from(imgBytes).toString("base64")}`;
  return {
    method: "layercam",
    model: "convnext_tiny",
    target: {
      head: "head_binary",
      class: "Malignant",
      requested: "auto",
      probability: 0.914,
    },
    heatmap_png_b64: b64,
    overlay_png_b64: b64,
    analysis_box: { x0: 10, y0: 10, x1: 500, y1: 500 },
    image_size: { width: 512, height: 512 },
    raw_peak: 0.842,
    lung_focus: {
      score: 0.673,
      lung_area_fraction: 0.312,
      quality: "ok",
      reason: "ok",
      num_components: 2,
      approximate: true,
    },
    notes: ["relative within this scan"],
    latency_ms: 195,
  };
}

function makeBenignDemoFixture(conflict = false) {
  return {
    scores: {
      normal: 0.145,
      benign: 0.782,
      malignant: 0.073,
    },
    flagged: true,
    threshold: 0.7,
    mode: "demo",
    demo: true,
    experimental: true,
    agreement_with_main: conflict ? "conflict" : "consistent",
    evidence: {
      benign_patients_validated: 3,
      benign_slices_validated: 22,
      val_benign_patients: 1,
      val_benign_slices: 10,
      test_benign_patients: 2,
      test_benign_slices: 12,
      hospital_count: 1,
      source: "IQ-OTH/NCCD",
    },
    notes: ["demo mode active"],
    config_version: "1.0.0",
  };
}

before(() => {
  fs.rmSync(BUILD_DIR, { recursive: true, force: true });
  fs.mkdirSync(SAMPLES_DIR, { recursive: true });

  const tscBin = path.join(FRONTEND_DIR, "node_modules", "typescript", "bin", "tsc");
  execFileSync(
    process.execPath,
    [
      tscBin,
      "--module",
      "commonjs",
      "--target",
      "ES2020",
      "--moduleResolution",
      "node",
      "--esModuleInterop",
      "--skipLibCheck",
      "--outDir",
      BUILD_DIR,
      path.join(FRONTEND_DIR, "src", "content", "reportCopy.ts"),
      path.join(FRONTEND_DIR, "src", "lib", "pdf", "types.ts"),
      path.join(FRONTEND_DIR, "src", "lib", "pdf", "sanitize.ts"),
      path.join(FRONTEND_DIR, "src", "lib", "pdf", "displayModel.ts"),
      path.join(FRONTEND_DIR, "src", "lib", "pdf", "sections.ts"),
      path.join(FRONTEND_DIR, "src", "lib", "pdf", "buildReportPdf.ts"),
    ],
    { cwd: FRONTEND_DIR, stdio: "inherit" }
  );

  ({ buildReportPdf } = require(path.join(BUILD_DIR, "lib", "pdf", "buildReportPdf.js")));
  ({ getReportDisplayModel } = require(path.join(BUILD_DIR, "lib", "pdf", "displayModel.js")));
  ({
    sanitizeCaseLabel,
    sanitizePdfText,
    createShortReportId,
    buildReportFilename,
    formatReportTimestamp,
  } = require(path.join(BUILD_DIR, "lib", "pdf", "sanitize.js")));
  ({ REPORT_COPY, BANNED_REPORT_TERMS } = require(path.join(BUILD_DIR, "content", "reportCopy.js")));
  ({ FORMAL_HEX } = require(path.join(BUILD_DIR, "lib", "pdf", "sections.js")));
});

test("sanitize helpers strip control chars, cap case label to 40, and build formal report No.", () => {
  assert.equal(sanitizeCaseLabel("  Case\u0000\u0007 12  "), "Case 12");
  assert.equal(sanitizeCaseLabel("A".repeat(80)).length, 40);
  assert.equal(sanitizePdfText("“Hello” — test • € 😀"), '"Hello" - test -');
  const dt = new Date(2026, 11, 31, 14, 5, 0);
  const reportNo = createShortReportId(dt);
  assert.match(reportNo, /^PA-20261231-[0-9A-F]{4}$/);
  assert.equal(buildReportFilename("PA-20261231-A1B2", dt), "PulmoAI_Report_20261231-1405_31A1B2.pdf");
  assert.match(formatReportTimestamp(dt), /^2026-12-31 14:05 \(UTC[+-]\d{2}:\d{2}\)$/);
});

test("shared display model keeps exact percentages aligned between UI and PDF", () => {
  const result = makeBaseResult({
    prediction: "Adenocarcinoma",
    probabilities: {
      Adenocarcinoma: 0.7234,
      "Large Cell Carcinoma": 0.1121,
      "Normal (Healthy Lung)": 0.0412,
      "Squamous Cell Carcinoma": 0.1233,
    },
    confidence_triage: makeConfidentTriage("Malignant", 0.9588),
    benign_check: makeBenignDemoFixture(true),
  });
  const display = getReportDisplayModel({
    result,
    explainResult: makeExplainFixture(),
    includeHeatmap: true,
    scanCheckPassed: true,
  });
  assert.equal(display.topScorePercentText, "72.34%");
  assert.equal(display.probabilities[0].scorePercentText, "72.34%");
  assert.equal(display.confidence.detectionPercentText, "95.9%");
  assert.equal(display.confidence.subtypeTop1PercentText, "71.2%");
  assert.equal(display.benign.benignPercentText, "78.2%");
  assert.equal(display.heatmap.lungFocusPercentText, "67.3%");
});

test("generates all 11 formal fixture PDFs under 2s and under 3 MB", async () => {
  const normalScan = loadPngBytes("frontend/public/samples/normal_lung.png");
  const adenoScan = loadPngBytes("frontend/public/samples/adenocarcinoma.png");
  const largeScan = loadPngBytes("frontend/public/samples/large_cell.png");
  const squamousScan = loadPngBytes("frontend/public/samples/squamous_cell.png");

  const largeImgPath = path.join(BUILD_DIR, "large_3000x2400.jpg");
  const smallImgPath = path.join(BUILD_DIR, "small_64x64.png");
  const logoSmallPath = path.join(BUILD_DIR, "logo_160.png");
  const adenoHeatPath = path.join(BUILD_DIR, "adeno_heatmap_mock.png");
  const adenoAbs = path.join(REPO_ROOT, "frontend/public/samples/adenocarcinoma.png");
  const logoAbs = path.join(REPO_ROOT, "frontend/public/logo.png");

  const pyHelper = [
    "from PIL import Image, ImageDraw",
    "import math",
    "im = Image.new('RGB', (1200, 960), (22, 28, 36))",
    "d = ImageDraw.Draw(im)",
    "d.ellipse((140, 120, 560, 840), outline=(200, 210, 220), width=18)",
    "d.ellipse((640, 120, 1060, 840), outline=(200, 210, 220), width=18)",
    `im.save(r'${largeImgPath}', quality=85)`,
    "sm = Image.new('RGB', (64, 64), (40, 50, 60))",
    "d2 = ImageDraw.Draw(sm)",
    "d2.ellipse((12, 12, 52, 52), fill=(120, 130, 140))",
    `sm.save(r'${smallImgPath}')`,
    `lg = Image.open(r'${logoAbs}').convert('RGBA')`,
    "bg = Image.new('RGBA', lg.size, (255, 255, 255, 255))",
    "bg.alpha_composite(lg)",
    `bg.convert('RGB').resize((160, 160), Image.Resampling.LANCZOS).save(r'${logoSmallPath}')`,
    `ct = Image.open(r'${adenoAbs}').convert('RGB')`,
    "w, h = ct.size",
    "ov = Image.new('RGB', (w, h))",
    "px = ct.load(); op = ov.load()",
    "cx, cy = int(w * 0.33), int(h * 0.44)",
    "for y in range(h):",
    "    for x in range(w):",
    "        r0, g0, b0 = px[x, y]",
    "        dx = (x - cx) / (w * 0.16); dy = (y - cy) / (h * 0.18)",
    "        heat = math.exp(-(dx * dx + dy * dy))",
    "        a = 0.58 * heat",
    "        hr = int(255 * min(1.0, heat * 1.6))",
    "        hg = int(200 * max(0.0, 1.0 - abs(heat - 0.5) * 2.0))",
    "        hb = int(220 * max(0.0, 1.0 - heat * 1.5))",
    "        op[x, y] = (int(r0 * (1 - a) + hr * a), int(g0 * (1 - a) + hg * a), int(b0 * (1 - a) + hb * a))",
    `ov.save(r'${adenoHeatPath}')`,
  ].join("\n");
  execFileSync("C:\\Python314\\python.exe", ["-c", pyHelper], { stdio: "inherit" });

  const largeBytes = new Uint8Array(fs.readFileSync(largeImgPath));
  const smallBytes = new Uint8Array(fs.readFileSync(smallImgPath));
  const adenoHeatBytes = new Uint8Array(fs.readFileSync(adenoHeatPath));
  const logoAsset = { bytes: new Uint8Array(fs.readFileSync(logoSmallPath)), format: "png", width: 160, height: 160, resized: true };

  const stamp = "2026-12-31 14:25 (UTC+05:30)";
  const secretFilename = "SECRET_PATIENT_SMITH_CT.png";

  const fixtures = [
    {
      name: "01_confident_normal",
      data: {
        reportId: "PA-20261231-A101",
        generatedAtIso: "2026-12-31T08:55:00Z",
        generatedAtDisplay: stamp,
        modelVersion: "3.0.0-v2-multitask",
        caseLabel: "Sample Normal 01",
        scanCheckPassed: true,
        includeHeatmap: false,
        includeReviewerNotes: true,
        result: makeBaseResult({ confidence_triage: makeConfidentTriage("Normal", 0.041) }),
      },
      assets: {
        scanImage: { bytes: normalScan, format: "png", width: 512, height: 512, originalWidth: 512, originalHeight: 512, resized: false },
        logoImage: logoAsset,
      },
      expect: [
        "PA-20261231-A101",
        "AUTOMATED LUNG CT ANALYSIS REPORT",
        "1. Scan details",
        "2. Result summary",
        "3. Model scores",
        "4. Confidence and reliability",
        "5. Important information",
        "6. Tool details",
        "7. Reviewer notes (blank)",
        "Figure 1.",
        "92.80%",
        "95.9%",
        REPORT_COPY.reviewerNotes.fixedText,
      ],
      forbid: [secretFilename],
    },
    {
      name: "02_malignant_with_heatmap",
      data: {
        reportId: "PA-20261231-B202",
        generatedAtIso: "2026-12-31T08:55:00Z",
        generatedAtDisplay: stamp,
        modelVersion: "3.0.0-v2-multitask",
        caseLabel: "Sample Adeno 02",
        scanCheckPassed: true,
        includeHeatmap: true,
        includeReviewerNotes: true,
        result: makeBaseResult({
          prediction: "Adenocarcinoma",
          probabilities: {
            Adenocarcinoma: 0.7234,
            "Large Cell Carcinoma": 0.1121,
            "Normal (Healthy Lung)": 0.0412,
            "Squamous Cell Carcinoma": 0.1233,
          },
          confidence_triage: makeConfidentTriage("Malignant", 0.9588),
        }),
        explainResult: makeExplainFixture(),
      },
      assets: {
        scanImage: { bytes: adenoScan, format: "png", width: 512, height: 512, originalWidth: 512, originalHeight: 512, resized: false },
        heatmapImage: { bytes: adenoHeatBytes, format: "png", width: 512, height: 512, originalWidth: 512, originalHeight: 512, resized: false },
        logoImage: logoAsset,
      },
      expect: [
        "PA-20261231-B202",
        "5. Model attention heatmap",
        "Figure 1.",
        "Figure 2.",
        "72.34%",
        "95.9%",
        "67.3%",
        "does not mark a tumor",
        "8. Reviewer notes (blank)",
      ],
      forbid: [secretFilename],
    },
    {
      name: "03_review_recommended",
      data: {
        reportId: "PA-20261231-C303",
        generatedAtIso: "2026-12-31T08:55:00Z",
        generatedAtDisplay: stamp,
        modelVersion: "3.0.0-v2-multitask",
        scanCheckPassed: true,
        includeHeatmap: false,
        includeReviewerNotes: true,
        result: makeBaseResult({
          prediction: "Squamous Cell Carcinoma",
          probabilities: {
            Adenocarcinoma: 0.214,
            "Large Cell Carcinoma": 0.122,
            "Normal (Healthy Lung)": 0.241,
            "Squamous Cell Carcinoma": 0.423,
          },
          confidence_triage: {
            ...makeConfidentTriage("Malignant", 0.759),
            triage_state: "review_recommended",
            overall_top3: [
              { class: "Squamous Cell Carcinoma", probability: 0.423 },
              { class: "Normal (Healthy Lung)", probability: 0.241 },
              { class: "Adenocarcinoma", probability: 0.214 },
            ],
            detection: {
              ...makeConfidentTriage("Malignant", 0.759).detection,
              level: "moderate",
            },
            reasons: [
              { code: "MODEL_DISAGREEMENT", text: "One of the three models leaned toward a different result." },
              { code: "SUBTYPE_UNCERTAIN", text: "The cancer type score is close between two choices." },
            ],
          },
        }),
      },
      assets: {
        scanImage: { bytes: squamousScan, format: "png", width: 512, height: 512, originalWidth: 512, originalHeight: 512, resized: false },
        logoImage: logoAsset,
      },
      expect: ["PA-20261231-C303", "REVIEW RECOMMENDED", "42.30%", "75.9%", "One of the three models leaned"],
      forbid: [secretFilename],
    },
    {
      name: "04_refer_to_radiologist",
      data: {
        reportId: "PA-20261231-D404",
        generatedAtIso: "2026-12-31T08:55:00Z",
        generatedAtDisplay: stamp,
        modelVersion: "3.0.0-v2-multitask",
        scanCheckPassed: true,
        includeHeatmap: false,
        includeReviewerNotes: true,
        result: makeBaseResult({
          prediction: "Large Cell Carcinoma",
          probabilities: {
            Adenocarcinoma: 0.295,
            "Large Cell Carcinoma": 0.341,
            "Normal (Healthy Lung)": 0.228,
            "Squamous Cell Carcinoma": 0.136,
          },
          confidence_triage: {
            ...makeConfidentTriage("Malignant", 0.562),
            triage_state: "refer_to_radiologist",
            overall_top3: [
              { class: "Large Cell Carcinoma", probability: 0.341 },
              { class: "Adenocarcinoma", probability: 0.295 },
              { class: "Normal (Healthy Lung)", probability: 0.228 },
            ],
            detection: {
              ...makeConfidentTriage("Malignant", 0.562).detection,
              level: "low",
            },
            signals: {
              ...makeConfidentTriage("Malignant", 0.562).signals,
              members_agree: 2,
              tta_views_agree: 3,
              gatekeeper_cosine: 0.561,
            },
            reasons: [
              { code: "LOW_CONFIDENCE", text: "Detection score fell below the review cutoff." },
              { code: "NEAR_DECISION_BOUNDARY", text: "The Normal vs cancer score sits close to the cutoff." },
              { code: "MODEL_DISAGREEMENT", text: "The three models did not agree on the same call." },
              { code: "TTA_INSTABILITY", text: "Results shifted when checked from slightly different angles." },
              { code: "NEAR_OOD_BOUNDARY", text: "This image is close to the edge of chest CT scans seen before." },
            ],
          },
        }),
      },
      assets: {
        scanImage: { bytes: largeScan, format: "png", width: 512, height: 512, originalWidth: 512, originalHeight: 512, resized: false },
        logoImage: logoAsset,
      },
      expect: ["PA-20261231-D404", "INCONCLUSIVE - REFER TO A RADIOLOGIST", "Leading model guess", "34.10%", "56.2%"],
      forbid: [secretFilename],
    },
    {
      name: "05_benign_demo_conflict",
      data: {
        reportId: "PA-20261231-E505",
        generatedAtIso: "2026-12-31T08:55:00Z",
        generatedAtDisplay: stamp,
        modelVersion: "3.0.0-v2-multitask",
        scanCheckPassed: true,
        includeHeatmap: true,
        includeReviewerNotes: true,
        result: makeBaseResult({
          prediction: "Adenocarcinoma",
          probabilities: {
            Adenocarcinoma: 0.618,
            "Large Cell Carcinoma": 0.142,
            "Normal (Healthy Lung)": 0.119,
            "Squamous Cell Carcinoma": 0.121,
          },
          confidence_triage: {
            ...makeConfidentTriage("Malignant", 0.881),
            triage_state: "review_recommended",
            reasons: [
              { code: "BENIGN_PATTERN_CONFLICT", text: "The separate benign nodule check disagreed with the main result." },
              { code: "SUBTYPE_UNCERTAIN", text: "Subtype scores are spread across multiple cancer types." },
            ],
          },
          benign_check: makeBenignDemoFixture(true),
        }),
        explainResult: makeExplainFixture(),
      },
      assets: {
        scanImage: { bytes: adenoScan, format: "png", width: 512, height: 512, originalWidth: 512, originalHeight: 512, resized: false },
        heatmapImage: { bytes: adenoHeatBytes, format: "png", width: 512, height: 512, originalWidth: 512, originalHeight: 512, resized: false },
        logoImage: logoAsset,
      },
      expect: [
        "PA-20261231-E505",
        "6. Benign nodule check, experimental",
        "7. Important information",
        "8. Tool details",
        "9. Reviewer notes (blank)",
        "DEMO NOTICE - EXPERIMENTAL PREVIEW ONLY",
        "78.2%",
        "THE TWO CHECKS DISAGREE",
        "Tested on 3 benign patients (22 slices)",
        "does not rule out cancer",
      ],
      forbid: [secretFilename],
    },
    {
      name: "06_missing_optional_data",
      data: {
        reportId: "PA-20261231-F606",
        generatedAtIso: "2026-12-31T08:55:00Z",
        generatedAtDisplay: stamp,
        modelVersion: "PulmoAI V2",
        scanCheckPassed: null,
        includeHeatmap: false,
        includeReviewerNotes: true,
        result: makeBaseResult(),
      },
      assets: { logoImage: logoAsset },
      expect: [
        "PA-20261231-F606",
        "1. Scan details",
        "2. Result summary",
        "3. Model scores",
        "4. Important information",
        "5. Tool details",
        "6. Reviewer notes (blank)",
        "92.80%",
        "Scan image could not be embedded",
      ],
      forbid: [secretFilename],
    },
    {
      name: "07_long_case_label_and_many_reasons",
      data: {
        reportId: "PA-20261231-A707",
        generatedAtIso: "2026-12-31T08:55:00Z",
        generatedAtDisplay: stamp,
        modelVersion: "3.0.0-v2-multitask",
        caseLabel: "LONG_LABEL_1234567890_ABCDEFGHIJKLMNOPQRST_EXTRA_IGNORED\u0007\n",
        scanCheckPassed: true,
        includeHeatmap: true,
        includeReviewerNotes: true,
        result: makeBaseResult({
          prediction: "Adenocarcinoma",
          probabilities: {
            Adenocarcinoma: 0.502,
            "Large Cell Carcinoma": 0.168,
            "Normal (Healthy Lung)": 0.19,
            "Squamous Cell Carcinoma": 0.14,
          },
          confidence_triage: {
            ...makeConfidentTriage("Malignant", 0.81),
            triage_state: "review_recommended",
            reasons: Array.from({ length: 8 }, (_, idx) => ({
              code: `REASON_${idx + 1}`,
              text: `Extra check note number ${idx + 1}: image texture and angle variations changed the model score slightly.`,
            })),
          },
          benign_check: makeBenignDemoFixture(true),
        }),
        explainResult: makeExplainFixture(),
      },
      assets: {
        scanImage: { bytes: adenoScan, format: "png", width: 512, height: 512, originalWidth: 512, originalHeight: 512, resized: false },
        heatmapImage: { bytes: adenoHeatBytes, format: "png", width: 512, height: 512, originalWidth: 512, originalHeight: 512, resized: false },
        logoImage: logoAsset,
      },
      expect: ["PA-20261231-A707", "50.20%", "LONG_LABEL_1234567890_ABCDEFGHIJKLMNOPQR"],
      forbid: ["EXTRA_IGNORED", secretFilename],
    },
    {
      name: "08_special_characters",
      data: {
        reportId: "PA-20261231-B808",
        generatedAtIso: "2026-12-31T08:55:00Z",
        generatedAtDisplay: stamp,
        modelVersion: "3.0.0-v2-multitask",
        caseLabel: "Café — “Slide” #8 😀",
        scanCheckPassed: true,
        includeHeatmap: false,
        includeReviewerNotes: true,
        result: makeBaseResult({
          confidence_triage: {
            ...makeConfidentTriage("Normal", 0.08),
            reasons: [{ code: "NOTE", text: "Angle “A” → “B” differed by ≤ 0.02% — café naïve 😀" }],
          },
        }),
      },
      assets: {
        scanImage: { bytes: normalScan, format: "png", width: 512, height: 512, originalWidth: 512, originalHeight: 512, resized: false },
        logoImage: logoAsset,
      },
      expect: ["PA-20261231-B808", "92.80%", "92.0%"],
      forbid: [secretFilename],
    },
    {
      name: "09_very_large_image_resized",
      data: {
        reportId: "PA-20261231-C909",
        generatedAtIso: "2026-12-31T08:55:00Z",
        generatedAtDisplay: stamp,
        modelVersion: "3.0.0-v2-multitask",
        scanCheckPassed: true,
        includeHeatmap: false,
        includeReviewerNotes: true,
        result: makeBaseResult({ confidence_triage: makeConfidentTriage("Normal", 0.03) }),
      },
      assets: {
        scanImage: { bytes: largeBytes, format: "jpeg", width: 1200, height: 960, originalWidth: 3000, originalHeight: 2400, resized: true },
        logoImage: logoAsset,
      },
      expect: ["PA-20261231-C909", "3000 x 2400 pixels", "Image resized for this report", "97.0%"],
      forbid: [secretFilename],
    },
    {
      name: "10_very_small_image",
      data: {
        reportId: "PA-20261231-D010",
        generatedAtIso: "2026-12-31T08:55:00Z",
        generatedAtDisplay: stamp,
        modelVersion: "3.0.0-v2-multitask",
        scanCheckPassed: true,
        includeHeatmap: false,
        includeReviewerNotes: true,
        result: makeBaseResult({ confidence_triage: makeConfidentTriage("Normal", 0.05) }),
      },
      assets: {
        scanImage: { bytes: smallBytes, format: "png", width: 64, height: 64, originalWidth: 64, originalHeight: 64, resized: false },
        logoImage: logoAsset,
      },
      expect: ["PA-20261231-D010", "64 x 64 pixels", "95.0%"],
      forbid: [secretFilename],
    },
    {
      name: "11_no_reviewer_notes",
      data: {
        reportId: "PA-20261231-E011",
        generatedAtIso: "2026-12-31T08:55:00Z",
        generatedAtDisplay: stamp,
        modelVersion: "3.0.0-v2-multitask",
        scanCheckPassed: true,
        includeHeatmap: true,
        includeReviewerNotes: false,
        result: makeBaseResult({
          prediction: "Adenocarcinoma",
          probabilities: {
            Adenocarcinoma: 0.7234,
            "Large Cell Carcinoma": 0.1121,
            "Normal (Healthy Lung)": 0.0412,
            "Squamous Cell Carcinoma": 0.1233,
          },
          confidence_triage: makeConfidentTriage("Malignant", 0.9588),
        }),
        explainResult: makeExplainFixture(),
      },
      assets: {
        scanImage: { bytes: adenoScan, format: "png", width: 512, height: 512, originalWidth: 512, originalHeight: 512, resized: false },
        heatmapImage: { bytes: adenoHeatBytes, format: "png", width: 512, height: 512, originalWidth: 512, originalHeight: 512, resized: false },
        logoImage: logoAsset,
      },
      expect: [
        "PA-20261231-E011",
        "1. Scan details",
        "2. Result summary",
        "3. Model scores",
        "4. Confidence and reliability",
        "5. Model attention heatmap",
        "6. Important information",
        "7. Tool details",
      ],
      forbid: ["Reviewer notes", REPORT_COPY.reviewerNotes.fixedText, secretFilename],
    },
  ];

  const manifest = [];
  for (const fx of fixtures) {
    const t0 = performance.now();
    const bytes = await buildReportPdf(fx.data, fx.assets);
    const ms = Math.round(performance.now() - t0);
    assert.ok(bytes.byteLength > 1000, `${fx.name} PDF unexpectedly tiny`);
    assert.ok(bytes.byteLength < 3 * 1024 * 1024, `${fx.name} exceeds 3 MB budget (${bytes.byteLength})`);
    assert.ok(ms < 2000, `${fx.name} took ${ms} ms (>= 2000 ms budget)`);

    const outPath = path.join(SAMPLES_DIR, `${fx.name}.pdf`);
    fs.writeFileSync(outPath, bytes);
    manifest.push({
      name: fx.name,
      pdfPath: outPath,
      sizeBytes: bytes.byteLength,
      buildMs: ms,
      expect: fx.expect,
      forbid: fx.forbid ?? [],
      caseLabelNotInMeta: fx.data.caseLabel ?? null,
      originalFilenameForbidden: secretFilename,
      expectBlankReviewerNotes: fx.data.includeReviewerNotes !== false,
    });
  }

  fs.writeFileSync(
    path.join(SAMPLES_DIR, "manifest.json"),
    JSON.stringify(
      {
        paletteHex: FORMAL_HEX,
        bannedTerms: BANNED_REPORT_TERMS,
        footerDisclaimer: REPORT_COPY.footerDisclaimer,
        reviewerFixedText: REPORT_COPY.reviewerNotes.fixedText,
        fixtures: manifest,
      },
      null,
      2
    )
  );
});
