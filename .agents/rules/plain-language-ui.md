---
description: Always-on plain-language writing rule for every piece of user-visible text and message in PulmoAI.
trigger: always_on
---

# Plain-Language UI Rule

Every word a user can see or hear in PulmoAI must be simple enough for a first-time visitor with no medical or AI background.

## Scope
- **Applies to:** page titles, headings, buttons, labels, tooltips, placeholders, loading text, empty states, error messages, modals, report text, benchmark captions, image `alt` text, `aria-label`s, and backend messages shown in the UI.
- **Does NOT apply to:** code identifiers, API field names, machine error codes, logs, code comments, or developer documentation.

## Audience
A person who has never seen this project and has no medical or AI background.

## How to Write
1. **Short sentences:** About 20 words or fewer, one idea per sentence, roughly an 8th-grade reading level.
2. **Everyday words:** Prefer common words. If a technical or medical word is unavoidable, say it in plain words first, put the term in brackets, and add a glossary tooltip.
3. **Action buttons:** Say what the button **does** (`"Check this scan"`), not how the system works (`"Run Tri-Ensemble Consensus"`).
4. **Explain every number:** Never show a bare number, score, or abbreviation without a one-line meaning in plain words.
5. **Helpful errors:** Say what happened, why in a short phrase, and what to do next. Never blame the user. Never show machine error codes on screen.
6. **One name per idea:** Use the exact name from `frontend/src/content/glossary.ts` everywhere. Use **`PulmoAI`** as the product name everywhere.
7. **Calm and respectful:** Never alarming and never falsely reassuring.
8. **No filler:** No slang, idioms, or unexplained abbreviations.
9. **Accessible labels:** `alt` text and `aria-label`s follow these exact same rules.
10. **Hide technical depth:** Model names, math, and technical metrics belong inside an expandable **"Technical details"** section (`data-technical-details`), placed after a plain-language explanation.

## Safety First (Overrides Simplicity)
- Never change meaning or weaken/remove a medical disclaimer. Rewrite it more clearly and keep it visible.
- Never overstate accuracy or imply a diagnosis, cure, or clearance (do not use `"safe"`, `"clear"`, `"harmless"`, or `"guarantee"` for results).
- Never alter a number or invent medical facts. Flag uncertain medical text in `docs/copy-needs-expert-review.md`.

## Required Steps Whenever You Add or Change UI Text
1. Write a short copy sheet (every new string + any new glossary terms) in your plan before coding.
2. Reuse exact names from `frontend/src/content/glossary.ts`.
3. Run `npm run check:copy` in `frontend/` and fix any violations.
4. Update `frontend/src/content/glossary.ts`, `docs/plain-language-glossary.md`, and `docs/copy-changelog.md`.
5. Summarize the new/changed copy — and anything needing expert review — in your final response.

## Handling Task Prompts With Technical Wording
If a task prompt gives exact wording that breaks this rule, keep its meaning and safety caveats, rewrite it in plain words, and list the change in your final summary.

## Examples (Before → After)
- `"Run Tri-Ensemble Consensus"` → `"Check this scan"`
- `"Gatekeeper"` → `"Scan check"`
- `OUT_OF_DISTRIBUTION_ANATOMY` shown raw → `"This does not look like a chest CT scan. Please upload a CT image of the chest."`
- `"Latency 285 ms"` → `"Result in under half a second"`
- `"Awaiting Inference"` → `"Ready to check"`
- `"Zero missed cancer guarantee"` → `"In the past test, no cancers were missed. This is not a guarantee for new scans."`
