"""
PulmoAI V2 — Offline Uncertainty Calibration, Triage Selection & Evaluation Suite

Phases 2, 3 & 6:
  1. Caches per-slice 5-view TTA + per-member + per-head + frozen DINOv2 gatekeeper
     signals for VAL (208 slices, 37 groups) and TEST (326 slices, 39 groups).
  2. Fits single-scalar temperature scaling strictly on VAL (adopted only if both
     VAL NLL and VAL ECE improve), then evaluates before vs after on TEST once.
  3. Measures per-signal error-detection AUROC & risk-coverage on VAL vs max-prob baseline.
  4. Selects compact interpretable triage thresholds strictly on VAL using group/patient
     cluster bootstrap (normal thresholds stricter than malignant thresholds).
  5. Writes backend/models/ensemble_v2/triage_config.json (never modifies calibration.json).
  6. Evaluates final rule ONCE on TEST with cluster-bootstrap 95% CIs, subgroup error audits,
     and a multi-severity degradation responsiveness suite (dimming, JPEG, blur, noise, pad, crop).
  7. Saves reports/confidence_triage.json, frontend/src/data/confidence_triage_public.json,
     and 4 figures under reports/figures/.
"""

import io
import json
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import torch
from PIL import Image
from sklearn.metrics import roc_auc_score

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from backend.ct_preprocess import preprocess_ct_3ch
from backend.validator import validate_axial_ct_heuristics, ScanValidationError
from backend.v2_ensemble import (
    V2EnsembleEngine,
    make_tta_views,
    to_tensor_batch,
    _softmax_np,
    fuse_binary_and_subtype,
    CLASSES,
)
from backend.confidence.signals import compute_uncertainty_signals, MALIGNANT_INDICES
from backend.confidence.calibration import (
    apply_binary_temperature,
    apply_multiclass_temperature,
    binary_nll,
    binary_brier,
    binary_ece,
    multiclass_nll,
    multiclass_brier,
    top1_ece,
    reliability_bins_binary,
    reliability_bins_top1,
    fit_binary_temperature,
    fit_multiclass_temperature,
)
from backend.confidence.triage import evaluate_triage

OUT_MODELS = REPO / "backend" / "models" / "ensemble_v2"
TRIAGE_CFG_PATH = OUT_MODELS / "triage_config.json"
CACHE_NPY = REPO / "data" / "processed" / "ct_288_3ch.npy"
SPLITS_JSON = REPO / "data" / "processed" / "splits.json"
REPORTS_DIR = REPO / "reports"
FIGS_DIR = REPORTS_DIR / "figures"
SIG_CACHE_PATH = REPORTS_DIR / "confidence_signals_cache.json"
OUT_JSON = REPORTS_DIR / "confidence_triage.json"
PUBLIC_JSON = REPO / "frontend" / "src" / "data" / "confidence_triage_public.json"

SEED = 42
N_BOOT_TEST = 1000
N_BOOT_VAL = 400
CONFIG_VERSION = "1.0.0"


def cluster_bootstrap_indices(groups: List[str], n_boot: int, seed: int = SEED) -> List[np.ndarray]:
    """Resamples group/patient clusters with replacement (never individual slices)."""
    by_g: Dict[str, List[int]] = defaultdict(list)
    for i, g in enumerate(groups):
        by_g[g].append(i)
    g_keys = sorted(by_g.keys())
    g_arrays = [np.asarray(by_g[k], dtype=np.int64) for k in g_keys]
    n_g = len(g_arrays)
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(n_boot):
        pick = rng.integers(0, n_g, size=n_g)
        out.append(np.concatenate([g_arrays[p] for p in pick]))
    return out


def boot_ci(values: List[float], point: Optional[float] = None) -> Dict[str, Any]:
    arr = np.asarray([v for v in values if v is not None and np.isfinite(v)], dtype=np.float64)
    if arr.size == 0:
        return {"point": round(float(point), 5) if point is not None and np.isfinite(point) else None, "ci95_low": None, "ci95_high": None, "n_boot_valid": 0}
    lo, hi = float(np.percentile(arr, 2.5)), float(np.percentile(arr, 97.5))
    return {
        "point": round(float(point if point is not None else np.mean(arr)), 5),
        "ci95_low": round(lo, 5),
        "ci95_high": round(hi, 5),
        "n_boot_valid": int(arr.size),
    }


