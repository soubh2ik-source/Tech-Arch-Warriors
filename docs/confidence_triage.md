# Confidence Calibration & Refer-to-Radiologist Triage

This document details the **uncertainty signals**, **calibration check**, **validated triage rule**, and **held-out evaluation results** for **PulmoAI V2**. Every number below comes verbatim from [`reports/confidence_triage.json`](../reports/confidence_triage.json), produced by [`scripts/evaluate_confidence_triage.py`](../scripts/evaluate_confidence_triage.py) (`config_version = "1.0.0"`, zero overlap across train/val/test scan groups and patients).

> **Important honesty note:** Binary errors are very rare on both held-out splits (`0 / 192` on `VAL`, `2 / 304` on `TEST`), which limits statistical power for binary error-catching confidence intervals and makes temperature scaling degenerate if unconstrained. See **Limitations** below.

---

## 1. Uncertainty Signals (Zero Extra Forward Passes)

Computed inside [`backend/confidence/signals.py`](../backend/confidence/signals.py) from the **exact same 5-view TTA forward passes** `/api/predict` already runs:

1. **Detection confidence & margin:** effective raw `P(Malignant)` (`ens_bin[1]` since `iq_blend = 0.0`) and `|p_mal - malig_threshold|`.
2. **Ensemble member disagreement:** each backbone's `P(Malignant)` (`ConvNeXt-Tiny`, `Swin-Tiny`, `DINOv2-Small`), spread/std, and count landing on the opposite side of `malig_threshold = 0.50`.
3. **5-view TTA stability:** standard deviation of fused `P(Malignant)` across the 5 views and agreement count with the final call.
4. **Head consistency:** spread across `head_binary[0]`, `head_iqoth[0]`, and `head_subtype[2]` (implied `P(Normal)`). **Dropped from the active triage rule** because `VAL` had `0` binary errors (`AUROC = None`).
5. **Conditional 3-cancer subtype uncertainty (malignant calls only):** normalized `[Adenocarcinoma, Large Cell Carcinoma, Squamous Cell Carcinoma]` probabilities, top-1 probability, top-1 − top-2 margin, and normalized entropy. Sets non-referral flag **`SUBTYPE_UNCERTAIN`**.
6. **Gatekeeper margin:** frozen `DINOv2-Small` CT cosine similarity minus `0.522`.

---

## 2. Calibration Results (Validation-Only Temperature Scaling)

Single-scalar temperature scaling was fitted **strictly on `VAL`** and adopted only if it improved **both** `VAL NLL` and `VAL ECE` (and **never** sharpened when `VAL` had `0` binary errors):

| Task | Split | `n` (groups) | `T_fit` | Adopted | `NLL` (95% CI) | `ECE` (95% CI) | `Brier` (95% CI) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Binary detection** | `VAL` | `192` (`35`) | `0.15001` | **No (`T=1.0`)** | `0.06074` | `0.0571` | `0.00631` |
| **Binary detection** | `TEST` | `304` (`36`) | — | `T=1.0` | `0.07148` (`[0.04394, 0.10414]`) | `0.05501` (`[0.03941, 0.07435]`) | `0.00992` (`[0.00299, 0.02139]`) |
| **3-cancer subtype** | `VAL` | `55` | `0.9473` | **No (`T=1.0`)** | `0.55729` | `0.11716` | `0.30954` |
| **3-cancer subtype** | `TEST` | `119` (`22`) | — | `T=1.0` | `0.89081` (`[0.46532, 1.33018]`) | `0.15717` (`[0.08335, 0.41469]`) | `0.55395` (`[0.26168, 0.85995]`) |

- **Why binary `T_fit = 0.15001` was rejected:** Because `VAL` is linearly separable (`0/192` errors), minimizing NLL pushes `T → 0+`, collapsing all `304` TEST probabilities into `[0.9, 1.0]` (`mean_confidence = 0.9996`) and erasing uncertainty margins. Keeping **`T = 1.0`** preserves the raw, slightly under-confident but well-ordered probabilities.
- **Why subtype `T_fit = 0.9473` was rejected:** It slightly improved `VAL NLL` (`0.55729 → 0.55656`) but worsened `VAL ECE` (`0.11716 → 0.13495`).

