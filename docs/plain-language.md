# Plain-Language Tooling & Guide

This repository enforces plain, everyday language for all user-visible text through:

1. **Always-on rule:** [`.agents/rules/plain-language-ui.md`](../.agents/rules/plain-language-ui.md)
2. **Review workflow:** [`.agents/workflows/plain-language-review.md`](../.agents/workflows/plain-language-review.md)
3. **Single-source glossary:** [`frontend/src/content/glossary.ts`](../frontend/src/content/glossary.ts) (readable table: [`docs/plain-language-glossary.md`](plain-language-glossary.md))
4. **Accessible tooltip:** [`frontend/src/components/GlossaryTooltip.tsx`](../frontend/src/components/GlossaryTooltip.tsx)
5. **Automated copy check:** [`scripts/check-copy.mjs`](../scripts/check-copy.mjs)

## How to Run the Copy Check

From `frontend/`:
```powershell
npm run check:copy
```
Or from the repo root:
```powershell
node scripts/check-copy.mjs
```

### What `check:copy` Checks
1. **Jargon scan:** Flags terms from the configurable `JARGON_TERMS` list (`ensemble`, `TTA`, `OOD`, `gatekeeper`, `logit`, `softmax`, `calibrated`, `AUC`, `ROC`, `ECE`, `AURC`, `sensitivity`, `specificity`, `F1`, `Grad-CAM`, `CNN`, `transformer`, `backbone`, `embedding`, `manifold`, `centroid`, `cosine`, `inference`, `preprocessing`, `checkpoint`, `tensor`, and medical acronyms/codes) when they appear outside allowed blocks.
2. **Readability check:** Estimates Flesch-Kincaid grade level for any user-visible string with 12 or more words and fails if above Grade `9.0`.
3. **Number preservation:** Verifies key baseline figures from `docs/copy-inventory.csv` remain present in the codebase.

### Allowlist Rules
Technical details belong inside `<details data-technical-details>` (or elements carrying `data-technical-details`), which `check:copy` explicitly skips after the plain-language explanation has already been shown. Machine error codes (`code: "OUT_OF_DISTRIBUTION_ANATOMY"`, etc.) and API field keys remain unchanged and are skipped cleanly.
