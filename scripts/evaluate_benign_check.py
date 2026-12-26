"""
PulmoAI V2 — Offline Benign Nodule Check Evaluation & Evidence Gate (Phases 2 & 3)

Uses existing leak-free splits (data/processed/splits.json) and cached preprocessed
288x288x3 CT images (data/processed/ct_288_3ch.npy). Never retrains or edits weights
or calibration.json.

Outputs:
  - reports/benign_signals_cache.json
  - backend/models/ensemble_v2/benign_config.json (NEW file)
  - reports/benign_check.json
  - frontend/src/data/benign_check_public.json
  - reports/figures/benign_confusion_and_auc.png
  - reports/figures/benign_main_pipeline_audit.png
  - reports/figures/benign_degradation.png
"""

import io
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import torch
from PIL import Image
from sklearn.metrics import confusion_matrix, f1_score, precision_recall_fscore_support, roc_auc_score

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from backend.validator import ScanValidationError, validate_axial_ct_heuristics
from backend.v2_ensemble import (
    CLASSES,
    V2EnsembleEngine,
    _softmax_np,
    fuse_binary_and_subtype,
    make_tta_views,
    to_tensor_batch,
)
from backend.benign.check import (
    compute_agreement,
    evaluate_evidence_gate,
    fuse_iqoth_scores,
)

OUT_MODELS = REPO / "backend" / "models" / "ensemble_v2"
BENIGN_CFG_PATH = OUT_MODELS / "benign_config.json"
CACHE_NPY = REPO / "data" / "processed" / "ct_288_3ch.npy"
SPLITS_JSON = REPO / "data" / "processed" / "splits.json"
REPORTS_DIR = REPO / "reports"
FIGS_DIR = REPORTS_DIR / "figures"
SIG_CACHE_PATH = REPORTS_DIR / "benign_signals_cache.json"
OUT_JSON = REPORTS_DIR / "benign_check.json"
PUBLIC_JSON = REPO / "frontend" / "src" / "data" / "benign_check_public.json"

IQ_CLASSES = ["Normal", "Benign", "Malignant"]
CONFIG_VERSION = "1.0.0"
SEED = 42


def flag_pred(scores: np.ndarray, thr: float) -> bool:
    return bool(scores[1] >= scores[0] and scores[1] >= scores[2] and scores[1] >= thr)