![Reliability diagrams](../reports/figures/confidence_reliability.png)

---

## 3. Signal Analysis (`VAL` Split Only)

| Signal | Binary `AUROC` (`0/192` err) | Subtype `AUROC` (`10/55` err) | Subtype `AURC` |
| :--- | :---: | :---: | :---: |
| `max_prob_baseline` | `None` | `0.59333` | `0.15786` |
| `top1_top2_margin` | — | `0.6` | `0.15632` |
| `subtype_entropy` | — | `0.58889` | `0.15925` |
| `member_p_mal_std` | `None` | `0.68` | `0.10088` |
| `tta_p_mal_std` | `None` | `0.61778` | `0.12355` |
| `head_conflict_spread` | `None` | `0.67333` | `0.09622` |
| `gatekeeper_proximity` | `None` | `0.68444` | `0.10641` |
| `combined_score` | `None` | `0.59333` | `0.15786` |

Because `VAL` has `0` binary errors, binary signal AUROCs are undefined (`None`). On `VAL` malignant subtypes (`10` errors / `55` slices), `head_conflict` was dropped from the binary rule because its binary error-detection gain could not be validated.

![Risk coverage](../reports/figures/confidence_risk_coverage.png)

![Signal AUROC](../reports/figures/confidence_signal_auroc.png)

---

## 4. Triage Rule & Chosen Thresholds (`triage_config.json`, v`1.0.0`)

Saved in [`backend/models/ensemble_v2/triage_config.json`](../backend/models/ensemble_v2/triage_config.json) (`calibration.json` untouched). Selected strictly on **`VAL`** (`n=192` binary, `35` groups, `0` errors; `val_coverage = 0.9427`, `FN rate = 0.0`, `FP rate = 0.0`, `n_conf_normal = 64`, `n_conf_malig = 117`):

- **`normal_high_conf`:** `0.90` | **`normal_refer_conf`:** `0.80` *(stricter for Normal calls)*
- **`malig_high_conf`:** `0.85` | **`malig_refer_conf`:** `0.75`
- **`member_disagree_refer_min`:** `1` (hard trigger → `refer_to_radiologist`)
- **`tta_std_review`:** `0.04` (soft trigger → `review_recommended`; also triggers when `<5/5` views agree)
- **`gatekeeper_margin_review`:** `0.15` (soft trigger → `review_recommended` when `cos - 0.522 < 0.15`)
- **`head_conflict_spread_review`:** `null` (disabled)
- **`subtype_high_conf`:** `0.65` | **`subtype_mod_conf`:** `0.50` (sets non-referral `SUBTYPE_UNCERTAIN` flag)

Fail-safe: if `triage_config.json` is missing or any signal fails, the API returns **`triage_state: "unavailable"`** (never `"confident"`).

---

## 5. Held-Out `TEST` Evaluation (`326` slices, `39` groups, cluster-bootstrap `B=1000`)

Overall counts across all `326` TEST slices (including `22` `IQ-OTH` Benign nodules): `confident = 302`, `review_recommended = 13`, `refer_to_radiologist = 11`, `unavailable = 0`.

### Binary Detection Subset (`n = 304`, `36` groups, `2` errors)

| Metric | Point Estimate | 95% Cluster-Bootstrap CI |
| :--- | :---: | :---: |
| **Confident coverage** | **`92.11%`** (`0.92105`) | `[83.40%, 98.79%]` |
| Review rate | `4.28%` (`0.04276`) | `[0.32%, 10.94%]` |
| Refer rate | `3.62%` (`0.03618`) | `[0.59%, 7.90%]` |
| Accuracy (all) | `99.34%` (`0.99342`) | `[97.78%, 100.0%]` |
| Accuracy (`confident`) | **`100.0%`** (`1.0`) | `[100.0%, 100.0%]` |
| Accuracy (non-confident) | `91.67%` (`0.91667`) | `[69.17%, 100.0%]` |
| Accuracy (`refer`) | `81.82%` (`0.81818`) | `[61.19%, 100.0%]` |
| Sensitivity / Specificity (`confident`) | `100.0%` / `100.0%` | `[100.0%, 100.0%]` |
| **Errors caught (review or refer)** | **`100.0%` (`2/2`)** | `[100.0%, 100.0%]` *(629/1000 resamples contained ≥1 error)* |
| Correct predictions flagged (cost of caution) | **`7.29%`** (`0.07285`) | `[1.19%, 15.82%]` |

