"""
Single-command reproducible ROC & cutoff reference generator for PulmoAI V2.

Produces:
  - reports/cache/cutoff_val_scores_v2.csv (+ .meta.json)  [IDs/labels/scores only; no images]
  - reports/roc_data.json
  - frontend/src/data/roc_data_public.json

Data discipline:
  - Presets are selected STRICTLY inside select_presets_from_val(val_scores, val_y),
    which never receives any TEST row.
  - TEST predictions are reused from reports/cache/test_predictions_v2.csv ONLY after
    verifying exact SHA-256 hashes of all 3 weights, splits.json, and calibration.json.
  - Output JSONs contain aggregate numbers and counts only (zero images or per-scan records).
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import json
import subprocess
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

import numpy as np
from sklearn.metrics import roc_curve

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from backend.decision import (
    BACKBONE_TAGS,
    CLASSES,
    DEFAULT_CUTOFF,
    compute_model_fingerprint,
)
from backend.v2_ensemble import (
    V2EnsembleEngine,
    _softmax_np,
    fuse_binary_and_subtype,
    make_tta_views,
    to_tensor_batch,
)
from benchmark_intervals.stats import (
    clopper_pearson_interval,
    round_outward_pct,
    small_test_status,
    stratified_cluster_bootstrap_auc,
    stratified_cluster_bootstrap_prop,
)

MODELS_DIR = REPO_ROOT / "backend" / "models" / "ensemble_v2"
SPLITS_JSON = REPO_ROOT / "data" / "processed" / "splits.json"
CACHE_NPY = REPO_ROOT / "data" / "processed" / "ct_288_3ch.npy"
VAL_CACHE_CSV = REPO_ROOT / "reports" / "cache" / "cutoff_val_scores_v2.csv"
VAL_CACHE_META = REPO_ROOT / "reports" / "cache" / "cutoff_val_scores_v2.meta.json"
TEST_CACHE_CSV = REPO_ROOT / "reports" / "cache" / "test_predictions_v2.csv"
TEST_CACHE_META = REPO_ROOT / "reports" / "cache" / "test_predictions_v2.meta.json"
OUT_JSON = REPO_ROOT / "reports" / "roc_data.json"
PUBLIC_JSON = REPO_ROOT / "frontend" / "src" / "data" / "roc_data_public.json"

N_BOOT_GRID = 2000
N_BOOT_KEY = 10000
SEED_BASE = 20270201
CUTOFF_GRID = [round(i * 0.01, 2) for i in range(1, 100)]
HIST_BINS = 20
FPR_BAND_GRID = np.linspace(0.0, 1.0, 51)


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


def get_hashes_and_fp() -> Tuple[Dict[str, str], str, str, str, Dict[str, Any]]:
    weights_sha256 = {f"{t}.pt": sha256_file(MODELS_DIR / f"{t}.pt") for t in BACKBONE_TAGS}
    splits_sha256 = sha256_file(SPLITS_JSON)
    cal_sha256 = sha256_file(MODELS_DIR / "calibration.json")
    cal_cfg = json.loads((MODELS_DIR / "calibration.json").read_text(encoding="utf-8"))
    fp = compute_model_fingerprint(MODELS_DIR, 5, cal_cfg, CLASSES)
    return weights_sha256, splits_sha256, cal_sha256, fp, cal_cfg


def build_or_load_val_scores(
    weights_sha256: Dict[str, str],
    splits_sha256: str,
    cal_sha256: str,
    fingerprint: str,
    cal_cfg: Dict[str, Any],
) -> List[Dict[str, Any]]:
    if VAL_CACHE_CSV.exists() and VAL_CACHE_META.exists():
        meta = json.loads(VAL_CACHE_META.read_text(encoding="utf-8"))
        if (
            meta.get("weights_sha256") == weights_sha256
            and meta.get("splits_sha256") == splits_sha256
            and meta.get("calibration_sha256") == cal_sha256
            and meta.get("fingerprint") == fingerprint
        ):
            with open(VAL_CACHE_CSV, "r", encoding="utf-8", newline="") as f:
                rows = list(csv.DictReader(f))
            print(f"[Cache] Reusing verified VAL binary score cache ({len(rows)} rows)")
            return rows

    print("[Cache] Building frozen V2 VAL binary score cache (5-view TTA, NO images/paths/PHI)...")
    import torch

    engine = V2EnsembleEngine(MODELS_DIR)
    records = json.loads(SPLITS_JSON.read_text(encoding="utf-8"))
    val_recs = [r for r in records if r["split"] == "val" and int(r["binary_y"]) >= 0]
    cache_imgs = np.load(str(CACHE_NPY), mmap_mode="r")

    weights = cal_cfg["weights"]
    malig_thr = float(cal_cfg["malig_threshold"])
    iq_blend = float(cal_cfg.get("iq_blend", 0.0))
    w_sum = sum(float(weights[t]) for t in BACKBONE_TAGS)

    rows_out: List[Dict[str, Any]] = []
    bs = 8
    for start in range(0, len(val_recs), bs):
        batch = val_recs[start:start + bs]
        per_model = {}
        with torch.inference_mode():
            for tag in BACKBONE_TAGS:
                model = engine.models[tag]
                sz = int(engine.specs[tag]["img_size"])
                views = np.concatenate([make_tta_views(cache_imgs[r["cache_idx"]], num_views=5) for r in batch], axis=0)
                x = to_tensor_batch(views, sz, engine.device)
                with torch.amp.autocast("cuda", enabled=(engine.device.type == "cuda")):
                    ls, lb, li, _ = model(x)
                ps = _softmax_np(ls.float().cpu().numpy()).reshape(len(batch), 5, 4).mean(axis=1)
                pb = _softmax_np(lb.float().cpu().numpy()).reshape(len(batch), 5, 2).mean(axis=1)
                pi = _softmax_np(li.float().cpu().numpy()).reshape(len(batch), 5, 3).mean(axis=1)
                per_model[tag] = {"sub": ps, "bin": pb, "iq": pi}

        for j, r in enumerate(batch):
            ens_sub = sum(float(weights[t]) * per_model[t]["sub"][j] for t in BACKBONE_TAGS) / w_sum
            ens_bin = sum(float(weights[t]) * per_model[t]["bin"][j] for t in BACKBONE_TAGS) / w_sum
            ens_iq = sum(float(weights[t]) * per_model[t]["iq"][j] for t in BACKBONE_TAGS) / w_sum
            fused = fuse_binary_and_subtype(ens_bin, ens_sub, ens_iq, malig_thr, iq_blend)
            p_mal = float(1.0 - fused[2])
            rows_out.append({
                "slice_id": f"val_{r['source']}_{r['cache_idx']:04d}",
                "group_id": str(r["group"]),
                "dataset": str(r["source"]),
                "binary_y": int(r["binary_y"]),
                "p_malignant": f"{p_mal:.8f}",
                "fingerprint": fingerprint,
            })

    VAL_CACHE_CSV.parent.mkdir(parents=True, exist_ok=True)
    with open(VAL_CACHE_CSV, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows_out[0].keys()))
        writer.writeheader()
        writer.writerows(rows_out)
    meta = {
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "n_val_binary_slices": len(rows_out),
        "weights_sha256": weights_sha256,
        "splits_sha256": splits_sha256,
        "calibration_sha256": cal_sha256,
        "fingerprint": fingerprint,
        "tta_views": 5,
        "privacy_note": "Aggregate/anonymous binary scores only. No images, paths, or personal data.",
    }
    VAL_CACHE_META.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(f"[Cache] Saved VAL binary score cache ({len(rows_out)} rows) -> {VAL_CACHE_CSV}")
    return rows_out


def load_verified_test_scores(
    weights_sha256: Dict[str, str],
    splits_sha256: str,
    cal_sha256: str,
) -> List[Dict[str, Any]]:
    meta = json.loads(TEST_CACHE_META.read_text(encoding="utf-8"))
    assert meta["weights_sha256"] == weights_sha256, "TEST cache weights hash mismatch!"
    assert meta["splits_sha256"] == splits_sha256, "TEST cache splits hash mismatch!"
    assert meta["calibration_sha256"] == cal_sha256, "TEST cache calibration hash mismatch!"
    with open(TEST_CACHE_CSV, "r", encoding="utf-8", newline="") as f:
        rows = [r for r in csv.DictReader(f) if int(r["binary_y"]) >= 0]
    return [
        {
            "slice_id": r["slice_id"],
            "group_id": r["group_id"],
            "dataset": r["dataset"],
            "binary_y": int(r["binary_y"]),
            "p_malignant": float(r["ens_p_malig"]),
        }
        for r in rows
    ]


def select_presets_from_val(
    val_scores: np.ndarray,
    val_y: np.ndarray,
    val_groups: Sequence[str],
) -> Dict[str, Any]:
    """
    Pure VAL-ONLY preset selector. Never receives or reads any TEST row.
    """
    y = np.asarray(val_y, dtype=np.int64)
    s = np.asarray(val_scores, dtype=np.float64)
    pos_mask = y == 1
    neg_mask = y == 0
    n_pos = int(pos_mask.sum())
    n_neg = int(neg_mask.sum())
    g_pos = len(set(g for g, fl in zip(val_groups, pos_mask) if fl))
    g_neg = len(set(g for g, fl in zip(val_groups, neg_mask) if fl))

    val_sizes = {
        "n_slices": int(len(y)),
        "cancer_slices": n_pos,
        "healthy_slices": n_neg,
        "cancer_units": g_pos,
        "healthy_units": g_neg,
        "total_units": g_pos + g_neg,
    }

    if n_pos == 0 or n_neg == 0 or g_pos < 2 or g_neg < 2:
        return {
            "val_sizes": val_sizes,
            "presets": {
                "standard": {"id": "standard", "label": "Standard", "cutoff": 0.50, "available": True, "how_chosen": "Fixed default cutoff (0.50)."},
                "balanced": {"id": "balanced", "label": "Balanced", "cutoff": None, "available": False, "reason": "Too few validation scans/groups."},
                "catch_more": {"id": "catch_more", "label": "Catch more cancers", "cutoff": None, "available": False, "reason": "Too few validation scans/groups."},
                "fewer_false_alarms": {"id": "fewer_false_alarms", "label": "Fewer false alarms", "cutoff": None, "available": False, "reason": "Too few validation scans/groups."},
            },
        }

    # Evaluate across grid [0.01..0.99] on VAL ONLY
    grid_rows = []
    for t in CUTOFF_GRID:
        pred = (s >= t).astype(np.int64)
        tp = int(np.sum((pred == 1) & pos_mask))
        fn = n_pos - tp
        tn = int(np.sum((pred == 0) & neg_mask))
        fp = n_neg - tn
        tpr = tp / n_pos
        tnr = tn / n_neg
        grid_rows.append({"t": t, "tpr": tpr, "tnr": tnr, "j": tpr + tnr - 1.0, "tp": tp, "fn": fn, "tn": tn, "fp": fp})

    # Balanced: Youden's J on VAL (ties broken closest to 0.50)
    max_j = max(r["j"] for r in grid_rows)
    j_ties = [r for r in grid_rows if abs(r["j"] - max_j) <= 1e-12]
    bal = min(j_ties, key=lambda r: abs(r["t"] - 0.50))

    # Catch more cancers: highest cutoff on VAL with TPR >= 0.99 (or best achievable)
    sens_ok = [r for r in grid_rows if r["tpr"] >= 0.99 - 1e-12]
    if sens_ok:
        cm = max(sens_ok, key=lambda r: r["t"])
        cm_met = True
        cm_how = f"Highest cutoff on VAL keeping cancer scans caught >= 99% (VAL: {cm['tpr']*100:.1f}% caught, {cm['tnr']*100:.1f}% healthy recognized)."
    else:
        best_tpr = max(r["tpr"] for r in grid_rows)
        cm = max([r for r in grid_rows if abs(r["tpr"] - best_tpr) <= 1e-12], key=lambda r: r["t"])
        cm_met = False
        cm_how = f"99% not reached; best achievable on VAL was {cm['tpr']*100:.1f}% caught at cutoff {cm['t']:.2f}."

    # Fewer false alarms: lowest cutoff on VAL with TNR >= 0.99 (or best achievable)
    spec_ok = [r for r in grid_rows if r["tnr"] >= 0.99 - 1e-12]
    if spec_ok:
        ff = min(spec_ok, key=lambda r: r["t"])
        ff_met = True
        ff_how = f"Lowest cutoff on VAL keeping healthy scans recognized >= 99% (VAL: {ff['tnr']*100:.1f}% healthy recognized, {ff['tpr']*100:.1f}% caught)."
    else:
        best_tnr = max(r["tnr"] for r in grid_rows)
        ff = min([r for r in grid_rows if abs(r["tnr"] - best_tnr) <= 1e-12], key=lambda r: r["t"])
        ff_met = False
        ff_how = f"99% not reached; best achievable on VAL was {ff['tnr']*100:.1f}% healthy recognized at cutoff {ff['t']:.2f}."

    std_row = next(r for r in grid_rows if abs(r["t"] - 0.50) < 1e-9)
    return {
        "val_sizes": val_sizes,
        "val_flat_warning": bool(max_j >= 0.999 and len(j_ties) > 1),
        "val_youden_tie_range": [j_ties[0]["t"], j_ties[-1]["t"]],
        "presets": {
            "standard": {
                "id": "standard",
                "label": "Standard",
                "cutoff": 0.50,
                "available": True,
                "target_met": True,
                "val_tpr": round(std_row["tpr"], 4),
                "val_tnr": round(std_row["tnr"], 4),
                "val_youden_j": round(std_row["j"], 4),
                "how_chosen": f"Fixed default cutoff (0.50). On VAL: {std_row['tpr']*100:.1f}% caught, {std_row['tnr']*100:.1f}% healthy recognized.",
                "plain_desc": "The tool's normal starting cutoff.",
            },
            "balanced": {
                "id": "balanced",
                "label": "Balanced",
                "cutoff": float(bal["t"]),
                "available": True,
                "target_met": True,
                "val_tpr": round(bal["tpr"], 4),
                "val_tnr": round(bal["tnr"], 4),
                "val_youden_j": round(bal["j"], 4),
                "tie_count": len(j_ties),
                "how_chosen": (
                    f"Best balance on VAL (Youden's J={max_j:.3f}; {len(j_ties)} tied cutoffs "
                    f"[{j_ties[0]['t']:.2f}–{j_ties[-1]['t']:.2f}], picked closest to 0.50)."
                ),
                "plain_desc": "Best balance between catching cancer and quiet healthy scans on setup scans.",
            },
            "catch_more": {
                "id": "catch_more",
                "label": "Catch more cancers",
                "cutoff": float(cm["t"]),
                "available": True,
                "target_met": cm_met,
                "val_tpr": round(cm["tpr"], 4),
                "val_tnr": round(cm["tnr"], 4),
                "val_youden_j": round(cm["j"], 4),
                "how_chosen": cm_how,
                "plain_desc": (
                    "Highest setup cutoff keeping at least 99% of setup cancers caught "
                    "(above 0.50 here because setup scans separated cleanly)."
                    if cm["t"] > 0.50
                    else "Lower cutoff keeping almost all setup cancer scans caught."
                ),
            },
            "fewer_false_alarms": {
                "id": "fewer_false_alarms",
                "label": "Fewer false alarms",
                "cutoff": float(ff["t"]),
                "available": True,
                "target_met": ff_met,
                "val_tpr": round(ff["tpr"], 4),
                "val_tnr": round(ff["tnr"], 4),
                "val_youden_j": round(ff["j"], 4),
                "how_chosen": ff_how,
                "plain_desc": (
                    "Lowest setup cutoff keeping at least 99% of setup healthy scans quiet "
                    "(below 0.50 here because setup scans separated cleanly)."
                    if ff["t"] < 0.50
                    else "Higher cutoff keeping almost all setup healthy scans quiet."
                ),
            },
        },
    }


def _unit_stats(y: np.ndarray, scores: np.ndarray, groups: Sequence[str]):
    pos_units: Dict[str, List[float]] = defaultdict(list)
    neg_units: Dict[str, List[float]] = defaultdict(list)
    for yi, si, gi in zip(y.tolist(), scores.tolist(), groups):
        if yi == 1:
            pos_units[gi].append(float(si))
        else:
            neg_units[gi].append(float(si))
    p_keys = sorted(pos_units.keys())
    n_keys = sorted(neg_units.keys())
    p_scores = [np.array(pos_units[k], dtype=np.float64) for k in p_keys]
    n_scores = [np.array(neg_units[k], dtype=np.float64) for k in n_keys]
    p_totals = np.array([len(a) for a in p_scores], dtype=np.float64)
    n_totals = np.array([len(a) for a in n_scores], dtype=np.float64)
    return p_keys, n_keys, p_scores, n_scores, p_totals, n_totals


def _prop_ci_bundle(
    unit_correct: np.ndarray,
    unit_totals: np.ndarray,
    boot_draws: np.ndarray,
    n_units_correct_ge50: int,
) -> Dict[str, Any]:
    point = float(unit_correct.sum() / max(unit_totals.sum(), 1.0))
    # Vectorized bootstrap across precomputed unit draw matrix (B, U)
    bc = unit_correct[boot_draws].sum(axis=1)
    bt = unit_totals[boot_draws].sum(axis=1)
    bvals = bc / np.maximum(bt, 1.0)
    lo = float(np.quantile(bvals, 0.025))
    hi = float(np.quantile(bvals, 0.975))
    lo_pct, hi_pct = round_outward_pct(lo, hi, decimals=1)
    degenerate = bool(np.isclose(lo, hi, atol=1e-12) and (point == 0.0 or point == 1.0))
    n_units = int(len(unit_totals))
    cp_lo, cp_hi = clopper_pearson_interval(int(n_units_correct_ge50), n_units)
    cp_lo_p, cp_hi_p = round_outward_pct(cp_lo, cp_hi, decimals=1)
    return {
        "point": round(point, 4),
        "ci_low": round(lo, 4),
        "ci_high": round(hi, 4),
        "ci_low_pct_outward": lo_pct,
        "ci_high_pct_outward": hi_pct,
        "degenerate": degenerate,
        "unit_exact_cp": {
            "k_units": int(n_units_correct_ge50),
            "n_units": n_units,
            "ci_low": round(cp_lo, 4),
            "ci_high": round(cp_hi, 4),
            "ci_low_pct_outward": cp_lo_p,
            "ci_high_pct_outward": cp_hi_p,
        },
    }


def compute_view_data(
    rows: List[Dict[str, Any]],
    view_id: str,
    label: str,
    seed: int,
    key_cutoffs: set[float],
) -> Dict[str, Any]:
    y = np.array([int(r["binary_y"]) for r in rows], dtype=np.int64)
    s = np.array([float(r["p_malignant"]) for r in rows], dtype=np.float64)
    g = [str(r["group_id"]) for r in rows]

    p_keys, n_keys, p_scores, n_scores, p_tot, n_tot = _unit_stats(y, s, g)
    n_pos_slices = int(p_tot.sum())
    n_neg_slices = int(n_tot.sum())
    n_pos_units = len(p_keys)
    n_neg_units = len(n_keys)
    small_flag, small_reasons = small_test_status({"healthy": n_neg_units, "cancer": n_pos_units})

    # Pre-draw stratified cluster bootstrap index matrices
    rng = np.random.default_rng(seed)
    p_draws_grid = rng.integers(0, n_pos_units, size=(N_BOOT_GRID, n_pos_units))
    n_draws_grid = rng.integers(0, n_neg_units, size=(N_BOOT_GRID, n_neg_units))
    p_draws_key = rng.integers(0, n_pos_units, size=(N_BOOT_KEY, n_pos_units))
    n_draws_key = rng.integers(0, n_neg_units, size=(N_BOOT_KEY, n_neg_units))

    # ROC curve matching sklearn.metrics.roc_curve exactly
    fpr_sk, tpr_sk, thr_sk = roc_curve(y, s)
    roc_points = [
        {
            "fpr": round(float(fp), 6),
            "tpr": round(float(tp), 6),
            "threshold": None if not np.isfinite(th) else round(float(th), 6),
        }
        for fp, tp, th in zip(fpr_sk, tpr_sk, thr_sk)
    ]

    # Cluster-bootstrap AUC (reuse benchmark_intervals helper)
    auc_res = stratified_cluster_bootstrap_auc(
        unit_y=[np.ones(len(a), dtype=np.int64) for a in p_scores] + [np.zeros(len(a), dtype=np.int64) for a in n_scores],
        unit_scores=p_scores + n_scores,
        strata_labels=["cancer"] * n_pos_units + ["healthy"] * n_neg_units,
        n_boot=N_BOOT_KEY,
        seed=seed + 11,
    )

    # Cluster-bootstrap ROC TPR band on FPR grid
    band_rng = np.random.default_rng(seed + 23)
    band_n = 1000
    strictly_sep = bool(s[y == 1].min() > s[y == 0].max())
    if strictly_sep:
        roc_band = [
            {"fpr": round(float(fx), 4), "tpr_low": 1.0, "tpr_high": 1.0, "tpr_point": 1.0}
            for fx in FPR_BAND_GRID
        ]
    else:
        tprs_mat = np.empty((band_n, len(FPR_BAND_GRID)), dtype=np.float64)
        for b in range(band_n):
            pi = band_rng.integers(0, n_pos_units, size=n_pos_units)
            ni = band_rng.integers(0, n_neg_units, size=n_neg_units)
            sb = np.concatenate([p_scores[i] for i in pi] + [n_scores[i] for i in ni])
            yb = np.concatenate([np.ones(len(p_scores[i]), dtype=np.int64) for i in pi] + [np.zeros(len(n_scores[i]), dtype=np.int64) for i in ni])
            fb, tb, _ = roc_curve(yb, sb)
            tprs_mat[b] = np.interp(FPR_BAND_GRID, fb, tb)
        pt_interp = np.interp(FPR_BAND_GRID, fpr_sk, tpr_sk)
        roc_band = [
            {
                "fpr": round(float(FPR_BAND_GRID[k]), 4),
                "tpr_point": round(float(pt_interp[k]), 4),
                "tpr_low": round(float(np.quantile(tprs_mat[:, k], 0.025)), 4),
                "tpr_high": round(float(np.quantile(tprs_mat[:, k], 0.975)), 4),
            }
            for k in range(len(FPR_BAND_GRID))
        ]

    # Per-cutoff grid metrics
    cutoff_grid = []
    for t in CUTOFF_GRID:
        p_corr = np.array([int(np.sum(a >= t)) for a in p_scores], dtype=np.float64)
        n_corr = np.array([int(np.sum(a < t)) for a in n_scores], dtype=np.float64)
        tp = int(p_corr.sum())
        fn = n_pos_slices - tp
        tn = int(n_corr.sum())
        fp = n_neg_slices - tn
        p_units_ok = sum(1 for c, tot in zip(p_corr, p_tot) if (c / tot) >= 0.5)
        n_units_ok = sum(1 for c, tot in zip(n_corr, n_tot) if (c / tot) >= 0.5)
        use_key = any(abs(t - kc) < 1e-9 for kc in key_cutoffs)
        sens_ci = _prop_ci_bundle(p_corr, p_tot, p_draws_key if use_key else p_draws_grid, p_units_ok)
        spec_ci = _prop_ci_bundle(n_corr, n_tot, n_draws_key if use_key else n_draws_grid, n_units_ok)
        cutoff_grid.append({
            "cutoff": t,
            "tp": tp,
            "fp": fp,
            "tn": tn,
            "fn": fn,
            "sensitivity": sens_ci,
            "specificity": spec_ci,
            "fpr": round(float(1.0 - spec_ci["point"]), 4),
            "n_boot": N_BOOT_KEY if use_key else N_BOOT_GRID,
            "near_scores_count": int(np.sum(np.abs(s - t) <= 0.05)),
        })

    # Score histograms (aggregate counts only, 20 bins of width 0.05)
    edges = np.linspace(0.0, 1.0, HIST_BINS + 1)
    h_counts, _ = np.histogram(s[y == 0], bins=edges)
    c_counts, _ = np.histogram(s[y == 1], bins=edges)
    histogram = [
        {
            "bin_low": round(float(edges[i]), 2),
            "bin_high": round(float(edges[i + 1]), 2),
            "healthy_count": int(h_counts[i]),
            "cancer_count": int(c_counts[i]),
        }
        for i in range(HIST_BINS)
    ]

    return {
        "id": view_id,
        "label": label,
        "sizes": {
            "total_slices": int(len(y)),
            "total_units": n_pos_units + n_neg_units,
            "cancer_slices": n_pos_slices,
            "cancer_units": n_pos_units,
            "healthy_slices": n_neg_slices,
            "healthy_units": n_neg_units,
        },
        "small_test": small_flag,
        "small_test_reasons": small_reasons,
        "auc": {
            "point": round(float(auc_res["point"]), 4),
            "ci_low": round(float(auc_res["ci_low"]), 4),
            "ci_high": round(float(auc_res["ci_high"]), 4),
            "degenerate": bool(auc_res["degenerate"]),
            "note": (
                f"Perfect separation on {n_pos_units + n_neg_units} independent units; "
                "the range is not reliable."
                if auc_res["degenerate"]
                else f"95% cluster-bootstrap range across {n_pos_units + n_neg_units} independent units."
            ),
        },
        "roc_curve": roc_points,
        "roc_band": roc_band,
        "histogram": histogram,
        "cutoffs": cutoff_grid,
    }


def main():
    weights_sha256, splits_sha256, cal_sha256, fingerprint, cal_cfg = get_hashes_and_fp()
    val_rows = build_or_load_val_scores(weights_sha256, splits_sha256, cal_sha256, fingerprint, cal_cfg)
    test_rows = load_verified_test_scores(weights_sha256, splits_sha256, cal_sha256)

    # STRICT VAL-ONLY preset selection (test_rows NOT passed in!)
    val_s = np.array([float(r["p_malignant"]) for r in val_rows], dtype=np.float64)
    val_y = np.array([int(r["binary_y"]) for r in val_rows], dtype=np.int64)
    val_g = [str(r["group_id"]) for r in val_rows]
    preset_bundle = select_presets_from_val(val_s, val_y, val_g)
    key_cutoffs = {0.50}
    for pr in preset_bundle["presets"].values():
        if pr.get("available") and pr.get("cutoff") is not None:
            key_cutoffs.add(float(pr["cutoff"]))

    print("\n=== VAL-ONLY PRESETS ===")
    for k, pr in preset_bundle["presets"].items():
        print(f"  {k:20s}: cutoff={pr.get('cutoff')} avail={pr.get('available')} | {pr.get('how_chosen', pr.get('reason'))}")

    # Compute TEST ROC & cutoff grid for all 3 views
    views_spec = [
        ("combined", "All scans (two hospitals)", test_rows),
        ("chest_ct", "Hospital 1 (chest_ct)", [r for r in test_rows if r["dataset"] == "chest_ct"]),
        ("iqoth", "Hospital 2 (IQ-OTH/NCCD)", [r for r in test_rows if r["dataset"] == "iqoth"]),
    ]
    views_out = {}
    for idx, (vid, vlabel, vrows) in enumerate(views_spec):
        vd = compute_view_data(vrows, vid, vlabel, seed=SEED_BASE + idx * 1000, key_cutoffs=key_cutoffs)
        views_out[vid] = vd
        std_c = next(c for c in vd["cutoffs"] if abs(c["cutoff"] - 0.50) < 1e-9)
        print(
            f"\n[TEST {vid:8s}] n={vd['sizes']['total_slices']} ({vd['sizes']['total_units']} units) "
            f"AUC={vd['auc']['point']:.4f} deg={vd['auc']['degenerate']} | "
            f"@0.50: TP={std_c['tp']} FN={std_c['fn']} TN={std_c['tn']} FP={std_c['fp']} "
            f"sens={std_c['sensitivity']['point']*100:.1f}% spec={std_c['specificity']['point']*100:.1f}%"
        )

    output = {
        "version": "1.0.0",
        "metadata": {
            "generated_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
            "git_commit": get_git_commit(),
            "fingerprint": fingerprint,
            "weights_sha256": weights_sha256,
            "splits_sha256": splits_sha256,
            "calibration_sha256": cal_sha256,
            "default_cutoff": DEFAULT_CUTOFF,
            "tta_views": 5,
            "ensemble_weights": cal_cfg["weights"],
            "iq_blend": cal_cfg.get("iq_blend", 0.0),
            "n_boot_grid": N_BOOT_GRID,
            "n_boot_key_and_auc": N_BOOT_KEY,
            "seed_base": SEED_BASE,
            "methods": "Stratified cluster bootstrap over whole patients/scan groups; unit-level exact Clopper-Pearson bounds for degenerate 0%/100% cells.",
            "caveat": "Tested on scans from only two hospitals. Test numbers are exploratory for any cutoff other than the setup presets.",
            "privacy_note": "Aggregate numbers and bin counts only. Contains zero images or per-scan records.",
        },
        "val_presets": preset_bundle,
        "views": views_out,
    }

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(output, indent=2), encoding="utf-8")
    PUBLIC_JSON.parent.mkdir(parents=True, exist_ok=True)
    PUBLIC_JSON.write_text(json.dumps(output, indent=2), encoding="utf-8")
    print(f"\nSaved -> {OUT_JSON} ({OUT_JSON.stat().st_size / 1024:.1f} KB)")
    print(f"Saved -> {PUBLIC_JSON}")


if __name__ == "__main__":
    main()