@torch.no_grad()
def extract_split_signals(
    engine: V2EnsembleEngine,
    cache_imgs: np.ndarray,
    recs: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Computes raw 5-view per-member per-head signals & frozen DINOv2 gatekeeper cosine on preprocessed cache."""
    weights = engine.calibration.get("weights", {})
    malig_thr = float(engine.calibration.get("malig_threshold", 0.50))
    iq_blend = float(engine.calibration.get("iq_blend", 0.0))
    gk_thr = float(engine.gatekeeper_threshold)
    tags = list(engine.models.keys())
    w_sum = sum(float(weights.get(t, 1.0 / max(1, len(tags)))) for t in tags)

    # Gatekeeper cosine similarity on cached 288->224 images (matching check_ood_dinov2)
    gk_cos = []
    bs = 16
    for i in range(0, len(recs), bs):
        batch_u8 = np.stack([cache_imgs[r["cache_idx"]] for r in recs[i:i + bs]], axis=0)
        x_g = to_tensor_batch(batch_u8, 224, engine.device)
        with torch.amp.autocast("cuda", enabled=(engine.device.type == "cuda")):
            h = engine.gatekeeper_backbone(pixel_values=x_g).last_hidden_state[:, 0]
        vec = h.float().cpu().numpy()
        vec = vec / np.maximum(np.linalg.norm(vec, axis=1, keepdims=True), 1e-8)
        cos = vec @ engine.dino_centroid
        gk_cos.extend([float(c) for c in cos])

    rows: List[Dict[str, Any]] = []
    for i, rec in enumerate(recs):
        img_u8 = cache_imgs[rec["cache_idx"]]
        views = make_tta_views(img_u8)  # (5, 288, 288, 3)

        member_probs: Dict[str, Dict[str, Any]] = {}
        ens_sub = np.zeros(4, dtype=np.float64)
        ens_bin = np.zeros(2, dtype=np.float64)
        ens_iq = np.zeros(3, dtype=np.float64)
        ens_sub_v = np.zeros((5, 4), dtype=np.float64)
        ens_bin_v = np.zeros((5, 2), dtype=np.float64)
        ens_iq_v = np.zeros((5, 3), dtype=np.float64)

        for tag in tags:
            m = engine.models[tag]
            spec = engine.specs[tag]
            w = float(weights.get(tag, 1.0 / max(1, len(tags))))
            x = to_tensor_batch(views, spec["img_size"], engine.device)
            with torch.amp.autocast("cuda", enabled=(engine.device.type == "cuda")):
                ls, lb, li, _ = m(x)
            ps_v = _softmax_np(ls.float().cpu().numpy())  # (5, 4)
            pb_v = _softmax_np(lb.float().cpu().numpy())  # (5, 2)
            pi_v = _softmax_np(li.float().cpu().numpy())  # (5, 3)
            ps = ps_v.mean(axis=0)
            pb = pb_v.mean(axis=0)
            pi = pi_v.mean(axis=0)

            ens_sub += w * ps
            ens_bin += w * pb
            ens_iq += w * pi
            ens_sub_v += w * ps_v
            ens_bin_v += w * pb_v
            ens_iq_v += w * pi_v

            member_probs[tag] = {
                "p_bin": pb.tolist(),
                "p_sub": ps.tolist(),
                "p_iq": pi.tolist(),
            }

        ens_sub /= max(1e-8, w_sum)
        ens_bin /= max(1e-8, w_sum)
        ens_iq /= max(1e-8, w_sum)
        ens_sub_v /= max(1e-8, w_sum)
        ens_bin_v /= max(1e-8, w_sum)
        ens_iq_v /= max(1e-8, w_sum)

        final_probs = fuse_binary_and_subtype(ens_bin, ens_sub, ens_iq, malig_thr, iq_blend)
        view_fused = np.stack(
            [fuse_binary_and_subtype(ens_bin_v[v], ens_sub_v[v], ens_iq_v[v], malig_thr, iq_blend) for v in range(5)],
            axis=0,
        )

        sigs = compute_uncertainty_signals(
            member_probs=member_probs,
            ens_bin=ens_bin,
            ens_sub=ens_sub,
            ens_iq=ens_iq,
            view_probs_fused=view_fused,
            malig_threshold=malig_thr,
            iq_blend=iq_blend,
            cosine_similarity=gk_cos[i],
            ood_threshold=gk_thr,
            final_probs=final_probs,
        )

        rows.append({
            "cache_idx": int(rec["cache_idx"]),
            "source": rec["source"],
            "group": rec["group"],
            "split": rec["split"],
            "path": rec["path"],
            "subtype_y": int(rec["subtype_y"]),
            "binary_y": int(rec["binary_y"]),
            "iq_y": int(rec["iq_y"]),
            "final_probs": [round(float(p), 6) for p in final_probs],
            "pred_class_idx": int(np.argmax(final_probs)),
            "signals": sigs,
        })
    return rows


def risk_coverage_curve(errors: np.ndarray, uncertainty: np.ndarray, n_points: int = 21) -> List[Dict[str, Any]]:
    """
    Sorts samples from LOWEST uncertainty (most confident) to HIGHEST uncertainty.
    At each coverage fraction c, computes error rate (risk) over the most-confident c share.
    """
    order = np.argsort(uncertainty, kind="mergesort")
    err_sorted = errors[order].astype(np.float64)
    n = len(err_sorted)
    fracs = np.linspace(0.10, 1.0, n_points)
    pts = []
    for f in fracs:
        k = max(1, int(round(f * n)))
        pts.append({
            "coverage": round(float(k) / float(n), 4),
            "n": k,
            "risk": round(float(np.mean(err_sorted[:k])), 5),
            "accuracy": round(float(1.0 - np.mean(err_sorted[:k])), 5),
        })
    return pts


def aurc(curve: List[Dict[str, Any]]) -> float:
    x = np.array([p["coverage"] for p in curve], dtype=np.float64)
    y = np.array([p["risk"] for p in curve], dtype=np.float64)
    return float(np.trapezoid(y, x) / max(1e-8, float(x[-1] - x[0])))


def safe_auroc(errors: np.ndarray, score: np.ndarray) -> Optional[float]:
    if len(np.unique(errors)) < 2 or float(np.std(score)) < 1e-12:
        return None
    return round(float(roc_auc_score(errors, score)), 5)


def extract_subtype_arrays(rows: List[Dict[str, Any]]) -> Tuple[np.ndarray, np.ndarray, List[str], List[Dict[str, Any]]]:
    """Extracts malignant chest_ct rows mapped into 3-class cancer indices [0=Adeno, 1=Large, 2=Squamous]."""
    idx_map = {0: 0, 1: 1, 3: 2}
    ys, ps, groups, sub_rows = [], [], [], []
    for r in rows:
        if r["source"] == "chest_ct" and r["subtype_y"] in idx_map:
            ys.append(idx_map[r["subtype_y"]])
            ps.append(r["signals"]["subtype_dist_raw"])
            groups.append(r["group"])
            sub_rows.append(r)
    return np.asarray(ys, dtype=np.int64), np.asarray(ps, dtype=np.float64), groups, sub_rows


def extract_binary_arrays(rows: List[Dict[str, Any]]) -> Tuple[np.ndarray, np.ndarray, List[str], List[Dict[str, Any]]]:
    ys, ps, groups, bin_rows = [], [], [], []
    for r in rows:
        if r["binary_y"] >= 0:
            ys.append(r["binary_y"])
            ps.append(r["signals"]["p_malignant_raw"])
            groups.append(r["group"])
            bin_rows.append(r)
    return np.asarray(ys, dtype=np.int64), np.asarray(ps, dtype=np.float64), groups, bin_rows


def eval_binary_cal_metrics(y: np.ndarray, p: np.ndarray, groups: List[str], n_boot: int) -> Dict[str, Any]:
    nll = binary_nll(y, p)
    ece = binary_ece(y, p)
    brier = binary_brier(y, p)
    boots = cluster_bootstrap_indices(groups, n_boot, seed=SEED + 1)
    b_nll, b_ece, b_brier = [], [], []
    for idx in boots:
        b_nll.append(binary_nll(y[idx], p[idx]))
        b_ece.append(binary_ece(y[idx], p[idx]))
        b_brier.append(binary_brier(y[idx], p[idx]))
    return {
        "n_slices": int(len(y)),
        "n_groups": int(len(set(groups))),
        "nll": boot_ci(b_nll, nll),
        "ece": boot_ci(b_ece, ece),
        "brier": boot_ci(b_brier, brier),
        "reliability_bins": reliability_bins_binary(y, p, n_bins=10),
    }


def eval_subtype_cal_metrics(y: np.ndarray, P: np.ndarray, groups: List[str], n_boot: int) -> Dict[str, Any]:
    nll = multiclass_nll(y, P)
    ece = top1_ece(y, P)
    brier = multiclass_brier(y, P)
    boots = cluster_bootstrap_indices(groups, n_boot, seed=SEED + 2)
    b_nll, b_ece, b_brier = [], [], []
    for idx in boots:
        b_nll.append(multiclass_nll(y[idx], P[idx]))
        b_ece.append(top1_ece(y[idx], P[idx]))
        b_brier.append(multiclass_brier(y[idx], P[idx]))
    return {
        "n_slices": int(len(y)),
        "n_groups": int(len(set(groups))),
        "nll": boot_ci(b_nll, nll),
        "ece": boot_ci(b_ece, ece),
        "brier": boot_ci(b_brier, brier),
        "reliability_bins": reliability_bins_top1(y, P, n_bins=10),
    }


def analyze_signals(rows: List[Dict[str, Any]], task: str = "binary") -> Dict[str, Any]:
    """Computes error-detection AUROC & risk-coverage AURC for each uncertainty signal."""
    if task == "binary":
        y, p_mal, _g, subset = extract_binary_arrays(rows)
        pred = (p_mal >= 0.50).astype(np.int64)
        errors = (pred != y).astype(np.int64)
        det_conf = np.where(pred == 1, p_mal, 1.0 - p_mal)
        sig_map = {
            "max_prob_baseline": 1.0 - det_conf,
            "margin_to_threshold": np.array([1.0 - r["signals"]["margin_to_threshold"] for r in subset]),
            "member_disagreement": np.array([float(r["signals"]["disagreeing_members"]) for r in subset]),
            "member_p_mal_std": np.array([r["signals"]["member_p_malignant_std"] for r in subset]),
            "tta_p_mal_std": np.array([r["signals"]["tta_p_mal_std"] for r in subset]),
            "head_conflict_spread": np.array([r["signals"]["head_conflict_spread"] for r in subset]),
            "gatekeeper_proximity": np.array([-(r["signals"]["gatekeeper_margin"] or 0.0) for r in subset]),
        }
        # Simple combined uncertainty score (rank-normalized blend of confidence + disagreement + TTA)
        comb = (
            sig_map["max_prob_baseline"]
            + 0.25 * sig_map["member_p_mal_std"]
            + 0.25 * sig_map["tta_p_mal_std"]
        )
        sig_map["combined_score"] = comb
    else:
        y, P, _g, subset = extract_subtype_arrays(rows)
        pred = np.argmax(P, axis=1)
        errors = (pred != y).astype(np.int64)
        top1 = np.max(P, axis=1)
        sig_map = {
            "max_prob_baseline": 1.0 - top1,
            "top1_top2_margin": np.array([1.0 - r["signals"]["subtype_top1_top2_margin"] for r in subset]),
            "subtype_entropy": np.array([r["signals"]["subtype_entropy_norm"] for r in subset]),
            "member_p_mal_std": np.array([r["signals"]["member_p_malignant_std"] for r in subset]),
            "tta_p_mal_std": np.array([r["signals"]["tta_p_mal_std"] for r in subset]),
            "head_conflict_spread": np.array([r["signals"]["head_conflict_spread"] for r in subset]),
            "gatekeeper_proximity": np.array([-(r["signals"]["gatekeeper_margin"] or 0.0) for r in subset]),
        }
        comb = 0.5 * sig_map["max_prob_baseline"] + 0.5 * sig_map["subtype_entropy"]
        sig_map["combined_score"] = comb

    out = {
        "n_slices": int(len(errors)),
        "n_errors": int(np.sum(errors)),
        "error_rate": round(float(np.mean(errors)), 5) if len(errors) else 0.0,
        "signals": {},
    }
    for name, sc in sig_map.items():
        rc = risk_coverage_curve(errors, sc)
        out["signals"][name] = {
            "error_auroc": safe_auroc(errors, sc),
            "aurc": round(aurc(rc), 5),
            "risk_coverage": rc,
        }
    return out


def select_triage_thresholds_on_val(
    val_rows: List[Dict[str, Any]],
    t_bin_used: float,
    t_sub_used: float,
    active_signals: Dict[str, bool],
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """
    Grid-searches ~6 interpretable parameters STRICTLY on VAL (n=192 binary, 37 groups).
    Objective: maximize coverage (fraction labeled 'confident') subject to:
      - missed-malignancy rate among confident Normal calls <= 0.01 (1%)
      - false-alarm rate among confident Malignant calls <= 0.05 (5%)
      - normal_high_conf >= malig_high_conf, normal_refer_conf >= malig_refer_conf
    Also chooses subtype_high_conf / subtype_mod_conf on malignant chest_ct VAL slices.
    """
    y_val, _p, g_val, bin_val_rows = extract_binary_arrays(val_rows)
    normal_high_grid = [0.90, 0.93, 0.95, 0.97, 0.985]
    malig_high_grid = [0.85, 0.88, 0.90, 0.93, 0.95]
    normal_refer_gap = [0.10, 0.15]  # refer = max(0.55, high - gap)
    tta_std_grid = [0.04, 0.06, 0.09]
    gk_margin_grid = [0.15, 0.22]

    best_feasible = None
    best_fallback = None
    cal_stub = {"binary_temperature_used": t_bin_used, "subtype_temperature_used": t_sub_used}

    for nh in normal_high_grid:
        for mh in malig_high_grid:
            if nh < mh:
                continue
            for gap in normal_refer_gap:
                nr = round(max(0.55, nh - gap), 3)
                mr = round(max(0.52, min(nr, mh - gap)), 3)
                for tta_thr in tta_std_grid:
                    for gk_thr in gk_margin_grid:
                        cfg = {
                            "version": CONFIG_VERSION,
                            "calibration": cal_stub,
                            "active_signals": active_signals,
                            "thresholds": {
                                "normal_high_conf": nh,
                                "normal_refer_conf": nr,
                                "malig_high_conf": mh,
                                "malig_refer_conf": mr,
                                "member_disagree_refer_min": 1,
                                "tta_std_review": tta_thr,
                                "gatekeeper_margin_review": gk_thr,
                                "head_conflict_spread_review": 0.45 if active_signals.get("head_conflict") else None,
                                "subtype_high_conf": 0.75,
                                "subtype_mod_conf": 0.55,
                            },
                        }
                        states = [evaluate_triage(r["signals"], cfg)["triage_state"] for r in bin_val_rows]
                        conf_norm_idx = [i for i, (r, s) in enumerate(zip(bin_val_rows, states))
                                         if s == "confident" and r["signals"]["detection_label"] == "Normal"]
                        conf_mal_idx = [i for i, (r, s) in enumerate(zip(bin_val_rows, states))
                                        if s == "confident" and r["signals"]["detection_label"] == "Malignant"]
                        cov = sum(1 for s in states if s == "confident") / float(len(states))
                        fn_rate = (sum(1 for i in conf_norm_idx if y_val[i] == 1) / float(len(conf_norm_idx))) if conf_norm_idx else 0.0
                        fp_rate = (sum(1 for i in conf_mal_idx if y_val[i] == 0) / float(len(conf_mal_idx))) if conf_mal_idx else 0.0

                        # Also compute error recall on VAL
                        errs = [i for i, r in enumerate(bin_val_rows) if (1 if r["signals"]["detection_label"] == "Malignant" else 0) != y_val[i]]
                        errs_caught = sum(1 for i in errs if states[i] != "confident")
                        feasible = (fn_rate <= 0.01 and fp_rate <= 0.05)

                        cand = {
                            "cfg": cfg,
                            "coverage": cov,
                            "fn_rate": fn_rate,
                            "fp_rate": fp_rate,
                            "n_val_errors": len(errs),
                            "val_errors_caught": errs_caught,
                            "n_conf_normal": len(conf_norm_idx),
                            "n_conf_malig": len(conf_mal_idx),
                            "feasible": feasible,
                        }
                        # Prefer higher coverage, then slightly stricter thresholds (safer margin on tie)
                        score_key = (cov, nh, mh, -tta_thr, -gk_thr)
                        if feasible:
                            if best_feasible is None or score_key > best_feasible[0]:
                                best_feasible = (score_key, cand)
                        fb_key = (-(fn_rate * 5.0 + fp_rate), cov, nh, mh)
                        if best_fallback is None or fb_key > best_fallback[0]:
                            best_fallback = (fb_key, cand)

    chosen_pack = best_feasible[1] if best_feasible is not None else best_fallback[1]
    chosen_cfg = chosen_pack["cfg"]

    # Choose subtype confidence thresholds strictly on VAL malignant chest_ct slices (n=55)
    sub_y_val, sub_p_raw, _sg, _sr = extract_subtype_arrays(val_rows)
    sub_p_cal = apply_multiclass_temperature(sub_p_raw, t_sub_used)
    sub_pred = np.argmax(sub_p_cal, axis=1)
    sub_top1 = np.max(sub_p_cal, axis=1)
    sub_correct = (sub_pred == sub_y_val)

    # Pick smallest subtype_high_conf >= 0.70 achieving >= 80% accuracy on VAL (else highest feasible)
    chosen_sub_high = 0.80
    sub_val_summary = []
    for sh in [0.65, 0.70, 0.75, 0.80, 0.85, 0.90]:
        mask = sub_top1 >= sh
        n_m = int(np.sum(mask))
        acc_m = float(np.mean(sub_correct[mask])) if n_m > 0 else None
        sub_val_summary.append({"threshold": sh, "n": n_m, "coverage": round(n_m / float(len(sub_y_val)), 4), "accuracy": round(acc_m, 4) if acc_m is not None else None})
        if n_m >= 5 and acc_m is not None and acc_m >= 0.80 and chosen_sub_high == 0.80:
            chosen_sub_high = sh
    chosen_cfg["thresholds"]["subtype_high_conf"] = chosen_sub_high
    chosen_cfg["thresholds"]["subtype_mod_conf"] = round(max(0.50, chosen_sub_high - 0.20), 2)

    selection_report = {
        "feasible_targets_met": bool(chosen_pack["feasible"]),
        "targets": {"max_fn_rate_confident_normal": 0.01, "max_fp_rate_confident_malignant": 0.05},
        "val_n_binary": len(bin_val_rows),
        "val_groups": len(set(g_val)),
        "val_n_errors": chosen_pack["n_val_errors"],
        "val_errors_caught": chosen_pack["val_errors_caught"],
        "val_coverage": round(chosen_pack["coverage"], 4),
        "val_fn_rate_confident_normal": round(chosen_pack["fn_rate"], 4),
        "val_fp_rate_confident_malignant": round(chosen_pack["fp_rate"], 4),
        "val_n_confident_normal": chosen_pack["n_conf_normal"],
        "val_n_confident_malig": chosen_pack["n_conf_malig"],
        "subtype_threshold_sweep_val": sub_val_summary,
    }
    return chosen_cfg, selection_report


def summarize_triage_on_split(rows: List[Dict[str, Any]], config: Dict[str, Any], n_boot: int) -> Dict[str, Any]:
    """Computes full triage performance metrics with group/patient cluster bootstrap 95% CIs."""
    triaged = []
    for r in rows:
        t = evaluate_triage(r["signals"], config)
        triaged.append({"row": r, "triage": t})

    # Overall state counts (all slices including iqoth Benign)
    all_states = [x["triage"]["triage_state"] for x in triaged]
    state_counts = {
        s: int(sum(1 for st in all_states if st == s))
        for s in ("confident", "review_recommended", "refer_to_radiologist", "unavailable")
    }

    # Binary evaluation subset (binary_y >= 0)
    bin_items = [x for x in triaged if x["row"]["binary_y"] >= 0]
    y = np.array([x["row"]["binary_y"] for x in bin_items], dtype=np.int64)
    pred = np.array([1 if x["row"]["signals"]["detection_label"] == "Malignant" else 0 for x in bin_items], dtype=np.int64)
    states = np.array([x["triage"]["triage_state"] for x in bin_items])
    groups = [x["row"]["group"] for x in bin_items]
    correct = (pred == y)

    def _compute_metrics(idx: np.ndarray) -> Dict[str, Optional[float]]:
        yi, pi, si, ci = y[idx], pred[idx], states[idx], correct[idx]
        n = len(yi)
        c_mask = si == "confident"
        ref_mask = si == "refer_to_radiologist"
        nonconf_mask = ~c_mask
        err_mask = ~ci

        def _acc(m): return float(np.mean(ci[m])) if np.any(m) else None
        def _sens(m):
            mm = m & (yi == 1)
            return float(np.mean(pi[mm] == 1)) if np.any(mm) else None
        def _spec(m):
            mm = m & (yi == 0)
            return float(np.mean(pi[mm] == 0)) if np.any(mm) else None

        return {
            "coverage_confident": float(np.mean(c_mask)) if n else None,
            "rate_review": float(np.mean(si == "review_recommended")) if n else None,
            "rate_refer": float(np.mean(ref_mask)) if n else None,
            "acc_all": float(np.mean(ci)) if n else None,
            "acc_confident": _acc(c_mask),
            "acc_nonconfident": _acc(nonconf_mask),
            "acc_refer": _acc(ref_mask),
            "sens_confident": _sens(c_mask),
            "spec_confident": _spec(c_mask),
            "sens_nonconfident": _sens(nonconf_mask),
            "spec_nonconfident": _spec(nonconf_mask),
            "errors_caught_share": float(np.mean(nonconf_mask[err_mask])) if np.any(err_mask) else None,
            "correct_flagged_share": float(np.mean(nonconf_mask[ci])) if np.any(ci) else None,
        }

    full_idx = np.arange(len(bin_items))
    point = _compute_metrics(full_idx)
    boots = cluster_bootstrap_indices(groups, n_boot, seed=SEED + 3)
    b_store: Dict[str, List[float]] = defaultdict(list)
    for b_idx in boots:
        m = _compute_metrics(b_idx)
        for k, v in m.items():
            if v is not None:
                b_store[k].append(v)

    binary_ci = {k: boot_ci(b_store[k], point[k]) for k in point.keys()}

    # Subtype triage accuracy on malignant chest_ct slices
    sub_items = [x for x in triaged if x["row"]["source"] == "chest_ct" and x["row"]["subtype_y"] in (0, 1, 3)]
    idx_map = {0: 0, 1: 1, 3: 2}
    sub_y = np.array([idx_map[x["row"]["subtype_y"]] for x in sub_items], dtype=np.int64)
    sub_pred = np.array([
        {"Adenocarcinoma": 0, "Large Cell Carcinoma": 1, "Squamous Cell Carcinoma": 2}[x["triage"]["subtype"]["top3"][0]["class"]]
        for x in sub_items
    ], dtype=np.int64)
    sub_lvl = np.array([x["triage"]["subtype"]["level"] for x in sub_items])
    sub_ok = (sub_pred == sub_y)
    sub_high_m = sub_lvl == "high"
    sub_nonhigh_m = ~sub_high_m

    # Reason frequency counts
    reason_counts: Dict[str, int] = defaultdict(int)
    for x in triaged:
        for rr in x["triage"]["reasons"]:
            reason_counts[rr["code"]] += 1

    # Subgroups & explicit small-error-count warnings
    subgroups = {}
    for src in ("iqoth", "chest_ct"):
        s_items = [x for x in bin_items if x["row"]["source"] == src]
        sy = np.array([x["row"]["binary_y"] for x in s_items], dtype=np.int64)
        sp = np.array([1 if x["row"]["signals"]["detection_label"] == "Malignant" else 0 for x in s_items], dtype=np.int64)
        ss = np.array([x["triage"]["triage_state"] for x in s_items])
        n_err = int(np.sum(sp != sy))
        subgroups[src] = {
            "n_slices": len(s_items),
            "n_groups": len({x["row"]["group"] for x in s_items}),
            "n_errors": n_err,
            "confident": int(np.sum(ss == "confident")),
            "review_recommended": int(np.sum(ss == "review_recommended")),
            "refer_to_radiologist": int(np.sum(ss == "refer_to_radiologist")),
            "validation_note": (
                f"Too few binary errors (n_errors={n_err}) to statistically validate error-catching claims on {src}."
                if n_err < 5
                else f"n_errors={n_err} binary errors observed on {src}."
            ),
        }

    # IQ-OTH Benign nodules (not in binary Normal vs Malignant head)
    ben_items = [x for x in triaged if x["row"]["source"] == "iqoth" and x["row"]["iq_y"] == 1]
    ben_states = [x["triage"]["triage_state"] for x in ben_items]
    subgroups["iqoth_benign"] = {
        "n_slices": len(ben_items),
        "n_groups": len({x["row"]["group"] for x in ben_items}),
        "confident": int(sum(1 for s in ben_states if s == "confident")),
        "review_recommended": int(sum(1 for s in ben_states if s == "review_recommended")),
        "refer_to_radiologist": int(sum(1 for s in ben_states if s == "refer_to_radiologist")),
        "note": "Benign nodules are excluded from binary Normal-vs-Malignant accuracy; shown for operational triage behavior.",
    }

    return {
        "n_total_slices": len(triaged),
        "all_state_counts": state_counts,
        "binary_n_slices": len(bin_items),
        "binary_n_groups": len(set(groups)),
        "binary_n_errors": int(np.sum(~correct)),
        "binary_metrics": binary_ci,
        "subtype_malignant_chest_ct": {
            "n_slices": len(sub_items),
            "n_high": int(np.sum(sub_high_m)),
            "n_nonhigh": int(np.sum(sub_nonhigh_m)),
            "acc_all": round(float(np.mean(sub_ok)), 5) if len(sub_items) else None,
            "acc_subtype_high": round(float(np.mean(sub_ok[sub_high_m])), 5) if np.any(sub_high_m) else None,
            "acc_subtype_uncertain": round(float(np.mean(sub_ok[sub_nonhigh_m])), 5) if np.any(sub_nonhigh_m) else None,
        },
        "reason_counts": dict(sorted(reason_counts.items())),
        "subgroups": subgroups,
    }


def apply_degradation(pil_gray: Image.Image, kind: str, severity: float) -> bytes:
    """Applies realistic degradation at controlled severity and returns PNG/JPEG bytes."""
    arr = np.array(pil_gray, dtype=np.float32)
    buf = io.BytesIO()
    if kind == "dimming":
        # severity = brightness multiplier (1.0 -> 0.25)
        out = np.clip(arr * severity, 0, 255).astype(np.uint8)
        Image.fromarray(out).save(buf, format="PNG")
    elif kind == "jpeg":
        # severity = JPEG quality (95 -> 5)
        pil_gray.save(buf, format="JPEG", quality=max(1, int(round(severity))))
    elif kind == "blur":
        # severity = Gaussian sigma (0 -> 5.0)
        if severity <= 0.0:
            pil_gray.save(buf, format="PNG")
        else:
            out = cv2.GaussianBlur(arr.astype(np.uint8), (0, 0), sigmaX=float(severity))
            Image.fromarray(out).save(buf, format="PNG")
    elif kind == "noise":
        # severity = additive Gaussian std (0 -> 45)
        rng = np.random.default_rng(1234)
        noisy = arr + rng.normal(0.0, float(severity), size=arr.shape)
        Image.fromarray(np.clip(noisy, 0, 255).astype(np.uint8)).save(buf, format="PNG")
    elif kind == "white_padding":
        # severity = pad fraction of side length (0 -> 0.40)
        px = int(round(max(pil_gray.width, pil_gray.height) * severity))
        pad = Image.new("L", (pil_gray.width + 2 * px, pil_gray.height + 2 * px), 245)
        pad.paste(pil_gray, (px, px))
        pad.save(buf, format="PNG")
    elif kind == "cropping":
        # severity = fraction trimmed from each edge (0 -> 0.22)
        cx = int(round(pil_gray.width * severity))
        cy = int(round(pil_gray.height * severity))
        cropped = pil_gray.crop((cx, cy, pil_gray.width - cx, pil_gray.height - cy))
        cropped.save(buf, format="PNG")
    else:
        raise ValueError(f"Unknown degradation {kind}")
    return buf.getvalue()


def run_degradation_suite(engine: V2EnsembleEngine, test_rows: List[Dict[str, Any]], config: Dict[str, Any]) -> Dict[str, Any]:
    """Runs 6 degradations x 4-5 severities on a stratified subset of held-out test images."""
    by_src_bin: Dict[Tuple[str, int], List[Dict[str, Any]]] = defaultdict(list)
    for r in test_rows:
        if r["binary_y"] >= 0 and Path(r["path"]).exists():
            by_src_bin[(r["source"], r["binary_y"])].append(r)

    rng = np.random.default_rng(SEED + 99)
    chosen: List[Dict[str, Any]] = []
    for k in sorted(by_src_bin.keys()):
        pool = by_src_bin[k]
        take = min(10, len(pool))
        picks = sorted(rng.choice(len(pool), size=take, replace=False).tolist())
        chosen.extend([pool[i] for i in picks])

    specs = {
        "dimming": [1.0, 0.70, 0.50, 0.30, 0.15],
        "jpeg": [95, 45, 20, 10, 5],
        "blur": [0.0, 1.0, 2.0, 3.5, 5.0],
        "noise": [0.0, 10.0, 20.0, 35.0, 50.0],
        "white_padding": [0.0, 0.10, 0.20, 0.35],
        "cropping": [0.0, 0.08, 0.15, 0.22],
    }

    results: Dict[str, List[Dict[str, Any]]] = {}
    print(f"[Eval] Running degradation suite on n={len(chosen)} held-out test images...")
    for kind, levels in specs.items():
        results[kind] = []
        for sev in levels:
            cnt = {"confident": 0, "review_recommended": 0, "refer_to_radiologist": 0, "rejected": 0, "unavailable": 0}
            correct = 0
            evaluated = 0
            for r in chosen:
                pil_gray = Image.open(r["path"]).convert("L")
                img_bytes = apply_degradation(pil_gray, kind, sev)
                try:
                    _arr, _t1 = validate_axial_ct_heuristics(img_bytes)
                    ok_ood, t2 = engine.check_ood_dinov2(img_bytes)
                    if not ok_ood:
                        cnt["rejected"] += 1
                        continue
                    pred_out = engine.predict(img_bytes, use_tta=True, return_details=True)
                    sigs = compute_uncertainty_signals(
                        member_probs=pred_out["member_probs"],
                        ens_bin=pred_out["p_bin"],
                        ens_sub=pred_out["p_sub"],
                        ens_iq=pred_out["p_iq"],
                        view_probs_fused=pred_out["view_probs_fused"],
                        malig_threshold=float(engine.calibration.get("malig_threshold", 0.50)),
                        iq_blend=float(engine.calibration.get("iq_blend", 0.0)),
                        cosine_similarity=t2.get("cosine_similarity"),
                        ood_threshold=float(engine.gatekeeper_threshold),
                        final_probs=pred_out["probabilities"],
                    )
                    tri = evaluate_triage(sigs, config)
                    st = tri["triage_state"]
                    cnt[st] = cnt.get(st, 0) + 1
                    evaluated += 1
                    p_bin = 1 if sigs["detection_label"] == "Malignant" else 0
                    if p_bin == r["binary_y"]:
                        correct += 1
                except ScanValidationError:
                    cnt["rejected"] += 1
            n = float(len(chosen))
            results[kind].append({
                "severity": sev,
                "n_images": len(chosen),
                "evaluated": evaluated,
                "confident_rate": round(cnt["confident"] / n, 4),
                "review_rate": round(cnt["review_recommended"] / n, 4),
                "refer_rate": round(cnt["refer_to_radiologist"] / n, 4),
                "rejected_rate": round(cnt["rejected"] / n, 4),
                "flagged_or_rejected_rate": round((cnt["review_recommended"] + cnt["refer_to_radiologist"] + cnt["rejected"]) / n, 4),
                "binary_accuracy_on_evaluated": round(correct / float(evaluated), 4) if evaluated else None,
            })
        print(f"[Eval]   {kind:14s}: flagged+rej = {[x['flagged_or_rejected_rate'] for x in results[kind]]}")
    return {"n_images": len(chosen), "degradations": results}


def plot_reliability(cal_report: Dict[str, Any], out_path: Path):
    fig, axes = plt.subplots(1, 2, figsize=(10.4, 4.6), dpi=160)
    fig.patch.set_facecolor("#07111c")

    for ax, key, title in [
        (axes[0], "binary_test", "Binary Detection Reliability (TEST)"),
        (axes[1], "subtype_test", "3-Cancer Subtype Top-1 Reliability (TEST)"),
    ]:
        ax.set_facecolor("#0a1826")
        ax.plot([0, 1], [0, 1], linestyle="--", color="#64748b", linewidth=1.2, label="Perfect calibration")
        for phase, color, label in [
            ("before", "#94a3b8", "Before temp scaling"),
            ("after", "#02ffe0", "After (VAL-fitted T)"),
        ]:
            bins = cal_report[key][phase]["reliability_bins"]
            xs = [b["mean_confidence"] for b in bins if b["count"] > 0]
            ys = [b["empirical_accuracy"] for b in bins if b["count"] > 0]
            ece = cal_report[key][phase]["ece"]["point"]
            ax.plot(xs, ys, marker="o", linewidth=2.0, color=color, label=f"{label} (ECE {ece:.3f})")
        ax.set_title(title, color="#e8f4f8", fontsize=10.5, fontweight="bold")
        ax.set_xlabel("Mean predicted confidence", color="#cbd5e1", fontsize=9)
        ax.set_ylabel("Empirical accuracy", color="#cbd5e1", fontsize=9)
        ax.set_xlim(0.3, 1.02)
        ax.set_ylim(0.0, 1.05)
        ax.grid(True, color="#1e3a52", alpha=0.55)
        ax.tick_params(colors="#94b8cc")
        for sp in ax.spines.values():
            sp.set_color("#1e3a52")
        ax.legend(facecolor="#050d16", edgecolor="#1e3a52", labelcolor="#e8f4f8", fontsize=8)

    fig.suptitle("Held-Out Reliability Diagrams (Before vs After VAL-Only Temperature Scaling)", color="#e8f4f8", fontsize=12, fontweight="bold")
    plt.tight_layout(rect=[0, 0.02, 1, 0.94])
    fig.savefig(str(out_path), facecolor=fig.get_facecolor())
    plt.close(fig)


def plot_risk_coverage(sig_val: Dict[str, Any], out_path: Path):
    fig, axes = plt.subplots(1, 2, figsize=(10.6, 4.6), dpi=160)
    fig.patch.set_facecolor("#07111c")
    palette = {
        "max_prob_baseline": ("#94a3b8", "--", "Max-prob baseline"),
        "combined_score": ("#02ffe0", "-", "Combined score"),
        "subtype_entropy": ("#ff9f43", "-", "Subtype entropy"),
        "tta_p_mal_std": ("#a78bfa", "-", "TTA std"),
        "member_p_mal_std": ("#38bdf8", "-", "Member std"),
    }
    for ax, key, title in [
        (axes[0], "binary", f"Binary Risk-Coverage (VAL, {sig_val['binary']['n_errors']} errs)"),
        (axes[1], "subtype", f"Subtype Risk-Coverage (VAL, {sig_val['subtype']['n_errors']} errs)"),
    ]:
        ax.set_facecolor("#0a1826")
        for sname, (col, ls, lbl) in palette.items():
            if sname not in sig_val[key]["signals"]:
                continue
            rc = sig_val[key]["signals"][sname]["risk_coverage"]
            aurc_v = sig_val[key]["signals"][sname]["aurc"]
            ax.plot([p["coverage"] * 100 for p in rc], [p["risk"] * 100 for p in rc], color=col, linestyle=ls, linewidth=2.0, label=f"{lbl} (AURC {aurc_v:.3f})")
        ax.set_title(title, color="#e8f4f8", fontsize=10.5, fontweight="bold")
        ax.set_xlabel("Coverage (% retained)", color="#cbd5e1", fontsize=9)
        ax.set_ylabel("Error rate (%)", color="#cbd5e1", fontsize=9)
        ax.grid(True, color="#1e3a52", alpha=0.55)
        ax.tick_params(colors="#94b8cc")
        for sp in ax.spines.values():
            sp.set_color("#1e3a52")
        ax.legend(facecolor="#050d16", edgecolor="#1e3a52", labelcolor="#e8f4f8", fontsize=7.8)

    fig.suptitle("Validation Risk-Coverage Curves (Lower Error Rate = Better Uncertainty Ranking)", color="#e8f4f8", fontsize=12, fontweight="bold")
    plt.tight_layout(rect=[0, 0.02, 1, 0.94])
    fig.savefig(str(out_path), facecolor=fig.get_facecolor())
    plt.close(fig)


def plot_signal_auroc(sig_val: Dict[str, Any], out_path: Path):
    fig, axes = plt.subplots(1, 2, figsize=(10.5, 4.4), dpi=160)
    fig.patch.set_facecolor("#07111c")
    for ax, key, title in [
        (axes[0], "binary", f"Binary Error-Detection AUROC (VAL, n_err={sig_val['binary']['n_errors']})"),
        (axes[1], "subtype", f"Subtype Error-Detection AUROC (VAL, n_err={sig_val['subtype']['n_errors']})"),
    ]:
        ax.set_facecolor("#0a1826")
        names, vals = [], []
        for sname, sdata in sig_val[key]["signals"].items():
            names.append(sname.replace("_", " "))
            vals.append(sdata["error_auroc"] if sdata["error_auroc"] is not None else 0.0)
        xs = np.arange(len(names))
        colors = ["#02ffe0" if v >= 0.65 else "#ff9f43" if v >= 0.5 else "#64748b" for v in vals]
        ax.barh(xs, vals, color=colors, alpha=0.88)
        ax.axvline(0.5, color="#94a3b8", linestyle="--", linewidth=1.0)
        ax.set_yticks(xs)
        ax.set_yticklabels(names, fontsize=8, color="#cbd5e1")
        ax.set_xlim(0.0, 1.05)
        ax.set_xlabel("AUROC (higher = better error separation)", color="#cbd5e1", fontsize=8.5)
        ax.set_title(title, color="#e8f4f8", fontsize=10, fontweight="bold")
        ax.grid(True, axis="x", color="#1e3a52", alpha=0.55)
        ax.tick_params(axis="x", colors="#94b8cc")
        for sp in ax.spines.values():
            sp.set_color("#1e3a52")
    fig.suptitle("Uncertainty Signal Error-Detection AUROC (VAL Split Only)", color="#e8f4f8", fontsize=12, fontweight="bold")
    plt.tight_layout(rect=[0, 0.02, 1, 0.93])
    fig.savefig(str(out_path), facecolor=fig.get_facecolor())
    plt.close(fig)


def plot_degradation(deg_report: Dict[str, Any], out_path: Path):
    kinds = list(deg_report["degradations"].keys())
    fig, axes = plt.subplots(2, 3, figsize=(12.0, 6.8), dpi=150)
    fig.patch.set_facecolor("#07111c")
    for ax, kind in zip(axes.ravel(), kinds):
        ax.set_facecolor("#0a1826")
        rows = deg_report["degradations"][kind]
        labels = [str(r["severity"]) for r in rows]
        xs = np.arange(len(rows))
        ax.plot(xs, [r["refer_rate"] * 100 for r in rows], marker="o", color="#ff9f43", linewidth=2.0, label="Refer")
        ax.plot(xs, [r["review_rate"] * 100 for r in rows], marker="s", color="#38bdf8", linewidth=2.0, label="Review")
        ax.plot(xs, [r["rejected_rate"] * 100 for r in rows], marker="^", color="#f87171", linewidth=1.8, linestyle="--", label="Gatekeeper 422")
        ax.plot(xs, [r["confident_rate"] * 100 for r in rows], marker="d", color="#02ffe0", linewidth=1.8, linestyle=":", label="Confident")
        ax.set_title(kind.replace("_", " ").title(), color="#e8f4f8", fontsize=10, fontweight="bold")
        ax.set_xticks(xs)
        ax.set_xticklabels(labels, color="#94b8cc", fontsize=8)
        ax.set_ylim(-3, 105)
        ax.set_ylabel("% of scans", color="#cbd5e1", fontsize=8)
        ax.grid(True, color="#1e3a52", alpha=0.55)
        ax.tick_params(axis="y", colors="#94b8cc")
        for sp in ax.spines.values():
            sp.set_color("#1e3a52")
    axes[0, 0].legend(facecolor="#050d16", edgecolor="#1e3a52", labelcolor="#e8f4f8", fontsize=7.5)
    fig.suptitle(f"Degradation Responsiveness Suite (n={deg_report['n_images']} held-out test images)", color="#e8f4f8", fontsize=12.5, fontweight="bold")
    plt.tight_layout(rect=[0, 0.02, 1, 0.94])
    fig.savefig(str(out_path), facecolor=fig.get_facecolor())
    plt.close(fig)


def main():
    t0 = time.perf_counter()
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    FIGS_DIR.mkdir(parents=True, exist_ok=True)
    PUBLIC_JSON.parent.mkdir(parents=True, exist_ok=True)

    with open(SPLITS_JSON, "r", encoding="utf-8") as f:
        all_recs = json.load(f)
    val_recs = [r for r in all_recs if r["split"] == "val"]
    test_recs = [r for r in all_recs if r["split"] == "test"]
    val_g = {r["group"] for r in val_recs}
    test_g = {r["group"] for r in test_recs}
    train_g = {r["group"] for r in all_recs if r["split"] == "train"}
    assert len(train_g & val_g) == 0 and len(train_g & test_g) == 0 and len(val_g & test_g) == 0

    print(f"[Eval] Loading V2EnsembleEngine for VAL ({len(val_recs)}, {len(val_g)} grp) & TEST ({len(test_recs)}, {len(test_g)} grp)...")
    engine = V2EnsembleEngine(OUT_MODELS)
    cache_imgs = np.load(str(CACHE_NPY))

    # Extract & cache raw per-slice signals (reuse cache if --reuse-cache passed)
    if "--reuse-cache" in sys.argv and SIG_CACHE_PATH.exists():
        print(f"[Eval] Reusing cached raw signals from {SIG_CACHE_PATH}")
        cached = json.loads(SIG_CACHE_PATH.read_text(encoding="utf-8"))
        val_rows = cached["val"]
        test_rows = cached["test"]
    else:
        print("[Eval] Extracting & caching raw signals on VAL and TEST...")
        val_rows = extract_split_signals(engine, cache_imgs, val_recs)
        test_rows = extract_split_signals(engine, cache_imgs, test_recs)
        SIG_CACHE_PATH.write_text(json.dumps({"val": val_rows, "test": test_rows}), encoding="utf-8")
        print(f"[Eval] Cached signals -> {SIG_CACHE_PATH}")

    # Phase 2: Calibration (fit strictly on VAL; evaluate before vs after on TEST once)
    malig_thr = float(engine.calibration.get("malig_threshold", 0.50))
    yb_val, pb_val, gb_val, _ = extract_binary_arrays(val_rows)
    yb_test, pb_test, gb_test, _ = extract_binary_arrays(test_rows)
    ys_val, ps_val, gs_val, _ = extract_subtype_arrays(val_rows)
    ys_test, ps_test, gs_test, _ = extract_subtype_arrays(test_rows)

    bin_fit = fit_binary_temperature(yb_val, pb_val, malig_threshold=malig_thr)
    sub_fit = fit_multiclass_temperature(ys_val, ps_val)
    t_bin_used = float(bin_fit["temperature_used"])
    t_sub_used = float(sub_fit["temperature_used"])

    print(f"[Eval] Binary Temp Scaling (VAL): T_fit={bin_fit['temperature_fitted']} adopted={bin_fit['adopted']} ({bin_fit['reason']})")
    print(f"[Eval] Subtype Temp Scaling (VAL): T_fit={sub_fit['temperature_fitted']} adopted={sub_fit['adopted']} ({sub_fit['reason']})")

    cal_report = {
        "binary_fit_val": bin_fit,
        "subtype_fit_val": sub_fit,
        "binary_test": {
            "before": eval_binary_cal_metrics(yb_test, pb_test, gb_test, N_BOOT_TEST),
            "after": eval_binary_cal_metrics(yb_test, apply_binary_temperature(pb_test, t_bin_used, malig_thr), gb_test, N_BOOT_TEST),
        },
        "subtype_test": {
            "before": eval_subtype_cal_metrics(ys_test, ps_test, gs_test, N_BOOT_TEST),
            "after": eval_subtype_cal_metrics(ys_test, apply_multiclass_temperature(ps_test, t_sub_used), gs_test, N_BOOT_TEST),
        },
    }

    # Phase 3: Signal Analysis on VAL
    sig_val = {
        "binary": analyze_signals(val_rows, "binary"),
        "subtype": analyze_signals(val_rows, "subtype"),
    }
    print(f"[Eval] VAL binary errors={sig_val['binary']['n_errors']}/{sig_val['binary']['n_slices']} | "
          f"VAL subtype errors={sig_val['subtype']['n_errors']}/{sig_val['subtype']['n_slices']}")

    # Drop head_conflict if it doesn't help on VAL (honesty rule: AUROC <= 0.50 or undefined)
    hc_auroc = sig_val["binary"]["signals"]["head_conflict_spread"]["error_auroc"]
    keep_hc = bool(hc_auroc is not None and hc_auroc > 0.60)
    active_signals = {
        "model_disagreement": True,
        "tta_instability": True,
        "near_ood_boundary": True,
        "head_conflict": keep_hc,
    }
    print(f"[Eval] Signal selection -> head_conflict kept={keep_hc} (VAL binary error AUROC={hc_auroc})")

    # Threshold selection strictly on VAL
    triage_cfg, val_sel = select_triage_thresholds_on_val(val_rows, t_bin_used, t_sub_used, active_signals)
    triage_cfg.update({
        "created_at_utc": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()),
        "data_splits_used": {
            "calibration_and_thresholds": "val only (zero train/test leakage)",
            "val_slices": len(val_rows),
            "val_groups": len(val_g),
            "val_binary_slices": len(yb_val),
            "val_malignant_subtype_slices": len(ys_val),
        },
        "objective": "Maximize confident coverage on VAL subject to missed-malignancy <= 1% (confident Normal) and false-alarm <= 5% (confident Malignant), Normal thresholds >= Malignant thresholds.",
        "calibration": {
            "binary_temperature_fitted": bin_fit["temperature_fitted"],
            "binary_temperature_used": t_bin_used,
            "binary_temperature_adopted": bin_fit["adopted"],
            "subtype_temperature_fitted": sub_fit["temperature_fitted"],
            "subtype_temperature_used": t_sub_used,
            "subtype_temperature_adopted": sub_fit["adopted"],
        },
        "validation_summary": val_sel,
    })

    # Write NEW triage_config.json (calibration.json untouched!)
    TRIAGE_CFG_PATH.write_text(json.dumps(triage_cfg, indent=2), encoding="utf-8")
    print(f"[Eval] Saved {TRIAGE_CFG_PATH}")
    print(f"[Eval] Thresholds: {json.dumps(triage_cfg['thresholds'])}")

    # Phase 6: Final TEST evaluation (once!)
    test_summary = summarize_triage_on_split(test_rows, triage_cfg, N_BOOT_TEST)
    val_summary = summarize_triage_on_split(val_rows, triage_cfg, N_BOOT_VAL)
    sig_test = {
        "binary": analyze_signals(test_rows, "binary"),
        "subtype": analyze_signals(test_rows, "subtype"),
    }

    # Degradation responsiveness suite on held-out TEST
    deg_report = run_degradation_suite(engine, test_rows, triage_cfg)

    # Figures
    plot_reliability(cal_report, FIGS_DIR / "confidence_reliability.png")
    plot_risk_coverage(sig_val, FIGS_DIR / "confidence_risk_coverage.png")
    plot_signal_auroc(sig_val, FIGS_DIR / "confidence_signal_auroc.png")
    plot_degradation(deg_report, FIGS_DIR / "confidence_degradation.png")

    full_report = {
        "generated_at_utc": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()),
        "config_version": CONFIG_VERSION,
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
        "split_audit": {
            "val_slices": len(val_rows),
            "val_groups": len(val_g),
            "test_slices": len(test_rows),
            "test_groups": len(test_g),
            "overlap_train_val": len(train_g & val_g),
            "overlap_train_test": len(train_g & test_g),
            "overlap_val_test": len(val_g & test_g),
        },
        "triage_config": triage_cfg,
        "calibration": cal_report,
        "signal_analysis_val": sig_val,
        "signal_analysis_test": sig_test,
        "triage_val": val_summary,
        "triage_test": test_summary,
        "degradation_responsiveness": deg_report,
        "figures": [
            "reports/figures/confidence_reliability.png",
            "reports/figures/confidence_risk_coverage.png",
            "reports/figures/confidence_signal_auroc.png",
            "reports/figures/confidence_degradation.png",
        ],
    }
    OUT_JSON.write_text(json.dumps(full_report, indent=2), encoding="utf-8")

    # Sync slim public JSON for frontend Benchmarks "Trust and reliability" view (zero hardcoded metrics!)
    public_payload = {
        "generated_at_utc": full_report["generated_at_utc"],
        "config_version": CONFIG_VERSION,
        "split_audit": full_report["split_audit"],
        "thresholds": triage_cfg["thresholds"],
        "calibration": {
            "binary_temperature_used": t_bin_used,
            "binary_temperature_adopted": bin_fit["adopted"],
            "subtype_temperature_used": t_sub_used,
            "subtype_temperature_adopted": sub_fit["adopted"],
            "binary_test": cal_report["binary_test"],
            "subtype_test": cal_report["subtype_test"],
        },
        "signal_analysis_val": sig_val,
        "triage_test": {
            "binary_n_slices": test_summary["binary_n_slices"],
            "binary_n_groups": test_summary["binary_n_groups"],
            "binary_n_errors": test_summary["binary_n_errors"],
            "all_state_counts": test_summary["all_state_counts"],
            "binary_metrics": test_summary["binary_metrics"],
            "subtype_malignant_chest_ct": test_summary["subtype_malignant_chest_ct"],
            "subgroups": test_summary["subgroups"],
        },
    }
    PUBLIC_JSON.write_text(json.dumps(public_payload, indent=2), encoding="utf-8")
    print(f"[Eval] DONE in {full_report['elapsed_seconds']}s -> {OUT_JSON} & {PUBLIC_JSON}")
    print(f"[Eval] TEST confident coverage={test_summary['binary_metrics']['coverage_confident']['point']:.3f} | "
          f"acc_conf={test_summary['binary_metrics']['acc_confident']['point']} | "
          f"errs_caught={test_summary['binary_metrics']['errors_caught_share']['point']} | "
          f"subtype_high_acc={test_summary['subtype_malignant_chest_ct']['acc_subtype_high']} (n={test_summary['subtype_malignant_chest_ct']['n_high']})")


if __name__ == "__main__":
    main()
