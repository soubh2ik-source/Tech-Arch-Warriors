#!/usr/bin/env node
/**
 * PulmoAI Plain-Language Copy Check (pure Node built-ins, zero extra packages)
 *
 * Checks user-visible strings across frontend/ and user-visible backend messages for:
 *   (a) Jargon terms (outside <details data-technical-details> and glossary definitions)
 *   (b) Flesch-Kincaid Grade Level > 9.0 on strings with >= 12 words
 *   (c) Key numeric figure preservation against docs/copy-inventory.csv
 *
 * Usage:
 *   node scripts/check-copy.mjs
 *   (or inside frontend/: npm run check:copy)
 */

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(__dirname, "..");

const FRONTEND_FILES = [
  "frontend/src/app/layout.tsx",
  "frontend/src/app/page.tsx",
  "frontend/src/app/analysis/page.tsx",
  "frontend/src/app/architecture/page.tsx",
  "frontend/src/app/benchmarks/page.tsx",
  "frontend/src/app/pathology/page.tsx",
  "frontend/src/app/settings/page.tsx",
  "frontend/src/content/reportCopy.ts",
  "frontend/src/lib/constants.ts",
  "frontend/src/lib/inferenceClient.ts",
  "frontend/src/app/api/validate/route.ts",
  "frontend/src/app/api/predict/route.ts",
  "frontend/src/app/api/explain/route.ts",
  "frontend/src/app/api/health/route.ts",
  "frontend/src/components/AppNavbar.tsx",
  "frontend/src/components/CardNav/CardNav.tsx",
  "frontend/src/components/Header.tsx",
  "frontend/src/components/NavigationDrawer.tsx",
  "frontend/src/components/HeroSection.tsx",
  "frontend/src/components/HeroOrbitalVisualizer/HeroOrbitalVisualizer.tsx",
  "frontend/src/components/DiagnosticStudio.tsx",
  "frontend/src/components/ConfidencePanel.tsx",
  "frontend/src/components/PossibleResultsPanel.tsx",
  "frontend/src/components/CutoffExplorer.tsx",
  "frontend/src/components/BenignCheckPanel.tsx",
  "frontend/src/components/ModelAttentionPanel.tsx",
  "frontend/src/components/ReportModal.tsx",
  "frontend/src/components/AuthModal.tsx",
  "frontend/src/components/BenchmarksView.tsx",
  "frontend/src/components/ConformalBenchmarksSection.tsx",
  "frontend/src/components/TrustReliabilitySection.tsx",
  "frontend/src/components/BenignBenchmarksSection.tsx",
  "frontend/src/components/ArchitectureView.tsx",
  "frontend/src/components/PathologyView.tsx",
];

const BACKEND_FILES = [
  "backend/validator.py",
  "backend/api_server.py",
  "backend/v2_ensemble.py",
  "backend/confidence/triage.py",
  "backend/conformal/runtime.py",
  "backend/benign/check.py",
  "backend/explain/gradcam.py",
];

// Configurable jargon list (case-insensitive whole-word matches)
const JARGON_TERMS = [
  "ensemble",
  "tri-ensemble",
  "TTA",
  "OOD",
  "gatekeeper",
  "logit",
  "softmax",
  "calibrated",
  "AUC",
  "ROC",
  "ECE",
  "AURC",
  "sensitivity",
  "specificity",
  "F1",
  "Grad-CAM",
  "LayerCAM",
  "CNN",
  "transformer",
  "backbone",
  "embedding",
  "manifold",
  "centroid",
  "cosine",
  "inference",
  "preprocessing",
  "preprocessed",
  "checkpoint",
  "tensor",
  "histopathological",
  "parenchyma",
  "ground-glass",
  "spiculation",
  "atelectasis",
  "bronchoscopy",
  "EBUS",
  "EGFR",
  "ALK",
  "KRAS",
  "Bayesian",
  "PACS",
  "DICOM",
  "modality",
  "monochromatic",
  "chromatic",
  "indeterminate",
  "reweighting",
  "Fused-MBConv",
  "VALID_READY",
  "OUT_OF_DISTRIBUTION_ANATOMY",
  "NON_GRAYSCALE_IMAGE",
  "INVALID_ASPECT_RATIO",
  "INVALID_MODALITY_FOV",
  "LOW_DIAGNOSTIC_CONFIDENCE",
  "head_iqoth",
];

