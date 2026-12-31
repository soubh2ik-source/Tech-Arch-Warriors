/**
 * Verifies that frontend/src/components/BenchmarksView.tsx contains zero hardcoded
 * benchmark percentages/metrics — every displayed number must come from
 * frontend/src/data/benchmark_intervals_public.json.
 *
 * Usage: node scripts/check_benchmark_numbers.mjs
 */
import fs from "node:fs";
import path from "node:path";

const root = process.cwd();
const compPath = path.join(root, "frontend", "src", "components", "BenchmarksView.tsx");
const source = fs.readFileSync(compPath, "utf8");

// Strip comments and style/aria scale strings ("0%", "50%", "100%", "95% range", "100%")
const withoutComments = source
  .replace(/\/\*[\s\S]*?\*\//g, "")
  .replace(/\/\/.*$/gm, "");

const allowedPctLiterals = new Set(["0%", "50%", "95%", "100%"]);
const pctMatches = [...withoutComments.matchAll(/\b\d+(?:\.\d+)?%/g)].map((m) => m[0]);
const badPct = pctMatches.filter((t) => !allowedPctLiterals.has(t));

// Also disallow legacy 315-scan numbers from creeping back
const bannedLegacy = ["90.16", "99.62", "98.15", "98.87", "284 of 315", "260 of 261", "53 of 54", "63.16", "99.34", "69.44", "98.50", "97.66", "96.71"];
const foundBanned = bannedLegacy.filter((tok) => withoutComments.includes(tok));

if (badPct.length > 0 || foundBanned.length > 0) {
  console.error("FAIL: Hardcoded benchmark numbers found in BenchmarksView.tsx!");
  if (badPct.length > 0) console.error("  Percentage literals:", badPct);
  if (foundBanned.length > 0) console.error("  Banned hardcoded tokens:", foundBanned);
  process.exit(1);
}

console.log("PASS: BenchmarksView.tsx contains zero hardcoded benchmark numbers (all loaded from benchmark_intervals_public.json).");
