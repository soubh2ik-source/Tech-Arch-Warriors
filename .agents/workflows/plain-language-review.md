---
description: Checklist for reviewing and enforcing plain-language UI copy on the current branch.
---

# Plain-Language Review Workflow

Run this checklist whenever adding, changing, or reviewing user-visible text in PulmoAI.

1. **List changed strings:** Inspect `git diff` across `frontend/src/` and user-visible message blocks in `backend/`. Add any new or updated strings (including `aria-label`, `alt`, `title`, placeholders, metadata, and error messages) to `docs/copy-inventory.csv`.
2. **Check the always-on rule:** Verify each string against `.agents/rules/plain-language-ui.md`:
   - Short sentences (~20 words or fewer, one idea each).
   - Everyday words; technical or medical terms paired with a `GlossaryTooltip` (`frontend/src/content/glossary.ts`).
   - Action buttons say what they do.
   - No raw numbers, abbreviations, internal state names, or error codes shown outside `"Technical details"` (`data-technical-details`).
   - Errors say what happened, why, and what to do next.
   - Disclaimers stay clear and strong; no `"safe"`, `"clear"`, `"harmless"`, or `"guarantee"` claims.
3. **Run automated copy check:**
   ```powershell
   cd frontend
   npm run check:copy
   ```
   Fix every jargon, readability, or number-preservation failure.
4. **Update glossary & changelog:** Add new terms to `frontend/src/content/glossary.ts` and `docs/plain-language-glossary.md`. Record every text change in `docs/copy-changelog.md`. Flag uncertain medical statements in `docs/copy-needs-expert-review.md`.
5. **Cold-read check:** Read every changed screen and error state as a first-time visitor with no medical or AI background. Record any remaining confusion in `reports/cold_read.md` and fix it before finishing.
6. **Verify:** Run `npm run lint`, `npm run type-check`, and `npm run build` in `frontend/`. If backend messages changed, run `pytest` on the affected backend tests.
