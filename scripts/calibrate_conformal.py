"""
Calibrates split conformal prediction sets STRICTLY on the VAL split (never touches TEST).

Steps:
  1. Builds (or reuses hash-verified) reports/cache/val_predictions_v2.csv using the frozen
     V2 Tri-Ensemble with 5-view TTA (zero images, paths, or PHI stored).
  2. Splits VAL into CALIBRATION / TUNING parts BY PATIENT OR SCAN GROUP (stratified by class)
     over 200 random splits to measure coverage, class-conditional coverage, set size, and stability.
  3. Compares LAC vs APS vs RAPS across marginal, class-conditional (Mondrian), asymmetric
     (95% cancer / 90% Normal), and cluster-weighted calibration.
  4. Applies the documented method selection rule on the tuning parts only:
     smallest average set size subject to mean per-class tuning coverage >= target - 0.02 slack
     (tie-breaking within 0.05 avg set size toward simplicity: LAC > APS > RAPS, marginal > mondrian).
  5. Calibrates final quantiles on ALL of VAL and writes:
     - backend/models/ensemble_v2/conformal_config.json (test_verification=null initially)
     - reports/conformal_val_selection.json
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import json
import math
import subprocess
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from backend.conformal import (
    CLASSES,
    NORMAL_IDX,
    CANCER_INDICES,
    calibrate_quantiles,
    compute_model_fingerprint,
    minimum_n_for_alpha,
    predict_sets_batch,
    save_conformal_config,
)
from backend.v2_ensemble import (
    V2EnsembleEngine,
    _softmax_np,
    fuse_binary_and_subtype,
    make_tta_views,
    to_tensor_batch,
)

MODELS_DIR = REPO_ROOT / "backend" / "models" / "ensemble_v2"
SPLITS_JSON = REPO_ROOT / "data" / "processed" / "splits.json"
CACHE_NPY = REPO_ROOT / "data" / "processed" / "ct_288_3ch.npy"
VAL_CACHE_CSV = REPO_ROOT / "reports" / "cache" / "val_predictions_v2.csv"
VAL_CACHE_META = REPO_ROOT / "reports" / "cache" / "val_predictions_v2.meta.json"
VAL_SELECTION_JSON = REPO_ROOT / "reports" / "conformal_val_selection.json"
BACKBONE_TAGS = ("convnext_tiny", "swin_tiny", "dinov2_small")
SHORT_NAMES = ["Adenocarcinoma", "Large Cell", "Normal", "Squamous"]

N_SPLITS = 200
SEED = 20270101
SLACK = 0.02
SIMPLICITY_TIE_EPS = 0.05
MAX_AVG_SET_SIZE = 3.0
MAX_DET_UNSURE_RATE = 0.35


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def get_git_commit() -> str:
    try:
        sha = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(REPO_ROOT),
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        dirty = subprocess.check_output(
            ["git", "status", "--porcelain"],
            cwd=str(REPO_ROOT),
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        return f"{sha}{' (dirty)' if dirty else ''}"
    except Exception:
        return "unknown"


def get_weights_hashes() -> Dict[str, str]:
    return {f"{tag}.pt": sha256_file(MODELS_DIR / f"{tag}.pt") for tag in BACKBONE_TAGS}


def build_or_load_val_cache() -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    weights_sha256 = get_weights_hashes()
    splits_sha256 = sha256_file(SPLITS_JSON)
    cal_sha256 = sha256_file(MODELS_DIR / "calibration.json")
    triage_path = MODELS_DIR / "triage_config.json"
    triage_cfg = json.loads(triage_path.read_text(encoding="utf-8")) if triage_path.exists() else None
    cal_cfg = json.loads((MODELS_DIR / "calibration.json").read_text(encoding="utf-8"))
    fingerprint = compute_model_fingerprint(MODELS_DIR, 5, cal_cfg, triage_cfg, CLASSES)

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
            print(f"[Cache] Reusing verified VAL cache ({len(rows)} rows) from {VAL_CACHE_CSV.name}")
            return rows, meta

    print("[Cache] Building frozen V2 VAL predictions cache (5-view TTA, NO images/paths/PHI)...")
    import torch

    engine = V2EnsembleEngine(MODELS_DIR)
    records = json.loads(SPLITS_JSON.read_text(encoding="utf-8"))
    val_recs = [r for r in records if r["split"] == "val"]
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
            pred_i = int(np.argmax(fused))
            # 4-class label: chest_ct uses subtype_y (0..3); iqoth Normal uses 2; iqoth Benign/Malig keep -1
            y4 = int(r["subtype_y"]) if int(r["subtype_y"]) >= 0 else (2 if (r["source"] == "iqoth" and int(r["iq_y"]) == 0) else -1)
            # Anonymous opaque slice ID (never includes raw filename/path)
            slice_id = f"val_{r['source']}_{r['cache_idx']:04d}"
            rows_out.append({
                "slice_id": slice_id,
                "group_id": str(r["group"]),
                "dataset": str(r["source"]),
                "binary_y": int(r["binary_y"]),
                "subtype_y": int(r["subtype_y"]),
                "iq_y": int(r["iq_y"]),
                "y4": y4,
                "ens_p_adeno": f"{fused[0]:.8f}",
                "ens_p_large": f"{fused[1]:.8f}",
                "ens_p_normal": f"{fused[2]:.8f}",
                "ens_p_squamous": f"{fused[3]:.8f}",
                "ens_pred_cls": pred_i,
                "ens_pred_label": CLASSES[pred_i],
                "fingerprint": fingerprint,
            })

    VAL_CACHE_CSV.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = list(rows_out[0].keys())
    with open(VAL_CACHE_CSV, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows_out)

    meta = {
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "n_val_slices": len(rows_out),
        "weights_sha256": weights_sha256,
        "splits_sha256": splits_sha256,
        "calibration_sha256": cal_sha256,
        "fingerprint": fingerprint,
        "tta_views": 5,
        "device": str(engine.device),
        "privacy_note": "Contains only opaque slice/group IDs, labels, model probabilities, and SHA-256 hashes. No images, file paths, or personal data.",
    }
    VAL_CACHE_META.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(f"[Cache] Saved VAL cache ({len(rows_out)} rows) -> {VAL_CACHE_CSV}")
    return rows_out, meta


def stratified_group_splits(
    group_ids: List[str],
    y4: np.ndarray,
    n_splits: int = N_SPLITS,
    cal_frac: float = 0.5,
    seed: int = SEED,
) -> List[Tuple[np.ndarray, np.ndarray]]:
    """
    Splits unique patient/scan groups into cal / tune halves stratified by class.
    Ensures zero group leakage and at least 1 group per class in both cal and tune.
    """
    cls_to_groups: Dict[int, List[str]] = defaultdict(list)
    seen_g = set()
    for g, c in zip(group_ids, y4.tolist()):
        if g not in seen_g:
            seen_g.add(g)
            cls_to_groups[c].append(g)
    for c in cls_to_groups:
        cls_to_groups[c].sort()

    rng = np.random.default_rng(seed)
    splits: List[Tuple[np.ndarray, np.ndarray]] = []
    groups_arr = np.array(group_ids)

    for _ in range(n_splits):
        cal_g = set()
        for c, glist in sorted(cls_to_groups.items()):
            perm = list(glist)
            rng.shuffle(perm)
            n_g = len(perm)
            n_cal = max(1, min(n_g - 1, int(round(n_g * cal_frac)))) if n_g >= 2 else 1
            cal_g.update(perm[:n_cal])
        cal_mask = np.array([g in cal_g for g in groups_arr], dtype=bool)
        tune_mask = ~cal_mask
        splits.append((cal_mask, tune_mask))
    return splits


def eval_candidate_on_splits(
    probs: np.ndarray,
    y4: np.ndarray,
    groups: List[str],
    splits: List[Tuple[np.ndarray, np.ndarray]],
    spec: Dict[str, Any],
) -> Dict[str, Any]:
    alphas = spec["alphas"]
    method = spec["method"]
    mode = spec["mode"]
    fallback = spec["small_class_fallback"]
    lam = float(spec.get("raps_lam", 0.05))
    k_reg = int(spec.get("raps_k_reg", 1))

    marg_covs = []
    grp_covs = []
    avg_sizes = []
    singleton_rates = []
    det_unsure_rates = []
    raw_empty_rates = []
    cls_covs = [[] for _ in range(4)]
    fallback_counts = [0, 0, 0, 0]

    for cal_mask, tune_mask in splits:
        cal_g = [groups[i] for i in range(len(groups)) if cal_mask[i]]
        tune_g = [groups[i] for i in range(len(groups)) if tune_mask[i]]
        cal = calibrate_quantiles(
            probs[cal_mask],
            y4[cal_mask],
            alpha_per_class=alphas,
            method=method,
            mode=mode,
            cal_groups=cal_g,
            raps_lam=lam,
            raps_k_reg=k_reg,
            small_class_fallback=fallback,
        )
        for fc in cal["fallback_classes"]:
            fallback_counts[fc] += 1

        in_set, raw_empty = predict_sets_batch(
            probs[tune_mask],
            cal["quantiles"],
            method=method,
            raps_lam=lam,
            raps_k_reg=k_reg,
            ensure_non_empty=True,
        )
        yt = y4[tune_mask]
        covered = in_set[np.arange(len(yt)), yt]
        sizes = in_set.sum(axis=1)
        has_norm = in_set[:, NORMAL_IDX]
        has_canc = np.any(in_set[:, list(CANCER_INDICES)], axis=1)

        marg_covs.append(float(covered.mean()))
        avg_sizes.append(float(sizes.mean()))
        singleton_rates.append(float((sizes == 1).mean()))
        det_unsure_rates.append(float((has_norm & has_canc).mean()))
        raw_empty_rates.append(float(raw_empty.mean()))

        # Group-equal coverage across tuning groups
        g_hits: Dict[str, List[float]] = defaultdict(list)
        for gi, hit in zip(tune_g, covered.tolist()):
            g_hits[gi].append(float(hit))
        grp_covs.append(float(np.mean([np.mean(v) for v in g_hits.values()])))

        for c in range(4):
            cm = yt == c
            if np.any(cm):
                cls_covs[c].append(float(covered[cm].mean()))

    per_class_summary = {}
    targets = [1.0 - a for a in alphas]
    meets_all_classes = True
    for c in range(4):
        arr = np.array(cls_covs[c], dtype=np.float64)
        mean_c = float(arr.mean())
        meets = mean_c >= (targets[c] - SLACK)
        if not meets:
            meets_all_classes = False
        per_class_summary[SHORT_NAMES[c]] = {
            "target": round(targets[c], 4),
            "mean_cov": round(mean_c, 4),
            "sd_cov": round(float(arr.std(ddof=1)), 4),
            "p05_cov": round(float(np.percentile(arr, 5)), 4),
            "p95_cov": round(float(np.percentile(arr, 95)), 4),
            "fallback_rate": round(fallback_counts[c] / len(splits), 4),
            "meets_target_minus_slack": meets,
        }

    m_arr = np.array(marg_covs)
    g_arr = np.array(grp_covs)
    s_arr = np.array(avg_sizes)
    return {
        "name": spec["name"],
        "method": method,
        "mode": mode,
        "alphas": alphas,
        "targets": targets,
        "small_class_fallback": fallback,
        "raps_lam": lam,
        "raps_k_reg": k_reg,
        "simplicity_rank": spec["simplicity_rank"],
        "marginal_cov_mean": round(float(m_arr.mean()), 4),
        "marginal_cov_sd": round(float(m_arr.std(ddof=1)), 4),
        "marginal_cov_p05": round(float(np.percentile(m_arr, 5)), 4),
        "marginal_cov_p95": round(float(np.percentile(m_arr, 95)), 4),
        "group_weighted_cov_mean": round(float(g_arr.mean()), 4),
        "group_weighted_cov_sd": round(float(g_arr.std(ddof=1)), 4),
        "avg_set_size_mean": round(float(s_arr.mean()), 4),
        "avg_set_size_sd": round(float(s_arr.std(ddof=1)), 4),
        "singleton_rate_mean": round(float(np.mean(singleton_rates)), 4),
        "det_unsure_rate_mean": round(float(np.mean(det_unsure_rates)), 4),
        "raw_empty_rate_mean": round(float(np.mean(raw_empty_rates)), 4),
        "per_class": per_class_summary,
        "meets_all_class_targets": meets_all_classes,
    }


def choose_best_candidate(results: List[Dict[str, Any]]) -> Tuple[Dict[str, Any], str]:
    """
    Documented selection rule (evaluated strictly on VAL tuning splits):
      1. Exclude trivial/unusable candidates whose mean tuning avg set size >= 3.0
         or whose detection-unsure rate (Normal + cancer both in set) >= 0.35.
         (Tiny Mondrian classes with +inf fallback otherwise return 3-4 classes on
         every scan, breaking usefulness as a decision-support shortlist.)
      2. Prefer usable candidates where mean tuning coverage >= target - 0.02 slack
         for EVERY class; pick smallest avg_set_size_mean (tie-breaking within 0.05
         toward lowest simplicity_rank: LAC > APS > RAPS; marginal > mondrian).
      3. If no usable candidate meets every class target simultaneously, report
         that plainly and pick the usable candidate with highest worst-class gap
         (ties broken by simplicity_rank, then smallest avg set size).
    """
    usable = [
        r for r in results
        if r["avg_set_size_mean"] < MAX_AVG_SET_SIZE and r["det_unsure_rate_mean"] < MAX_DET_UNSURE_RATE
    ]
    disqualified = [r["name"] for r in results if r not in usable]
    pool = usable if usable else results

    feasible = [r for r in pool if r["meets_all_class_targets"]]
    if feasible:
        min_size = min(r["avg_set_size_mean"] for r in feasible)
        tied = [r for r in feasible if r["avg_set_size_mean"] <= min_size + SIMPLICITY_TIE_EPS]
        chosen = sorted(tied, key=lambda r: (r["simplicity_rank"], r["avg_set_size_mean"]))[0]
        rationale = (
            f"Usable pool: {len(usable)}/{len(results)} candidates (excluded {len(disqualified)} trivial/noisy "
            f"with avg_size >= {MAX_AVG_SET_SIZE} or det_unsure >= {MAX_DET_UNSURE_RATE}). "
            f"Feasible: {len(feasible)}. Picked simplest within +{SIMPLICITY_TIE_EPS:.2f} of min size "
            f"{min_size:.3f}: '{chosen['name']}' (avg_size={chosen['avg_set_size_mean']:.3f}, "
            f"group_cov={chosen['group_weighted_cov_mean']:.3f}, marginal_cov={chosen['marginal_cov_mean']:.3f})."
        )
        return chosen, rationale

    def worst_gap(r: Dict[str, Any]) -> float:
        return min(v["mean_cov"] - v["target"] for v in r["per_class"].values())

    chosen = sorted(pool, key=lambda r: (-round(worst_gap(r), 4), r["simplicity_rank"], r["avg_set_size_mean"]))[0]
    w_gap = worst_gap(chosen)
    rationale = (
        f"Excluded {len(disqualified)} trivial/noisy candidate(s) (avg_size >= {MAX_AVG_SET_SIZE} or "
        f"det_unsure >= {MAX_DET_UNSURE_RATE}). None of the {len(usable)} usable candidates met every "
        f"class target minus {SLACK:.2f} slack across {N_SPLITS} VAL splits (tiny Large Cell n=8 / 4 groups "
        f"and Squamous n=7 / 4 groups); chose highest worst-class gap '{chosen['name']}' "
        f"(worst_gap={w_gap:+.3f}, avg_size={chosen['avg_set_size_mean']:.3f}, "
        f"group_cov={chosen['group_weighted_cov_mean']:.3f}, marginal_cov={chosen['marginal_cov_mean']:.3f})."
    )
    return chosen, rationale


def main():
    rows, cache_meta = build_or_load_val_cache()
    labeled = [r for r in rows if int(r["y4"]) >= 0]
    probs = np.array(
        [[float(r["ens_p_adeno"]), float(r["ens_p_large"]), float(r["ens_p_normal"]), float(r["ens_p_squamous"])] for r in labeled],
        dtype=np.float64,
    )
    y4 = np.array([int(r["y4"]) for r in labeled], dtype=np.int64)
    groups = [r["group_id"] for r in labeled]
    datasets = [r["dataset"] for r in labeled]

    print(f"\n[VAL] 4-class labeled: {len(labeled)} slices across {len(set(groups))} unique patients/groups")
    for c in range(4):
        m = y4 == c
        gs = set(g for g, fl in zip(groups, m) if fl)
        ds_cnt = {d: sum(1 for di, fl in zip(datasets, m) if fl and di == d) for d in sorted(set(datasets))}
        print(f"  Class {c} ({SHORT_NAMES[c]:14s}): {int(m.sum()):3d} slices, {len(gs):2d} units  {ds_cnt}")

    splits = stratified_group_splits(groups, y4, n_splits=N_SPLITS, cal_frac=0.5, seed=SEED)

    candidates = [
        # Marginal 90%
        {"name": "lac_marginal_90", "method": "lac", "mode": "marginal", "alphas": [0.10] * 4, "small_class_fallback": "include_class", "simplicity_rank": 1},
        {"name": "aps_marginal_90", "method": "aps", "mode": "marginal", "alphas": [0.10] * 4, "small_class_fallback": "include_class", "simplicity_rank": 2},
        {"name": "raps_marginal_90", "method": "raps", "mode": "marginal", "alphas": [0.10] * 4, "raps_lam": 0.05, "raps_k_reg": 1, "small_class_fallback": "include_class", "simplicity_rank": 3},
        # Cluster-weighted marginal 90%
        {"name": "lac_cw_marginal_90", "method": "lac", "mode": "cluster_weighted_marginal", "alphas": [0.10] * 4, "small_class_fallback": "include_class", "simplicity_rank": 4},
        {"name": "aps_cw_marginal_90", "method": "aps", "mode": "cluster_weighted_marginal", "alphas": [0.10] * 4, "small_class_fallback": "include_class", "simplicity_rank": 5},
        {"name": "raps_cw_marginal_90", "method": "raps", "mode": "cluster_weighted_marginal", "alphas": [0.10] * 4, "raps_lam": 0.05, "raps_k_reg": 1, "small_class_fallback": "include_class", "simplicity_rank": 6},
        # Class-conditional (Mondrian) 90% — include_class vs pooled_quantile fallback
        {"name": "lac_mondrian_90_incl", "method": "lac", "mode": "class_conditional", "alphas": [0.10] * 4, "small_class_fallback": "include_class", "simplicity_rank": 7},
        {"name": "lac_mondrian_90_pool", "method": "lac", "mode": "class_conditional", "alphas": [0.10] * 4, "small_class_fallback": "pooled_quantile", "simplicity_rank": 8},
        {"name": "aps_mondrian_90_incl", "method": "aps", "mode": "class_conditional", "alphas": [0.10] * 4, "small_class_fallback": "include_class", "simplicity_rank": 9},
        {"name": "aps_mondrian_90_pool", "method": "aps", "mode": "class_conditional", "alphas": [0.10] * 4, "small_class_fallback": "pooled_quantile", "simplicity_rank": 10},
        {"name": "raps_mondrian_90_pool", "method": "raps", "mode": "class_conditional", "alphas": [0.10] * 4, "raps_lam": 0.05, "raps_k_reg": 1, "small_class_fallback": "pooled_quantile", "simplicity_rank": 11},
        # Cluster-weighted Mondrian 90%
        {"name": "lac_cw_mondrian_90_incl", "method": "lac", "mode": "cluster_weighted_mondrian", "alphas": [0.10] * 4, "small_class_fallback": "include_class", "simplicity_rank": 12},
        {"name": "lac_cw_mondrian_90_pool", "method": "lac", "mode": "cluster_weighted_mondrian", "alphas": [0.10] * 4, "small_class_fallback": "pooled_quantile", "simplicity_rank": 13},
        # Asymmetric (95% cancer classes, 90% Normal)
        {"name": "lac_asym_95_90_incl", "method": "lac", "mode": "class_conditional", "alphas": [0.05, 0.05, 0.10, 0.05], "small_class_fallback": "include_class", "simplicity_rank": 14},
        {"name": "lac_asym_95_90_pool", "method": "lac", "mode": "class_conditional", "alphas": [0.05, 0.05, 0.10, 0.05], "small_class_fallback": "pooled_quantile", "simplicity_rank": 15},
    ]

    print(f"\n[VAL Selection] Evaluating {len(candidates)} candidates across {N_SPLITS} group-stratified splits...")
    comp = []
    for spec in candidates:
        res = eval_candidate_on_splits(probs, y4, groups, splits, spec)
        comp.append(res)
        pc_str = " ".join(f"{k[:4]}={v['mean_cov']:.2f}" for k, v in res["per_class"].items())
        flag = "PASS" if res["meets_all_class_targets"] else "FAIL"
        print(
            f"  {res['name']:24s} [{flag}] marg={res['marginal_cov_mean']:.3f}±{res['marginal_cov_sd']:.3f} "
            f"grp={res['group_weighted_cov_mean']:.3f} size={res['avg_set_size_mean']:.2f} "
            f"sing={res['singleton_rate_mean']:.2f} det_uns={res['det_unsure_rate_mean']:.2f} | {pc_str}"
        )

    winner, rationale = choose_best_candidate(comp)
    print(f"\n>> SELECTED ON VAL ONLY: {winner['name']}")
    print(f"   {rationale}")

    # Calibrate FINAL quantiles on ALL of VAL
    final_cal = calibrate_quantiles(
        probs,
        y4,
        alpha_per_class=winner["alphas"],
        method=winner["method"],
        mode=winner["mode"],
        cal_groups=groups,
        raps_lam=winner["raps_lam"],
        raps_k_reg=winner["raps_k_reg"],
        small_class_fallback=winner["small_class_fallback"],
    )

    # Also compute ALL-of-VAL reference quantiles for every candidate (saved for diagnostics only)
    print("\n[Final Full-VAL Calibration]")
    print(f"  method={final_cal['method']} mode={final_cal['mode']} fallback={final_cal['small_class_fallback']}")
    print(f"  pooled_quantile={final_cal['pooled_quantile']:.6f}")
    cal_sizes = {
        "total_slices": int(len(labeled)),
        "total_units": int(len(set(groups))),
        "per_class": {},
        "per_dataset": {
            "chest_ct": {
                "slices": sum(1 for d in datasets if d == "chest_ct"),
                "units": len(set(g for g, d in zip(groups, datasets) if d == "chest_ct")),
            },
            "iqoth_normal_only": {
                "slices": sum(1 for d in datasets if d == "iqoth"),
                "units": len(set(g for g, d in zip(groups, datasets) if d == "iqoth")),
            },
        },
        "excluded_val_iqoth_malignant": {
            "slices": sum(1 for r in rows if r["dataset"] == "iqoth" and int(r["iq_y"]) == 2),
            "units": len(set(r["group_id"] for r in rows if r["dataset"] == "iqoth" and int(r["iq_y"]) == 2)),
        },
        "excluded_val_iqoth_benign": {
            "slices": sum(1 for r in rows if r["dataset"] == "iqoth" and int(r["iq_y"]) == 1),
            "units": len(set(r["group_id"] for r in rows if r["dataset"] == "iqoth" and int(r["iq_y"]) == 1)),
        },
    }

    fallback_classes_out = []
    small_sample_flag = False
    for ci in final_cal["class_info"]:
        idx = ci["class_idx"]
        cname = CLASSES[idx]
        q_val = ci["quantile"]
        q_str = "inf (always include)" if math.isinf(q_val) else f"{q_val:.6f}"
        print(
            f"  Class {idx} ({SHORT_NAMES[idx]:14s}): alpha={ci['alpha']:.2f} "
            f"n={ci['n_slices']:2d} units={ci['n_units']:2d} q={q_str} fallback={ci['is_fallback']} ({ci['fallback_used']})"
        )
        cal_sizes["per_class"][cname] = {
            "slices": ci["n_slices"],
            "units": ci["n_units"],
            "min_n_required": ci["min_n_required"],
            "below_min_slices": ci["n_slices"] < ci["min_n_required"],
            "below_min_units": ci["n_units"] < ci["min_n_required"],
        }
        if ci["n_units"] < 10 or ci["n_slices"] < ci["min_n_required"] or ci["is_fallback"]:
            small_sample_flag = True
        if ci["is_fallback"]:
            fallback_classes_out.append({
                "class": cname,
                "n_slices": ci["n_slices"],
                "n_units": ci["n_units"],
                "alpha": ci["alpha"],
                "fallback_used": ci["fallback_used"],
                "reason": ci["fallback_reason"],
            })

    # Also serialize full-VAL quantiles JSON-safely (+inf -> null means always include class)
    quantiles_json = [None if math.isinf(q) else round(float(q), 8) for q in final_cal["quantiles"]]
    nominal_level = round(1.0 - max(winner["alphas"]), 4)
    caveats = [
        "This is an average over many scans, not a score for this one scan.",
        "Only tested on scans from two hospitals. New hospitals or scanners may miss more often.",
        "Slices from the same person are linked, so the coverage goal is only approximate.",
    ]
    if small_sample_flag:
        caveats.append(
            "Some lung groups had very few validation scans (fewer than 10 groups or below the minimum count needed for the goal), so this list is experimental."
        )
    if fallback_classes_out:
        fnames = ", ".join(fc["class"] for fc in fallback_classes_out)
        caveats.append(
            f"Backup rule used for small group(s): {fnames}."
        )

    config = {
        "version": "1.0.0",
        "created_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "git_commit": get_git_commit(),
        "fingerprint": cache_meta["fingerprint"],
        "weights_sha256": cache_meta["weights_sha256"],
        "splits_sha256": cache_meta["splits_sha256"],
        "calibration_sha256": cache_meta["calibration_sha256"],
        "tta_views": 5,
        "classes": CLASSES,
        "selected_name": winner["name"],
        "selection_rationale": rationale,
        "method": final_cal["method"],
        "mode": final_cal["mode"],
        "raps_lam": final_cal["raps_lam"],
        "raps_k_reg": final_cal["raps_k_reg"],
        "small_class_fallback": final_cal["small_class_fallback"],
        "level": nominal_level,
        "coverage_target": nominal_level,
        "alpha_targets_per_class": {CLASSES[i]: winner["alphas"][i] for i in range(4)},
        "quantiles": quantiles_json,
        "pooled_quantile": None if math.isinf(final_cal["pooled_quantile"]) else round(float(final_cal["pooled_quantile"]), 8),
        "calibration_sizes": cal_sizes,
        "fallback_classes": fallback_classes_out,
        "small_sample_flag": small_sample_flag,
        "experimental": True,
        "caveats": caveats,
        "test_verification": None,
    }
    cfg_path = save_conformal_config(config)
    print(f"\nSaved conformal config -> {cfg_path}")

    val_report = {
        "generated_at_utc": config["created_at_utc"],
        "git_commit": config["git_commit"],
        "fingerprint": config["fingerprint"],
        "n_splits": N_SPLITS,
        "cal_frac": 0.5,
        "seed": SEED,
        "slack": SLACK,
        "simplicity_tie_eps": SIMPLICITY_TIE_EPS,
        "val_calibration_sizes": cal_sizes,
        "candidates": comp,
        "selected": winner["name"],
        "selection_rationale": rationale,
        "final_full_val_calibration": final_cal,
    }
    VAL_SELECTION_JSON.write_text(json.dumps(val_report, indent=2), encoding="utf-8")
    print(f"Saved VAL selection report -> {VAL_SELECTION_JSON}")


if __name__ == "__main__":
    main()
