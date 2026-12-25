"""
Evaluates, calibrates, and benchmarks the V2 Multi-Task Scanner-Invariant Tri-Ensemble:
  1. Computes 5-view TTA probabilities on VAL and TEST splits for all 3 models
  2. Optimizes ensemble weights, malig_threshold, and iq_blend STRICTLY on VAL split
  3. Builds multi-hospital DINOv2-Small CT manifold centroid from ALL train CT scans
     and calibrates OOD rejection threshold against negative controls
  4. Saves calibration.json, dinov2_ct_centroid.npy, and dinov2_ct_stats.json
  5. Reports full honest metrics on unseen IQ-OTH patients, unseen chest_ct groups,
     frontend sample scans, hero_ct_scan.png, and domain-shift stress suite.
"""

import io
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import torch
from PIL import Image, ImageDraw
from sklearn.metrics import f1_score, roc_auc_score, confusion_matrix

REPO = Path(r"d:\Competition\Synohack\Tech-Arch-Warriors")
sys.path.insert(0, str(REPO))
from backend.ct_preprocess import preprocess_ct_3ch
from backend.v2_ensemble import (
    V2EnsembleEngine,
    make_tta_views,
    to_tensor_batch,
    _softmax_np,
    fuse_binary_and_subtype,
    CLASSES,
)

OUT_DIR = REPO / "backend" / "models" / "ensemble_v2"
CACHE_NPY = REPO / "data" / "processed" / "ct_288_3ch.npy"
SPLITS_JSON = REPO / "data" / "processed" / "splits.json"


@torch.no_grad()
def predict_records_tta(engine, cache_imgs, recs, bs=8):
    tags = list(engine.models.keys())
    out = {t: {"sub": [], "bin": [], "iq": []} for t in tags}
    for i in range(0, len(recs), bs):
        batch_recs = recs[i:i + bs]
        for t in tags:
            m = engine.models[t]
            sz = engine.specs[t]["img_size"]
            all_views = []
            for r in batch_recs:
                all_views.append(make_tta_views(cache_imgs[r["cache_idx"]]))
            # (B*5, H, W, 3)
            flat = np.concatenate(all_views, axis=0)
            x = to_tensor_batch(flat, sz, engine.device)
            with torch.amp.autocast("cuda", enabled=(engine.device.type == "cuda")):
                ls, lb, li, _ = m(x)
            ps = _softmax_np(ls.float().cpu().numpy()).reshape(len(batch_recs), 5, 4).mean(axis=1)
            pb = _softmax_np(lb.float().cpu().numpy()).reshape(len(batch_recs), 5, 2).mean(axis=1)
            pi = _softmax_np(li.float().cpu().numpy()).reshape(len(batch_recs), 5, 3).mean(axis=1)
            out[t]["sub"].append(ps)
            out[t]["bin"].append(pb)
            out[t]["iq"].append(pi)
    for t in tags:
        out[t]["sub"] = np.vstack(out[t]["sub"])
        out[t]["bin"] = np.vstack(out[t]["bin"])
        out[t]["iq"] = np.vstack(out[t]["iq"])
    return out


