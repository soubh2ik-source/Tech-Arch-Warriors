import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import ts from "typescript";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(__dirname, "../..");
const SRC = path.join(REPO, "frontend/src/lib/decision.ts");
const BUILD_DIR = path.join(REPO, "frontend/.decision-test-build");
const VECTORS = JSON.parse(fs.readFileSync(path.join(REPO, "tests/fixtures/decision_vectors.json"), "utf8"));

async function loadDecisionModule() {
  fs.mkdirSync(BUILD_DIR, { recursive: true });
  const raw = fs.readFileSync(SRC, "utf8");
  const transpiled = ts.transpileModule(raw, {
    compilerOptions: {
      module: ts.ModuleKind.ES2022,
      target: ts.ScriptTarget.ES2022,
    },
  });
  const outFile = path.join(BUILD_DIR, "decision.mjs");
  fs.writeFileSync(outFile, transpiled.outputText, "utf8");
  return await import(`file://${outFile.replace(/\\/g, "/")}`);
}

test("decision.ts matches shared Python/TS test vectors", async () => {
  const mod = await loadDecisionModule();
  for (const vec of VECTORS.vectors) {
    const out = mod.applyCutoffDecision(
      vec.probabilities,
      vec.cutoff,
      vec.p_malignant_override
    );
    assert.equal(out.binary_label, vec.expected_binary_label, vec.name);
    assert.equal(out.predicted_class, vec.expected_predicted_class, vec.name);
    assert.equal(out.top_cancer_type, vec.expected_top_cancer_type, vec.name);
    assert.ok(Math.abs(out.p_malignant - vec.expected_p_malignant) <= 1e-9, vec.name);
  }
});

test("computeExamplePer1000 matches exact known case", async () => {
  const mod = await loadDecisionModule();
  for (const c of VECTORS.example_1000_cases) {
    const res = mod.computeExamplePer1000(c.cancer_per_1000, c.tpr, c.tnr);
    assert.ok(Math.abs(res.cancers_caught - c.expected_cancers_caught) <= 1e-9);
    assert.ok(Math.abs(res.cancers_missed - c.expected_cancers_missed) <= 1e-9);
    assert.ok(Math.abs(res.false_alarms - c.expected_false_alarms) <= 1e-9);
    assert.ok(Math.abs(res.healthy_correct - c.expected_healthy_correct) <= 1e-9);
    assert.ok(Math.abs(res.flagged_truly_cancer_share - c.expected_ppv) <= 1e-6);
  }
});
