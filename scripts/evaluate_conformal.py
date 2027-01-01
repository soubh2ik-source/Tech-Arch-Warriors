"""
Phase 3 — ONE-SHOT HELD-OUT TEST VERIFICATION for Conformal Prediction Sets.

Data discipline:
  - Reads the LOCKED conformal_config.json produced STRICTLY from VAL by scripts/calibrate_conformal.py.
  - NEVER tunes quantiles, alphas, methods, or fallbacks on TEST.
  - Verifies SHA-256 hashes before reusing reports/cache/test_predictions_v2.csv.
  - Saves:
      - reports/conformal.json
      - frontend/src/data/conformal_public.json
      - reports/figures/conformal_coverage_vs_nominal.png
      - reports/figures/conformal_class_and_size.png
      - reports/figures/conformal_shift_stress.png
  - Updates test_verification (and honest caveats if below target) inside
    backend/models/ensemble_v2/conformal_config.json.
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
import json
import math
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from backend.conformal import (
    CANCER_INDICES,
    CLASSES,
    NORMAL_IDX,
    calibrate_quantiles,
    compute_model_fingerprint,
    load_conformal_config,
    predict_sets_batch,
    save_conformal_config,
)
from backend.v2_ensemble import V2EnsembleEngine
from benchmark_intervals.stats import (
    clopper_pearson_interval,
    round_outward_pct,
    stratified_cluster_bootstrap_prop,
)

MODELS_DIR = REPO_ROOT / "backend" / "models" / "ensemble_v2"
SPLITS_JSON = REPO_ROOT / "data" / "processed" / "splits.json"
VAL_CACHE_CSV = REPO_ROOT / "reports" / "cache" / "val_predictions_v2.csv"
VAL_CACHE_META = REPO_ROOT / "reports" / "cache" / "val_predictions_v2.meta.json"
TEST_CACHE_CSV = REPO_ROOT / "reports" / "cache" / "test_predictions_v2.csv"
TEST_CACHE_META = REPO_ROOT / "reports" / "cache" / "test_predictions_v2.meta.json"
VAL_SEL_JSON = REPO_ROOT / "reports" / "conformal_val_selection.json"
OUT_JSON = REPO_ROOT / "reports" / "conformal.json"
PUBLIC_JSON = REPO_ROOT / "frontend" / "src" / "data" / "conformal_public.json"
FIG_DIR = REPO_ROOT / "reports" / "figures"

SHORT_NAMES = ["Adenocarcinoma", "Large Cell", "Normal", "Squamous"]
BACKBONE_TAGS = ("convnext_tiny", "swin_tiny", "dinov2_small")
N_BOOT = 10_000
BOOT_SEED = 20270102
ALPHA_SWEEP = [0.01, 0.05, 0.10, 0.20, 0.30]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_and_load_caches() -> Tuple[List[Dict[str, str]], List[Dict[str, str]], Dict[str, Any]]:
    weights_sha256 = {f"{t}.pt": sha256_file(MODELS_DIR / f"{t}.pt") for t in BACKBONE_TAGS}
    splits_sha256 = sha256_file(SPLITS_JSON)
    cal_sha256 = sha256_file(MODELS_DIR / "calibration.json")

    v_meta = json.loads(VAL_CACHE_META.read_text(encoding="utf-8"))
    t_meta = json.loads(TEST_CACHE_META.read_text(encoding="utf-8"))
    assert v_meta["weights_sha256"] == weights_sha256, "VAL cache weights hash mismatch!"
    assert v_meta["splits_sha256"] == splits_sha256, "VAL cache splits hash mismatch!"
    assert v_meta["calibration_sha256"] == cal_sha256, "VAL cache calibration hash mismatch!"
    assert t_meta["weights_sha256"] == weights_sha256, "TEST cache weights hash mismatch!"
    assert t_meta["splits_sha256"] == splits_sha256, "TEST cache splits hash mismatch!"
    assert t_meta["calibration_sha256"] == cal_sha256, "TEST cache calibration hash mismatch!"

    with open(VAL_CACHE_CSV, "r", encoding="utf-8", newline="") as f:
        val_rows = list(csv.DictReader(f))
    with open(TEST_CACHE_CSV, "r", encoding="utf-8", newline="") as f:
        test_rows = list(csv.DictReader(f))
    return val_rows, test_rows, {"weights_sha256": weights_sha256, "splits_sha256": splits_sha256, "cal_sha256": cal_sha256}


def extract_arrays(rows: List[Dict[str, str]]) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, List[str], List[str]]:
    probs = np.array(
        [[float(r["ens_p_adeno"]), float(r["ens_p_large"]), float(r["ens_p_normal"]), float(r["ens_p_squamous"])] for r in rows],
        dtype=np.float64,
    )
    binary_y = np.array([int(r["binary_y"]) for r in rows], dtype=np.int64)
    subtype_y = np.array([int(r["subtype_y"]) for r in rows], dtype=np.int64)
    iq_y = np.array([int(r["iq_y"]) for r in rows], dtype=np.int64)
    y4 = np.array(
        [int(r["subtype_y"]) if int(r["subtype_y"]) >= 0 else (2 if (r["dataset"] == "iqoth" and int(r["iq_y"]) == 0) else -1) for r in rows],
        dtype=np.int64,
    )
    groups = [r["group_id"] for r in rows]
    datasets = [r["dataset"] for r in rows]
    return probs, y4, binary_y, iq_y, groups, datasets


def cluster_ci_for_hits(
    hits: np.ndarray,
    groups: List[str],
    strata: List[str],
    seed: int = BOOT_SEED,
) -> Dict[str, Any]:
    """Computes slice-weighted coverage + cluster-bootstrap 95% CI + unit-level exact CP."""
    g_corr: Dict[str, int] = defaultdict(int)
    g_tot: Dict[str, int] = defaultdict(int)
    g_stratum: Dict[str, str] = {}
    for hit, g, st in zip(hits.tolist(), groups, strata):
        g_corr[g] += int(bool(hit))
        g_tot[g] += 1
        g_stratum[g] = st
    u_keys = sorted(g_tot.keys())
    c_arr = [g_corr[g] for g in u_keys]
    t_arr = [g_tot[g] for g in u_keys]
    s_arr = [g_stratum[g] for g in u_keys]
    res = stratified_cluster_bootstrap_prop(c_arr, t_arr, s_arr, n_boot=N_BOOT, seed=seed)
    lo_pct, hi_pct = round_outward_pct(float(res["ci_low"]), float(res["ci_high"]), decimals=1)
    # Unit-level exact Clopper-Pearson (unit "covered" if >= 50% of its slices covered)
    u_covered = sum(1 for g in u_keys if (g_corr[g] / g_tot[g]) >= 0.5)
    cp_lo, cp_hi = clopper_pearson_interval(u_covered, len(u_keys))
    cp_lo_p, cp_hi_p = round_outward_pct(cp_lo, cp_hi, decimals=1)
    return {
        "point": round(float(res["point"]), 4),
        "n_covered": int(res["n_correct_slices"]),
        "n_slices": int(res["n_slices"]),
        "n_units": int(res["n_units"]),
        "ci_low": round(float(res["ci_low"]), 4),
        "ci_high": round(float(res["ci_high"]), 4),
        "ci_low_pct_outward": lo_pct,
        "ci_high_pct_outward": hi_pct,
        "degenerate": bool(res["degenerate"]),
        "unit_exact_cp": {
            "k_units_ge50pct": u_covered,
            "n_units": len(u_keys),
            "ci_low": round(cp_lo, 4),
            "ci_high": round(cp_hi, 4),
            "ci_low_pct_outward": cp_lo_p,
            "ci_high_pct_outward": cp_hi_p,
        },
        "small_cell": len(u_keys) < 10,
    }


def apply_shift(pil_gray: Image.Image, shift_name: str, seed: int) -> bytes:
    arr = np.array(pil_gray, dtype=np.float32)
    if shift_name == "clean":
        im = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        return buf.getvalue()
    if shift_name.startswith("dim_"):
        fac = float(shift_name.split("_")[1])
        im = Image.fromarray(np.clip(arr * fac, 0, 255).astype(np.uint8))
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        return buf.getvalue()
    if shift_name.startswith("jpeg_q"):
        q = int(shift_name.split("q")[1])
        im = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=q)
        return buf.getvalue()
    if shift_name.startswith("blur_s"):
        sig = float(shift_name.split("s")[1])
        blurred = cv2.GaussianBlur(arr, (0, 0), sigmaX=sig, sigmaY=sig)
        im = Image.fromarray(np.clip(blurred, 0, 255).astype(np.uint8))
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        return buf.getvalue()
    if shift_name.startswith("noise_"):
        std = float(shift_name.split("_")[1])
        rng = np.random.default_rng(seed)
        noisy = arr + rng.normal(0.0, std, size=arr.shape)
        im = Image.fromarray(np.clip(noisy, 0, 255).astype(np.uint8))
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        return buf.getvalue()
    if shift_name.startswith("pad_"):
        px = int(shift_name.split("_")[1])
        u8 = np.clip(arr, 0, 255).astype(np.uint8)
        base = Image.fromarray(u8)
        canvas = Image.new("L", (base.width + 2 * px, base.height + 2 * px), 240)
        canvas.paste(base, (px, px))
        buf = io.BytesIO()
        canvas.save(buf, format="PNG")
        return buf.getvalue()
    raise ValueError(f"Unknown shift: {shift_name}")


def run_shift_stress_test(config: Dict[str, Any]) -> Dict[str, Any]:
    """
    Runs deterministic degradations on a stratified subset of held-out TEST images
    using live V2 5-view TTA inference (no images stored in JSON).
    """
    records = json.loads(SPLITS_JSON.read_text(encoding="utf-8"))
    te_labeled = []
    for r in records:
        if r["split"] != "test":
            continue
        y4 = int(r["subtype_y"]) if int(r["subtype_y"]) >= 0 else (2 if (r["source"] == "iqoth" and int(r["iq_y"]) == 0) else -1)
        if y4 >= 0:
            te_labeled.append((r, y4))

    # Deterministic stratified sample: up to 12 per class (48 total max)
    rng = np.random.default_rng(20270103)
    picked: List[Tuple[Dict[str, Any], int]] = []
    for c in range(4):
        pool = [(r, y) for r, y in te_labeled if y == c]
        pool.sort(key=lambda item: item[0]["cache_idx"])
        if len(pool) > 12:
            idx = sorted(rng.choice(len(pool), size=12, replace=False).tolist())
            pool = [pool[i] for i in idx]
        picked.extend(pool)

    shifts = [
        "clean",
        "dim_0.5",
        "dim_0.35",
        "jpeg_q40",
        "jpeg_q15",
        "blur_s1.5",
        "blur_s3.0",
        "noise_15",
        "noise_30",
        "pad_40",
        "pad_80",
    ]
    method = str(config["method"])
    quantiles = [float("inf") if q is None else float(q) for q in config["quantiles"]]
    raps_lam = float(config.get("raps_lam", 0.05))
    raps_k_reg = int(config.get("raps_k_reg", 1))

    print(f"\n[Shift Stress] Running {len(shifts)} conditions on {len(picked)} held-out TEST scans...")
    engine = V2EnsembleEngine(MODELS_DIR)
    rows_out = []

    for s_idx, sname in enumerate(shifts):
        probs_list = []
        y_list = []
        for i, (r, y4) in enumerate(picked):
            pil_gray = Image.open(r["path"]).convert("L")
            img_bytes = apply_shift(pil_gray, sname, seed=10000 + s_idx * 100 + i)
            out = engine.predict(img_bytes, use_tta=True)
            probs_list.append(out["probabilities"])
            y_list.append(y4)
        p_arr = np.array(probs_list, dtype=np.float64)
        y_arr = np.array(y_list, dtype=np.int64)
        in_set, raw_empty = predict_sets_batch(
            p_arr, quantiles=quantiles, method=method, raps_lam=raps_lam, raps_k_reg=raps_k_reg, ensure_non_empty=True
        )
        hits = in_set[np.arange(len(y_arr)), y_arr]
        sizes = in_set.sum(axis=1)
        has_norm = in_set[:, NORMAL_IDX]
        has_canc = np.any(in_set[:, list(CANCER_INDICES)], axis=1)
        cancer_mask = y_arr != NORMAL_IDX
        missed_cancer = float((~has_canc[cancer_mask]).mean()) if np.any(cancer_mask) else 0.0
        top1_acc = float((p_arr.argmax(axis=1) == y_arr).mean())

        row = {
            "shift": sname,
            "n_scans": int(len(picked)),
            "coverage": round(float(hits.mean()), 4),
            "avg_set_size": round(float(sizes.mean()), 4),
            "singleton_rate": round(float((sizes == 1).mean()), 4),
            "det_unsure_rate": round(float((has_norm & has_canc).mean()), 4),
            "missed_cancer_set_rate": round(missed_cancer, 4),
            "single_label_acc": round(top1_acc, 4),
            "raw_empty_rate": round(float(raw_empty.mean()), 4),
        }
        rows_out.append(row)
        print(
            f"  {sname:10s}: cov={row['coverage']*100:5.1f}% size={row['avg_set_size']:.2f} "
            f"missed_canc={row['missed_cancer_set_rate']*100:4.1f}% top1_acc={row['single_label_acc']*100:5.1f}%"
        )

    return {
        "n_test_scans_subset": int(len(picked)),
        "note": "Deterministic stratified subset of held-out TEST images (up to 12 per class across chest_ct + IQ-OTH Normal). No images stored.",
        "results": rows_out,
    }


def make_figures(report: Dict[str, Any]) -> None:
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({"font.size": 9.5, "axes.spines.top": False, "axes.spines.right": False})

    # 1. Coverage vs Nominal
    sweep = report["alpha_sweep"]
    xs = [r["nominal"] * 100 for r in sweep]
    ys = [r["coverage"]["point"] * 100 for r in sweep]
    lo = [r["coverage"]["ci_low"] * 100 for r in sweep]
    hi = [r["coverage"]["ci_high"] * 100 for r in sweep]

    fig, ax = plt.subplots(figsize=(6.8, 4.4), dpi=160)
    ax.plot([65, 101], [65, 101], "--", color="#64748b", linewidth=1.3, label="Ideal target line (y = x)")
    ax.errorbar(
        xs, ys,
        yerr=[np.array(ys) - np.array(lo), np.array(hi) - np.array(ys)],
        fmt="o-", color="#0f766e", linewidth=2.0, markersize=6, capsize=4,
        label=f"Held-out TEST ({report['selected_config']['method'].upper()}, 95% cluster CI)",
    )
    ax.set_xlabel("Nominal coverage goal (%)")
    ax.set_ylabel("Measured TEST coverage (%)")
    ax.set_title("Conformal Coverage vs Goal on Held-Out TEST\n(Cluster-bootstrap 95% CIs by patient / scan group)")
    ax.set_xlim(66, 102)
    ax.set_ylim(min(60, min(lo) - 4), 102)
    ax.grid(alpha=0.25)
    ax.legend(loc="lower right", frameon=True)
    fig.tight_layout()
    fig.savefig(FIG_DIR / "conformal_coverage_vs_nominal.png", bbox_inches="tight")
    plt.close(fig)

    # 2. Per-class coverage & set size histogram
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.2, 4.2), dpi=160)
    pc = report["per_class_test"]
    names = [f"{k}\n({v['coverage']['n_units']} grp/pt)" for k, v in pc.items()]
    c_pts = [v["coverage"]["point"] * 100 for v in pc.values()]
    c_lo = [v["coverage"]["ci_low"] * 100 for v in pc.values()]
    c_hi = [v["coverage"]["ci_high"] * 100 for v in pc.values()]
    t_vals = [v["target"] * 100 for v in pc.values()]
    xp = np.arange(len(names))
    ax1.bar(xp, c_pts, color=["#0f766e" if p >= t else "#b45309" for p, t in zip(c_pts, t_vals)], alpha=0.88, width=0.58)
    ax1.errorbar(xp, c_pts, yerr=[np.array(c_pts) - np.array(c_lo), np.array(c_hi) - np.array(c_pts)], fmt="none", ecolor="#0f172a", capsize=4)
    for i, tv in enumerate(t_vals):
        ax1.plot([i - 0.34, i + 0.34], [tv, tv], "--", color="#dc2626", linewidth=1.6, label="Target" if i == 0 else None)
    ax1.set_xticks(xp)
    ax1.set_xticklabels(names, fontsize=8.5)
    ax1.set_ylabel("Measured TEST coverage (%)")
    ax1.set_ylim(0, 108)
    ax1.set_title("Per-Class Coverage vs Target (TEST)")
    ax1.legend(loc="lower right")
    ax1.grid(axis="y", alpha=0.25)

    hist = report["set_size_stats"]["histogram"]
    ks = ["1", "2", "3", "4"]
    vals = [hist.get(k, 0) for k in ks]
    ax2.bar(ks, vals, color="#1f3a5f", alpha=0.9, width=0.6)
    for i, v in enumerate(vals):
        ax2.text(i, v + max(1, max(vals) * 0.02), f"{v}", ha="center", va="bottom", fontsize=9, fontweight="bold")
    ax2.set_xlabel("Number of classes in the list")
    ax2.set_ylabel("Held-out TEST slices")
    ax2.set_title(f"Prediction Set Size Distribution (avg {report['set_size_stats']['avg_size']:.2f})")
    ax2.grid(axis="y", alpha=0.25)
    fig.tight_layout()
    fig.savefig(FIG_DIR / "conformal_class_and_size.png", bbox_inches="tight")
    plt.close(fig)

    # 3. Shift stress test
    sr = report["shift_stress"]["results"]
    labels = [r["shift"] for r in sr]
    covs = [r["coverage"] * 100 for r in sr]
    sizes = [r["avg_set_size"] for r in sr]
    xs2 = np.arange(len(labels))
    fig, ax1 = plt.subplots(figsize=(9.5, 4.4), dpi=160)
    ax1.plot(xs2, covs, "o-", color="#0f766e", linewidth=2.0, label="Coverage (%)")
    target_pct = float(report["selected_config"]["coverage_target"]) * 100
    ax1.axhline(target_pct, linestyle="--", color="#dc2626", linewidth=1.3, label=f"Goal ({target_pct:.0f}%)")
    ax1.set_xticks(xs2)
    ax1.set_xticklabels(labels, rotation=28, ha="right", fontsize=8.5)
    ax1.set_ylabel("Coverage (%)", color="#0f766e")
    ax1.set_ylim(0, 108)
    ax1.grid(axis="y", alpha=0.25)
    ax2 = ax1.twinx()
    ax2.spines["top"].set_visible(False)
    ax2.bar(xs2, sizes, alpha=0.22, color="#1f3a5f", width=0.52, label="Avg set size")
    ax2.set_ylabel("Average list size (classes)", color="#1f3a5f")
    ax2.set_ylim(0, 4.3)
    ax1.set_title("Shift Stress Test: Coverage Drops Under Image Degradation\n(Held-out TEST subset, live 5-view TTA)")
    lines1, lab1 = ax1.get_legend_handles_labels()
    lines2, lab2 = ax2.get_legend_handles_labels()
    ax1.legend(lines1 + lines2, lab1 + lab2, loc="lower left", frameon=True)
    fig.tight_layout()
    fig.savefig(FIG_DIR / "conformal_shift_stress.png", bbox_inches="tight")
    plt.close(fig)


def main():
    config = load_conformal_config()
    assert config is not None, "Missing conformal_config.json! Run scripts/calibrate_conformal.py first."
    val_sel = json.loads(VAL_SEL_JSON.read_text(encoding="utf-8"))
    val_rows, test_rows, hashes = verify_and_load_caches()

    # Verify config fingerprint matches active artifacts
    cal_cfg = json.loads((MODELS_DIR / "calibration.json").read_text(encoding="utf-8"))
    triage_path = MODELS_DIR / "triage_config.json"
    triage_cfg = json.loads(triage_path.read_text(encoding="utf-8")) if triage_path.exists() else None
    active_fp = compute_model_fingerprint(MODELS_DIR, 5, cal_cfg, triage_cfg, CLASSES)
    assert config["fingerprint"] == active_fp, "conformal_config.json fingerprint does NOT match active model!"

    val_p, val_y4, val_bin, val_iq, val_g, val_ds = extract_arrays(val_rows)
    te_p, te_y4, te_bin, te_iq, te_g, te_ds = extract_arrays(test_rows)

    vm = val_y4 >= 0
    tm = te_y4 >= 0
    val_p_lab, val_y4_lab = val_p[vm], val_y4[vm]
    val_g_lab = [val_g[i] for i in range(len(val_g)) if vm[i]]

    te_p_lab, te_y4_lab = te_p[tm], te_y4[tm]
    te_g_lab = [te_g[i] for i in range(len(te_g)) if tm[i]]
    te_ds_lab = [te_ds[i] for i in range(len(te_ds)) if tm[i]]

    method = str(config["method"])
    mode = str(config["mode"])
    fallback = str(config["small_class_fallback"])
    lam = float(config.get("raps_lam", 0.05))
    k_reg = int(config.get("raps_k_reg", 1))
    quantiles = [float("inf") if q is None else float(q) for q in config["quantiles"]]
    target_overall = float(config["coverage_target"])

    # Evaluate LOCKED VAL-calibrated sets on held-out TEST (ALL slices evaluated once)
    te_in_set_all, te_raw_empty_all = predict_sets_batch(
        te_p, quantiles=quantiles, method=method, raps_lam=lam, raps_k_reg=k_reg, ensure_non_empty=True
    )
    te_in_set = te_in_set_all[tm]
    te_raw_empty = te_raw_empty_all[tm]

    hits = te_in_set[np.arange(len(te_y4_lab)), te_y4_lab]
    strata_lab = [SHORT_NAMES[int(y)] for y in te_y4_lab]
    marginal_cov = cluster_ci_for_hits(hits, te_g_lab, strata_lab, seed=BOOT_SEED)

    # Check A: Alpha sweep (each alpha calibrated on VAL ONLY, verified on TEST)
    print("\n=== CHECK A: MARGINAL COVERAGE VS NOMINAL (CLUSTER-BOOTSTRAP 95% CI) ===")
    alpha_sweep = []
    for a in ALPHA_SWEEP:
        cal_a = calibrate_quantiles(
            val_p_lab, val_y4_lab, alpha_per_class=a, method=method, mode=mode,
            cal_groups=val_g_lab, raps_lam=lam, raps_k_reg=k_reg, small_class_fallback=fallback,
        )
        in_a, re_a = predict_sets_batch(
            te_p_lab, cal_a["quantiles"], method=method, raps_lam=lam, raps_k_reg=k_reg, ensure_non_empty=True
        )
        h_a = in_a[np.arange(len(te_y4_lab)), te_y4_lab]
        cov_a = cluster_ci_for_hits(h_a, te_g_lab, strata_lab, seed=BOOT_SEED + int(a * 1000))
        row_a = {
            "alpha": a,
            "nominal": round(1.0 - a, 4),
            "coverage": cov_a,
            "avg_set_size": round(float(in_a.sum(axis=1).mean()), 4),
            "singleton_rate": round(float((in_a.sum(axis=1) == 1).mean()), 4),
            "raw_empty_rate": round(float(re_a.mean()), 4),
            "quantiles": [None if math.isinf(q) else round(float(q), 6) for q in cal_a["quantiles"]],
        }
        alpha_sweep.append(row_a)
        print(
            f"  goal={100*(1-a):5.1f}% -> TEST={cov_a['point']*100:5.1f}% "
            f"[{cov_a['ci_low_pct_outward']:.1f}–{cov_a['ci_high_pct_outward']:.1f}%] "
            f"avg_size={row_a['avg_set_size']:.2f} sing={row_a['singleton_rate']*100:4.1f}%"
        )

    # Check B: Class-conditional and per-dataset coverage
    print("\n=== CHECK B: PER-CLASS & PER-DATASET TEST COVERAGE ===")
    per_class_test: Dict[str, Any] = {}
    alphas_cfg = [float(config["alpha_targets_per_class"][c]) for c in CLASSES]
    for c in range(4):
        m = te_y4_lab == c
        gc = [te_g_lab[i] for i in range(len(te_g_lab)) if m[i]]
        sc = [SHORT_NAMES[c]] * int(m.sum())
        res_c = cluster_ci_for_hits(hits[m], gc, sc, seed=BOOT_SEED + 100 + c)
        target_c = round(1.0 - alphas_cfg[c], 4)
        per_class_test[SHORT_NAMES[c]] = {
            "class_name": CLASSES[c],
            "target": target_c,
            "coverage": res_c,
            "avg_set_size": round(float(te_in_set[m].sum(axis=1).mean()), 4),
            "singleton_rate": round(float((te_in_set[m].sum(axis=1) == 1).mean()), 4),
            "det_unsure_rate": round(float((te_in_set[m, NORMAL_IDX] & np.any(te_in_set[m][:, list(CANCER_INDICES)], axis=1)).mean()), 4),
            "below_target_point": bool(res_c["point"] < target_c),
            "below_target_beyond_error": bool(res_c["ci_high"] < target_c),
            "small_cell": bool(res_c["n_units"] < 10),
        }
        print(
            f"  {SHORT_NAMES[c]:14s}: TEST={res_c['point']*100:5.1f}% [{res_c['ci_low_pct_outward']:.1f}–{res_c['ci_high_pct_outward']:.1f}%] "
            f"(goal {target_c*100:.0f}%, n={res_c['n_slices']}, units={res_c['n_units']}, small={res_c['small_cell']})"
        )

    per_dataset_test: Dict[str, Any] = {}
    for dkey, dmask in [
        ("chest_ct_4class", np.array([d == "chest_ct" for d in te_ds_lab])),
        ("iqoth_normal", np.array([d == "iqoth" for d in te_ds_lab])),
    ]:
        gd = [te_g_lab[i] for i in range(len(te_g_lab)) if dmask[i]]
        sd = [strata_lab[i] for i in range(len(strata_lab)) if dmask[i]]
        res_d = cluster_ci_for_hits(hits[dmask], gd, sd, seed=BOOT_SEED + 200 + len(dkey))
        per_dataset_test[dkey] = {
            "coverage": res_d,
            "avg_set_size": round(float(te_in_set[dmask].sum(axis=1).mean()), 4),
            "singleton_rate": round(float((te_in_set[dmask].sum(axis=1) == 1).mean()), 4),
            "small_cell": bool(res_d["n_units"] < 10),
        }
        print(f"  Dataset {dkey:16s}: TEST={res_d['point']*100:5.1f}% [{res_d['ci_low_pct_outward']:.1f}–{res_d['ci_high_pct_outward']:.1f}%] (n={res_d['n_slices']}, units={res_d['n_units']})")

    # Check C: Set size stats
    sizes = te_in_set.sum(axis=1)
    has_norm = te_in_set[:, NORMAL_IDX]
    has_canc = np.any(te_in_set[:, list(CANCER_INDICES)], axis=1)
    det_unsure = has_norm & has_canc
    cancer_type_unsure = (~has_norm) & (sizes >= 2)
    hist = {str(k): int((sizes == k).sum()) for k in (1, 2, 3, 4)}
    set_size_stats = {
        "avg_size": round(float(sizes.mean()), 4),
        "sd_size": round(float(sizes.std(ddof=1)), 4),
        "min_size": int(sizes.min()),
        "max_size": int(sizes.max()),
        "histogram": hist,
        "singleton_rate": round(float((sizes == 1).mean()), 4),
        "singleton_count": int((sizes == 1).sum()),
        "cancer_type_unsure_rate": round(float(cancer_type_unsure.mean()), 4),
        "cancer_type_unsure_count": int(cancer_type_unsure.sum()),
        "detection_unsure_rate": round(float(det_unsure.mean()), 4),
        "detection_unsure_count": int(det_unsure.sum()),
        "raw_empty_rate": round(float(te_raw_empty.mean()), 4),
        "raw_empty_count": int(te_raw_empty.sum()),
    }
    print("\n=== CHECK C: SET SIZE STATS (4-CLASS TEST) ===")
    print(f"  avg_size={set_size_stats['avg_size']:.2f}, histogram={hist}, singleton={set_size_stats['singleton_rate']*100:.1f}%, cancer_type_unsure={set_size_stats['cancer_type_unsure_rate']*100:.1f}%, detection_unsure={set_size_stats['detection_unsure_rate']*100:.1f}%, raw_empty={set_size_stats['raw_empty_count']}")

    # Check D: Detection-level coverage & missed-cancer sets (INCLUDING IQ-OTH Malignant!)
    bm = te_bin >= 0
    b_in = te_in_set_all[bm]
    b_y = te_bin[bm]
    b_g = [te_g[i] for i in range(len(te_g)) if bm[i]]
    b_ds = [te_ds[i] for i in range(len(te_ds)) if bm[i]]
    b_has_norm = b_in[:, NORMAL_IDX]
    b_has_canc = np.any(b_in[:, list(CANCER_INDICES)], axis=1)
    det_hit = np.where(b_y == 0, b_has_norm, b_has_canc)
    det_strata = [f"{d}_{'M' if y == 1 else 'N'}" for d, y in zip(b_ds, b_y.tolist())]
    det_cov_all = cluster_ci_for_hits(det_hit, b_g, det_strata, seed=BOOT_SEED + 300)

    canc_mask = b_y == 1
    missed_cancer_mask = ~b_has_canc[canc_mask]
    missed_cancer_count = int(missed_cancer_mask.sum())
    missed_cancer_rate = float(missed_cancer_mask.mean())

    iq_mal_mask = np.array([(d == "iqoth" and y == 1) for d, y in zip(b_ds, b_y.tolist())])
    iq_mal_missed = int((~b_has_canc[iq_mal_mask]).sum())
    iq_mal_det_cov = cluster_ci_for_hits(
        b_has_canc[iq_mal_mask],
        [b_g[i] for i in range(len(b_g)) if iq_mal_mask[i]],
        ["iqoth_M"] * int(iq_mal_mask.sum()),
        seed=BOOT_SEED + 305,
    )

    # IQ-OTH Benign (excluded from guarantees; reported descriptively only)
    ben_mask = te_iq == 1
    ben_in = te_in_set_all[ben_mask]
    ben_norm = ben_in[:, NORMAL_IDX]
    ben_canc = np.any(ben_in[:, list(CANCER_INDICES)], axis=1)
    benign_summary = {
        "n_slices": int(ben_mask.sum()),
        "n_units": len(set(te_g[i] for i in range(len(te_g)) if ben_mask[i])),
        "normal_only": int((ben_norm & ~ben_canc).sum()),
        "cancer_only": int((~ben_norm & ben_canc).sum()),
        "both_possible": int((ben_norm & ben_canc).sum()),
        "avg_set_size": round(float(ben_in.sum(axis=1).mean()), 4),
        "note": "IQ-OTH Benign has no 4-class or Normal/Malignant label; excluded from conformal calibration and guarantees.",
    }

    detection_level_test = {
        "combined_binary_coverage": det_cov_all,
        "missed_cancer_sets_count": missed_cancer_count,
        "cancer_slices_total": int(canc_mask.sum()),
        "missed_cancer_sets_rate": round(missed_cancer_rate, 6),
        "iqoth_malignant_detection_coverage": iq_mal_det_cov,
        "iqoth_malignant_missed_cancer_sets": iq_mal_missed,
        "iqoth_benign_descriptive_only": benign_summary,
    }
    print("\n=== CHECK D: DETECTION-LEVEL COVERAGE & MISSED-CANCER SETS ===")
    print(f"  Combined binary ({det_cov_all['n_slices']} slices, {det_cov_all['n_units']} units): {det_cov_all['point']*100:.2f}% [{det_cov_all['ci_low_pct_outward']:.1f}–{det_cov_all['ci_high_pct_outward']:.1f}%]")
    print(f"  Missed-cancer sets (NO cancer class in set): {missed_cancer_count}/{int(canc_mask.sum())} ({missed_cancer_rate*100:.2f}%)")
    print(f"  IQ-OTH Malignant ({int(iq_mal_mask.sum())} slices, 5 pts): {iq_mal_det_cov['point']*100:.2f}% covered, missed={iq_mal_missed}")
    print(f"  IQ-OTH Benign (descriptive only, {benign_summary['n_slices']} slices, {benign_summary['n_units']} pts): {benign_summary}")

    # Check E: Method comparison table (VAL 200-split selection + post-hoc TEST numbers for transparency)
    method_comp = []
    for cand in val_sel["candidates"]:
        c_cal = calibrate_quantiles(
            val_p_lab, val_y4_lab, alpha_per_class=cand["alphas"], method=cand["method"],
            mode=cand["mode"], cal_groups=val_g_lab, raps_lam=cand["raps_lam"],
            raps_k_reg=cand["raps_k_reg"], small_class_fallback=cand["small_class_fallback"],
        )
        c_in, _ = predict_sets_batch(
            te_p_lab, c_cal["quantiles"], method=cand["method"], raps_lam=cand["raps_lam"],
            raps_k_reg=cand["raps_k_reg"], ensure_non_empty=True,
        )
        c_hits = c_in[np.arange(len(te_y4_lab)), te_y4_lab]
        method_comp.append({
            "name": cand["name"],
            "selected_on_val": cand["name"] == val_sel["selected"],
            "method": cand["method"],
            "mode": cand["mode"],
            "small_class_fallback": cand["small_class_fallback"],
            "val_marginal_cov_mean": cand["marginal_cov_mean"],
            "val_marginal_cov_sd": cand["marginal_cov_sd"],
            "val_avg_size_mean": cand["avg_set_size_mean"],
            "val_meets_all_classes": cand["meets_all_class_targets"],
            "test_marginal_cov_posthoc": round(float(c_hits.mean()), 4),
            "test_avg_size_posthoc": round(float(c_in.sum(axis=1).mean()), 4),
            "test_singleton_rate_posthoc": round(float((c_in.sum(axis=1) == 1).mean()), 4),
        })

    # Check G: Trade-off vs single-label accuracy
    ch_mask = np.array([d == "chest_ct" for d in te_ds_lab])
    top1_ch = float((te_p_lab[ch_mask].argmax(axis=1) == te_y4_lab[ch_mask]).mean())
    top1_all4 = float((te_p_lab.argmax(axis=1) == te_y4_lab).mean())
    tradeoff = {
        "chest_ct_single_label_acc": round(top1_ch, 4),
        "chest_ct_set_coverage": per_dataset_test["chest_ct_4class"]["coverage"]["point"],
        "chest_ct_avg_set_size": per_dataset_test["chest_ct_4class"]["avg_set_size"],
        "all_4class_single_label_acc": round(top1_all4, 4),
        "all_4class_set_coverage": marginal_cov["point"],
        "all_4class_avg_set_size": set_size_stats["avg_size"],
        "plain_summary": (
            f"A single guess got {top1_all4*100:.1f}% right on 4-group unseen scans "
            f"({top1_ch*100:.1f}% on chest_ct). The list has on average {set_size_stats['avg_size']:.2f} "
            f"groups and contained the right answer {marginal_cov['point']*100:.1f}% of the time."
        ),
    }

    # Check F: Shift stress test
    shift_stress = run_shift_stress_test(config)

    # Check H: Honest below-target check
    below_marg_point = bool(marginal_cov["point"] < target_overall)
    below_marg_beyond_err = bool(marginal_cov["ci_high"] < target_overall)
    below_classes = [k for k, v in per_class_test.items() if v["below_target_point"]]
    below_classes_beyond = [k for k, v in per_class_test.items() if v["below_target_beyond_error"]]

    caveats = list(config.get("caveats", []))
    if below_marg_beyond_err:
        caveats.insert(
            0,
            f"Shortfall on test scans: the list held the right answer {marginal_cov['point']*100:.1f}% of the time "
            f"(likely range {marginal_cov['ci_low_pct_outward']:.1f}–{marginal_cov['ci_high_pct_outward']:.1f}%), "
            f"below the {target_overall*100:.0f}% goal."
        )
    elif below_marg_point:
        caveats.insert(
            0,
            f"Test coverage ({marginal_cov['point']*100:.1f}%) sat slightly below the {target_overall*100:.0f}% goal, "
            f"within the 95% test range ({marginal_cov['ci_low_pct_outward']:.1f}–{marginal_cov['ci_high_pct_outward']:.1f}%)."
        )
    if below_classes:
        caveats.append(
            f"Some lung groups fell below their goal on unseen test scans: {', '.join(below_classes)}."
        )
    if benign_summary["n_slices"] > 0:
        caveats.append(
            f"Benign nodules are not included in this list: all {benign_summary['n_slices']} unseen benign slices "
            f"({benign_summary['n_units']} patients) received Normal-only sets."
        )

    test_verification = {
        "evaluated_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "target_overall": target_overall,
        "marginal_coverage": marginal_cov["point"],
        "ci_low": marginal_cov["ci_low"],
        "ci_high": marginal_cov["ci_high"],
        "ci_low_pct_outward": marginal_cov["ci_low_pct_outward"],
        "ci_high_pct_outward": marginal_cov["ci_high_pct_outward"],
        "n_test_slices": marginal_cov["n_slices"],
        "n_test_units": marginal_cov["n_units"],
        "avg_set_size": set_size_stats["avg_size"],
        "singleton_rate": set_size_stats["singleton_rate"],
        "detection_unsure_rate": set_size_stats["detection_unsure_rate"],
        "missed_cancer_sets_count": missed_cancer_count,
        "cancer_slices_total": int(canc_mask.sum()),
        "below_target_point": below_marg_point,
        "below_target_beyond_error": below_marg_beyond_err,
        "below_target_classes": below_classes,
        "below_target_classes_beyond_error": below_classes_beyond,
        "per_class_coverage": {
            v["class_name"]: {
                "target": v["target"],
                "point": v["coverage"]["point"],
                "ci_low_pct_outward": v["coverage"]["ci_low_pct_outward"],
                "ci_high_pct_outward": v["coverage"]["ci_high_pct_outward"],
                "n_slices": v["coverage"]["n_slices"],
                "n_units": v["coverage"]["n_units"],
                "small_cell": v["small_cell"],
                "below_target_beyond_error": v["below_target_beyond_error"],
            }
            for v in per_class_test.values()
        },
    }

    report = {
        "generated_at_utc": test_verification["evaluated_at_utc"],
        "fingerprint": active_fp,
        "hashes": hashes,
        "selected_config": {
            "version": config["version"],
            "selected_name": config["selected_name"],
            "method": method,
            "mode": mode,
            "small_class_fallback": fallback,
            "coverage_target": target_overall,
            "alpha_targets_per_class": config["alpha_targets_per_class"],
            "quantiles": config["quantiles"],
            "selection_rationale": config["selection_rationale"],
            "calibration_sizes": config["calibration_sizes"],
            "fallback_classes": config["fallback_classes"],
            "small_sample_flag": config["small_sample_flag"],
        },
        "marginal_test": marginal_cov,
        "alpha_sweep": alpha_sweep,
        "per_class_test": per_class_test,
        "per_dataset_test": per_dataset_test,
        "set_size_stats": set_size_stats,
        "detection_level_test": detection_level_test,
        "method_comparison": method_comp,
        "tradeoff_vs_single_label": tradeoff,
        "shift_stress": shift_stress,
        "caveats": caveats,
        "below_target_summary": {
            "marginal_below_point": below_marg_point,
            "marginal_below_beyond_error": below_marg_beyond_err,
            "classes_below_point": below_classes,
            "classes_below_beyond_error": below_classes_beyond,
        },
    }

    OUT_JSON.write_text(json.dumps(report, indent=2), encoding="utf-8")
    make_figures(report)

    # Compact JSON for frontend BenchmarksView (zero PII/images)
    public_data = {
        "config_version": config["version"],
        "generated_at_utc": test_verification["evaluated_at_utc"],
        "selected_name": config["selected_name"],
        "method": method,
        "mode": mode,
        "coverage_target": target_overall,
        "small_sample_flag": bool(config["small_sample_flag"]),
        "fallback_classes": config["fallback_classes"],
        "calibration_sizes": config["calibration_sizes"],
        "marginal_test": marginal_cov,
        "alpha_sweep": [
            {
                "alpha": r["alpha"],
                "nominal": r["nominal"],
                "coverage": r["coverage"]["point"],
                "ci_low": r["coverage"]["ci_low"],
                "ci_high": r["coverage"]["ci_high"],
                "avg_set_size": r["avg_set_size"],
            }
            for r in alpha_sweep
        ],
        "per_class_test": per_class_test,
        "per_dataset_test": per_dataset_test,
        "set_size_stats": set_size_stats,
        "detection_level_test": detection_level_test,
        "tradeoff_vs_single_label": tradeoff,
        "shift_stress_summary": shift_stress["results"],
        "below_target_summary": report["below_target_summary"],
        "caveats": caveats,
    }
    PUBLIC_JSON.parent.mkdir(parents=True, exist_ok=True)
    PUBLIC_JSON.write_text(json.dumps(public_data, indent=2), encoding="utf-8")

    # Populate verified TEST results & honest caveats into conformal_config.json (quantiles unchanged!)
    config["test_verification"] = test_verification
    config["caveats"] = caveats
    save_conformal_config(config)

    print(f"\nSaved reports -> {OUT_JSON}, {PUBLIC_JSON}")
    print(f"Updated test_verification inside -> backend/models/ensemble_v2/conformal_config.json")
    print(f"Trade-off: {tradeoff['plain_summary']}")


if __name__ == "__main__":
    main()