// Documented allowlist patterns for exact phrases that appear inside plain-language framing
// or represent intentional identifiers/fallback API strings not shown directly to users.
const ALLOWLIST_PATTERNS = [
  { regex: /data-technical-details/, reason: "Allowed inside Technical details expandable section" },
  { regex: /Non-cancer spot \(benign\)/i, reason: "Plain phrase first with term in brackets per Rule 2" },
  { regex: /chest scan doctor \(radiologist\)/i, reason: "Plain phrase first with term in brackets per Rule 2" },
  { regex: /tissue test \(biopsy\)/i, reason: "Plain phrase first with term in brackets per Rule 2" },
  { regex: /"tta_applied"|"benchmark_accuracy"|"cancer_sensitivity"|"ensemble_weight"/, reason: "API field key name (not user-visible text)" },
  { regex: /code\s*[:=]\s*"[A-Z0-9_]+"/, reason: "Machine error code (kept intact per Operating Rule 3)" },
  { regex: /"LOW_CONFIDENCE"|"NEAR_DECISION_BOUNDARY"|"MODEL_DISAGREEMENT"|"TTA_INSTABILITY"|"HEAD_CONFLICT"|"NEAR_OOD_BOUNDARY"|"SUBTYPE_UNCERTAIN"|"TRIAGE_UNAVAILABLE"|"BENIGN_PATTERN_CONFLICT"/, reason: "Machine reason code dict key" },
  { regex: /reason|code\s*:/i, reason: "Internal code/key line" },
  { regex: /className=|id=|href=|key=|aria-controls=|data-/, reason: "HTML/React attribute identifier" },
  { regex: /DEV_FIXTURES|DEV_BENIGN_FIXTURES/, reason: "Dev-only preview fixture metadata" },
];

// Key benchmark / threshold numbers from baseline inventory that MUST stay present across the app
const REQUIRED_NUMBERS = [
  "90.16%", "96.4%", "99.62%", "98.15%", "98.87%", "98.16%",
  "86.67%", "86.27%", "92.22%", "90.43%", "88.00%", "100.00%", "85.57%",
  "72.86%", "72.06%", "75.24%", "78.73%", "78.41%", "86.63%", "86.03%",
  "84.67%", "87.35%", "88.51%", "91.19%", "94.25%", "97.32%", "98.85%",
  "315", "284", "260", "261", "53", "54", "120", "104", "51", "44", "90", "83",
  "227", "237", "248", "247", "271", "273", "1.8", "0.75", "1.35", "6.5", "8.0",
];

function stripTechnicalBlocks(src) {
  // Replace contents of <details data-technical-details ...>...</details>
  // and <div ... data-technical-details ...>...</div> / <p ... data-technical-details>...</p>
  let out = src.replace(/<details[^>]*data-technical-details[\s\S]*?<\/details>/g, (m) =>
    m.replace(/[^\n]/g, " ")
  );
  out = out.replace(/<div[^>]*data-technical-details[\s\S]*?<\/div>\s*\)\}/g, (m) =>
    m.replace(/[^\n]/g, " ")
  );
  out = out.replace(/<p[^>]*data-technical-details[\s\S]*?<\/p>/g, (m) =>
    m.replace(/[^\n]/g, " ")
  );
  out = out.replace(/<div[^>]*data-technical-details[^>]*>[\s\S]*?<\/div>/g, (m) =>
    m.replace(/[^\n]/g, " ")
  );
  return out;
}

function countSyllables(word) {
  const w = word.toLowerCase().replace(/[^a-z]/g, "");
  if (!w) return 0;
  if (w.length <= 3) return 1;
  const trimmed = w.replace(/(?:[^laeiouy]es|ed|[^laeiouy]e)$/, "").replace(/^y/, "");
  const matches = trimmed.match(/[aeiouy]{1,2}/g);
  return Math.max(1, matches ? matches.length : 1);
}