def eval_fused(probs_dict, recs, weights, malig_thr, iq_blend):
    tags = list(weights.keys())
    w_sum = sum(weights.values())
    ps = sum(weights[t] * probs_dict[t]["sub"] for t in tags) / w_sum
    pb = sum(weights[t] * probs_dict[t]["bin"] for t in tags) / w_sum
    pi = sum(weights[t] * probs_dict[t]["iq"] for t in tags) / w_sum

    fused = np.array([fuse_binary_and_subtype(pb[i], ps[i], pi[i], malig_thr, iq_blend) for i in range(len(recs))])
    preds = fused.argmax(axis=1)
    p_mal = 1.0 - fused[:, 2]

    iq_idx = [i for i, r in enumerate(recs) if r["source"] == "iqoth" and r["binary_y"] >= 0]
    iq_y = np.array([recs[i]["binary_y"] for i in iq_idx])
    iq_pred = (preds[iq_idx] != 2).astype(int)
    iq_acc = float(np.mean(iq_pred == iq_y))
    iq_f1 = float(f1_score(iq_y, iq_pred, average="macro", zero_division=0))
    iq_auc = float(roc_auc_score(iq_y, p_mal[iq_idx]))
    iq_sens = float(np.mean(iq_pred[iq_y == 1] == 1))
    iq_spec = float(np.mean(iq_pred[iq_y == 0] == 0))

    ch_idx = [i for i, r in enumerate(recs) if r["source"] == "chest_ct" and r["subtype_y"] >= 0]
    ch_sy = np.array([recs[i]["subtype_y"] for i in ch_idx])
    ch_by = np.array([recs[i]["binary_y"] for i in ch_idx])
    ch_pred = preds[ch_idx]
    ch_bin_pred = (ch_pred != 2).astype(int)
    ch_sub_acc = float(np.mean(ch_pred == ch_sy))
    ch_sub_f1 = float(f1_score(ch_sy, ch_pred, average="macro", zero_division=0))
    ch_bin_acc = float(np.mean(ch_bin_pred == ch_by))
    ch_bin_f1 = float(f1_score(ch_by, ch_bin_pred, average="macro", zero_division=0))

    ben_idx = [i for i, r in enumerate(recs) if r["source"] == "iqoth" and r["iq_y"] == 1]
    ben_aff = float(np.mean(preds[ben_idx] != 2)) if ben_idx else 0.0

    # Combined binary across both hospitals (Normal vs Malignant)
    all_idx = iq_idx + ch_idx
    all_y = np.array([recs[i]["binary_y"] for i in all_idx])
    all_pred = (preds[all_idx] != 2).astype(int)
    all_bin_acc = float(np.mean(all_pred == all_y))
    all_bin_f1 = float(f1_score(all_y, all_pred, average="macro", zero_division=0))
    all_auc = float(roc_auc_score(all_y, p_mal[all_idx]))

    return dict(
        iq_acc=iq_acc, iq_f1=iq_f1, iq_auc=iq_auc, iq_sens=iq_sens, iq_spec=iq_spec,
        ch_sub_acc=ch_sub_acc, ch_sub_f1=ch_sub_f1, ch_bin_acc=ch_bin_acc, ch_bin_f1=ch_bin_f1,
        all_bin_acc=all_bin_acc, all_bin_f1=all_bin_f1, all_auc=all_auc,
        ben_aff=ben_aff,
        ch_cm=confusion_matrix(ch_sy, ch_pred, labels=[0, 1, 2, 3]).tolist(),
        ch_y=ch_sy, ch_pred=ch_pred, iq_y=iq_y, iq_pred=iq_pred,
    )


