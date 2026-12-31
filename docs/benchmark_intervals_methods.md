# Benchmark Confidence Interval Methods (Pre-Specified)

> **Status:** Pre-specified **before** computing intervals on the held-out test cache. Coverage simulation results are appended in Section 8 after execution.

## 1. Why Slice-Level Intervals Are Misleading
Slices from the same CT scan series (`chest_ct` scan group) or the same patient (`IQ-OTH/NCCD` patient) are **strongly correlated**. Treating `304` slices as `304` independent coins makes error bars artificially narrow and hides how small the independent test set really is (`11` patients in `IQ-OTH` binary, `25` scan groups in `chest_ct`, only `9` Normal units combined).

## 2. Primary Estimand & Interval Level
- **Level:** 95% two-sided confidence intervals (`alpha = 0.05`, quantiles `0.025` and `0.975`).
- **Headline interval:** Cluster-aware stratified bootstrap over **independent units** (whole patients for `IQ-OTH/NCCD`, whole scan groups for `chest_ct`), resampling units with replacement and including **all slices** of each selected unit in the resample.
- **Resamples:** `B = 10,000` per benchmark, deterministic NumPy `default_rng` seeds recorded in `reports/benchmark_intervals.json`.

## 3. Stratification & Empty-Class Handling
- **Binary metrics (accuracy, sensitivity, specificity, ROC AUC):** Clusters are stratified by `(source, binary_class)` where possible — i.e., for `IQ-OTH`, separately resample the `6` Normal patients and `5` Malignant patients; for `chest_ct`, separately resample the `3` Normal groups and `22` Cancer groups; for combined cross-hospital binary, separately resample all four strata `(iqoth, Normal)`, `(iqoth, Malignant)`, `(chest_ct, Normal)`, `(chest_ct, Malignant)`. Every resample preserves exact hospital × class cluster counts, guaranteeing both classes exist for sensitivity, specificity, and ROC AUC.
- **4-class subtype metrics (`chest_ct` accuracy, macro F1, per-class precision & recall):** Clusters are stratified by `subtype_class` (`13` Adeno, `4` Large Cell, `3` Normal, `5` Squamous groups). Because every stratum has `>= 3` groups, every resample contains all 4 ground-truth classes. If a predicted class ever receives `0` predicted slices in a resample, `precision` for that class uses `0.0` (matching `sklearn` `zero_division=0`) and the count of undefined/zero-denominator resamples is recorded honestly.
- **Zero-variance / degenerate resamples:** If a metric is constant across all `10,000` resamples (e.g., `100%` accuracy or `AUC = 1.000` with zero errors), the bootstrap interval collapses to `[1.0, 1.0]`. We **never** display `"100% (100–100%)"`. Instead:
  - For proportions (accuracy, sensitivity, specificity), we report the exact **unit-level Clopper-Pearson** 95% interval and phrase it plainly as `"at least X%"` with the unit count `N`.
  - For `ROC AUC = 1.000` with degenerate bootstrap, we mark `degenerate: true` and display `"Perfect separation on N units; the interval is not reliable"` with per-class unit counts.

## 4. Comparison & Supporting Intervals
1. **Naive slice-level Wilson interval (comparison only):** Computed via the Wilson score formula (`z = 1.959963984540054`) treating every slice as independent. Shown **only** in comparison / Technical Details to demonstrate how much clustering widens uncertainty (`width_ratio = cluster_width / naive_wilson_width`).
2. **Unit-level supporting metrics (exact Clopper-Pearson):**
   - Pre-specified aggregation rule: for each patient or scan group, compute the **mean predicted probability vector** across all slices in that unit (`mean(p_fused)`), then take `argmax` (or `p_mal >= malig_threshold` for binary, matching `0.50`).
   - Evaluate unit-level accuracy, sensitivity, specificity, and 4-class accuracy with **exact two-sided Clopper-Pearson** intervals (`scipy.stats.beta.ppf` at `alpha/2` and `1 - alpha/2`, with boundary `0` when `k = 0` and `1` when `k = n`).