@torch.no_grad()
def extract_split_outputs(engine: V2EnsembleEngine, cache_imgs: np.ndarray, recs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    weights = engine.calibration.get("weights", {})
    malig_thr = float(engine.calibration.get("malig_threshold", 0.50))
    iq_blend = float(engine.calibration.get("iq_blend", 0.0))
    tags = list(engine.models.keys())
    w_sum = sum(float(weights.get(t, 1.0 / max(1, len(tags)))) for t in tags)

    rows = []
    for rec in recs:
        views = make_tta_views(cache_imgs[rec["cache_idx"]])
        member_iq: Dict[str, List[float]] = {}
        ens_sub = np.zeros(4, dtype=np.float64)
        ens_bin = np.zeros(2, dtype=np.float64)
        for tag in tags:
            m = engine.models[tag]
            sz = engine.specs[tag]["img_size"]
            w = float(weights.get(tag, 1.0 / max(1, len(tags))))
            x = to_tensor_batch(views, sz, engine.device)
            with torch.amp.autocast("cuda", enabled=(engine.device.type == "cuda")):
                ls, lb, li, _ = m(x)
            ps = _softmax_np(ls.float().cpu().numpy()).mean(axis=0)
            pb = _softmax_np(lb.float().cpu().numpy()).mean(axis=0)
            pi = _softmax_np(li.float().cpu().numpy()).mean(axis=0)
            ens_sub += w * ps
            ens_bin += w * pb
            member_iq[tag] = pi.tolist()
        ens_sub /= max(1e-8, w_sum)
        ens_bin /= max(1e-8, w_sum)
        ens_iq = fuse_iqoth_scores(member_iq, weights)
        main_probs = fuse_binary_and_subtype(ens_bin, ens_sub, ens_iq, malig_thr, iq_blend)
        top_i = int(np.argmax(main_probs))

        rows.append({
            "cache_idx": int(rec["cache_idx"]),
            "source": rec["source"],
            "group": rec["group"],
            "split": rec["split"],
            "path": rec["path"],
            "subtype_y": int(rec["subtype_y"]),
            "binary_y": int(rec["binary_y"]),
            "iq_y": int(rec["iq_y"]),
            "p_iq": [round(float(x), 6) for x in ens_iq],
            "main_probs": {CLASSES[i]: round(float(main_probs[i]), 6) for i in range(4)},
            "main_pred_class": CLASSES[top_i],
            "main_top_conf": round(float(main_probs[top_i]), 6),
        })
    return rows


def benign_reliability_bins(y_true_bin: np.ndarray, score_ben: np.ndarray, n_bins: int = 10) -> List[Dict[str, Any]]:
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    bins = []
    for i in range(n_bins):
        lo, hi = float(edges[i]), float(edges[i + 1])
        mask = (score_ben >= lo) & (score_ben <= hi if i == n_bins - 1 else score_ben < hi)
        cnt = int(np.sum(mask))
        bins.append({
            "bin_low": round(lo, 2),
            "bin_high": round(hi, 2),
            "count": cnt,
            "mean_benign_score": round(float(np.mean(score_ben[mask])), 5) if cnt else None,
            "empirical_benign_rate": round(float(np.mean(y_true_bin[mask])), 5) if cnt else None,
        })
    return bins


def compute_iqoth_metrics(iq_rows: List[Dict[str, Any]], level: str = "slice") -> Dict[str, Any]:
    """Computes 3-class head_iqoth metrics at slice level or patient level (mean score per patient)."""
    if level == "patient":
        by_p: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for r in iq_rows:
            by_p[r["group"]].append(r)
        ys, scores_list, groups = [], [], []
        for g in sorted(by_p.keys()):
            items = by_p[g]
            y_vals = {it["iq_y"] for it in items}
            assert len(y_vals) == 1, f"Inconsistent labels in patient {g}: {y_vals}"
            ys.append(next(iter(y_vals)))
            scores_list.append(np.mean([it["p_iq"] for it in items], axis=0))
            groups.append(g)
        y = np.asarray(ys, dtype=np.int64)
        P = np.asarray(scores_list, dtype=np.float64)
    else:
        y = np.asarray([r["iq_y"] for r in iq_rows], dtype=np.int64)
        P = np.asarray([r["p_iq"] for r in iq_rows], dtype=np.float64)
        groups = [r["group"] for r in iq_rows]

    pred = np.argmax(P, axis=1)
    cm = confusion_matrix(y, pred, labels=[0, 1, 2]).tolist()
    prec, rec, f1, sup = precision_recall_fscore_support(y, pred, labels=[0, 1, 2], zero_division=0)
    macro_f1 = float(f1_score(y, pred, average="macro", zero_division=0))

    y_ben = (y == 1).astype(np.int64)
    ben_auc = float(roc_auc_score(y_ben, P[:, 1])) if len(np.unique(y_ben)) == 2 else None

    # Patient-level cluster bootstrap CI for benign OvR AUC (only meaningful if enough benign patients)
    ben_patients = len({r["group"] for r in iq_rows if r["iq_y"] == 1})
    ci_note = (
        f"Only {ben_patients} benign patient(s) in this split; patient-level cluster-bootstrap CIs "
        "for benign metrics are not reliable and raw counts are reported instead."
        if ben_patients < 5
        else f"Cluster bootstrap (B=1000) resampled by patient across {ben_patients} benign patients."
    )
    auc_ci = None
    if level == "slice" and ben_patients >= 2 and ben_auc is not None:
        by_g: Dict[str, List[int]] = defaultdict(list)
        for i, g in enumerate(groups):
            by_g[g].append(i)
        g_arrs = [np.asarray(by_g[k], dtype=np.int64) for k in sorted(by_g.keys())]
        rng = np.random.default_rng(SEED)
        boots = []
        for _ in range(1000):
            pick = rng.integers(0, len(g_arrs), size=len(g_arrs))
            idx = np.concatenate([g_arrs[p] for p in pick])
            yb = y_ben[idx]
            if len(np.unique(yb)) == 2:
                boots.append(float(roc_auc_score(yb, P[idx, 1])))
        if boots:
            auc_ci = {
                "ci95_low": round(float(np.percentile(boots, 2.5)), 4),
                "ci95_high": round(float(np.percentile(boots, 97.5)), 4),
                "valid_resamples": len(boots),
                "warning": "Unreliable with <5 benign patients; interpret raw counts first." if ben_patients < 5 else None,
            }

    return {
        "level": level,
        "n_units": int(len(y)),
        "n_patients": int(len(set(groups))),
        "benign_patients": ben_patients,
        "class_counts": {IQ_CLASSES[i]: int(sup[i]) for i in range(3)},
        "confusion_matrix_labels": IQ_CLASSES,
        "confusion_matrix": cm,
        "per_class": {
            IQ_CLASSES[i]: {
                "precision": round(float(prec[i]), 4),
                "recall": round(float(rec[i]), 4),
                "f1": round(float(f1[i]), 4),
                "support": int(sup[i]),
            }
            for i in range(3)
        },
        "macro_f1": round(macro_f1, 4),
        "benign_ovr_auc": round(ben_auc, 4) if ben_auc is not None else None,
        "benign_ovr_auc_cluster_ci": auc_ci,
        "ci_note": ci_note,
        "benign_reliability_bins": benign_reliability_bins(y_ben, P[:, 1], n_bins=10) if level == "slice" else None,
    }


def eval_dangerous_and_domain_rates(rows: List[Dict[str, Any]], thr: float) -> Dict[str, Any]:
    iq = [r for r in rows if r["source"] == "iqoth"]
    ch = [r for r in rows if r["source"] == "chest_ct"]

    def _rate(sub):
        if not sub:
            return {"flagged": 0, "total": 0, "rate": None}
        fl = sum(1 for r in sub if flag_pred(np.asarray(r["p_iq"]), thr))
        return {"flagged": int(fl), "total": int(len(sub)), "rate": round(fl / float(len(sub)), 5)}

    iq_n = [r for r in iq if r["iq_y"] == 0]
    iq_b = [r for r in iq if r["iq_y"] == 1]
    iq_m = [r for r in iq if r["iq_y"] == 2]
    ch_n = [r for r in ch if r["binary_y"] == 0]
    ch_c = [r for r in ch if r["binary_y"] == 1]

    # Patient-level dangerous error counts on IQ-OTH
    def _pat_flagged(sub):
        by_p = defaultdict(list)
        for r in sub:
            by_p[r["group"]].append(r["p_iq"])
        fl = sum(1 for g, lst in by_p.items() if flag_pred(np.mean(lst, axis=0), thr))
        return {"flagged_patients": int(fl), "total_patients": int(len(by_p))}

    return {
        "threshold": round(thr, 4),
        "iqoth_benign_recall_slices": _rate(iq_b),
        "iqoth_benign_recall_patients": _pat_flagged(iq_b),
        "iqoth_malignant_flagged_benign_slices": _rate(iq_m),
        "iqoth_malignant_flagged_benign_patients": _pat_flagged(iq_m),
        "iqoth_normal_flagged_benign_slices": _rate(iq_n),
        "iqoth_normal_flagged_benign_patients": _pat_flagged(iq_n),
        "chest_ct_all_flagged_benign": _rate(ch),
        "chest_ct_normal_flagged_benign": _rate(ch_n),
        "chest_ct_cancer_flagged_benign": _rate(ch_c),
    }


def select_threshold_on_val(val_rows: List[Dict[str, Any]]) -> Tuple[float, List[Dict[str, Any]]]:
    """
    Chooses benign flag threshold STRICTLY on VAL:
      1. Keep malignant -> benign flag rate <= 5% (or lowest achievable)
      2. Among feasible thresholds, maximize benign slice recall (tie-break: lower normal->benign, higher thr)
    """
    grid = [round(t, 2) for t in np.arange(0.35, 0.91, 0.05)]
    sweep = []
    best_feasible = None
    best_fallback = None
    for t in grid:
        m = eval_dangerous_and_domain_rates(val_rows, t)
        m2b = m["iqoth_malignant_flagged_benign_slices"]["rate"]
        n2b = m["iqoth_normal_flagged_benign_slices"]["rate"]
        brec = m["iqoth_benign_recall_slices"]["rate"]
        sweep.append({
            "threshold": t,
            "benign_recall": brec,
            "benign_flagged": m["iqoth_benign_recall_slices"]["flagged"],
            "malig_to_benign_rate": m2b,
            "malig_flagged": m["iqoth_malignant_flagged_benign_slices"]["flagged"],
            "normal_to_benign_rate": n2b,
            "normal_flagged": m["iqoth_normal_flagged_benign_slices"]["flagged"],
        })
        feasible = (m2b is not None and m2b <= 0.05)
        if feasible:
            key = (brec or 0.0, -(n2b or 0.0), t)
            if best_feasible is None or key > best_feasible[0]:
                best_feasible = (key, t)
        fb_key = (-(m2b or 1.0), brec or 0.0, -(n2b or 0.0), t)
        if best_fallback is None or fb_key > best_fallback[0]:
            best_fallback = (fb_key, t)

    chosen = best_feasible[1] if best_feasible is not None else best_fallback[1]
    return float(chosen), sweep


def audit_main_pipeline_on_benign(rows: List[Dict[str, Any]], thr: float) -> Dict[str, Any]:
    ben = [r for r in rows if r["source"] == "iqoth" and r["iq_y"] == 1]
    pred_counts = Counter(r["main_pred_class"] for r in ben)
    high_adeno = sum(1 for r in ben if r["main_pred_class"] == "Adenocarcinoma" and r["main_top_conf"] >= 0.80)
    high_any_mal = sum(1 for r in ben if "Normal" not in r["main_pred_class"] and r["main_top_conf"] >= 0.80)
    ag_counts = Counter()
    for r in ben:
        fl = flag_pred(np.asarray(r["p_iq"]), thr)
        ag = compute_agreement(fl, r["p_iq"], r["main_pred_class"], r["main_probs"], gatekeeper_passed=True)
        ag_counts[ag] += 1

    # Also compute agreement across ALL rows in split
    all_ag = Counter()
    for r in rows:
        fl = flag_pred(np.asarray(r["p_iq"]), thr)
        all_ag[compute_agreement(fl, r["p_iq"], r["main_pred_class"], r["main_probs"], gatekeeper_passed=True)] += 1

    return {
        "benign_slices": len(ben),
        "benign_patients": len({r["group"] for r in ben}),
        "main_4class_predictions": dict(pred_counts),
        "called_adeno_ge_80pct": int(high_adeno),
        "called_any_malignant_ge_80pct": int(high_any_mal),
        "agreement_on_benign_slices": dict(ag_counts),
        "agreement_on_all_split_slices": dict(all_ag),
    }


def apply_degradation(pil_gray: Image.Image, kind: str, severity: float) -> bytes:
    arr = np.array(pil_gray, dtype=np.float32)
    buf = io.BytesIO()
    if kind == "dimming":
        Image.fromarray(np.clip(arr * severity, 0, 255).astype(np.uint8)).save(buf, format="PNG")
    elif kind == "jpeg":
        pil_gray.save(buf, format="JPEG", quality=max(1, int(round(severity))))
    elif kind == "blur":
        out = arr.astype(np.uint8) if severity <= 0 else cv2.GaussianBlur(arr.astype(np.uint8), (0, 0), sigmaX=float(severity))
        Image.fromarray(out).save(buf, format="PNG")
    elif kind == "noise":
        rng = np.random.default_rng(777)
        Image.fromarray(np.clip(arr + rng.normal(0.0, float(severity), size=arr.shape), 0, 255).astype(np.uint8)).save(buf, format="PNG")
    elif kind == "white_padding":
        px = int(round(max(pil_gray.width, pil_gray.height) * severity))
        pad = Image.new("L", (pil_gray.width + 2 * px, pil_gray.height + 2 * px), 245)
        pad.paste(pil_gray, (px, px))
        pad.save(buf, format="PNG")
    else:
        raise ValueError(kind)
    return buf.getvalue()


def run_degradation_suite(engine: V2EnsembleEngine, test_rows: List[Dict[str, Any]], thr: float) -> Dict[str, Any]:
    # Include benign, normal, malignant IQ-OTH + chest_ct held-out slices
    buckets = [
        [r for r in test_rows if r["source"] == "iqoth" and r["iq_y"] == 1 and Path(r["path"]).exists()],
        [r for r in test_rows if r["source"] == "iqoth" and r["iq_y"] == 0 and Path(r["path"]).exists()],
        [r for r in test_rows if r["source"] == "iqoth" and r["iq_y"] == 2 and Path(r["path"]).exists()],
        [r for r in test_rows if r["source"] == "chest_ct" and Path(r["path"]).exists()],
    ]
    rng = np.random.default_rng(SEED + 31)
    chosen = []
    for pool in buckets:
        take = min(10, len(pool))
        for i in sorted(rng.choice(len(pool), size=take, replace=False).tolist()):
            chosen.append(pool[i])

    specs = {
        "dimming": [1.0, 0.70, 0.45, 0.25],
        "jpeg": [95, 40, 15, 5],
        "blur": [0.0, 1.5, 3.0, 5.0],
        "noise": [0.0, 15.0, 30.0, 50.0],
        "white_padding": [0.0, 0.12, 0.25, 0.40],
    }
    res: Dict[str, List[Dict[str, Any]]] = {}
    print(f"[Eval] Running benign degradation responsiveness on n={len(chosen)} TEST images...")
    for kind, levels in specs.items():
        res[kind] = []
        for sev in levels:
            n_ben_flagged_all = 0
            n_nonben_flagged = 0
            n_nonben_eval = 0
            n_ben_total_eval = 0
            n_ben_hit = 0
            n_rej = 0
            for r in chosen:
                pil = Image.open(r["path"]).convert("L")
                b = apply_degradation(pil, kind, sev)
                try:
                    validate_axial_ct_heuristics(b)
                    ok_ood, _ = engine.check_ood_dinov2(b)
                    if not ok_ood:
                        n_rej += 1
                        continue
                    out = engine.predict(b, use_tta=True)
                    sc = np.asarray(out["p_iq"], dtype=np.float64)
                    fl = flag_pred(sc, thr)
                    if fl:
                        n_ben_flagged_all += 1
                    if r["source"] == "iqoth" and r["iq_y"] == 1:
                        n_ben_total_eval += 1
                        if fl:
                            n_ben_hit += 1
                    else:
                        n_nonben_eval += 1
                        if fl:
                            n_nonben_flagged += 1
                except ScanValidationError:
                    n_rej += 1
            res[kind].append({
                "severity": sev,
                "n_images": len(chosen),
                "rejected": n_rej,
                "benign_flagged_overall": n_ben_flagged_all,
                "benign_flagged_rate_overall": round(n_ben_flagged_all / float(len(chosen)), 4),
                "benign_recall_on_benign_eval": round(n_ben_hit / float(n_ben_total_eval), 4) if n_ben_total_eval else None,
                "false_benign_rate_on_nonbenign_eval": round(n_nonben_flagged / float(n_nonben_eval), 4) if n_nonben_eval else None,
            })
        print(f"[Eval]   {kind:14s}: false_benign={ [x['false_benign_rate_on_nonbenign_eval'] for x in res[kind]] } | ben_rec={ [x['benign_recall_on_benign_eval'] for x in res[kind]] } | rej={ [x['rejected'] for x in res[kind]] }")
    return {"n_images": len(chosen), "degradations": res}


def plot_confusion_and_bars(test_slice_m: Dict[str, Any], test_pat_m: Dict[str, Any], rates_test: Dict[str, Any], out_path: Path):
    fig, axes = plt.subplots(1, 2, figsize=(10.2, 4.4), dpi=160)
    fig.patch.set_facecolor("#07111c")

    # Left: slice confusion matrix
    ax = axes[0]
    cm = np.asarray(test_slice_m["confusion_matrix"], dtype=np.int64)
    ax.imshow(cm, cmap="PuBuGn")
    ax.set_xticks(range(3))
    ax.set_yticks(range(3))
    ax.set_xticklabels(IQ_CLASSES, color="#cbd5e1", fontsize=8.5)
    ax.set_yticklabels(IQ_CLASSES, color="#cbd5e1", fontsize=8.5)
    ax.set_xlabel("Predicted (head_iqoth)", color="#cbd5e1", fontsize=9)
    ax.set_ylabel("True label (IQ-OTH TEST)", color="#cbd5e1", fontsize=9)
    ax.set_title(f"Slice-level CM (n={test_slice_m['n_units']}, {test_slice_m['benign_patients']} benign pts)", color="#e8f4f8", fontsize=10, fontweight="bold")
    for i in range(3):
        for j in range(3):
            ax.text(j, i, str(cm[i, j]), ha="center", va="center", color="#050d16" if cm[i, j] > cm.max() * 0.45 else "#e8f4f8", fontsize=11, fontweight="bold")

    # Right: dangerous & domain flag rates bar chart
    ax2 = axes[1]
    ax2.set_facecolor("#0a1826")
    labels = ["Benign\nrecall", "Normal\n→Benign", "Malignant\n→Benign", "chest_ct\n→Benign"]
    vals = [
        (rates_test["iqoth_benign_recall_slices"]["rate"] or 0) * 100,
        (rates_test["iqoth_normal_flagged_benign_slices"]["rate"] or 0) * 100,
        (rates_test["iqoth_malignant_flagged_benign_slices"]["rate"] or 0) * 100,
        (rates_test["chest_ct_all_flagged_benign"]["rate"] or 0) * 100,
    ]
    colors = ["#02ffe0", "#38bdf8", "#f59e0b", "#fb7185"]
    ax2.bar(labels, vals, color=colors, alpha=0.88)
    ax2.axhline(5.0, color="#fbbf24", linestyle="--", linewidth=1.2, label="5% gate ceiling")
    ax2.set_ylabel("% flagged benign", color="#cbd5e1", fontsize=9)
    ax2.set_ylim(0, max(105, max(vals) + 12))
    ax2.set_title(f"TEST Flag Rates at thr={rates_test['threshold']:.2f} (pat AUC={test_pat_m['benign_ovr_auc']})", color="#e8f4f8", fontsize=10, fontweight="bold")
    ax2.grid(True, axis="y", color="#1e3a52", alpha=0.55)
    ax2.tick_params(colors="#94b8cc", labelsize=8)
    for sp in ax2.spines.values():
        sp.set_color("#1e3a52")
    ax2.legend(facecolor="#050d16", edgecolor="#1e3a52", labelcolor="#e8f4f8", fontsize=8)
    for i, v in enumerate(vals):
        ax2.text(i, v + 1.8, f"{v:.1f}%", ha="center", color="#e8f4f8", fontsize=8.5, fontweight="bold")

    fig.suptitle("head_iqoth Benign Check — Held-Out TEST Evaluation", color="#e8f4f8", fontsize=12, fontweight="bold")
    plt.tight_layout(rect=[0, 0.02, 1, 0.93])
    fig.savefig(str(out_path), facecolor=fig.get_facecolor())
    plt.close(fig)


def plot_main_pipeline_audit(audit_test: Dict[str, Any], out_path: Path):
    fig, ax = plt.subplots(figsize=(7.6, 4.2), dpi=150)
    fig.patch.set_facecolor("#07111c")
    ax.set_facecolor("#0a1826")
    labels = CLASSES
    vals = [audit_test["main_4class_predictions"].get(c, 0) for c in labels]
    colors = ["#f59e0b" if "Normal" not in c else "#02ffe0" for c in labels]
    ax.bar(labels, vals, color=colors, alpha=0.88)
    ax.set_title(f"What the MAIN 4-Class Pipeline Predicts on Held-Out Benign TEST Scans (n={audit_test['benign_slices']}, {audit_test['benign_patients']} pts)",
                 color="#e8f4f8", fontsize=10, fontweight="bold")
    ax.set_ylabel("Slice count", color="#cbd5e1", fontsize=9)
    ax.tick_params(colors="#94b8cc", labelsize=8)
    ax.grid(True, axis="y", color="#1e3a52", alpha=0.55)
    for sp in ax.spines.values():
        sp.set_color("#1e3a52")
    for i, v in enumerate(vals):
        ax.text(i, v + 0.3, str(v), ha="center", color="#e8f4f8", fontsize=9.5, fontweight="bold")
    plt.tight_layout()
    fig.savefig(str(out_path), facecolor=fig.get_facecolor())
    plt.close(fig)


def plot_degradation(deg: Dict[str, Any], out_path: Path):
    kinds = list(deg["degradations"].keys())
    fig, axes = plt.subplots(2, 3, figsize=(11.5, 6.2), dpi=150)
    fig.patch.set_facecolor("#07111c")
    for ax, kind in zip(axes.ravel(), kinds):
        ax.set_facecolor("#0a1826")
        rows = deg["degradations"][kind]
        xs = np.arange(len(rows))
        ax.plot(xs, [(r["false_benign_rate_on_nonbenign_eval"] or 0) * 100 for r in rows], marker="o", color="#f59e0b", linewidth=2.0, label="False benign (non-benign)")
        ax.plot(xs, [(r["benign_recall_on_benign_eval"] or 0) * 100 for r in rows], marker="s", color="#02ffe0", linewidth=2.0, label="Benign recall")
        ax.set_title(kind.replace("_", " ").title(), color="#e8f4f8", fontsize=10, fontweight="bold")
        ax.set_xticks(xs)
        ax.set_xticklabels([str(r["severity"]) for r in rows], color="#94b8cc", fontsize=8)
        ax.set_ylim(-3, 105)
        ax.set_ylabel("% of evaluated slices", color="#cbd5e1", fontsize=8)
        ax.grid(True, color="#1e3a52", alpha=0.55)
        ax.tick_params(axis="y", colors="#94b8cc")
        for sp in ax.spines.values():
            sp.set_color("#1e3a52")
    axes.ravel()[-1].axis("off")
    axes[0, 0].legend(facecolor="#050d16", edgecolor="#1e3a52", labelcolor="#e8f4f8", fontsize=7.5)
    fig.suptitle(f"Benign Check Degradation Responsiveness (n={deg['n_images']} held-out TEST slices)", color="#e8f4f8", fontsize=12, fontweight="bold")
    plt.tight_layout(rect=[0, 0.02, 1, 0.94])
    fig.savefig(str(out_path), facecolor=fig.get_facecolor())
    plt.close(fig)


def main():
    t0 = time.perf_counter()
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    FIGS_DIR.mkdir(parents=True, exist_ok=True)
    PUBLIC_JSON.parent.mkdir(parents=True, exist_ok=True)

    all_recs = json.loads(SPLITS_JSON.read_text(encoding="utf-8"))
    val_recs = [r for r in all_recs if r["split"] == "val"]
    test_recs = [r for r in all_recs if r["split"] == "test"]
    train_recs = [r for r in all_recs if r["split"] == "train"]

    assert len({r["group"] for r in train_recs} & {r["group"] for r in val_recs}) == 0
    assert len({r["group"] for r in train_recs} & {r["group"] for r in test_recs}) == 0
    assert len({r["group"] for r in val_recs} & {r["group"] for r in test_recs}) == 0

    engine = V2EnsembleEngine(OUT_MODELS)
    cache_imgs = np.load(str(CACHE_NPY))

    if "--reuse-cache" in sys.argv and SIG_CACHE_PATH.exists():
        print(f"[Eval] Reusing cached outputs from {SIG_CACHE_PATH}")
        cached = json.loads(SIG_CACHE_PATH.read_text(encoding="utf-8"))
        val_rows, test_rows = cached["val"], cached["test"]
    else:
        print(f"[Eval] Extracting cached 5-view TTA head_iqoth + main outputs on VAL ({len(val_recs)}) & TEST ({len(test_recs)})...")
        val_rows = extract_split_outputs(engine, cache_imgs, val_recs)
        test_rows = extract_split_outputs(engine, cache_imgs, test_recs)
        SIG_CACHE_PATH.write_text(json.dumps({"val": val_rows, "test": test_rows}), encoding="utf-8")

    # Split counts
    def _cnt_ben(rows):
        b = [r for r in rows if r["source"] == "iqoth" and r["iq_y"] == 1]
        return len(b), len({r["group"] for r in b})

    val_b_s, val_b_p = _cnt_ben(val_rows)
    test_b_s, test_b_p = _cnt_ben(test_rows)
    train_b_s, train_b_p = _cnt_ben(train_recs)

    # Phase 3: Choose threshold strictly on VAL
    thr, val_sweep = select_threshold_on_val(val_rows)
    val_rates = eval_dangerous_and_domain_rates(val_rows, thr)
    test_rates = eval_dangerous_and_domain_rates(test_rows, thr)

    # Phase 2A: Slice-level & patient-level metrics on IQ-OTH
    val_iq = [r for r in val_rows if r["source"] == "iqoth"]
    test_iq = [r for r in test_rows if r["source"] == "iqoth"]
    val_slice_m = compute_iqoth_metrics(val_iq, "slice")
    val_pat_m = compute_iqoth_metrics(val_iq, "patient")
    test_slice_m = compute_iqoth_metrics(test_iq, "slice")
    test_pat_m = compute_iqoth_metrics(test_iq, "patient")

    # Phase 2D: Main pipeline audit on benign slices
    main_audit_val = audit_main_pipeline_on_benign(val_rows, thr)
    main_audit_test = audit_main_pipeline_on_benign(test_rows, thr)

    # Phase 3: 4-part evidence gate evaluated on TEST once
    gate = evaluate_evidence_gate(
        val_malig_to_benign_rate=val_rates["iqoth_malignant_flagged_benign_slices"]["rate"],
        test_malig_to_benign_rate=test_rates["iqoth_malignant_flagged_benign_slices"]["rate"],
        test_chest_ct_benign_rate=test_rates["chest_ct_all_flagged_benign"]["rate"],
        test_benign_ovr_auc=test_slice_m["benign_ovr_auc"],
        val_benign_patients=val_b_p,
        test_benign_patients=test_b_p,
    )

    # Phase 2E: Degradation responsiveness
    deg = run_degradation_suite(engine, test_rows, thr)

    # Save NEW benign_config.json (never touches calibration.json)
    cfg = {
        "version": CONFIG_VERSION,
        "created_at_utc": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()),
        "requested_mode": "auto",
        "resolved_mode": gate["auto_resolved_mode"],
        "threshold": round(thr, 4),
        "gate": gate,
        "evidence": {
            "benign_patients_validated": val_b_p + test_b_p,
            "benign_slices_validated": val_b_s + test_b_s,
            "train_benign_patients": train_b_p,
            "train_benign_slices": train_b_s,
            "val_benign_patients": val_b_p,
            "val_benign_slices": val_b_s,
            "test_benign_patients": test_b_p,
            "test_benign_slices": test_b_s,
            "hospital_count": 1,
            "source": "IQ-OTH/NCCD",
        },
        "weights_used": engine.calibration.get("weights", {}),
    }
    BENIGN_CFG_PATH.write_text(json.dumps(cfg, indent=2), encoding="utf-8")

    # Figures
    plot_confusion_and_bars(test_slice_m, test_pat_m, test_rates, FIGS_DIR / "benign_confusion_and_auc.png")
    plot_main_pipeline_audit(main_audit_test, FIGS_DIR / "benign_main_pipeline_audit.png")
    plot_degradation(deg, FIGS_DIR / "benign_degradation.png")

    report = {
        "generated_at_utc": cfg["created_at_utc"],
        "config_version": CONFIG_VERSION,
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
        "split_sizes": cfg["evidence"],
        "threshold_selection_val": {
            "chosen_threshold": round(thr, 4),
            "val_sweep": val_sweep,
        },
        "gate": gate,
        "metrics_val": {
            "slice_level": val_slice_m,
            "patient_level": val_pat_m,
            "rates": val_rates,
            "main_pipeline_on_benign": main_audit_val,
        },
        "metrics_test": {
            "slice_level": test_slice_m,
            "patient_level": test_pat_m,
            "rates": test_rates,
            "main_pipeline_on_benign": main_audit_test,
        },
        "degradation_responsiveness": deg,
        "figures": [
            "reports/figures/benign_confusion_and_auc.png",
            "reports/figures/benign_main_pipeline_audit.png",
            "reports/figures/benign_degradation.png",
        ],
    }
    OUT_JSON.write_text(json.dumps(report, indent=2), encoding="utf-8")

    public = {
        "generated_at_utc": cfg["created_at_utc"],
        "config_version": CONFIG_VERSION,
        "evidence": cfg["evidence"],
        "threshold": round(thr, 4),
        "gate": gate,
        "test_slice": {
            "n_units": test_slice_m["n_units"],
            "n_patients": test_slice_m["n_patients"],
            "benign_patients": test_slice_m["benign_patients"],
            "class_counts": test_slice_m["class_counts"],
            "per_class": test_slice_m["per_class"],
            "macro_f1": test_slice_m["macro_f1"],
            "benign_ovr_auc": test_slice_m["benign_ovr_auc"],
        },
        "test_rates": test_rates,
        "val_rates": val_rates,
        "main_pipeline_on_benign_test": main_audit_test,
    }
    PUBLIC_JSON.write_text(json.dumps(public, indent=2), encoding="utf-8")

    print(f"\n[Eval] DONE in {report['elapsed_seconds']}s | chosen_thr={thr:.2f}")
    print(f"[Eval] GATE passed={gate['passed']} -> auto resolved to '{gate['auto_resolved_mode']}'")
    for fc in gate["failed_conditions"]:
        print(f"  FAILED: {fc}")
    print(f"[Eval] TEST benign OvR AUC (slice)={test_slice_m['benign_ovr_auc']} (pat)={test_pat_m['benign_ovr_auc']}")
    print(f"[Eval] TEST benign recall={test_rates['iqoth_benign_recall_slices']} | malig->ben={test_rates['iqoth_malignant_flagged_benign_slices']} | norm->ben={test_rates['iqoth_normal_flagged_benign_slices']} | chest_ct->ben={test_rates['chest_ct_all_flagged_benign']}")
    print(f"[Eval] Main 4-class on TEST benign: {main_audit_test['main_4class_predictions']}")


if __name__ == "__main__":
    main()
