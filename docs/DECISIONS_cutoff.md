# Cutoff Explorer — Decisions Log

**Date:** 2027-01-01
**Branch:** `feature/cutoff-explorer` (from `main` @ `1342083`; prior `feature/conformal-sets` WIP stashed safely in `stash@{0}`).

| ID | Decision | Reason & Evidence |
| :--- | :--- | :--- |
| **D1** | Define single source of truth `apply_cutoff_decision` in both `backend/decision.py` and `frontend/src/lib/decision.ts` | Verified identically against `tests/fixtures/decision_vectors.json` including boundary `p == cutoff`, split cancer mass vs `argmax`, and extreme cutoffs `0.0` / `1.0`. |
| **D2** | Expose additive `decision` object on `/api/predict` and `model_fingerprint` on `/api/health` | Uses exact unrounded fused `P(Malignant)` (`v2_out["p_bin"][1]`) without altering any existing response field or changing the server's stateless default (`0.50`). |
| **D3** | Keep custom cutoff session-only in React state (`page.tsx`), resetting to `0.50` on every new scan | Never written to `localStorage`, `sessionStorage`, URL params, cookies, or backend. |
| **D4** | Select presets strictly inside pure function `select_presets_from_val(val_scores, val_y, val_groups)` | Unit test verifies `TEST` rows never enter preset selection. |
| **D5** | Keep exact `VAL`-computed presets (`standard=0.50`, `balanced=0.50`, `catch_more=0.65`, `fewer_false_alarms=0.19`) and explain the inversion plainly | `VAL` (`192` slices / `35` units) had **zero binary errors** across the wide empty gap `[0.19, 0.63]`: 45 cutoffs tied on Youden's `J = 1.000`, so the highest cutoff keeping sens ≥ `99%` landed at `0.65` (above `0.50`) and the lowest keeping spec ≥ `99%` landed at `0.19` (below `0.50`). We never peeked at `TEST` or manually altered those cutoffs. |
| **D6** | Use stratified cluster bootstrap (`B=2,000` grid / `B=10,000` key cutoffs & AUC) + exact unit-level Clopper-Pearson bounds for degenerate `0%`/`100%` cells | Reuses `scripts/benchmark_intervals/stats.py` and never renders `"100 to 100"`. |
| **D7** | Plain SVG responsive charts (`Trade-off chart` + `Score spread`) | Zero new dependencies; full keyboard/ARIA/mobile/reduced-motion support; text equivalents for every chart. |
| **D8** | Leave `backend/confidence/` unchanged and show `"Checks like this were tested at the standard cutoff."` | Prevents misleading users into assuming confidence triage guarantees hold at custom cutoffs. |
| **D9** | Leave `deploy/smoke_routes.json` unchanged | No new HTTP route added. |