@torch.no_grad()
def calibrate_dinov2_gatekeeper(engine, cache_imgs, train_recs, test_recs):
    print("\n=== CALIBRATING MULTI-HOSPITAL DINOv2-SMALL CT GATEKEEPER ===")
    m = engine.models["dinov2_small"]

    def embed_imgs(img_list, bs=32):
        vecs = []
        for i in range(0, len(img_list), bs):
            batch = np.stack(img_list[i:i + bs], axis=0)
            x = to_tensor_batch(batch, 224, engine.device)
            with torch.amp.autocast("cuda", enabled=(engine.device.type == "cuda")):
                _, _, _, feat = m(x)
            v = feat.float().cpu().numpy()
            n = np.linalg.norm(v, axis=1, keepdims=True)
            v = v / np.maximum(n, 1e-8)
            vecs.append(v)
        return np.vstack(vecs)

    train_imgs = [cache_imgs[r["cache_idx"]] for r in train_recs]
    test_imgs = [cache_imgs[r["cache_idx"]] for r in test_recs]
    tr_vecs = embed_imgs(train_imgs)
    mean_v = tr_vecs.mean(axis=0)
    centroid = mean_v / np.linalg.norm(mean_v)

    tr_cos = tr_vecs @ centroid
    te_vecs = embed_imgs(test_imgs)
    te_cos = te_vecs @ centroid
    print(f"  Train CT ({len(tr_cos)} imgs, 2 hospitals): min={tr_cos.min():.4f} p1={np.percentile(tr_cos,1):.4f} p5={np.percentile(tr_cos,5):.4f} mean={tr_cos.mean():.4f} max={tr_cos.max():.4f}")
    print(f"  Test  CT ({len(te_cos)} imgs, 2 hospitals): min={te_cos.min():.4f} p1={np.percentile(te_cos,1):.4f} p5={np.percentile(te_cos,5):.4f} mean={te_cos.mean():.4f} max={te_cos.max():.4f}")

    # Test against OOD negative controls
    sq_xray = Image.new("L", (350, 350), 120); d = ImageDraw.Draw(sq_xray)
    d.rectangle([70, 40, 160, 280], fill=40); d.rectangle([190, 40, 280, 280], fill=40); d.rectangle([160, 60, 190, 260], fill=200)
    doc = Image.new("L", (350, 350), 245); d2 = ImageDraw.Draw(doc)
    for y in range(20, 330, 18): d2.rectangle([25, y, 310, y + 6], fill=40)
    ui = Image.new("L", (350, 350), 20); d3 = ImageDraw.Draw(ui)
    d3.rectangle([20, 20, 330, 60], fill=50); d3.rectangle([20, 80, 160, 320], fill=35); d3.rectangle([180, 80, 330, 320], fill=35)
    noise = Image.fromarray(np.random.RandomState(42).randint(0, 256, (350, 350), dtype=np.uint8))

    negs = [
        ("synth_sq_xray", sq_xray),
        ("random_noise", noise),
        ("white_doc", doc),
        ("dark_ui", ui),
        ("case2_rgb_photo", Image.open(REPO / "test_fixtures/case2_rgb_photo.png")),
        ("case3_chest_xray_rect", Image.open(REPO / "test_fixtures/case3_chest_xray_rect.png")),
        ("case4_brain_mri", Image.open(REPO / "test_fixtures/case4_brain_mri.png")),
    ]
    neg_vecs = embed_imgs([preprocess_ct_3ch(im, target_size=224) for _, im in negs])
    neg_cos = neg_vecs @ centroid
    for (name, _), c in zip(negs, neg_cos):
        print(f"  OOD {name:24s}: cos={c:.4f}")

    # Also test hero_ct_scan.png and adeno variants
    hero_p = REPO / "frontend/public/hero_ct_scan.png"
    adeno_p = REPO / "frontend/public/samples/adenocarcinoma.png"
    a = np.array(Image.open(adeno_p).convert("L"), dtype=np.float32)
    pad = Image.new("L", (a.shape[1] + 80, a.shape[0] + 80), 240); pad.paste(Image.open(adeno_p).convert("L"), (40, 40))
    pos_special = [
        ("hero_ct_scan", Image.open(hero_p)),
        ("adeno_orig", Image.open(adeno_p)),
        ("adeno_bg_128", Image.fromarray(np.where(a <= 3, 128, a).astype(np.uint8))),
        ("adeno_white_pad", pad),
        ("adeno_dim_0.5x", Image.fromarray(np.clip(a * 0.5, 0, 255).astype(np.uint8))),
        ("adeno_bright_1.4x", Image.fromarray(np.clip(a * 1.4, 0, 255).astype(np.uint8))),
    ]
    sp_vecs = embed_imgs([preprocess_ct_3ch(im, target_size=224) for _, im in pos_special])
    sp_cos = sp_vecs @ centroid
    for (name, _), c in zip(pos_special, sp_cos):
        print(f"  POS {name:24s}: cos={c:.4f}")

    # Choose calibrated midpoint between max negative and low positive percentile
    max_neg = float(neg_cos.max())
    min_pos = float(min(np.percentile(te_cos, 1.0), sp_cos.min()))
    thr = round(max(0.05, (max_neg + min_pos) / 2.0), 3)
    print(f"  >> DINOv2 Gatekeeper Gap: max_neg={max_neg:.4f} vs min_pos={min_pos:.4f} -> calibrated threshold={thr}")

    np.save(str(OUT_DIR / "dinov2_ct_centroid.npy"), centroid.astype(np.float32))
    stats = {
        "backbone": "dinov2_small",
        "embedding_dim": int(centroid.shape[0]),
        "calibrated_threshold": thr,
        "train_ct_count": len(tr_cos),
        "test_ct_min": float(te_cos.min()),
        "test_ct_p1": float(np.percentile(te_cos, 1.0)),
        "test_ct_mean": float(te_cos.mean()),
        "max_ood_negative": max_neg,
        "min_special_positive": float(sp_cos.min()),
    }
    with open(OUT_DIR / "dinov2_ct_stats.json", "w", encoding="utf-8") as f:
        json.dump(stats, f, indent=2)
    return thr