3. **Small-test flag (`configurable`):** Default thresholds `MIN_UNITS_TOTAL = 30` and `MIN_UNITS_MINOR_CLASS = 10`. A benchmark is flagged `small_test = true` whenever total independent units `< 30` OR the smallest class in that benchmark has `< 10` units. Per-class subtype metrics additionally flag classes with `< 10` groups.
4. **Legacy README figures (non-paired, approximate):** Since legacy `.h5` weights were removed, legacy metrics are computed from published README integer counts (`21/40`, `56/80`, `77/120`, `44/45`, `23/45`) using Wilson intervals and explicitly labeled `"approximate, scan-level, grouping unknown — different test scans than V2"`.
5. **Warm inference latency:** Measured on `>= 200` sequential warm requests (after warm-up runs) on the local device via `V2EnsembleEngine.predict`, recording median (`p50`) and `p95` with percentile bootstrap 95% intervals (`B = 10,000`) over runs.

## 5. Exact Mathematical Formulas
- **Wilson score (95%):** $\text{center} = \frac{\hat{p} + z^2/(2n)}{1 + z^2/n}$, $\text{half} = \frac{z}{1 + z^2/n}\sqrt{\frac{\hat{p}(1-\hat{p})}{n} + \frac{z^2}{4n^2}}$.
- **Clopper-Pearson (95% exact):** $L = B^{-1}(\alpha/2; k, n-k+1)$ for $k>0$ ($0$ if $k=0$); $U = B^{-1}(1-\alpha/2; k+1, n-k)$ for $k<n$ ($1$ if $k=n$).

## 6. Rounding Policy (Never Round Inward)
Display rounding uses **floor to 1 decimal place** for lower bounds (`floor(low * 1000) / 10`) and **ceil to 1 decimal place** for upper bounds (`ceil(high * 1000) / 10`) so displayed intervals are never falsely narrower than exact computed bounds. Raw float values are stored in JSON.

## 7. What These Intervals Do NOT Cover
These intervals quantify **only finite-sample uncertainty within the same two hospitals' test splits**. They do **NOT** cover:
- Different hospitals, scanners, reconstruction kernels, or slice thicknesses.
- Different patient demographics, disease prevalence, or benign/non-lung nodule mixes.
- Label noise or slice-selection bias in public Kaggle datasets.
- Shifts from internet-downloaded images (screenshots, borders, lossy JPEG).

## 8. Coverage Simulation Results (`reports/interval_coverage_simulation.json`)
Beta-Binomial clustered simulation (`M = 500` synthetic studies per scenario, `B = 1,000` cluster bootstrap resamples per study), matching real unequal cluster sizes (`[1..31]` slices/unit):

| Scenario | True Acc | ICC | Clusters | Cluster Bootstrap Coverage (MC SE) | Mean Width | Naive Wilson Coverage (MC SE) | Mean Width | Width Ratio |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `chest_ct`-like (`25` groups) | `65%` | `0.50` | `25` | **`90.0%`** (`±1.3%`) | `0.3759` | **`50.8%`** (`±2.2%`) | `0.1579` | `2.38×` |
| Combined-like (`36` units) | `90%` | `0.50` | `36` | **`83.8%`** (`±1.7%`) | `0.1701` | **`49.6%`** (`±2.2%`) | `0.0655` | `2.60×` |
| `IQ-OTH`-like (`11` patients) | `85%` | `0.60` | `11` | **`83.8%`** (`±1.7%`) | `0.2945` | **`42.0%`** (`±2.2%`) | `0.1016` | `2.90×` |

**Honest takeaway from the simulation:**
- Naive slice-level Wilson intervals fail catastrophically on clustered CT data — covering the truth only **`42%–51%`** of the time instead of `95%` (they are **`2.4×–2.9×` too narrow**).
- The percentile cluster bootstrap dramatically improves coverage (**`83.8%–90.0%`**) by resampling whole patients/groups, **but still slightly undercovers `95%`** when the cluster count is small (`G = 11–36`), cluster sizes are very unequal (`1–31` slices), and accuracy is high (`p = 0.85–0.90`). This reinforces why every headline metric is flagged **`Small test`** and why exact unit-level Clopper-Pearson intervals (`"at least X%"`) are always reported alongside zero-error bootstrap estimates.