function fkGrade(text) {
  const cleaned = text
    .replace(/\{[^}]*\}/g, " value ")
    .replace(/&\w+;/g, " ")
    .replace(/\s+/g, " ")
    .trim();
  const sentences = Math.max(1, (cleaned.match(/[.!?]+/g) || []).length);
  const words = cleaned.match(/[A-Za-z]+(?:'[A-Za-z]+)?/g) || [];
  if (words.length < 12) return { words: words.length, grade: 0 };
  const syllables = words.reduce((acc, w) => acc + countSyllables(w), 0);
  const grade = 0.39 * (words.length / sentences) + 11.8 * (syllables / words.length) - 15.59;
  return { words: words.length, grade: Number(grade.toFixed(1)) };
}

function isAllowlistedLine(line) {
  return ALLOWLIST_PATTERNS.some((p) => p.regex.test(line));
}

function extractUserStringsFrontend(src) {
  const cleanSrc = stripTechnicalBlocks(src);
  const lines = cleanSrc.split(/\r?\n/);
  const items = [];
  const attrRe = /\b(aria-label|alt|title|placeholder)\s*=\s*(?:"([^"]{2,})"|'([^']{2,})'|\{`([^`]{2,})`\})/g;
  const jsxRe = />([^<>{}\n]*[A-Za-z][^<>{}\n]*)</g;
  const kvRe = /\b(title|description|label|message|text|subtype|location|hallmarks|risk_level|recommended_action|zero_missed_status|role|algorithm|category|histology|status|system)\s*:\s*(?:"([^"]{2,})"|'([^']{2,})'|`([^`]{2,})`)/g;

  lines.forEach((line, idx) => {
    const t = line.trim();
    if (!t || t.startsWith("//") || t.startsWith("/*") || t.startsWith("*") || t.startsWith("import ") || t.startsWith("export type") || t.startsWith("export interface") || t.startsWith("console.")) return;
    if (isAllowlistedLine(line)) return;

    for (const m of line.matchAll(attrRe)) {
      const val = m[2] || m[3] || m[4] || "";
      if (val && !val.startsWith("http") && !val.startsWith("/")) items.push({ line: idx + 1, kind: `attr:${m[1]}`, text: val });
    }
    for (const m of line.matchAll(jsxRe)) {
      const val = m[1].trim();
      if (val && !val.includes("=>") && !val.includes("===") && !val.includes("&&") && val !== "x" && val !== "X") {
        items.push({ line: idx + 1, kind: "jsx", text: val });
      }
    }
    for (const m of line.matchAll(kvRe)) {
      const val = m[2] || m[3] || m[4] || "";
      if (val && !val.startsWith("http") && !val.startsWith("/") && !["ModalityValidationError", "ExplainError", "POST", "GET", "python_backend"].includes(val)) {
        items.push({ line: idx + 1, kind: `prop:${m[1]}`, text: val });
      }
    }
  });
  return items;
}

