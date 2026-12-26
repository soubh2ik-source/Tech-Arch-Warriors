"""
PulmoAI V2 — Held-Out Explainability Validation Suite (Phase 4)

Evaluates Grad-CAM (stages[3], 9x9) and LayerCAM (stages[2], 18x18) for ConvNeXt-Tiny
STRICTLY on held-out test groups/patients from data/processed/splits.json (split == "test").
Never touches train or validation images, and never modifies model weights on disk.

Outputs:
  - reports/gradcam_validation.json
  - reports/figures/gradcam_deletion_curves.png
  - reports/figures/gradcam_randomization_sanity.png
  - reports/figures/gradcam_example_grid.png
  - reports/figures/gradcam_failure_gallery.png
"""

import copy
import json
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Dict, Any, List, Tuple

import cv2
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import torch
import torch.nn as nn
from scipy.ndimage import gaussian_filter
from scipy.stats import spearmanr

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.v2_ensemble import MultiTaskCTModel, IMAGENET_MEAN, IMAGENET_STD, CLASSES
from backend.explain.gradcam import ConvNeXtCAMExplainer
from backend.explain.lung_mask import compute_lung_focus
from backend.explain.render import blend_overlay

SEED = 42
RANDOM_DEL_SEEDS = [101, 202, 303, 404, 505]
DEL_FRACS = [round(k / 100.0, 2) for k in range(0, 55, 5)]  # 0%, 5%, ..., 50%
TARGET_SIZE = 288
RAND_SUBSET_SIZE = 56  # 8 per stratum across 7 strata

STRATUM_CAPS = {
    "chest_ct:Adenocarcinoma": 35,
    "chest_ct:Large Cell Carcinoma": 15,
    "chest_ct:Normal": 14,
    "chest_ct:Squamous Cell Carcinoma": 30,
    "iqoth:Normal": 38,
    "iqoth:Benign": 22,
    "iqoth:Malignant": 46,
}

CHEST_SUBTYPE_NAMES = {
    0: "Adenocarcinoma",
    1: "Large Cell Carcinoma",
    2: "Normal",
    3: "Squamous Cell Carcinoma",
}
IQOTH_NAMES = {
    0: "Normal",
    1: "Benign",
    2: "Malignant",
}


def stratum_label(rec: Dict[str, Any]) -> Tuple[str, str]:
    """Returns (stratum_key, unified_class_name)."""
    src = rec["source"]
    if src == "chest_ct":
        cls_name = CHEST_SUBTYPE_NAMES[int(rec["subtype_y"])]
    else:
        cls_name = IQOTH_NAMES[int(rec["iq_y"])]
    return f"{src}:{cls_name}", cls_name