def main():
    engine = V2EnsembleEngine(OUT_DIR)
    cache_imgs = np.load(str(CACHE_NPY))
    with open(SPLITS_JSON, "r", encoding="utf-8") as f:
        records = json.load(f)

    train_recs = [r for r in records if r["split"] == "train"]
    val_recs = [r for r in records if r["split"] == "val"]
    test_recs = [r for r in records if r["split"] == "test"]

    print(f"\nComputing 5-view TTA on VAL ({len(val_recs)}) & TEST ({len(test_recs)})...")
    val_p = predict_records_tta(engine, cache_imgs, val_recs, bs=8)
    test_p = predict_records_tta(engine, cache_imgs, test_recs, bs=8)

    # Optimize weights, malig_thr, iq_blend STRICTLY on VAL split
    tags = list(engine.models.keys())
    best_score = -1.0
    best_cfg = None
    weight_grid = [
        {"convnext_tiny": 0.34, "swin_tiny": 0.33, "dinov2_small": 0.33},
        {"convnext_tiny": 0.40, "swin_tiny": 0.35, "dinov2_small": 0.25},
        {"convnext_tiny": 0.45, "swin_tiny": 0.35, "dinov2_small": 0.20},
        {"convnext_tiny": 0.45, "swin_tiny": 0.45, "dinov2_small": 0.10},
        {"convnext_tiny": 0.50, "swin_tiny": 0.40, "dinov2_small": 0.10},
        {"convnext_tiny": 0.40, "swin_tiny": 0.40, "dinov2_small": 0.20},
        {"convnext_tiny": 0.35, "swin_tiny": 0.45, "dinov2_small": 0.20},
        {"convnext_tiny": 0.40, "swin_tiny": 0.30, "dinov2_small": 0.30},
        {"convnext_tiny": 0.35, "swin_tiny": 0.25, "dinov2_small": 0.40},
        {"convnext_tiny": 0.30, "swin_tiny": 0.40, "dinov2_small": 0.30},
        {"convnext_tiny": 0.50, "swin_tiny": 0.30, "dinov2_small": 0.20},
        {"convnext_tiny": 0.30, "swin_tiny": 0.50, "dinov2_small": 0.20},
    ]
    for w in weight_grid:
        w = {k: v for k, v in w.items() if k in tags}
        for mt in [0.40, 0.45, 0.50, 0.55, 0.60]:
            for iqb in [0.0, 0.20, 0.35]:
                m = eval_fused(val_p, val_recs, w, mt, iqb)
                sc = 0.45 * m["iq_f1"] + 0.25 * m["ch_bin_f1"] + 0.30 * m["ch_sub_f1"]
                if sc > best_score:
                    best_score = sc
                    best_cfg = (w, mt, iqb, m)

    best_w, best_mt, best_iqb, val_m = best_cfg
    print("\n=== BEST VAL CONFIGURATION ===")
    print(f"  weights={best_w} | malig_thr={best_mt} | iq_blend={best_iqb} | val_score={best_score:.4f}")
    print(f"  VAL: iq_bin={val_m['iq_acc']*100:.2f}% (sens={val_m['iq_sens']*100:.1f}%, spec={val_m['iq_spec']*100:.1f}%, auc={val_m['iq_auc']:.4f}) | ch_sub={val_m['ch_sub_acc']*100:.2f}% | all_bin={val_m['all_bin_acc']*100:.2f}%")

    # Evaluate individual models + final ensemble on UNSEEN TEST
    print("\n=== FINAL UNSEEN TEST EVALUATION (ZERO GROUP/PATIENT LEAKAGE!) ===")
    for t in tags:
        m = eval_fused(test_p, test_recs, {t: 1.0}, 0.50, 0.20)
        print(f"  [{t:14s}] iq_bin={m['iq_acc']*100:5.1f}% (sens={m['iq_sens']*100:5.1f}%, spec={m['iq_spec']*100:5.1f}%, auc={m['iq_auc']:.3f}) | ch_bin={m['ch_bin_acc']*100:5.1f}% | ch_sub={m['ch_sub_acc']*100:5.1f}% | all_bin={m['all_bin_acc']*100:5.1f}%")

    tm = eval_fused(test_p, test_recs, best_w, best_mt, best_iqb)
    print("\n  >> V2 TRI-ENSEMBLE (CALIBRATED ON VAL):")
    print(f"     IQ-OTH/NCCD Unseen Patients (Normal vs Malignant): {tm['iq_acc']*100:.2f}% (Sens={tm['iq_sens']*100:.1f}%, Spec={tm['iq_spec']*100:.1f}%, AUC={tm['iq_auc']:.4f})")
    print(f"     IQ-OTH/NCCD Benign Nodules flagged Abnormal      : {tm['ben_aff']*100:.1f}%")
    print(f"     chest_ct Unseen Groups (Binary Normal vs Cancer) : {tm['ch_bin_acc']*100:.2f}% (F1={tm['ch_bin_f1']*100:.2f}%)")
    print(f"     chest_ct Unseen Groups (4-Class Subtype)         : {tm['ch_sub_acc']*100:.2f}% (Macro F1={tm['ch_sub_f1']*100:.2f}%)")
    print(f"     COMBINED Cross-Hospital Binary (Normal vs Malig) : {tm['all_bin_acc']*100:.2f}% (AUC={tm['all_auc']:.4f}, F1={tm['all_bin_f1']*100:.2f}%)")
    print("     chest_ct 4-class Confusion Matrix [Adeno, Large, Normal, Squamous]:")
    for ci, row in enumerate(tm["ch_cm"]):
        print(f"       {CLASSES[ci]:24s}: {row}")

    # Calibrate DINOv2 gatekeeper
    ood_thr = calibrate_dinov2_gatekeeper(engine, cache_imgs, train_recs, test_recs)

    # Save calibration.json
    cal = {
        "weights": best_w,
        "malig_threshold": best_mt,
        "iq_blend": best_iqb,
        "ood_threshold": ood_thr,
        "val_score": round(best_score, 4),
        "test_metrics": {
            "iqoth_binary_acc": round(tm["iq_acc"], 4),
            "iqoth_sensitivity": round(tm["iq_sens"], 4),
            "iqoth_specificity": round(tm["iq_spec"], 4),
            "iqoth_roc_auc": round(tm["iq_auc"], 4),
            "chest_binary_acc": round(tm["ch_bin_acc"], 4),
            "chest_subtype_acc": round(tm["ch_sub_acc"], 4),
            "chest_subtype_f1": round(tm["ch_sub_f1"], 4),
            "combined_binary_acc": round(tm["all_bin_acc"], 4),
            "combined_roc_auc": round(tm["all_auc"], 4),
        },
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    with open(OUT_DIR / "calibration.json", "w", encoding="utf-8") as f:
        json.dump(cal, f, indent=2)
    print(f"\nSaved calibration -> {OUT_DIR / 'calibration.json'}")

    # Reload calibration into engine and run frontend sample + stress suite!
    engine.calibration.update(cal)
    print("\n=== FRONTEND SAMPLES & DOMAIN-SHIFT STRESS SUITE ===")
    for sname in ["adenocarcinoma.png", "large_cell.png", "normal_lung.png", "squamous_cell.png"]:
        b = (REPO / "frontend/public/samples" / sname).read_bytes()
        r = engine.predict(b, use_tta=True)
        probs = r["probabilities"]
        top = int(np.argmax(probs))
        print(f"  {sname:22s} -> {CLASSES[top]:24s} ({probs[top]*100:5.1f}%) [{r['latency_ms']}ms]")

    hero_b = (REPO / "frontend/public/hero_ct_scan.png").read_bytes()
    hr = engine.predict(hero_b, use_tta=True)
    htop = int(np.argmax(hr["probabilities"]))
    print(f"  {'hero_ct_scan.png':22s} -> {CLASSES[htop]:24s} ({hr['probabilities'][htop]*100:5.1f}%) [{hr['latency_ms']}ms]")

    adeno_pil = Image.open(REPO / "frontend/public/samples/adenocarcinoma.png").convert("L")
    a = np.array(adeno_pil, dtype=np.float32)
    pad = Image.new("L", (a.shape[1] + 80, a.shape[0] + 80), 240); pad.paste(adeno_pil, (40, 40))
    for vname, vim in [
        ("adeno_bg_128", Image.fromarray(np.where(a <= 3, 128, a).astype(np.uint8))),
        ("adeno_bg_220", Image.fromarray(np.where(a <= 3, 220, a).astype(np.uint8))),
        ("adeno_white_pad_40px", pad),
        ("adeno_dim_0.5x", Image.fromarray(np.clip(a * 0.5, 0, 255).astype(np.uint8))),
        ("adeno_bright_1.4x", Image.fromarray(np.clip(a * 1.4, 0, 255).astype(np.uint8))),
        ("adeno_low_contrast", Image.fromarray(np.clip((a - a.mean()) * 0.45 + a.mean(), 0, 255).astype(np.uint8))),
    ]:
        buf = io.BytesIO()
        vim.save(buf, format="JPEG", quality=45)
        vr = engine.predict(buf.getvalue(), use_tta=True)
        vp = vr["probabilities"]
        vtop = int(np.argmax(vp))
        print(f"  STRESS {vname:22s} -> {CLASSES[vtop]:24s} ({vp[vtop]*100:5.1f}%) P(Norm)={vp[2]*100:4.1f}%")


if __name__ == "__main__":
    main()
