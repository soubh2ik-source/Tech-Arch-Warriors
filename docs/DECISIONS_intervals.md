# Decisions Log: Benchmark Confidence Intervals (`feature/benchmark-intervals`)

## D1. Working Tree Stash & Branch Creation
- Before creating `feature/benchmark-intervals` from `main` (`931d69e`), uncommitted work on `feature/public-backend-deploy` was stashed with `git stash push -u` as `stash@{0}`. Prior stashes (`feature/pdf-report-export + plain-language-ui` and `chore/plain-language-ui`) remain untouched at `stash@{1}` and `stash@{2}`.

## D2. Reuse Existing Libraries Only
- NumPy `2.4.6`, SciPy `1.18.0`, and Matplotlib `3.11.2` are already installed locally. All Wilson, Clopper-Pearson, stratified cluster bootstrap, and forest plot utilities are implemented directly in `scripts/benchmark_intervals/` with zero new dependencies.

## D3. Pre-Processed Cache & Zero-Leakage Privacy
- Predictions are generated from the existing `data/processed/ct_288_3ch.npy` cache using the exact production 5-view TTA path (`make_tta_views`, `to_tensor_batch`, `fuse_binary_and_subtype`, `calibration.json` weights `0.4/0.4/0.2`, `malig_threshold=0.5`, `iq_blend=0.0`).
- `reports/cache/test_predictions_v2.csv` stores only opaque IDs (`slice_id`, `group_id`, `dataset`), integer/string labels, probabilities, predicted label, and model weight SHA-256 hashes — **no images, no file paths, no personal data**.

## D4. Replacing Hardcoded Legacy 315-Scan UI in `BenchmarksView.tsx`
- On `main`, `BenchmarksView.tsx` still displays hardcoded legacy single-hospital 315-image KPI cards (`90.16%`, `99.62%`, `98.15%`, `0 (Zero)`, `Macro F1: 98.87%`) even though the V2 audit showed `270/315` test images leaked scan groups across train/test.
- Decision: Replace those hardcoded blocks in `BenchmarksView.tsx` with data-driven V2 benchmark cards, interval bars, a 4-class `chest_ct` confusion matrix (from held-out test cache), per-backbone table, and a clearly labeled **non-paired** Legacy vs V2 table — all loaded from `frontend/src/data/benchmark_intervals_public.json`. Preserve the existing `TrustReliabilitySection` and `BenignBenchmarksSection` components below.

## D5. Outward Rounding & Plain-Language Wording
- `.agent/rules/plain-language-ui.md` is not present on `main` (it lives in a stashed branch), so we follow its plain-language guidelines directly: short sentences, everyday words (`"most likely between X% and Y%"`, `"Small test"`, `"tested on 171 slices from 11 patients"`), statistical jargon kept inside an expandable **Technical details** section.
- Lower bounds round down (floor) and upper bounds round up (ceil) so displayed intervals never narrow artificially.

## D6. Headline Perfect-Score Presentation
- When a bootstrap interval degenerates to `[1.0, 1.0]` (zero observed errors), headline copy reports the exact **unit-level Clopper-Pearson** lower bound (`"at least X%"` across `N` units) and for `AUC = 1.000` explicitly says `"Perfect separation on N units; the interval is not reliable."`

## D7. Combined Binary Stratification
- Combined cross-hospital binary (`n = 304`, `36` units) is stratified by `(source, binary_class)` across 4 strata (`iqoth Normal = 6`, `iqoth Malignant = 5`, `chest_ct Normal = 3`, `chest_ct Cancer = 22`) so every bootstrap resample preserves both hospital mix and class balance.