**Subgroup caveats:**
- **`iqoth` (`171` slices, `11` groups, `0` errors):** `154` confident, `12` review, `5` refer — **too few errors (`0`) to statistically validate error-catching claims on `iqoth`.**
- **`chest_ct` (`133` slices, `25` groups, `2` errors):** `126` confident, `1` review, `6` refer — **too few errors (`2`) to statistically validate error-catching claims on `chest_ct`.**
- **`iqoth_benign` (`22` slices, `3` groups):** **All `22/22` labeled `confident`** — benign nodules are excluded from the binary head and are **not** caught by this triage rule.

### Malignant Subtype Reliability (`chest_ct`, `n = 119`)
- Overall 3-cancer subtype accuracy: **`60.50%`** (`0.60504`)
- `subtype.level == "high"` (`≥ 0.65`, `n = 81`): **`65.43%`** (`0.65432`) — substantially lower than `VAL` (`89.47%` on `n = 38`).
- `subtype.level != "high"` (`n = 38`): **`50.00%`** (`0.50`)

---

## 6. Degradation Responsiveness (`n = 40` held-out test images)

Measured `flagged_or_rejected_rate` (`review + refer + Gatekeeper 422`) across increasing severities:

| Degradation | Severities | `flagged + rejected` Rate | Binary Acc (evaluated) | Assessment |
| :--- | :--- | :--- | :--- | :--- |
| **Dimming** (`×`) | `1.0, 0.7, 0.5, 0.3, 0.15` | `30.0% → 32.5% → 37.5% → 67.5% → 77.5%` | `100% → 92.6%` | **Responsive** |
| **JPEG quality** | `95, 45, 20, 10, 5` | `30.0% → 30.0% → 40.0% → 75.0% → 90.0%` | `100% → 96.6%` (`q=10`) | **Responsive** |
| **Gaussian blur** (`σ`) | `0.0, 1.0, 2.0, 3.5, 5.0` | `30.0% → 60.0% → 62.5% → 80.0% → 87.5%` | `100% → 62.1% → 82.8%` | **Responsive** |
| **Center crop** (edge frac) | `0.0, 0.08, 0.15, 0.22` | `30.0% → 35.0% → 67.5% → 70.0%` | `100% → 93.1%` | **Responsive** |
| **Gaussian noise** (`σ`) | `0, 10, 20, 35, 50` | **`30.0% → 32.5% → 27.5% → 30.0% → 32.5%`** | **`100% → 65.5%`** | **FAILED (flat despite 34.5 pt accuracy drop!)** |
| **White padding** (pad frac) | `0.0, 0.10, 0.20, 0.35` | `30.0% → 17.5% → 7.5% → 7.5%` | `100%` at all levels | **Dropped** because square padding restored non-square `chest_ct` aspect ratios into `[0.75, 1.35]` while `strip_uniform_borders` removed the white margin cleanly |

![Degradation responsiveness](../reports/figures/confidence_degradation.png)

---

## 7. Limitations

1. **Too few binary errors for strong statistical claims:** `0` on `VAL`, `2` on `TEST` (both in one scan group `chest_C0094`). Point estimate `2/2` (`100%`) caught must be interpreted cautiously.
2. **Silent failure under additive Gaussian noise:** Binary accuracy on evaluated slices dropped from `100%` to `65.5%` at `σ = 10–50`, while `confident_rate` stayed `67.5%–72.5%`.
3. **Subtype overconfidence gap:** `subtype_high_conf = 0.65` achieved `89.47%` on `VAL` (`n = 38`) but only **`65.43%`** on `TEST` (`n = 81`).
4. **Benign nodules not flagged:** All `22/22` `IQ-OTH` Benign slices received `"confident"` under the binary rule.
5. **Not clinical clearance:** Even `"confident"` outputs require qualified radiologist confirmation.
