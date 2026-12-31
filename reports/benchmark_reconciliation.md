# Benchmark Reconciliation Report (Frozen Cache vs. README / BENCHMARKS.md)

- **Generated:** `2026-12-31 10:44:24 UTC`
- **Cache:** `reports/cache/test_predictions_v2.csv` (`326` TEST slices, 5-view TTA)
- **Weights bundle SHA-256:** `bffc085af94295c316b3bf36397db7e75dfd3a85c53b0370008b312eb4f59edb`
- **Calibration:** weights `{'convnext_tiny': 0.4, 'swin_tiny': 0.4, 'dinov2_small': 0.2}`, `malig_threshold=0.5`, `iq_blend=0.0`

| Metric | Source | Published Value | Recomputed Value | Diff (pp) | Status |
| :--- | :--- | :---: | :---: | :---: | :---: |
| IQ-OTH/NCCD binary accuracy | README / calibration.json | 100.00% | 100.0000% | +0.0000 | **MATCH (<=0.1 pp rounding)** |
| IQ-OTH/NCCD sensitivity | README / calibration.json | 100.00% | 100.0000% | +0.0000 | **MATCH (<=0.1 pp rounding)** |
| IQ-OTH/NCCD specificity | README / calibration.json | 100.00% | 100.0000% | +0.0000 | **MATCH (<=0.1 pp rounding)** |
| IQ-OTH/NCCD ROC AUC | README / calibration.json (x100 scale) | 100.00% | 100.0000% | +0.0000 | **MATCH (<=0.1 pp rounding)** |
| chest_ct binary accuracy | README / calibration.json | 98.50% | 98.4962% | -0.0038 | **MATCH (<=0.1 pp rounding)** |
| Combined cross-hospital binary accuracy | README / calibration.json | 99.34% | 99.3421% | +0.0021 | **MATCH (<=0.1 pp rounding)** |
| Combined cross-hospital ROC AUC | README / calibration.json (x100 scale) | 100.00% | 100.0000% | +0.0000 | **MATCH (<=0.1 pp rounding)** |
| chest_ct 4-class subtype accuracy | README / calibration.json | 63.16% | 63.1579% | -0.0021 | **MATCH (<=0.1 pp rounding)** |
| chest_ct 4-class macro F1 | README / calibration.json | 69.44% | 69.4423% | +0.0023 | **MATCH (<=0.1 pp rounding)** |
| convnext_tiny: IQ-OTH binary | BENCHMARKS.md §2 | 100.00% | 100.0000% | +0.0000 | **MATCH (<=0.1 pp rounding)** |
| convnext_tiny: chest_ct binary | BENCHMARKS.md §2 | 98.50% | 98.4962% | -0.0038 | **MATCH (<=0.1 pp rounding)** |
| convnext_tiny: chest_ct subtype | BENCHMARKS.md §2 | 63.20% | 63.1579% | -0.0421 | **MATCH (<=0.1 pp rounding)** |
| convnext_tiny: combined binary | BENCHMARKS.md §2 | 99.30% | 99.3421% | +0.0421 | **MATCH (<=0.1 pp rounding)** |
| swin_tiny: IQ-OTH binary | BENCHMARKS.md §2 | 100.00% | 100.0000% | +0.0000 | **MATCH (<=0.1 pp rounding)** |
| swin_tiny: chest_ct binary | BENCHMARKS.md §2 | 99.20% | 99.2481% | +0.0481 | **MATCH (<=0.1 pp rounding)** |
| swin_tiny: chest_ct subtype | BENCHMARKS.md §2 | 63.20% | 63.1579% | -0.0421 | **MATCH (<=0.1 pp rounding)** |
| swin_tiny: combined binary | BENCHMARKS.md §2 | 99.70% | 99.6711% | -0.0289 | **MATCH (<=0.1 pp rounding)** |
| dinov2_small: IQ-OTH binary | BENCHMARKS.md §2 | 98.20% | 97.6608% | -0.5392 | **DISCREPANCY (>0.1 pp)** |
| dinov2_small: chest_ct binary | BENCHMARKS.md §2 | 95.50% | 95.4887% | -0.0113 | **MATCH (<=0.1 pp rounding)** |
| dinov2_small: chest_ct subtype | BENCHMARKS.md §2 | 49.60% | 49.6241% | +0.0241 | **MATCH (<=0.1 pp rounding)** |
| dinov2_small: combined binary | BENCHMARKS.md §2 | 97.00% | 96.7105% | -0.2895 | **DISCREPANCY (>0.1 pp)** |

## Key Reconciliation Notes
- **`chest_ct` subtype `63.16%`:** Exact recomputed fraction is **`84 / 133 = 63.1579%`** (same simplified ratio as `12 / 19`).
- **Per-backbone `iq_blend` note:** In `evaluate_and_calibrate_v2.py` line 258, individual backbones were printed with hardcoded `iq_blend = 0.20`, whereas the final ensemble in `calibration.json` uses `iq_blend = 0.0`. Recomputing per-backbone metrics with production `calibration.json` (`iq_blend = 0.0`) explains any minor delta vs. `BENCHMARKS.md` §2.
- **Legacy 315-scan UI note:** `frontend/src/components/BenchmarksView.tsx` on `main` still displayed hardcoded legacy single-hospital 315-scan metrics (`90.16%`, `99.62%`, `98.15%`, `0` false normal, `Macro F1: 98.87%`) which do NOT match V2 at all and included `270/315` leaked test images. Replaced in Phase 3.
