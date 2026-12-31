"""
Single-command reproducible benchmark confidence-interval generator for PulmoAI V2.

Does NOT retrain, modify weights, thresholds, or change any model behavior.
  1. Caches frozen V2 Tri-Ensemble (5-view TTA) TEST predictions to reports/cache/test_predictions_v2.csv
     (reused if model weights SHA-256, splits.json, and calibration.json match).
     NO images, NO file paths, NO personal data are written.
  2. Reconciles every point estimate against README.md, BENCHMARKS.md, and calibration.json
     -> reports/benchmark_reconciliation.md
  3. Computes cluster-aware stratified bootstrap 95% CIs (B = 10,000), naive slice-level Wilson CIs,
     exact unit-level Clopper-Pearson CIs, and legacy README approximate Wilson CIs.
  4. Optionally measures >= 200 warm inference requests on the active device (CUDA default).
  5. Runs the clustered coverage simulation (reports/interval_coverage_simulation.json).
  6. Writes reports/benchmark_intervals.json, frontend/src/data/benchmark_intervals_public.json,
     and reports/figures/benchmark_forest_plot.png.

Usage:
    python scripts/compute_benchmark_intervals.py
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import math
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
import scipy

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from backend.v2_ensemble import CLASSES, V2EnsembleEngine, _softmax_np, fuse_binary_and_subtype, make_tta_views, to_tensor_batch
from benchmark_intervals import (
    DEFAULT_ALPHA,
    DEFAULT_MIN_UNITS_MINOR_CLASS,
    DEFAULT_MIN_UNITS_TOTAL,
    DEFAULT_N_BOOT,
    bootstrap_latency,
    clopper_pearson_interval,
    compute_auc,
    compute_confusion_matrix,
    compute_macro_f1_from_cm,
    round_outward_pct,
    small_test_status,
    stratified_cluster_bootstrap_auc,
    stratified_cluster_bootstrap_cm,
    stratified_cluster_bootstrap_prop,
    wilson_interval,
)
from benchmark_intervals.plots import render_forest_plot
from benchmark_intervals.simulation import run_coverage_simulations

MODELS_DIR = REPO_ROOT / "backend" / "models" / "ensemble_v2"
SPLITS_JSON = REPO_ROOT / "data" / "processed" / "splits.json"
CACHE_NPY = REPO_ROOT / "data" / "processed" / "ct_288_3ch.npy"
PRED_CACHE_CSV = REPO_ROOT / "reports" / "cache" / "test_predictions_v2.csv"
PRED_CACHE_META = REPO_ROOT / "reports" / "cache" / "test_predictions_v2.meta.json"
RECON_MD = REPO_ROOT / "reports" / "benchmark_reconciliation.md"
OUT_JSON = REPO_ROOT / "reports" / "benchmark_intervals.json"
FRONTEND_JSON = REPO_ROOT / "frontend" / "src" / "data" / "benchmark_intervals_public.json"
SIM_JSON = REPO_ROOT / "reports" / "interval_coverage_simulation.json"
FOREST_PNG = REPO_ROOT / "reports" / "figures" / "benchmark_forest_plot.png"

SHORT_CLASS_NAMES = ["Adenocarcinoma", "Large Cell", "Normal", "Squamous"]
BACKBONE_TAGS = ["convnext_tiny", "swin_tiny", "dinov2_small"]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def get_git_commit() -> str:
    try:
        sha = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], cwd=str(REPO_ROOT), stderr=subprocess.DEVNULL, text=True
        ).strip()
        dirty = subprocess.check_output(
            ["git", "status", "--porcelain"], cwd=str(REPO_ROOT), stderr=subprocess.DEVNULL, text=True
        ).strip()
        return f"{sha}{' (dirty)' if dirty else ''}"
    except Exception:
        return "unknown"


def get_weights_hashes() -> Dict[str, str]:
    return {f"{tag}.pt": sha256_file(MODELS_DIR / f"{tag}.pt") for tag in BACKBONE_TAGS}


def build_or_load_prediction_cache(
    weights_sha256: Dict[str, str],
    splits_sha256: str,
    cal_sha256: str,
    rebuild: bool = False,
) -> Tuple[List[Dict[str, Any]], V2EnsembleEngine | None, bool]:
    """
    Loads cached TEST predictions if hashes match; otherwise runs frozen V2 models with 5-view TTA.
    Stores NO images, NO file paths, and NO personal data.
    """
    if not rebuild and PRED_CACHE_CSV.exists() and PRED_CACHE_META.exists():
        meta = json.loads(PRED_CACHE_META.read_text(encoding="utf-8"))
        if (
            meta.get("weights_sha256") == weights_sha256
            and meta.get("splits_sha256") == splits_sha256
            and meta.get("calibration_sha256") == cal_sha256
        ):
            with open(PRED_CACHE_CSV, "r", encoding="utf-8", newline="") as f:
                rows = list(csv.DictReader(f))
            print(f"[Cache] Reusing verified TEST cache ({len(rows)} rows) from {PRED_CACHE_CSV.name}")
            return rows, None, True

    print("[Cache] Building frozen V2 TEST predictions cache (5-view TTA)...")
    import torch

    engine = V2EnsembleEngine(MODELS_DIR)
    cal = json.loads((MODELS_DIR / "calibration.json").read_text(encoding="utf-8"))
    weights = cal["weights"]
    malig_thr = float(cal["malig_threshold"])
    iq_blend = float(cal.get("iq_blend", 0.0))
    w_sum = sum(float(weights[t]) for t in BACKBONE_TAGS)

    records = json.loads(SPLITS_JSON.read_text(encoding="utf-8"))
    test_recs = [r for r in records if r["split"] == "test"]
    cache_imgs = np.load(str(CACHE_NPY))

    per_tag: Dict[str, Dict[str, np.ndarray]] = {t: {"sub": [], "bin": [], "iq": []} for t in BACKBONE_TAGS}
    bs = 8
    with torch.no_grad():
        for i in range(0, len(test_recs), bs):
            batch_recs = test_recs[i:i + bs]
            for t in BACKBONE_TAGS:
                m = engine.models[t]
                sz = int(engine.specs[t]["img_size"])
                views = [make_tta_views(cache_imgs[r["cache_idx"]]) for r in batch_recs]
                flat = np.concatenate(views, axis=0)
                x = to_tensor_batch(flat, sz, engine.device)
                with torch.amp.autocast("cuda", enabled=(engine.device.type == "cuda")):
                    ls, lb, li, _ = m(x)
                ps = _softmax_np(ls.float().cpu().numpy()).reshape(len(batch_recs), 5, 4).mean(axis=1)
                pb = _softmax_np(lb.float().cpu().numpy()).reshape(len(batch_recs), 5, 2).mean(axis=1)
                pi = _softmax_np(li.float().cpu().numpy()).reshape(len(batch_recs), 5, 3).mean(axis=1)
                per_tag[t]["sub"].append(ps)
                per_tag[t]["bin"].append(pb)
                per_tag[t]["iq"].append(pi)

    for t in BACKBONE_TAGS:
        for head in ("sub", "bin", "iq"):
            per_tag[t][head] = np.vstack(per_tag[t][head])

    ens_sub = sum(float(weights[t]) * per_tag[t]["sub"] for t in BACKBONE_TAGS) / w_sum
    ens_bin = sum(float(weights[t]) * per_tag[t]["bin"] for t in BACKBONE_TAGS) / w_sum
    ens_iq = sum(float(weights[t]) * per_tag[t]["iq"] for t in BACKBONE_TAGS) / w_sum

    combined_hash = hashlib.sha256(json.dumps(weights_sha256, sort_keys=True).encode("utf-8")).hexdigest()

    PRED_CACHE_CSV.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "slice_id", "group_id", "dataset", "binary_y", "subtype_y", "iq_y",
        "ens_p_adeno", "ens_p_large", "ens_p_normal", "ens_p_squamous", "ens_p_malig", "ens_pred_cls", "ens_pred_label",
        "ens_bin_p_mal",
        "convnext_p_adeno", "convnext_p_large", "convnext_p_normal", "convnext_p_squamous", "convnext_p_malig", "convnext_pred_cls",
        "swin_p_adeno", "swin_p_large", "swin_p_normal", "swin_p_squamous", "swin_p_malig", "swin_pred_cls",
        "dinov2_p_adeno", "dinov2_p_large", "dinov2_p_normal", "dinov2_p_squamous", "dinov2_p_malig", "dinov2_pred_cls",
        "weights_sha256_bundle",
    ]
    short_tag = {"convnext_tiny": "convnext", "swin_tiny": "swin", "dinov2_small": "dinov2"}

    rows: List[Dict[str, Any]] = []
    for idx, r in enumerate(test_recs):
        fused = fuse_binary_and_subtype(ens_bin[idx], ens_sub[idx], ens_iq[idx], malig_thr, iq_blend)
        pred_cls = int(np.argmax(fused))
        # Anonymized opaque slice identifier (no file path, no image bytes)
        row: Dict[str, Any] = {
            "slice_id": f"{r['source']}_c{int(r['cache_idx']):04d}",
            "group_id": str(r["group"]),
            "dataset": str(r["source"]),
            "binary_y": int(r["binary_y"]),
            "subtype_y": int(r["subtype_y"]),
            "iq_y": int(r["iq_y"]),
            "ens_p_adeno": f"{float(fused[0]):.8f}",
            "ens_p_large": f"{float(fused[1]):.8f}",
            "ens_p_normal": f"{float(fused[2]):.8f}",
            "ens_p_squamous": f"{float(fused[3]):.8f}",
            "ens_p_malig": f"{float(1.0 - fused[2]):.8f}",
            "ens_pred_cls": pred_cls,
            "ens_pred_label": CLASSES[pred_cls],
            "ens_bin_p_mal": f"{float(ens_bin[idx, 1]):.8f}",
            "weights_sha256_bundle": combined_hash,
        }
        for t in BACKBONE_TAGS:
            mf = fuse_binary_and_subtype(per_tag[t]["bin"][idx], per_tag[t]["sub"][idx], per_tag[t]["iq"][idx], malig_thr, iq_blend)
            mc = int(np.argmax(mf))
            st = short_tag[t]
            row[f"{st}_p_adeno"] = f"{float(mf[0]):.8f}"
            row[f"{st}_p_large"] = f"{float(mf[1]):.8f}"
            row[f"{st}_p_normal"] = f"{float(mf[2]):.8f}"
            row[f"{st}_p_squamous"] = f"{float(mf[3]):.8f}"
            row[f"{st}_p_malig"] = f"{float(1.0 - mf[2]):.8f}"
            row[f"{st}_pred_cls"] = mc
        rows.append(row)

    with open(PRED_CACHE_CSV, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    meta = {
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "n_test_slices": len(rows),
        "weights_sha256": weights_sha256,
        "weights_sha256_bundle": combined_hash,
        "splits_sha256": splits_sha256,
        "calibration_sha256": cal_sha256,
        "tta_views": 5,
        "device": str(engine.device),
        "privacy_note": "Contains only opaque slice/group IDs, labels, model probabilities, and SHA-256 hashes. No images, file paths, or personal data.",
    }
    PRED_CACHE_META.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(f"[Cache] Saved {len(rows)} anonymized TEST rows -> {PRED_CACHE_CSV}")
    return rows, engine, False


def _fmt_pct_range(lo: float, hi: float) -> Tuple[float, float]:
    return round_outward_pct(lo, hi, decimals=1)


def build_prop_benchmark(
    bid: str,
    label: str,
    short_label: str,
    dataset_label: str,
    unit_noun: str,
    unit_rows: Dict[str, List[Dict[str, Any]]],
    strata_fn,
    correct_fn,
    unit_class_fn,
    unit_correct_fn,
    class_unit_counts: Dict[str, int],
    n_boot: int,
    seed: int,
    min_units_total: int,
    min_units_minor: int,
) -> Dict[str, Any]:
    gids = sorted(unit_rows.keys())
    corr_per_unit = [sum(1 for r in unit_rows[g] if correct_fn(r)) for g in gids]
    tot_per_unit = [len(unit_rows[g]) for g in gids]
    strata = [strata_fn(unit_rows[g]) for g in gids]

    cl = stratified_cluster_bootstrap_prop(corr_per_unit, tot_per_unit, strata, n_boot=n_boot, seed=seed)
    k_slice = int(cl["n_correct_slices"])
    n_slice = int(cl["n_slices"])
    nw_lo, nw_hi = wilson_interval(k_slice, n_slice)

    # Unit-level exact Clopper-Pearson (mean probability rule)
    u_corr = sum(1 for g in gids if unit_correct_fn(unit_rows[g]))
    u_tot = len(gids)
    cp_lo, cp_hi = clopper_pearson_interval(u_corr, u_tot)
    cp_lo_pct, cp_hi_pct = _fmt_pct_range(cp_lo, cp_hi)

    small_flag, small_reasons = small_test_status(class_unit_counts, min_units_total, min_units_minor)
    cl_lo_pct, cl_hi_pct = _fmt_pct_range(float(cl["ci_low"]), float(cl["ci_high"]))
    nw_width = max(nw_hi - nw_lo, 1e-12)
    cl_width = float(cl["ci_high"]) - float(cl["ci_low"])

    is_deg = bool(cl["degenerate"])
    if is_deg:
        plain_range = f"at least {cp_lo_pct:.1f}% across {u_tot} {unit_noun}"
        summary_text = f"Perfect on this test ({k_slice}/{n_slice} slices, {u_corr}/{u_tot} {unit_noun}), but only {u_tot} {unit_noun} were tested — real accuracy could be as low as {cp_lo_pct:.1f}%."
    else:
        plain_range = f"most likely between {cl_lo_pct:.1f}% and {cl_hi_pct:.1f}%"
        summary_text = f"{cl['point']*100:.2f}% ({k_slice}/{n_slice} slices, {plain_range})."

    return {
        "id": bid,
        "label": label,
        "short_label": short_label,
        "dataset_label": dataset_label,
        "metric_type": "proportion",
        "point": float(cl["point"]),
        "n_slices": n_slice,
        "n_correct_slices": k_slice,
        "n_units": u_tot,
        "unit_noun": unit_noun,
        "class_unit_counts": class_unit_counts,
        "cluster_ci": {
            "method": f"stratified_cluster_bootstrap (B={n_boot}, seed={seed})",
            "low": float(cl["ci_low"]),
            "high": float(cl["ci_high"]),
            "degenerate": is_deg,
            "n_boot": n_boot,
            "seed": seed,
        },
        "naive_wilson_ci": {
            "method": "naive_slice_wilson (comparison only)",
            "low": float(nw_lo),
            "high": float(nw_hi),
        },
        "width_ratio_cluster_vs_naive": None if is_deg else round(cl_width / nw_width, 3),
        "unit_level_exact": {
            "aggregation_rule": "mean predicted probability vector per unit",
            "method": "exact_clopper_pearson",
            "k_units": int(u_corr),
            "n_units": int(u_tot),
            "point": float(u_corr / max(u_tot, 1)),
            "ci_low": float(cp_lo),
            "ci_high": float(cp_hi),
            "ci_low_pct_outward": cp_lo_pct,
            "ci_high_pct_outward": cp_hi_pct,
        },
        "small_test": small_flag,
        "small_test_reasons": small_reasons,
        "display": {
            "point_text": f"{cl['point']*100:.2f}%" if cl["point"] < 1.0 else "100.0%",
            "ci_low_pct": cp_lo_pct if is_deg else cl_lo_pct,
            "ci_high_pct": cp_hi_pct if is_deg else cl_hi_pct,
            "exact_unit_lower_pct": cp_lo_pct,
            "plain_range": plain_range,
            "size_text": f"tested on {n_slice} slices from {u_tot} {unit_noun}",
            "summary_text": summary_text,
        },
    }


def build_auc_benchmark(
    bid: str,
    label: str,
    short_label: str,
    dataset_label: str,
    unit_noun: str,
    unit_rows: Dict[str, List[Dict[str, Any]]],
    strata_fn,
    score_fn,
    class_unit_counts: Dict[str, int],
    n_boot: int,
    seed: int,
    min_units_total: int,
    min_units_minor: int,
) -> Dict[str, Any]:
    gids = sorted(unit_rows.keys())
    unit_y = [np.array([int(r["binary_y"]) for r in unit_rows[g]], dtype=np.int64) for g in gids]
    unit_s = [np.array([float(score_fn(r)) for r in unit_rows[g]], dtype=np.float64) for g in gids]
    strata = [strata_fn(unit_rows[g]) for g in gids]

    res = stratified_cluster_bootstrap_auc(unit_y, unit_s, strata, n_boot=n_boot, seed=seed)
    n_slice = int(res["n_slices"])
    u_tot = int(res["n_units"])
    # Approximate Hanley-McNeil / naive comparison width placeholder via slice-level standard Wilson? No, use slice-level bootstrap for honest AUC comparison!
    y_all = np.concatenate(unit_y)
    s_all = np.concatenate(unit_s)
    rng_n = np.random.default_rng(seed + 999)
    pos_s, neg_s = s_all[y_all == 1], s_all[y_all == 0]
    strict_sep = bool(pos_s.min() > neg_s.max())
    if strict_sep:
        nw_lo, nw_hi = 1.0, 1.0
    else:
        n_b = 2000
        vals = np.empty(n_b, dtype=np.float64)
        idx_p = np.where(y_all == 1)[0]
        idx_n = np.where(y_all == 0)[0]
        for b in range(n_b):
            sel = np.concatenate([rng_n.choice(idx_p, len(idx_p), replace=True), rng_n.choice(idx_n, len(idx_n), replace=True)])
            vals[b] = compute_auc(y_all[sel], s_all[sel])
        nw_lo = float(np.quantile(vals, 0.025))
        nw_hi = float(np.quantile(vals, 0.975))

    small_flag, small_reasons = small_test_status(class_unit_counts, min_units_total, min_units_minor)
    is_deg = bool(res["degenerate"])
    counts_txt = ", ".join(f"{v} {k}" for k, v in class_unit_counts.items())
    if is_deg:
        plain_range = f"perfect separation on {u_tot} {unit_noun} ({counts_txt}); the interval is not reliable"
        summary_text = f"AUC {res['point']:.3f} — perfect separation on {u_tot} {unit_noun} ({counts_txt}); the interval is not reliable."
    else:
        lo_r = math.floor(float(res["ci_low"]) * 1000) / 1000
        hi_r = math.ceil(float(res["ci_high"]) * 1000) / 1000
        plain_range = f"most likely between {lo_r:.3f} and {hi_r:.3f}"
        summary_text = f"AUC {res['point']:.3f} ({plain_range})."

    return {
        "id": bid,
        "label": label,
        "short_label": short_label,
        "dataset_label": dataset_label,
        "metric_type": "auc",
        "point": float(res["point"]),
        "n_slices": n_slice,
        "n_units": u_tot,
        "unit_noun": unit_noun,
        "class_unit_counts": class_unit_counts,
        "cluster_ci": {
            "method": f"stratified_cluster_bootstrap (B={n_boot}, seed={seed})",
            "low": float(res["ci_low"]),
            "high": float(res["ci_high"]),
            "degenerate": is_deg,
            "n_boot": n_boot,
            "seed": seed,
        },
        "naive_wilson_ci": {
            "method": "naive_slice_stratified_bootstrap (comparison only for AUC)",
            "low": float(nw_lo),
            "high": float(nw_hi),
        },
        "width_ratio_cluster_vs_naive": None if is_deg or (nw_hi - nw_lo) < 1e-12 else round((res["ci_high"] - res["ci_low"]) / (nw_hi - nw_lo), 3),
        "unit_level_exact": None,
        "small_test": small_flag,
        "small_test_reasons": small_reasons,
        "display": {
            "point_text": f"{res['point']:.3f}",
            "ci_low_pct": math.floor(float(res["ci_low"]) * 1000) / 10,
            "ci_high_pct": math.ceil(float(res["ci_high"]) * 1000) / 10,
            "plain_range": plain_range,
            "size_text": f"tested on {n_slice} slices from {u_tot} {unit_noun}",
            "summary_text": summary_text,
        },
    }


def group_rows(rows: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    g: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in rows:
        g[r["group_id"]].append(r)
    return dict(g)


def mean_fused_vec(rows_u: List[Dict[str, Any]], prefix: str) -> np.ndarray:
    arr = np.array([
        [float(r[f"{prefix}_p_adeno"]), float(r[f"{prefix}_p_large"]), float(r[f"{prefix}_p_normal"]), float(r[f"{prefix}_p_squamous"])]
        for r in rows_u
    ], dtype=np.float64)
    return arr.mean(axis=0)


def build_model_metrics(rows: List[Dict[str, Any]], prefix: str, malig_thr: float, n_boot: int, seed_base: int) -> Dict[str, Any]:
    iq_bin_rows = [r for r in rows if r["dataset"] == "iqoth" and int(r["binary_y"]) >= 0]
    ch_rows = [r for r in rows if r["dataset"] == "chest_ct" and int(r["subtype_y"]) >= 0]
    all_rows = iq_bin_rows + ch_rows

    iq_g = group_rows(iq_bin_rows)
    ch_g = group_rows(ch_rows)
    all_g = group_rows(all_rows)

    def pred_bin(r: Dict[str, Any]) -> int:
        return int(int(r[f"{prefix}_pred_cls"]) != 2)

    def unit_pred_bin(ru: List[Dict[str, Any]]) -> int:
        mv = mean_fused_vec(ru, prefix)
        return int((1.0 - mv[2]) >= malig_thr)

    iq_b = build_prop_benchmark(
        f"{prefix}_iq_bin", f"IQ-OTH binary ({prefix})", f"IQ-OTH ({prefix})", "IQ-OTH/NCCD", "patients",
        iq_g,
        lambda ru: str(int(ru[0]["binary_y"])),
        lambda r: pred_bin(r) == int(r["binary_y"]),
        lambda ru: str(int(ru[0]["binary_y"])),
        lambda ru: unit_pred_bin(ru) == int(ru[0]["binary_y"]),
        {"Normal": sum(1 for ru in iq_g.values() if int(ru[0]["binary_y"]) == 0),
         "Malignant": sum(1 for ru in iq_g.values() if int(ru[0]["binary_y"]) == 1)},
        n_boot=n_boot, seed=seed_base + 1, min_units_total=DEFAULT_MIN_UNITS_TOTAL, min_units_minor=DEFAULT_MIN_UNITS_MINOR_CLASS,
    )
    ch_b = build_prop_benchmark(
        f"{prefix}_ch_bin", f"chest_ct binary ({prefix})", f"chest_ct bin ({prefix})", "chest_ct", "scan groups",
        ch_g,
        lambda ru: str(int(ru[0]["binary_y"])),
        lambda r: pred_bin(r) == int(r["binary_y"]),
        lambda ru: str(int(ru[0]["binary_y"])),
        lambda ru: unit_pred_bin(ru) == int(ru[0]["binary_y"]),
        {"Normal": sum(1 for ru in ch_g.values() if int(ru[0]["binary_y"]) == 0),
         "Cancer": sum(1 for ru in ch_g.values() if int(ru[0]["binary_y"]) == 1)},
        n_boot=n_boot, seed=seed_base + 2, min_units_total=DEFAULT_MIN_UNITS_TOTAL, min_units_minor=DEFAULT_MIN_UNITS_MINOR_CLASS,
    )
    all_b = build_prop_benchmark(
        f"{prefix}_all_bin", f"Combined binary ({prefix})", f"Combined ({prefix})", "IQ-OTH + chest_ct", "units (patients + groups)",
        all_g,
        lambda ru: f"{ru[0]['dataset']}_{int(ru[0]['binary_y'])}",
        lambda r: pred_bin(r) == int(r["binary_y"]),
        lambda ru: str(int(ru[0]["binary_y"])),
        lambda ru: unit_pred_bin(ru) == int(ru[0]["binary_y"]),
        {"Normal": sum(1 for ru in all_g.values() if int(ru[0]["binary_y"]) == 0),
         "Malignant": sum(1 for ru in all_g.values() if int(ru[0]["binary_y"]) == 1)},
        n_boot=n_boot, seed=seed_base + 3, min_units_total=DEFAULT_MIN_UNITS_TOTAL, min_units_minor=DEFAULT_MIN_UNITS_MINOR_CLASS,
    )
    iq_auc = build_auc_benchmark(
        f"{prefix}_iq_auc", f"IQ-OTH AUC ({prefix})", f"IQ-OTH AUC ({prefix})", "IQ-OTH/NCCD", "patients",
        iq_g,
        lambda ru: str(int(ru[0]["binary_y"])),
        lambda r: float(r[f"{prefix}_p_malig"]),
        {"Normal": sum(1 for ru in iq_g.values() if int(ru[0]["binary_y"]) == 0),
         "Malignant": sum(1 for ru in iq_g.values() if int(ru[0]["binary_y"]) == 1)},
        n_boot=n_boot, seed=seed_base + 4, min_units_total=DEFAULT_MIN_UNITS_TOTAL, min_units_minor=DEFAULT_MIN_UNITS_MINOR_CLASS,
    )
    ch_gids = sorted(ch_g.keys())
    cms = np.stack([
        compute_confusion_matrix(
            [int(r["subtype_y"]) for r in ch_g[g]],
            [int(r[f"{prefix}_pred_cls"]) for r in ch_g[g]],
            num_classes=4,
        ) for g in ch_gids
    ], axis=0)
    ch_strata = [str(int(ch_g[g][0]["subtype_y"])) for g in ch_gids]
    cm_boot = stratified_cluster_bootstrap_cm(cms, ch_strata, n_boot=n_boot, seed=seed_base + 5)

    return {
        "iq_bin_acc": iq_b,
        "iq_roc_auc": iq_auc,
        "ch_bin_acc": ch_b,
        "all_bin_acc": all_b,
        "ch_sub_acc": cm_boot["accuracy"],
        "ch_sub_macro_f1": cm_boot["macro_f1"],
        "ch_cm": cm_boot["confusion_matrix"],
    }


def write_reconciliation(
    headline: List[Dict[str, Any]],
    per_backbone: List[Dict[str, Any]],
    cal: Dict[str, Any],
    cache_meta: Dict[str, Any],
) -> Tuple[List[Dict[str, Any]], bool]:
    by_id = {b["id"]: b for b in headline}
    checks = [
        ("IQ-OTH/NCCD binary accuracy", 100.0, by_id["iqoth_binary_acc"]["point"] * 100.0, "README / calibration.json"),
        ("IQ-OTH/NCCD sensitivity", 100.0, by_id["iqoth_sensitivity"]["point"] * 100.0, "README / calibration.json"),
        ("IQ-OTH/NCCD specificity", 100.0, by_id["iqoth_specificity"]["point"] * 100.0, "README / calibration.json"),
        ("IQ-OTH/NCCD ROC AUC", 100.0, by_id["iqoth_roc_auc"]["point"] * 100.0, "README / calibration.json (x100 scale)"),
        ("chest_ct binary accuracy", 98.5, by_id["chest_binary_acc"]["point"] * 100.0, "README / calibration.json"),
        ("Combined cross-hospital binary accuracy", 99.34, by_id["combined_binary_acc"]["point"] * 100.0, "README / calibration.json"),
        ("Combined cross-hospital ROC AUC", 100.0, by_id["combined_roc_auc"]["point"] * 100.0, "README / calibration.json (x100 scale)"),
        ("chest_ct 4-class subtype accuracy", 63.16, by_id["chest_subtype_acc"]["point"] * 100.0, "README / calibration.json"),
        ("chest_ct 4-class macro F1", 69.44, by_id["chest_subtype_macro_f1"]["point"] * 100.0, "README / calibration.json"),
    ]
    # Also reconcile BENCHMARKS.md §2 per-backbone numbers (note README/BENCHMARKS reported from evaluate_and_calibrate_v2)
    bb_expected = {
        "convnext_tiny": (100.0, 98.5, 63.2, 99.3),
        "swin_tiny": (100.0, 99.2, 63.2, 99.7),
        "dinov2_small": (98.2, 95.5, 49.6, 97.0),
    }
    for bb in per_backbone:
        t = bb["tag"]
        if t in bb_expected:
            ei, ec, es, ea = bb_expected[t]
            checks.append((f"{t}: IQ-OTH binary", ei, bb["metrics"]["iq_bin_acc"]["point"] * 100.0, "BENCHMARKS.md §2"))
            checks.append((f"{t}: chest_ct binary", ec, bb["metrics"]["ch_bin_acc"]["point"] * 100.0, "BENCHMARKS.md §2"))
            checks.append((f"{t}: chest_ct subtype", es, bb["metrics"]["ch_sub_acc"]["point"] * 100.0, "BENCHMARKS.md §2"))
            checks.append((f"{t}: combined binary", ea, bb["metrics"]["all_bin_acc"]["point"] * 100.0, "BENCHMARKS.md §2"))

    entries = []
    any_large = False
    lines = [
        "# Benchmark Reconciliation Report (Frozen Cache vs. README / BENCHMARKS.md)",
        "",
        f"- **Generated:** `{dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}`",
        f"- **Cache:** `reports/cache/test_predictions_v2.csv` (`{cache_meta['n_test_slices']}` TEST slices, 5-view TTA)",
        f"- **Weights bundle SHA-256:** `{cache_meta['weights_sha256_bundle']}`",
        f"- **Calibration:** weights `{cal['weights']}`, `malig_threshold={cal['malig_threshold']}`, `iq_blend={cal.get('iq_blend', 0.0)}`",
        "",
        "| Metric | Source | Published Value | Recomputed Value | Diff (pp) | Status |",
        "| :--- | :--- | :---: | :---: | :---: | :---: |",
    ]
    for name, pub, rec, src in checks:
        diff = rec - pub
        large = abs(diff) > 0.1
        if large:
            any_large = True
        status = "DISCREPANCY (>0.1 pp)" if large else "MATCH (<=0.1 pp rounding)"
        entries.append({
            "metric": name,
            "source": src,
            "published_pct": pub,
            "recomputed_pct": round(rec, 4),
            "diff_pp": round(diff, 4),
            "flagged": large,
        })
        lines.append(f"| {name} | {src} | {pub:.2f}% | {rec:.4f}% | {diff:+.4f} | **{status}** |")

    lines.extend([
        "",
        "## Key Reconciliation Notes",
        "- **`chest_ct` subtype `63.16%`:** Exact recomputed fraction is **`84 / 133 = 63.1579%`** (same simplified ratio as `12 / 19`).",
        "- **Per-backbone `iq_blend` note:** In `evaluate_and_calibrate_v2.py` line 258, individual backbones were printed with hardcoded `iq_blend = 0.20`, whereas the final ensemble in `calibration.json` uses `iq_blend = 0.0`. Recomputing per-backbone metrics with production `calibration.json` (`iq_blend = 0.0`) explains any minor delta vs. `BENCHMARKS.md` §2.",
        "- **Legacy 315-scan UI note:** `frontend/src/components/BenchmarksView.tsx` on `main` still displayed hardcoded legacy single-hospital 315-scan metrics (`90.16%`, `99.62%`, `98.15%`, `0` false normal, `Macro F1: 98.87%`) which do NOT match V2 at all and included `270/315` leaked test images. Replaced in Phase 3.",
        "",
    ])
    RECON_MD.write_text("\n".join(lines), encoding="utf-8")
    return entries, any_large


def build_legacy_comparison() -> Dict[str, Any]:
    """Approximate scan-level Wilson intervals from README legacy integer counts (NON-PAIRED)."""
    specs = [
        ("legacy_iqoth_binary_acc", "IQ-OTH/NCCD binary accuracy (legacy TF)", 77, 120, "21/40 Normal + 56/80 Malignant = 77/120 (64.2% rounded in README)"),
        ("legacy_iqoth_spec", "IQ-OTH/NCCD Normal specificity (legacy TF)", 21, 40, "19/40 Normal falsely flagged as Adenocarcinoma -> 21/40 correct"),
        ("legacy_iqoth_sens", "IQ-OTH/NCCD Malignant sensitivity (legacy TF)", 56, 80, "24/80 Malignant missed as Normal -> 56/80 detected"),
        ("legacy_chest_bin", "chest_ct non-leaked binary accuracy (legacy TF)", 44, 45, "README reports 97.8% on 45 non-leaked images (44/45 = 97.78%)"),
        ("legacy_chest_sub", "chest_ct non-leaked 4-class subtype (legacy TF)", 23, 45, "README reports 51.1% (23/45 = 51.11%) on 45 non-leaked images"),
    ]
    out = []
    for lid, label, k, n, note in specs:
        lo, hi = wilson_interval(k, n)
        lo_p, hi_p = _fmt_pct_range(lo, hi)
        out.append({
            "id": lid,
            "label": label,
            "k": k,
            "n": n,
            "point": k / n,
            "ci_low": lo,
            "ci_high": hi,
            "ci_low_pct_outward": lo_p,
            "ci_high_pct_outward": hi_p,
            "method": "approximate scan-level Wilson (grouping unknown)",
            "provenance_note": note,
        })
    return {
        "paired_with_v2": False,
        "plain_note": (
            "Before vs. after scores are NOT a paired comparison. Legacy models were tested on different scans "
            "(120 IQ-OTH images with unknown patient grouping, and 45 non-leaked chest_ct images), and the legacy "
            "model files were removed so they cannot be re-run on V2's held-out patients."
        ),
        "metrics": out,
    }


def measure_warm_latency(engine: V2EnsembleEngine | None, n_warmup: int = 15, n_runs: int = 220) -> Dict[str, Any]:
    import torch

    if engine is None:
        engine = V2EnsembleEngine(MODELS_DIR)
    sample_bytes = (REPO_ROOT / "frontend" / "public" / "samples" / "adenocarcinoma.png").read_bytes()
    dev_name = torch.cuda.get_device_name(0) if engine.device.type == "cuda" else f"CPU ({engine.device})"
    print(f"[Latency] Running {n_warmup} warm-up + {n_runs} timed 5-view TTA requests on {dev_name}...")
    for _ in range(n_warmup):
        engine.predict(sample_bytes, use_tta=True)
    if engine.device.type == "cuda":
        torch.cuda.synchronize()
    lats: List[float] = []
    for _ in range(n_runs):
        t0 = time.perf_counter()
        engine.predict(sample_bytes, use_tta=True)
        if engine.device.type == "cuda":
            torch.cuda.synchronize()
        lats.append((time.perf_counter() - t0) * 1000.0)
    stats = bootstrap_latency(lats, n_boot=DEFAULT_N_BOOT, seed=202699)
    stats["device_name"] = dev_name
    stats["sample_image"] = "frontend/public/samples/adenocarcinoma.png"
    stats["tta_views"] = 5
    return stats


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rebuild-cache", action="store_true")
    parser.add_argument("--n-boot", type=int, default=DEFAULT_N_BOOT)
    parser.add_argument("--seed", type=int, default=20260401)
    parser.add_argument("--min-units", type=int, default=DEFAULT_MIN_UNITS_TOTAL)
    parser.add_argument("--min-minor-class", type=int, default=DEFAULT_MIN_UNITS_MINOR_CLASS)
    parser.add_argument("--skip-latency", action="store_true")
    parser.add_argument("--latency-runs", type=int, default=220)
    parser.add_argument("--run-simulation", action="store_true")
    args = parser.parse_args()

    weights_sha = get_weights_hashes()
    splits_sha = sha256_file(SPLITS_JSON)
    cal = json.loads((MODELS_DIR / "calibration.json").read_text(encoding="utf-8"))
    cal_sha = sha256_file(MODELS_DIR / "calibration.json")
    malig_thr = float(cal["malig_threshold"])

    rows, engine, reused = build_or_load_prediction_cache(weights_sha, splits_sha, cal_sha, rebuild=args.rebuild_cache)
    cache_meta = json.loads(PRED_CACHE_META.read_text(encoding="utf-8"))

    iq_all = [r for r in rows if r["dataset"] == "iqoth"]
    iq_bin = [r for r in iq_all if int(r["binary_y"]) >= 0]
    iq_pos = [r for r in iq_bin if int(r["binary_y"]) == 1]
    iq_neg = [r for r in iq_bin if int(r["binary_y"]) == 0]
    iq_ben = [r for r in iq_all if int(r["iq_y"]) == 1]
    ch_all = [r for r in rows if r["dataset"] == "chest_ct" and int(r["subtype_y"]) >= 0]
    comb = iq_bin + ch_all

    iq_g = group_rows(iq_bin)
    iq_pos_g = group_rows(iq_pos)
    iq_neg_g = group_rows(iq_neg)
    ch_g = group_rows(ch_all)
    comb_g = group_rows(comb)

    pred_ens_bin = lambda r: int(int(r["ens_pred_cls"]) != 2)
    unit_ens_bin = lambda ru: int((1.0 - mean_fused_vec(ru, "ens")[2]) >= malig_thr)

    n_boot = args.n_boot
    sd = args.seed
    mu, mm = args.min_units, args.min_minor_class

    headline: List[Dict[str, Any]] = [
        build_prop_benchmark(
            "iqoth_binary_acc", "IQ-OTH/NCCD Unseen Patients (Normal vs Malignant)", "IQ-OTH Binary Acc",
            "IQ-OTH/NCCD", "patients", iq_g,
            lambda ru: str(int(ru[0]["binary_y"])),
            lambda r: pred_ens_bin(r) == int(r["binary_y"]),
            lambda ru: str(int(ru[0]["binary_y"])),
            lambda ru: unit_ens_bin(ru) == int(ru[0]["binary_y"]),
            {"Normal": len(iq_neg_g), "Malignant": len(iq_pos_g)},
            n_boot=n_boot, seed=sd + 1, min_units_total=mu, min_units_minor=mm,
        ),
        build_prop_benchmark(
            "iqoth_sensitivity", "IQ-OTH/NCCD Malignant Sensitivity (Recall)", "IQ-OTH Sensitivity",
            "IQ-OTH/NCCD", "patients", iq_pos_g,
            lambda ru: "pos",
            lambda r: pred_ens_bin(r) == 1,
            lambda ru: "pos",
            lambda ru: unit_ens_bin(ru) == 1,
            {"Malignant": len(iq_pos_g)},
            n_boot=n_boot, seed=sd + 2, min_units_total=mu, min_units_minor=mm,
        ),
        build_prop_benchmark(
            "iqoth_specificity", "IQ-OTH/NCCD Healthy Specificity", "IQ-OTH Specificity",
            "IQ-OTH/NCCD", "patients", iq_neg_g,
            lambda ru: "neg",
            lambda r: pred_ens_bin(r) == 0,
            lambda ru: "neg",
            lambda ru: unit_ens_bin(ru) == 0,
            {"Normal": len(iq_neg_g)},
            n_boot=n_boot, seed=sd + 3, min_units_total=mu, min_units_minor=mm,
        ),
        build_auc_benchmark(
            "iqoth_roc_auc", "IQ-OTH/NCCD ROC AUC (Normal vs Malignant)", "IQ-OTH ROC AUC",
            "IQ-OTH/NCCD", "patients", iq_g,
            lambda ru: str(int(ru[0]["binary_y"])),
            lambda r: float(r["ens_p_malig"]),
            {"Normal": len(iq_neg_g), "Malignant": len(iq_pos_g)},
            n_boot=n_boot, seed=sd + 4, min_units_total=mu, min_units_minor=mm,
        ),
        build_prop_benchmark(
            "chest_binary_acc", "chest_ct Unseen Groups (Normal vs Cancer)", "chest_ct Binary Acc",
            "chest_ct", "scan groups", ch_g,
            lambda ru: str(int(ru[0]["binary_y"])),
            lambda r: pred_ens_bin(r) == int(r["binary_y"]),
            lambda ru: str(int(ru[0]["binary_y"])),
            lambda ru: unit_ens_bin(ru) == int(ru[0]["binary_y"]),
            {"Normal": sum(1 for ru in ch_g.values() if int(ru[0]["binary_y"]) == 0),
             "Cancer": sum(1 for ru in ch_g.values() if int(ru[0]["binary_y"]) == 1)},
            n_boot=n_boot, seed=sd + 5, min_units_total=mu, min_units_minor=mm,
        ),
        build_prop_benchmark(
            "combined_binary_acc", "Combined Cross-Hospital Binary Accuracy", "Combined Binary Acc",
            "IQ-OTH + chest_ct", "units (patients + groups)", comb_g,
            lambda ru: f"{ru[0]['dataset']}_{int(ru[0]['binary_y'])}",
            lambda r: pred_ens_bin(r) == int(r["binary_y"]),
            lambda ru: str(int(ru[0]["binary_y"])),
            lambda ru: unit_ens_bin(ru) == int(ru[0]["binary_y"]),
            {"Normal": sum(1 for ru in comb_g.values() if int(ru[0]["binary_y"]) == 0),
             "Malignant": sum(1 for ru in comb_g.values() if int(ru[0]["binary_y"]) == 1)},
            n_boot=n_boot, seed=sd + 6, min_units_total=mu, min_units_minor=mm,
        ),
        build_auc_benchmark(
            "combined_roc_auc", "Combined Cross-Hospital ROC AUC", "Combined ROC AUC",
            "IQ-OTH + chest_ct", "units (patients + groups)", comb_g,
            lambda ru: f"{ru[0]['dataset']}_{int(ru[0]['binary_y'])}",
            lambda r: float(r["ens_p_malig"]),
            {"Normal": sum(1 for ru in comb_g.values() if int(ru[0]["binary_y"]) == 0),
             "Malignant": sum(1 for ru in comb_g.values() if int(ru[0]["binary_y"]) == 1)},
            n_boot=n_boot, seed=sd + 7, min_units_total=mu, min_units_minor=mm,
        ),
    ]

    # 4-class chest_ct confusion matrices per scan group
    ch_gids = sorted(ch_g.keys())
    ch_unit_cms = np.stack([
        compute_confusion_matrix(
            [int(r["subtype_y"]) for r in ch_g[g]],
            [int(r["ens_pred_cls"]) for r in ch_g[g]],
            num_classes=4,
        ) for g in ch_gids
    ], axis=0)
    ch_strata = [str(int(ch_g[g][0]["subtype_y"])) for g in ch_gids]
    cm_boot = stratified_cluster_bootstrap_cm(ch_unit_cms, ch_strata, n_boot=n_boot, seed=sd + 8)
    ch_grp_cls_counts = {
        SHORT_CLASS_NAMES[c]: sum(1 for g in ch_gids if int(ch_g[g][0]["subtype_y"]) == c) for c in range(4)
    }
    ch_small, ch_reasons = small_test_status(ch_grp_cls_counts, mu, mm)

    # Unit-level 4-class subtype accuracy (exact Clopper-Pearson)
    u_sub_corr = sum(1 for g in ch_gids if int(np.argmax(mean_fused_vec(ch_g[g], "ens"))) == int(ch_g[g][0]["subtype_y"]))
    u_cp_lo, u_cp_hi = clopper_pearson_interval(u_sub_corr, len(ch_gids))

    # Naive Wilson for subtype accuracy
    sub_acc_pt = float(cm_boot["accuracy"]["point"])
    sub_k = int(cm_boot["accuracy"]["n_correct_slices"])
    sub_n = int(cm_boot["accuracy"]["n_slices"])
    sw_lo, sw_hi = wilson_interval(sub_k, sub_n)
    slo_p, shi_p = _fmt_pct_range(cm_boot["accuracy"]["ci_low"], cm_boot["accuracy"]["ci_high"])
    headline.append({
        "id": "chest_subtype_acc",
        "label": "chest_ct Unseen Groups (4-Class Subtype Accuracy)",
        "short_label": "chest_ct 4-Class Acc",
        "dataset_label": "chest_ct",
        "metric_type": "proportion",
        "point": sub_acc_pt,
        "n_slices": sub_n,
        "n_correct_slices": sub_k,
        "n_units": len(ch_gids),
        "unit_noun": "scan groups",
        "class_unit_counts": ch_grp_cls_counts,
        "cluster_ci": {
            "method": f"stratified_cluster_bootstrap (B={n_boot}, seed={sd + 8})",
            "low": float(cm_boot["accuracy"]["ci_low"]),
            "high": float(cm_boot["accuracy"]["ci_high"]),
            "degenerate": False,
            "n_boot": n_boot,
            "seed": sd + 8,
        },
        "naive_wilson_ci": {"method": "naive_slice_wilson (comparison only)", "low": float(sw_lo), "high": float(sw_hi)},
        "width_ratio_cluster_vs_naive": round((cm_boot["accuracy"]["ci_high"] - cm_boot["accuracy"]["ci_low"]) / max(sw_hi - sw_lo, 1e-12), 3),
        "unit_level_exact": {
            "aggregation_rule": "mean predicted probability vector per scan group",
            "method": "exact_clopper_pearson",
            "k_units": int(u_sub_corr),
            "n_units": len(ch_gids),
            "point": float(u_sub_corr / len(ch_gids)),
            "ci_low": float(u_cp_lo),
            "ci_high": float(u_cp_hi),
            "ci_low_pct_outward": _fmt_pct_range(u_cp_lo, u_cp_hi)[0],
            "ci_high_pct_outward": _fmt_pct_range(u_cp_lo, u_cp_hi)[1],
        },
        "small_test": ch_small,
        "small_test_reasons": ch_reasons,
        "display": {
            "point_text": f"{sub_acc_pt*100:.2f}%",
            "ci_low_pct": slo_p,
            "ci_high_pct": shi_p,
            "plain_range": f"most likely between {slo_p:.1f}% and {shi_p:.1f}%",
            "size_text": f"tested on {sub_n} slices from {len(ch_gids)} scan groups",
            "summary_text": f"{sub_acc_pt*100:.2f}% ({sub_k}/{sub_n} slices, most likely between {slo_p:.1f}% and {shi_p:.1f}%).",
        },
    })

    # Naive bootstrap for macro F1 comparison
    rng_mf = np.random.default_rng(sd + 1008)
    y_ch = np.array([int(r["subtype_y"]) for r in ch_all], dtype=np.int64)
    p_ch = np.array([int(r["ens_pred_cls"]) for r in ch_all], dtype=np.int64)
    nb_f1 = np.empty(2000, dtype=np.float64)
    for b in range(2000):
        idx_b = rng_mf.integers(0, len(y_ch), size=len(y_ch))
        cm_b = compute_confusion_matrix(y_ch[idx_b], p_ch[idx_b], num_classes=4)
        nb_f1[b] = compute_macro_f1_from_cm(cm_b)[0]
    mf_nlo, mf_nhi = float(np.quantile(nb_f1, 0.025)), float(np.quantile(nb_f1, 0.975))
    mf_pt = float(cm_boot["macro_f1"]["point"])
    mflo_p, mfhi_p = _fmt_pct_range(cm_boot["macro_f1"]["ci_low"], cm_boot["macro_f1"]["ci_high"])
    headline.append({
        "id": "chest_subtype_macro_f1",
        "label": "chest_ct Unseen Groups (4-Class Macro F1)",
        "short_label": "chest_ct Macro F1",
        "dataset_label": "chest_ct",
        "metric_type": "macro_f1",
        "point": mf_pt,
        "n_slices": sub_n,
        "n_units": len(ch_gids),
        "unit_noun": "scan groups",
        "class_unit_counts": ch_grp_cls_counts,
        "cluster_ci": {
            "method": f"stratified_cluster_bootstrap (B={n_boot}, seed={sd + 8})",
            "low": float(cm_boot["macro_f1"]["ci_low"]),
            "high": float(cm_boot["macro_f1"]["ci_high"]),
            "degenerate": False,
            "n_boot": n_boot,
            "seed": sd + 8,
        },
        "naive_wilson_ci": {"method": "naive_slice_bootstrap (comparison only for Macro F1)", "low": mf_nlo, "high": mf_nhi},
        "width_ratio_cluster_vs_naive": round((cm_boot["macro_f1"]["ci_high"] - cm_boot["macro_f1"]["ci_low"]) / max(mf_nhi - mf_nlo, 1e-12), 3),
        "unit_level_exact": None,
        "small_test": ch_small,
        "small_test_reasons": ch_reasons,
        "display": {
            "point_text": f"{mf_pt*100:.2f}%",
            "ci_low_pct": mflo_p,
            "ci_high_pct": mfhi_p,
            "plain_range": f"most likely between {mflo_p:.1f}% and {mfhi_p:.1f}%",
            "size_text": f"tested on {sub_n} slices from {len(ch_gids)} scan groups",
            "summary_text": f"{mf_pt*100:.2f}% (most likely between {mflo_p:.1f}% and {mfhi_p:.1f}%).",
        },
    })

    # Per-class subtype details
    subtype_per_class = []
    for c_entry in cm_boot["per_class"]:
        ci = c_entry["class_idx"]
        grp_cnt = ch_grp_cls_counts[SHORT_CLASS_NAMES[ci]]
        p_lo, p_hi = _fmt_pct_range(c_entry["precision"]["ci_low"], c_entry["precision"]["ci_high"])
        r_lo, r_hi = _fmt_pct_range(c_entry["recall"]["ci_low"], c_entry["recall"]["ci_high"])
        subtype_per_class.append({
            "class_idx": ci,
            "class_name": CLASSES[ci],
            "short_name": SHORT_CLASS_NAMES[ci],
            "support_slices": c_entry["support_slices"],
            "predicted_slices": c_entry["predicted_slices"],
            "support_groups": grp_cnt,
            "small_class_flag": grp_cnt < mm,
            "precision": {**c_entry["precision"], "ci_low_pct_outward": p_lo, "ci_high_pct_outward": p_hi},
            "recall": {**c_entry["recall"], "ci_low_pct_outward": r_lo, "ci_high_pct_outward": r_hi},
        })

    # Per-backbone breakdown (production calibration.json weights/threshold/iq_blend=0.0)
    per_backbone = [
        {"tag": "convnext_tiny", "name": "ConvNeXt-Tiny", "input_px": 288, "weight": float(cal["weights"]["convnext_tiny"]),
         "metrics": build_model_metrics(rows, "convnext", malig_thr, n_boot, sd + 100)},
        {"tag": "swin_tiny", "name": "Swin-Tiny", "input_px": 224, "weight": float(cal["weights"]["swin_tiny"]),
         "metrics": build_model_metrics(rows, "swin", malig_thr, n_boot, sd + 200)},
        {"tag": "dinov2_small", "name": "DINOv2-Small", "input_px": 224, "weight": float(cal["weights"]["dinov2_small"]),
         "metrics": build_model_metrics(rows, "dinov2", malig_thr, n_boot, sd + 300)},
    ]

    # Reconciliation
    reconciliation, has_large_disc = write_reconciliation(headline, per_backbone, cal, cache_meta)

    # Latency benchmark (optional)
    latency = None
    if not args.skip_latency:
        try:
            latency = measure_warm_latency(engine, n_warmup=15, n_runs=args.latency_runs)
        except Exception as exc:
            print(f"[Latency] Skipped due to error: {exc}")

    # Coverage simulation
    if args.run_simulation or not SIM_JSON.exists():
        print("[Simulation] Running clustered Beta-Binomial coverage simulation...")
        sim_data = run_coverage_simulations(SIM_JSON, n_trials=500, n_boot=1000)
    else:
        sim_data = json.loads(SIM_JSON.read_text(encoding="utf-8"))

    # Legacy approximate intervals
    legacy_comp = build_legacy_comparison()

    # Exact split summary for UI/docs
    split_summary = {
        "iqoth_test_total_slices": len(iq_all),
        "iqoth_test_total_patients": len(group_rows(iq_all)),
        "iqoth_binary_slices": len(iq_bin),
        "iqoth_binary_patients": len(iq_g),
        "iqoth_normal_slices": len(iq_neg),
        "iqoth_normal_patients": len(iq_neg_g),
        "iqoth_malignant_slices": len(iq_pos),
        "iqoth_malignant_patients": len(iq_pos_g),
        "iqoth_benign_excluded_slices": len(iq_ben),
        "iqoth_benign_excluded_patients": len(group_rows(iq_ben)),
        "chest_ct_test_slices": len(ch_all),
        "chest_ct_test_groups": len(ch_g),
        "chest_ct_group_class_counts": ch_grp_cls_counts,
        "chest_ct_slice_class_counts": {
            SHORT_CLASS_NAMES[c]: sum(1 for r in ch_all if int(r["subtype_y"]) == c) for c in range(4)
        },
        "combined_binary_slices": len(comb),
        "combined_binary_units": len(comb_g),
        "combined_normal_units": sum(1 for ru in comb_g.values() if int(ru[0]["binary_y"]) == 0),
        "combined_malignant_units": sum(1 for ru in comb_g.values() if int(ru[0]["binary_y"]) == 1),
        "exclusions_note": "IQ-OTH Benign slices (22 slices, 3 patients) are excluded from strict Normal vs Malignant binary metrics, matching evaluate_and_calibrate_v2.py.",
    }

    payload: Dict[str, Any] = {
        "metadata": {
            "generated_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
            "git_commit": get_git_commit(),
            "cache_reused": reused,
            "weights_sha256": weights_sha,
            "weights_sha256_bundle": cache_meta["weights_sha256_bundle"],
            "splits_sha256": splits_sha,
            "calibration_sha256": cal_sha,
            "calibration_config": {
                "weights": cal["weights"],
                "malig_threshold": malig_thr,
                "iq_blend": float(cal.get("iq_blend", 0.0)),
                "ood_threshold": float(cal.get("ood_threshold", 0.522)),
            },
            "alpha": DEFAULT_ALPHA,
            "confidence_level": 0.95,
            "n_boot": n_boot,
            "seed": sd,
            "small_test_thresholds": {"min_units_total": mu, "min_units_minor_class": mm},
            "library_versions": {
                "python": sys.version.split()[0],
                "numpy": np.__version__,
                "scipy": scipy.__version__,
            },
            "methods_doc": "docs/benchmark_intervals_methods.md",
            "limitations_note": (
                "These ranges measure only test-set sample uncertainty within the same two hospitals. "
                "They do NOT cover new hospitals, different scanners, different populations, or image quality shifts."
            ),
        },
        "split_summary": split_summary,
        "headline_benchmarks": headline,
        "chest_ct_confusion_matrix": {
            "classes": SHORT_CLASS_NAMES,
            "full_classes": CLASSES,
            "matrix": cm_boot["confusion_matrix"],
            "n_slices": sub_n,
            "n_groups": len(ch_gids),
        },
        "subtype_per_class": subtype_per_class,
        "per_backbone": per_backbone,
        "legacy_comparison": legacy_comp,
        "reconciliation": {
            "has_large_discrepancy": has_large_disc,
            "entries": reconciliation,
        },
        "latency": latency,
        "coverage_simulation": sim_data,
    }

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    FRONTEND_JSON.parent.mkdir(parents=True, exist_ok=True)
    FRONTEND_JSON.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    render_forest_plot(payload, FOREST_PNG)
    print(f"[Done] Wrote:\n  - {OUT_JSON}\n  - {FRONTEND_JSON}\n  - {RECON_MD}\n  - {FOREST_PNG}")
    if has_large_disc:
        print("[WARN] Reconciliation found >=1 discrepancy > 0.1 pp — see reports/benchmark_reconciliation.md")


if __name__ == "__main__":
    main()