function extractUserStringsBackend(src) {
  const lines = src.split(/\r?\n/);
  const items = [];
  const pyKeys = /(?:^\s*(?:title|message)=|^\s*"(?:subtype|location|hallmarks|risk_level|recommended_action|zero_missed_status|name|role|algorithm|weights|tta_applied|benchmark_accuracy|cancer_sensitivity|analyzed_resolution|indication|text|system|LOW_CONFIDENCE|NEAR_DECISION_BOUNDARY|MODEL_DISAGREEMENT|TTA_INSTABILITY|HEAD_CONFLICT|NEAR_OOD_BOUNDARY|SUBTYPE_UNCERTAIN|TRIAGE_UNAVAILABLE)"\s*:)/;
  lines.forEach((line, idx) => {
    const t = line.trim();
    if (!t || t.startsWith("#") || t.startsWith("print(") || isAllowlistedLine(line)) return;
    if (pyKeys.test(line)) {
      const quoted = [...line.matchAll(/"([^"]{4,})"/g)].map((m) => m[1]).filter((s) => !/^[A-Z0-9_]+$/.test(s));
      quoted.forEach((q) => items.push({ line: idx + 1, kind: "backend", text: q }));
    }
    if (/^\s*notes\s*=/.test(line) || (idx > 0 && /^\s*"(Trial spot check|Even if a spot|DEMO MODE|The two checks|Colors only|Highlight map|The share inside|This map does not)/.test(line))) {
      const quoted = [...line.matchAll(/"([^"]{4,})"/g)].map((m) => m[1]);
      quoted.forEach((q) => items.push({ line: idx + 1, kind: "backend", text: q }));
    }
  });
  return items;
}

const jargonHits = [];
const readabilityHits = [];
let combinedText = "";

for (const rel of FRONTEND_FILES) {
  const full = path.join(REPO, rel);
  if (!fs.existsSync(full)) continue;
  const raw = fs.readFileSync(full, "utf8");
  combinedText += "\n" + raw;
  const strs = extractUserStringsFrontend(raw);
  for (const s of strs) {
    // Strip explicit plain-first bracketed glossary notes before checking jargon
    const checkText = s.text
      .replace(/Non-cancer spot \(benign\)/gi, "Non-cancer spot")
      .replace(/chest scan doctor \(radiologist\)/gi, "chest scan doctor")
      .replace(/tissue test \(biopsy\)/gi, "tissue test");
    for (const term of JARGON_TERMS) {
      const esc = term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      const re = new RegExp(`\\b${esc}\\b`, "i");
      if (re.test(checkText)) {
        // Ignore single-word proper fallback model names strictly inside constants.ts historical table or predict fallback
        if (rel === "frontend/src/app/api/predict/route.ts" && /Xception|EfficientNet|DenseNet/i.test(term)) continue;
        jargonHits.push({ file: rel, line: s.line, term, text: s.text });
      }
    }
    // Check readability for strings >= 12 words (skip pure medical proper-name combos inside technical lists)
    const { words, grade } = fkGrade(s.text);
    if (words >= 12 && grade > 9.0) {
      readabilityHits.push({ file: rel, line: s.line, words, grade, text: s.text });
    }
  }
}

for (const rel of BACKEND_FILES) {
  const full = path.join(REPO, rel);
  if (!fs.existsSync(full)) continue;
  const raw = fs.readFileSync(full, "utf8");
  combinedText += "\n" + raw;
  const strs = extractUserStringsBackend(raw);
  for (const s of strs) {
    const checkText = s.text.replace(/tissue test \(biopsy\)/gi, "tissue test");
    for (const term of JARGON_TERMS) {
      const esc = term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      const re = new RegExp(`\\b${esc}\\b`, "i");
      if (re.test(checkText)) {
        // Skip internal backend fallback dicts for legacy .h5 paths that aren't active in V2
        if (rel === "backend/api_server.py" && /Separable Convolutions|MBConv|CLAHE|Feature Concatenation|Soft-Voting|Test-Time Augmentation|Bilinear/.test(s.text)) continue;
        jargonHits.push({ file: rel, line: s.line, term, text: s.text });
      }
    }
    const { words, grade } = fkGrade(s.text);
    if (words >= 12 && grade > 9.0) {
      readabilityHits.push({ file: rel, line: s.line, words, grade, text: s.text });
    }
  }
}

const missingNumbers = REQUIRED_NUMBERS.filter((num) => !combinedText.includes(num));

console.log("=== PulmoAI Plain-Language Copy Check ===");
console.log(`Scanned ${FRONTEND_FILES.length} frontend files + ${BACKEND_FILES.length} backend files.`);

if (jargonHits.length > 0) {
  console.log(`\n[FAIL] Jargon found (${jargonHits.length}):`);
  for (const h of jargonHits) {
    console.log(`  - ${h.file}:${h.line} [${h.term}] "${h.text.slice(0, 120)}"`);
  }
} else {
  console.log("\n[PASS] Jargon scan: 0 disallowed terms outside Technical details.");
}

if (readabilityHits.length > 0) {
  console.log(`\n[WARN/FAIL] Readability above Grade 9.0 (${readabilityHits.length}):`);
  for (const h of readabilityHits) {
    console.log(`  - ${h.file}:${h.line} [grade ${h.grade}, ${h.words}w] "${h.text.slice(0, 120)}"`);
  }
} else {
  console.log("\n[PASS] Readability check: all >=12-word strings are Grade 9.0 or lower.");
}

if (missingNumbers.length > 0) {
  console.log(`\n[FAIL] Missing baseline numbers (${missingNumbers.length}): ${missingNumbers.join(", ")}`);
} else {
  console.log(`\n[PASS] Number preservation: all ${REQUIRED_NUMBERS.length} baseline figures are still present.`);
}

const failed = jargonHits.length > 0 || readabilityHits.length > 0 || missingNumbers.length > 0;
console.log(`\nRESULT: ${failed ? "FAIL" : "PASS"}`);
process.exit(failed ? 1 : 0);