def select_stratified_test_records(recs: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    train_groups = {r["group"] for r in recs if r["split"] == "train"}
    val_groups = {r["group"] for r in recs if r["split"] == "val"}
    test_recs = [r for r in recs if r["split"] == "test"]
    test_groups = {r["group"] for r in test_recs}

    assert len(train_groups & test_groups) == 0, "Leakage detected between train and test groups!"
    assert len(val_groups & test_groups) == 0, "Leakage detected between val and test groups!"

    by_stratum: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in test_recs:
        sk, _ = stratum_label(r)
        by_stratum[sk].append(r)

    rng = np.random.default_rng(SEED)
    selected: List[Dict[str, Any]] = []
    counts_available = {}
    counts_selected = {}
    for sk in sorted(STRATUM_CAPS.keys()):
        pool = sorted(by_stratum[sk], key=lambda x: x["cache_idx"])
        counts_available[sk] = len(pool)
        cap = min(STRATUM_CAPS[sk], len(pool))
        idx = sorted(rng.choice(len(pool), size=cap, replace=False).tolist())
        chosen = [pool[i] for i in idx]
        selected.extend(chosen)
        counts_selected[sk] = len(chosen)

    audit = {
        "total_test_available": len(test_recs),
        "total_test_groups": len(test_groups),
        "overlap_train_test_groups": len(train_groups & test_groups),
        "overlap_val_test_groups": len(val_groups & test_groups),
        "selected_total": len(selected),
        "selected_groups": len({r["group"] for r in selected}),
        "counts_available": counts_available,
        "counts_selected": counts_selected,
        "seed": SEED,
    }
    return selected, audit


def ci95(vals: List[float]) -> Dict[str, Any]:
    arr = np.asarray(vals, dtype=np.float64)
    n = len(arr)
    if n == 0:
        return {"n": 0, "mean": None, "std": None, "median": None, "ci95_low": None, "ci95_high": None}
    mean = float(np.mean(arr))
    std = float(np.std(arr, ddof=1)) if n > 1 else 0.0
    half = 1.96 * std / np.sqrt(n) if n > 1 else 0.0
    return {
        "n": n,
        "mean": round(mean, 5),
        "std": round(std, 5),
        "median": round(float(np.median(arr)), 5),
        "ci95_low": round(mean - half, 5),
        "ci95_high": round(mean + half, 5),
    }


def ssim_wang(img1: np.ndarray, img2: np.ndarray, data_range: float = 1.0, sigma: float = 1.5) -> float:
    """
    Standard Wang et al. (2004) SSIM using scipy.ndimage.gaussian_filter
    (no scikit-image dependency required).
    """
    x = img1.astype(np.float64)
    y = img2.astype(np.float64)
    c1 = (0.01 * data_range) ** 2
    c2 = (0.03 * data_range) ** 2

    ux = gaussian_filter(x, sigma=sigma, mode="reflect")
    uy = gaussian_filter(y, sigma=sigma, mode="reflect")
    uxx = gaussian_filter(x * x, sigma=sigma, mode="reflect")
    uyy = gaussian_filter(y * y, sigma=sigma, mode="reflect")
    uxy = gaussian_filter(x * y, sigma=sigma, mode="reflect")

    vx = np.maximum(0.0, uxx - ux * ux)
    vy = np.maximum(0.0, uyy - uy * uy)
    vxy = uxy - ux * uy

    num = (2.0 * ux * uy + c1) * (2.0 * vxy + c2)
    den = (ux * ux + uy * uy + c1) * (vx + vy + c2)
    return float(np.mean(num / np.maximum(den, 1e-12)))


def normalize_batch_to_tensor(imgs_u8: np.ndarray, device: torch.device) -> torch.Tensor:
    arr = imgs_u8.astype(np.float32) / 255.0
    arr = (arr - IMAGENET_MEAN[None, None, None, :]) / IMAGENET_STD[None, None, None, :]
    arr = np.transpose(arr, (0, 3, 1, 2))
    return torch.from_numpy(arr).to(device=device, dtype=torch.float32)


@torch.no_grad()
def eval_deletion_curve(
    model: nn.Module,
    proc_u8: np.ndarray,
    body_mask: np.ndarray,
    order_indices: np.ndarray,
    body_coords: Tuple[np.ndarray, np.ndarray],
    target_bin_idx: int,
    device: torch.device,
) -> List[float]:
    """
    Replaces top-k% of body-mask pixels (for k in DEL_FRACS) with per-channel body mean
    and returns target binary-head probability at each k.
    """
    by, bx = body_coords
    n_body = len(by)
    body_mean = proc_u8[body_mask].astype(np.float32).mean(axis=0)  # (3,)
    body_mean_u8 = np.clip(np.round(body_mean), 0, 255).astype(np.uint8)

    batch = np.repeat(proc_u8[None], len(DEL_FRACS), axis=0)
    for bi, frac in enumerate(DEL_FRACS):
        n_del = int(round(n_body * frac))
        if n_del > 0:
            sel = order_indices[:n_del]
            batch[bi, by[sel], bx[sel], :] = body_mean_u8

    x = normalize_batch_to_tensor(batch, device)
    with torch.amp.autocast("cuda", enabled=False):
        _ls, lb, _li, _feat = model(x)
        probs = torch.softmax(lb.float(), dim=-1)[:, target_bin_idx].cpu().numpy()
    return [float(p) for p in probs]


def normalized_auc(probs: List[float]) -> float:
    x = np.asarray(DEL_FRACS, dtype=np.float64)
    y = np.asarray(probs, dtype=np.float64)
    span = float(x[-1] - x[0])
    return float(np.trapezoid(y, x) / max(1e-8, span))


def reinit_module(module: nn.Module, gen: torch.Generator):
    """Deterministically re-initializes leaf learnable parameters in-place."""
    for m in module.modules():
        if isinstance(m, (nn.Conv2d, nn.Linear)):
            nn.init.kaiming_uniform_(m.weight, a=np.sqrt(5), generator=gen)
            if m.bias is not None:
                nn.init.zeros_(m.bias)
        elif isinstance(m, nn.LayerNorm):
            if m.weight is not None:
                nn.init.ones_(m.weight)
            if m.bias is not None:
                nn.init.zeros_(m.bias)
        elif hasattr(m, "layer_scale_parameter") and isinstance(m.layer_scale_parameter, nn.Parameter):
            with torch.no_grad():
                m.layer_scale_parameter.fill_(1e-6)


def select_rand_subset(selected: List[Dict[str, Any]], max_n: int = RAND_SUBSET_SIZE) -> List[int]:
    by_stratum: Dict[str, List[int]] = defaultdict(list)
    for i, r in enumerate(selected):
        sk, _ = stratum_label(r)
        by_stratum[sk].append(i)
    per = max(1, max_n // max(1, len(by_stratum)))
    rng = np.random.default_rng(SEED + 7)
    chosen = []
    for sk in sorted(by_stratum.keys()):
        pool = by_stratum[sk]
        k = min(per, len(pool))
        chosen.extend(rng.choice(pool, size=k, replace=False).tolist())
    return sorted(chosen)


def safe_spearman(a: np.ndarray, b: np.ndarray) -> float:
    if a.size < 10 or float(np.std(a)) < 1e-12 or float(np.std(b)) < 1e-12:
        return 0.0
    val = spearmanr(a, b).statistic
    return float(0.0 if np.isnan(val) else val)


def plot_deletion_curves(del_summary: Dict[str, Any], out_path: Path):
    ks = [int(round(f * 100)) for f in DEL_FRACS]
    fig, ax = plt.subplots(figsize=(8.2, 5.2), dpi=160)
    fig.patch.set_facecolor("#07111c")
    ax.set_facecolor("#0a1826")

    styles = [
        ("gradcam", "Grad-CAM (stages[3], 9x9)", "#02ffe0", "-"),
        ("layercam", "LayerCAM (stages[2], 18x18)", "#ff9f43", "-"),
        ("random", "Random deletion (5 seeds avg)", "#94a3b8", "--"),
    ]
    for key, label, color, ls in styles:
        curve = del_summary["curves"][key]
        means = np.array([c["mean"] for c in curve])
        lo = np.array([c["ci95_low"] for c in curve])
        hi = np.array([c["ci95_high"] for c in curve])
        auc_m = del_summary["auc"][key]["mean"]
        ax.plot(ks, means, linestyle=ls, linewidth=2.3, color=color, marker="o", markersize=4,
                label=f"{label}  (AUC {auc_m:.3f})")
        ax.fill_between(ks, lo, hi, color=color, alpha=0.14)

    ax.set_title("Faithfulness Deletion Test — Held-Out Test Set (n=" + str(del_summary["n_images"]) + ")",
                 color="#e8f4f8", fontsize=12, fontweight="bold", pad=12)
    ax.set_xlabel("% of body-mask pixels replaced with body-mean intensity", color="#cbd5e1", fontsize=10)
    ax.set_ylabel("ConvNeXt-Tiny target class probability", color="#cbd5e1", fontsize=10)
    ax.set_xlim(0, 50)
    ax.set_ylim(0, 1.02)
    ax.set_xticks(ks)
    ax.grid(True, color="#1e3a52", alpha=0.55, linewidth=0.7)
    ax.tick_params(colors="#94b8cc")
    for sp in ax.spines.values():
        sp.set_color("#1e3a52")
    leg = ax.legend(facecolor="#050d16", edgecolor="#1e3a52", labelcolor="#e8f4f8", fontsize=9)
    leg.get_frame().set_alpha(0.92)
    fig.text(0.01, 0.01, "Lower curve / lower AUC = steeper confidence drop when top-ranked pixels are removed. Shaded bands = 95% CI across images.",
             color="#94b8cc", fontsize=7.5)
    plt.tight_layout(rect=[0, 0.03, 1, 1])
    fig.savefig(str(out_path), facecolor=fig.get_facecolor())
    plt.close(fig)


def plot_randomization_sanity(rand_summary: Dict[str, Any], out_path: Path):
    levels = rand_summary["levels"]
    labels = [lv.replace("+", "\n+") for lv in levels]
    xs = np.arange(len(levels))

    fig, axes = plt.subplots(1, 2, figsize=(10.5, 4.6), dpi=160)
    fig.patch.set_facecolor("#07111c")

    for ax, metric_key, title, ylabel in [
        (axes[0], "spearman", "Spearman Rank Correlation vs Original CAM", "Spearman r (within body mask)"),
        (axes[1], "ssim", "SSIM vs Original CAM", "SSIM (Wang et al., sigma=1.5)"),
    ]:
        ax.set_facecolor("#0a1826")
        for method, mlabel, color in [
            ("gradcam", "Grad-CAM (stages[3])", "#02ffe0"),
            ("layercam", "LayerCAM (stages[2])", "#ff9f43"),
        ]:
            means = [rand_summary["methods"][method][lv][metric_key]["mean"] for lv in levels]
            lo = [rand_summary["methods"][method][lv][metric_key]["ci95_low"] for lv in levels]
            hi = [rand_summary["methods"][method][lv][metric_key]["ci95_high"] for lv in levels]
            ax.plot(xs, means, color=color, linewidth=2.2, marker="o", label=mlabel)
            ax.fill_between(xs, lo, hi, color=color, alpha=0.14)
        ax.axhline(0.0, color="#64748b", linewidth=0.8, linestyle=":")
        ax.set_title(title, color="#e8f4f8", fontsize=10.5, fontweight="bold")
        ax.set_xticks(xs)
        ax.set_xticklabels(labels, fontsize=7.5, color="#94b8cc")
        ax.set_ylabel(ylabel, color="#cbd5e1", fontsize=9)
        ax.set_ylim(-0.35, 1.05)
        ax.grid(True, color="#1e3a52", alpha=0.5, linewidth=0.7)
        ax.tick_params(axis="y", colors="#94b8cc")
        for sp in ax.spines.values():
            sp.set_color("#1e3a52")
        ax.legend(facecolor="#050d16", edgecolor="#1e3a52", labelcolor="#e8f4f8", fontsize=8.5)

    fig.suptitle(f"Cascading Weight Randomization Sanity Check (n={rand_summary['n_images']} held-out images)",
                 color="#e8f4f8", fontsize=12, fontweight="bold")
    fig.text(0.01, 0.01, "Values should drop sharply as deeper layers are randomized; flat curves near 1.0 indicate model-independence.",
             color="#94b8cc", fontsize=7.5)
    plt.tight_layout(rect=[0, 0.03, 1, 0.94])
    fig.savefig(str(out_path), facecolor=fig.get_facecolor())
    plt.close(fig)


def overlay_lung_mask_rgb(scan_gray_u8: np.ndarray, lung_mask: np.ndarray, quality: str) -> np.ndarray:
    rgb = np.stack([scan_gray_u8, scan_gray_u8, scan_gray_u8], axis=-1).astype(np.float32)
    tint = np.array([2.0, 255.0, 224.0], dtype=np.float32) if quality == "ok" else np.array([245.0, 158.0, 11.0], dtype=np.float32)
    m = lung_mask.astype(bool)
    rgb[m] = 0.62 * rgb[m] + 0.38 * tint
    out = np.clip(np.round(rgb), 0, 255).astype(np.uint8)
    contours, _ = cv2.findContours(m.astype(np.uint8) * 255, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    col = (2, 255, 224) if quality == "ok" else (245, 158, 11)
    cv2.drawContours(out, contours, -1, col, 1)
    return out


def plot_example_grid(items: List[Dict[str, Any]], method: str, out_path: Path):
    target_classes = ["Adenocarcinoma", "Large Cell Carcinoma", "Squamous Cell Carcinoma", "Normal", "Benign"]
    rows = []
    for cls in target_classes:
        cands = [it for it in items if it["class_name"] == cls and it["lung_quality"] == "ok"]
        if len(cands) < 2:
            cands = [it for it in items if it["class_name"] == cls]
        # Deterministic pick: 1 median-ish and 1 representative index
        cands = sorted(cands, key=lambda x: x["cache_idx"])
        picked = [cands[0], cands[len(cands) // 2]] if len(cands) >= 2 else cands
        if picked:
            rows.append((cls, picked))

    n_rows = len(rows)
    fig, axes = plt.subplots(n_rows, 6, figsize=(13.5, 2.35 * n_rows), dpi=140)
    fig.patch.set_facecolor("#07111c")
    if n_rows == 1:
        axes = axes[None, :]

    col_titles = ["Scan #1", f"{method} #1", "Approx. Lung #1", "Scan #2", f"{method} #2", "Approx. Lung #2"]
    for c_i, t in enumerate(col_titles):
        axes[0, c_i].set_title(t, color="#02ffe0", fontsize=9, fontweight="bold", pad=6)

    for r_i, (cls, picked) in enumerate(rows):
        for pair_i in range(2):
            col0 = pair_i * 3
            if pair_i >= len(picked):
                for off in range(3):
                    axes[r_i, col0 + off].axis("off")
                continue
            it = picked[pair_i]
            scan_ch0 = it["proc_ch0"]
            scan_rgb = np.stack([scan_ch0, scan_ch0, scan_ch0], axis=-1)
            ov = blend_overlay(scan_rgb, it["cam"], alpha=0.48, palette="turbo")
            lm_vis = overlay_lung_mask_rgb(scan_ch0, it["lung_mask"], it["lung_quality"])

            axes[r_i, col0].imshow(scan_ch0, cmap="gray", vmin=0, vmax=255)
            axes[r_i, col0 + 1].imshow(ov)
            axes[r_i, col0 + 2].imshow(lm_vis)

            lf_str = f"{it['lung_focus']:.2f}" if it["lung_focus"] is not None else "low-q"
            axes[r_i, col0].set_xlabel(f"{it['source']} | tgt:{it['target_cls']} ({it['target_prob']:.2f})", color="#cbd5e1", fontsize=7)
            axes[r_i, col0 + 1].set_xlabel(f"raw pk {it['raw_peak']:.2f}", color="#94b8cc", fontsize=7)
            axes[r_i, col0 + 2].set_xlabel(f"LF={lf_str} | area={it['lung_area']:.2f}", color="#94b8cc", fontsize=7)
            for off in range(3):
                axes[r_i, col0 + off].set_xticks([])
                axes[r_i, col0 + off].set_yticks([])
                for sp in axes[r_i, col0 + off].spines.values():
                    sp.set_color("#1e3a52")
        axes[r_i, 0].set_ylabel(cls, color="#e8f4f8", fontsize=9, fontweight="bold")

    fig.suptitle(f"Held-Out Example Grid — ConvNeXt-Tiny {method.upper()} (2 scans per class)",
                 color="#e8f4f8", fontsize=12.5, fontweight="bold")
    fig.text(0.01, 0.005, "Relative heatmaps within each scan (Turbo, alpha=0.48). LF = approximate lung-focus share; compare to lung area baseline. Not lesion segmentation.",
             color="#94b8cc", fontsize=7.5)
    plt.tight_layout(rect=[0, 0.02, 1, 0.96])
    fig.savefig(str(out_path), facecolor=fig.get_facecolor())
    plt.close(fig)


def plot_failure_gallery(low_items: List[Dict[str, Any]], method: str, n_low_quality: int, out_path: Path):
    k = len(low_items)
    fig, axes = plt.subplots(k, 3, figsize=(8.2, 2.55 * k), dpi=140)
    fig.patch.set_facecolor("#07111c")
    if k == 1:
        axes = axes[None, :]

    for c_i, t in enumerate(["Preprocessed Scan (Ch0)", f"{method.upper()} Overlay", "Approx. Lung Mask"]):
        axes[0, c_i].set_title(t, color="#ff9f43", fontsize=9.5, fontweight="bold", pad=6)

    for r_i, it in enumerate(low_items):
        scan_ch0 = it["proc_ch0"]
        scan_rgb = np.stack([scan_ch0, scan_ch0, scan_ch0], axis=-1)
        ov = blend_overlay(scan_rgb, it["cam"], alpha=0.52, palette="turbo")
        lm_vis = overlay_lung_mask_rgb(scan_ch0, it["lung_mask"], it["lung_quality"])

        axes[r_i, 0].imshow(scan_ch0, cmap="gray", vmin=0, vmax=255)
        axes[r_i, 1].imshow(ov)
        axes[r_i, 2].imshow(lm_vis)

        axes[r_i, 0].set_ylabel(f"#{r_i + 1}\n{it['class_name']}", color="#e8f4f8", fontsize=8.5, fontweight="bold")
        axes[r_i, 0].set_xlabel(f"{it['source']} | grp {it['group']}", color="#cbd5e1", fontsize=7.2)
        axes[r_i, 1].set_xlabel(f"tgt:{it['target_cls']} ({it['target_prob']:.2f}) | raw pk {it['raw_peak']:.2f}", color="#94b8cc", fontsize=7.2)
        axes[r_i, 2].set_xlabel(f"LF={it['lung_focus']:.3f} vs area={it['lung_area']:.3f}", color="#fca5a5", fontsize=7.2)
        for off in range(3):
            axes[r_i, off].set_xticks([])
            axes[r_i, off].set_yticks([])
            for sp in axes[r_i, off].spines.values():
                sp.set_color("#3b2833")

    fig.suptitle(f"Failure Gallery — 6 Lowest Lung-Focus Held-Out Cases ({method.upper()})",
                 color="#e8f4f8", fontsize=12, fontweight="bold")
    fig.text(0.01, 0.005, f"Shows scans with quality='ok' approximate lung masks where model attention landed least inside lung tissue. "
                          f"({n_low_quality} additional scans had quality='low' masks and are excluded from LF ranking.)",
             color="#94b8cc", fontsize=7.2)
    plt.tight_layout(rect=[0, 0.02, 1, 0.96])
    fig.savefig(str(out_path), facecolor=fig.get_facecolor())
    plt.close(fig)


def main():
    t_start = time.perf_counter()
    splits_path = REPO_ROOT / "data" / "processed" / "splits.json"
    cache_path = REPO_ROOT / "data" / "processed" / "ct_288_3ch.npy"
    models_dir = REPO_ROOT / "backend" / "models" / "ensemble_v2"
    reports_dir = REPO_ROOT / "reports"
    figs_dir = reports_dir / "figures"
    reports_dir.mkdir(parents=True, exist_ok=True)
    figs_dir.mkdir(parents=True, exist_ok=True)

    print("[Eval] Loading held-out test split manifest & preprocessed 288px cache...")
    with open(splits_path, "r", encoding="utf-8") as f:
        all_recs = json.load(f)
    selected, split_audit = select_stratified_test_records(all_recs)
    print(f"[Eval] Selected {len(selected)} held-out test images across {split_audit['selected_groups']} groups (0 train/val overlap).")

    cache = np.load(str(cache_path), mmap_mode="r")

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    with open(models_dir / "manifest.json", "r", encoding="utf-8") as f:
        manifest = json.load(f)
    cn_spec = next(s for s in manifest["models"] if s["tag"] == "convnext_tiny")
    ckpt_path = models_dir / "convnext_tiny.pt"
    print(f"[Eval] Loading ConvNeXt-Tiny on {device} from {ckpt_path.name}...")
    ckpt = torch.load(str(ckpt_path), map_location="cpu", weights_only=False)
    model = MultiTaskCTModel(cn_spec["hf_id"], pool_mode=cn_spec["pool"], dropout=0.0)
    sd_fp32 = {k: (v.float() if v.is_floating_point() else v) for k, v in ckpt["state_dict"].items()}
    model.load_state_dict(sd_fp32, strict=True)
    model.to(device).eval()

    explainer = ConvNeXtCAMExplainer(model, img_size=TARGET_SIZE, device=device)

    # Pre-run canonical predictions and CAMs for both methods
    print("[Eval] Running Grad-CAM, LayerCAM, lung-focus, and deletion tests on held-out images...")
    methods = ("gradcam", "layercam")
    per_method_records: Dict[str, List[Dict[str, Any]]] = {m: [] for m in methods}
    del_curves: Dict[str, List[List[float]]] = {"gradcam": [], "layercam": [], "random": []}
    del_aucs: Dict[str, List[float]] = {"gradcam": [], "layercam": [], "random": []}
    # Cache original CAMs for randomization subset
    rand_indices = select_rand_subset(selected, RAND_SUBSET_SIZE)
    rand_index_set = set(rand_indices)
    orig_cams_for_rand: Dict[str, Dict[int, Tuple[np.ndarray, np.ndarray, int]]] = {"gradcam": {}, "layercam": {}}

    # Save gallery records per method (keep images only for needed subset? 200*288*288 uint8 = ~16MB, tiny!)
    gallery_items: Dict[str, List[Dict[str, Any]]] = {"gradcam": [], "layercam": []}

    rng_rand_order = [np.random.default_rng(s) for s in RANDOM_DEL_SEEDS]

    for i, rec in enumerate(selected):
        cidx = int(rec["cache_idx"])
        proc_u8 = np.array(cache[cidx], dtype=np.uint8)
        body_mask = proc_u8[:, :, 0] > 0
        body_coords = np.where(body_mask)
        n_body = len(body_coords[0])
        sk, cls_name = stratum_label(rec)

        # Predict target binary class once using canonical fp32 pass (matches target="auto")
        x_in = normalize_batch_to_tensor(proc_u8[None], device)
        with torch.no_grad(), torch.amp.autocast("cuda", enabled=False):
            _ls, lb, _li, _f = model(x_in)
            p_bin = torch.softmax(lb.float(), dim=-1)[0].cpu().numpy()
        target_bin_idx = int(np.argmax(p_bin))
        target_str = "normal" if target_bin_idx == 0 else "malignant"
        target_cls_name = "Normal" if target_bin_idx == 0 else "Malignant"

        # Random deletion curves (5 seeds averaged) for this image
        rand_curves_img = []
        for r_gen in rng_rand_order:
            r_order = r_gen.permutation(n_body)
            rand_curves_img.append(
                eval_deletion_curve(model, proc_u8, body_mask, r_order, body_coords, target_bin_idx, device)
            )
        rand_mean_curve = np.mean(rand_curves_img, axis=0).tolist()
        del_curves["random"].append(rand_mean_curve)
        del_aucs["random"].append(normalized_auc(rand_mean_curve))

        for m in methods:
            out = explainer.explain_preprocessed(
                proc_u8=proc_u8,
                body_mask_canvas=body_mask,
                target=target_str,
                method=m,
            )
            cam = out["cam_288"]
            lf = out["lung_focus"]
            lm = out["lung_mask_288"]

            # Order body-mask pixels by descending CAM importance
            body_scores = cam[body_coords]
            cam_order = np.argsort(-body_scores, kind="mergesort")
            curve = eval_deletion_curve(model, proc_u8, body_mask, cam_order, body_coords, target_bin_idx, device)
            auc_val = normalized_auc(curve)
            del_curves[m].append(curve)
            del_aucs[m].append(auc_val)

            if i in rand_index_set:
                orig_cams_for_rand[m][i] = (cam.copy(), body_mask.copy(), target_bin_idx)

            rec_entry = {
                "cache_idx": cidx,
                "source": rec["source"],
                "group": rec["group"],
                "stratum": sk,
                "class_name": cls_name,
                "target_class": target_cls_name,
                "target_prob": float(out["target"]["probability"]),
                "raw_peak": float(out["raw_peak"]),
                "deletion_auc": round(auc_val, 5),
                "random_deletion_auc": round(del_aucs["random"][-1], 5),
                "prob_drop_50": round(float(curve[0] - curve[-1]), 5),
                "lung_focus": lf["score"],
                "lung_area_fraction": lf["lung_area_fraction"],
                "lung_quality": lf["quality"],
                "lung_reason": lf["reason"],
            }
            per_method_records[m].append(rec_entry)

            gallery_items[m].append({
                "cache_idx": cidx,
                "source": rec["source"],
                "group": rec["group"],
                "class_name": cls_name,
                "target_cls": target_cls_name,
                "target_prob": float(out["target"]["probability"]),
                "raw_peak": float(out["raw_peak"]),
                "lung_focus": lf["score"],
                "lung_area": lf["lung_area_fraction"],
                "lung_quality": lf["quality"],
                "proc_ch0": proc_u8[:, :, 0].copy(),
                "cam": cam.copy(),
                "lung_mask": lm.copy(),
            })

        if (i + 1) % 40 == 0 or (i + 1) == len(selected):
            print(f"[Eval]   Processed {i + 1}/{len(selected)} held-out images...")

    # Summarize Deletion Test
    del_summary: Dict[str, Any] = {
        "n_images": len(selected),
        "fractions": DEL_FRACS,
        "random_seeds": RANDOM_DEL_SEEDS,
        "curves": {},
        "auc": {},
        "delta_auc_random_minus_cam": {},
        "fraction_images_beating_random": {},
    }
    for key in ("gradcam", "layercam", "random"):
        arr = np.asarray(del_curves[key], dtype=np.float64)  # (N, 11)
        del_summary["curves"][key] = [ci95(arr[:, j].tolist()) for j in range(arr.shape[1])]
        del_summary["auc"][key] = ci95(del_aucs[key])

    for m in methods:
        deltas = [r - c for r, c in zip(del_aucs["random"], del_aucs[m])]
        del_summary["delta_auc_random_minus_cam"][m] = ci95(deltas)
        del_summary["fraction_images_beating_random"][m] = round(
            float(np.mean([1.0 if d > 0 else 0.0 for d in deltas])), 4
        )

    # Compare methods empirically by deletion AUC (lower CAM AUC = stronger drop = better faithfulness)
    gc_auc = del_summary["auc"]["gradcam"]["mean"]
    lc_auc = del_summary["auc"]["layercam"]["mean"]
    rand_auc = del_summary["auc"]["random"]["mean"]
    if lc_auc < gc_auc:
        winner = "layercam"
        loser = "gradcam"
    else:
        winner = "gradcam"
        loser = "layercam"
    paired_diff_gc_minus_lc = [g - l for g, l in zip(del_aucs["gradcam"], del_aucs["layercam"])]
    method_comparison = {
        "criterion": "Lower normalized deletion AUC (0%-50% body-mask pixels replaced with body mean)",
        "gradcam_auc_mean": gc_auc,
        "layercam_auc_mean": lc_auc,
        "random_auc_mean": rand_auc,
        "paired_diff_gradcam_minus_layercam": ci95(paired_diff_gc_minus_lc),
        "recommended_default_method": winner,
        "rationale": (
            f"{winner} achieved lower deletion AUC ({del_summary['auc'][winner]['mean']:.4f}) "
            f"than {loser} ({del_summary['auc'][loser]['mean']:.4f}) "
            f"vs random ({rand_auc:.4f}) on n={len(selected)} held-out test images."
        ),
    }

    # Summarize Lung Focus per stratum & overall (separating low-quality masks!)
    lung_summary: Dict[str, Any] = {}
    for m in methods:
        recs_m = per_method_records[m]
        ok_all = [r for r in recs_m if r["lung_quality"] == "ok" and r["lung_focus"] is not None]
        low_all = [r for r in recs_m if r["lung_quality"] != "ok" or r["lung_focus"] is None]
        low_reasons = defaultdict(int)
        for r in low_all:
            low_reasons[r["lung_reason"]] += 1

        by_stratum_stats = {}
        for sk in sorted(STRATUM_CAPS.keys()):
            sub = [r for r in recs_m if r["stratum"] == sk]
            sub_ok = [r for r in sub if r["lung_quality"] == "ok" and r["lung_focus"] is not None]
            sub_low = [r for r in sub if r["lung_quality"] != "ok" or r["lung_focus"] is None]
            lf_vals = [r["lung_focus"] for r in sub_ok]
            area_vals = [r["lung_area_fraction"] for r in sub_ok]
            diff_vals = [r["lung_focus"] - r["lung_area_fraction"] for r in sub_ok]
            ratio_vals = [r["lung_focus"] / max(1e-6, r["lung_area_fraction"]) for r in sub_ok]
            by_stratum_stats[sk] = {
                "n_total": len(sub),
                "n_ok": len(sub_ok),
                "n_low_quality": len(sub_low),
                "lung_focus": ci95(lf_vals),
                "lung_area_baseline": ci95(area_vals),
                "delta_focus_minus_area": ci95(diff_vals),
                "enrichment_ratio": ci95(ratio_vals),
            }

        lung_summary[m] = {
            "n_total": len(recs_m),
            "n_ok": len(ok_all),
            "n_low_quality": len(low_all),
            "low_quality_reasons": dict(low_reasons),
            "overall": {
                "lung_focus": ci95([r["lung_focus"] for r in ok_all]),
                "lung_area_baseline": ci95([r["lung_area_fraction"] for r in ok_all]),
                "delta_focus_minus_area": ci95([r["lung_focus"] - r["lung_area_fraction"] for r in ok_all]),
                "enrichment_ratio": ci95([r["lung_focus"] / max(1e-6, r["lung_area_fraction"]) for r in ok_all]),
                "fraction_above_baseline": round(
                    float(np.mean([1.0 if r["lung_focus"] > r["lung_area_fraction"] else 0.0 for r in ok_all])), 4
                ) if ok_all else None,
            },
            "by_stratum": by_stratum_stats,
        }

    # B. Cascading Weight Randomization Sanity Check (in-memory only, restored in finally)
    print(f"[Eval] Running cascading weight randomization sanity check on {len(rand_indices)} held-out images...")
    orig_sd_cpu = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
    cascade_steps = [
        ("heads", [model.head_subtype, model.head_binary, model.head_iqoth, model.norm, model.backbone.layernorm]),
        ("+stages[3]", [model.backbone.encoder.stages[3]]),
        ("+stages[2]", [model.backbone.encoder.stages[2]]),
        ("+stages[1]", [model.backbone.encoder.stages[1]]),
        ("+stages[0]", [model.backbone.encoder.stages[0]]),
        ("+embeddings", [model.backbone.embeddings]),
    ]
    rand_results: Dict[str, Any] = {
        "n_images": len(rand_indices),
        "levels": [name for name, _ in cascade_steps],
        "methods": {m: {} for m in methods},
    }
    try:
        gen = torch.Generator(device=device if device.type == "cuda" else "cpu")
        gen.manual_seed(999)
        for step_name, modules in cascade_steps:
            for mod in modules:
                reinit_module(mod, gen)
            model.eval()
            for m in methods:
                sp_vals = []
                ssim_vals = []
                for idx in rand_indices:
                    rec = selected[idx]
                    proc_u8 = np.array(cache[int(rec["cache_idx"])], dtype=np.uint8)
                    orig_cam, bm, tgt_bin_idx = orig_cams_for_rand[m][idx]
                    tgt_str = "normal" if tgt_bin_idx == 0 else "malignant"
                    out_r = explainer.explain_preprocessed(
                        proc_u8=proc_u8,
                        body_mask_canvas=bm,
                        target=tgt_str,
                        method=m,
                    )
                    rcam = out_r["cam_288"]
                    sp_vals.append(safe_spearman(orig_cam[bm], rcam[bm]))
                    ssim_vals.append(ssim_wang(orig_cam, rcam, data_range=1.0, sigma=1.5))
                rand_results["methods"][m][step_name] = {
                    "spearman": ci95(sp_vals),
                    "ssim": ci95(ssim_vals),
                }
            print(f"[Eval]   Randomization {step_name}: "
                  f"gradcam r={rand_results['methods']['gradcam'][step_name]['spearman']['mean']:.3f}, "
                  f"layercam r={rand_results['methods']['layercam'][step_name]['spearman']['mean']:.3f}")
    finally:
        model.load_state_dict(orig_sd_cpu, strict=True)
        model.to(device).eval()

    # Failure gallery details (6 lowest lung-focus quality='ok' cases for winner method)
    ok_gallery = [it for it in gallery_items[winner] if it["lung_quality"] == "ok" and it["lung_focus"] is not None]
    ok_gallery.sort(key=lambda x: x["lung_focus"])
    low6 = ok_gallery[:6]
    n_low_q_winner = sum(1 for it in gallery_items[winner] if it["lung_quality"] != "ok" or it["lung_focus"] is None)
    failure_gallery_meta = [
        {
            "cache_idx": it["cache_idx"],
            "source": it["source"],
            "group": it["group"],
            "class_name": it["class_name"],
            "target_class": it["target_cls"],
            "target_prob": round(it["target_prob"], 4),
            "lung_focus": round(it["lung_focus"], 4),
            "lung_area_fraction": round(it["lung_area"], 4),
            "raw_peak": round(it["raw_peak"], 4),
        }
        for it in low6
    ]

    # Generate figures
    print("[Eval] Rendering validation figures...")
    plot_deletion_curves(del_summary, figs_dir / "gradcam_deletion_curves.png")
    plot_randomization_sanity(rand_results, figs_dir / "gradcam_randomization_sanity.png")
    plot_example_grid(gallery_items[winner], winner, figs_dir / "gradcam_example_grid.png")
    plot_failure_gallery(low6, winner, n_low_q_winner, figs_dir / "gradcam_failure_gallery.png")

    elapsed_s = round(time.perf_counter() - t_start, 2)
    payload = {
        "generated_at_utc": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()),
        "device": str(device),
        "elapsed_seconds": elapsed_s,
        "model": "convnext_tiny",
        "weights_file": str(ckpt_path.name),
        "methods_evaluated": {
            "gradcam": "backbone.encoder.stages[3] (9x9, 768 ch)",
            "layercam": "backbone.encoder.stages[2] (18x18, 384 ch)",
        },
        "split_audit": split_audit,
        "deletion_test": del_summary,
        "method_comparison": method_comparison,
        "randomization_sanity": rand_results,
        "lung_focus": lung_summary,
        "failure_gallery_lowest6": {
            "method": winner,
            "excluded_low_quality_count": n_low_q_winner,
            "cases": failure_gallery_meta,
        },
        "figures": [
            "reports/figures/gradcam_deletion_curves.png",
            "reports/figures/gradcam_randomization_sanity.png",
            "reports/figures/gradcam_example_grid.png",
            "reports/figures/gradcam_failure_gallery.png",
        ],
    }

    out_json = reports_dir / "gradcam_validation.json"
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)

    print(f"\n[Eval] DONE in {elapsed_s}s -> {out_json}")
    print(f"[Eval] Winner: {winner} | {method_comparison['rationale']}")
    print(f"[Eval] Grad-CAM lung_focus (ok={lung_summary['gradcam']['n_ok']}, low={lung_summary['gradcam']['n_low_quality']}): "
          f"mean={lung_summary['gradcam']['overall']['lung_focus']['mean']:.3f} "
          f"vs area={lung_summary['gradcam']['overall']['lung_area_baseline']['mean']:.3f}")
    print(f"[Eval] LayerCAM lung_focus (ok={lung_summary['layercam']['n_ok']}, low={lung_summary['layercam']['n_low_quality']}): "
          f"mean={lung_summary['layercam']['overall']['lung_focus']['mean']:.3f} "
          f"vs area={lung_summary['layercam']['overall']['lung_area_baseline']['mean']:.3f}")


if __name__ == "__main__":
    main()
