"""
PulmoVision AI V2 — Multi-Task Scanner-Invariant Tri-Ensemble Trainer
Trains 3 architecturally distinct open-weights Hugging Face backbones on RTX 3050 CUDA:
  1. facebook/convnext-tiny-224     (288x288 modern ConvNet)
  2. microsoft/swin-tiny-patch4-window7-224 (224x224 Shifted-Window Transformer)
  3. facebook/dinov2-small          (224x224 Self-Supervised Foundation Model)

Multi-task objective eliminates single-hospital shortcuts:
  - head_subtype (4-class): Adeno, Large Cell, Normal, Squamous (chest_ct)
  - head_binary  (2-class): Normal vs Malignant (BOTH chest_ct + IQ-OTH/NCCD!)
  - head_iqoth   (3-class): Normal, Benign, Malignant (IQ-OTH/NCCD)

All splits are strictly leakage-free (grouped by scan series for chest_ct,
and grouped by Patient ID for IQ-OTH/NCCD).
"""

import json
import math
import os
import random
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.utils.data import Dataset, DataLoader
from sklearn.metrics import f1_score, roc_auc_score, confusion_matrix
from transformers import AutoModel, AutoConfig

REPO = Path(r"d:\Competition\Synohack\Tech-Arch-Warriors")
sys.path.insert(0, str(REPO))

CACHE_NPY = REPO / "data" / "processed" / "ct_288_3ch.npy"
SPLITS_JSON = REPO / "data" / "processed" / "splits.json"
OUT_DIR = REPO / "backend" / "models" / "ensemble_v2"
OUT_DIR.mkdir(parents=True, exist_ok=True)

SEED = 42
random.seed(SEED)
np.random.seed(SEED)
torch.manual_seed(SEED)
torch.cuda.manual_seed_all(SEED)

IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
IMAGENET_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)

MODEL_SPECS = [
    {
        "tag": "convnext_tiny",
        "hf_id": "facebook/convnext-tiny-224",
        "img_size": 288,
        "batch_size": 16,
        "epochs": 18,
        "lr_backbone": 5e-5,
        "lr_head": 5e-4,
        "weight_decay": 0.02,
        "pool": "pooler_or_mean",
    },
    {
        "tag": "swin_tiny",
        "hf_id": "microsoft/swin-tiny-patch4-window7-224",
        "img_size": 224,
        "batch_size": 16,
        "epochs": 18,
        "lr_backbone": 5e-5,
        "lr_head": 5e-4,
        "weight_decay": 0.02,
        "pool": "pooler_or_mean",
    },
    {
        "tag": "dinov2_small",
        "hf_id": "facebook/dinov2-small",
        "img_size": 224,
        "batch_size": 16,
        "epochs": 18,
        "lr_backbone": 2.5e-5,
        "lr_head": 5e-4,
        "weight_decay": 0.02,
        "pool": "cls_and_mean",
    },
]


def augment_ct(img: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Strong domain-randomization augmentations for internet CT generalization."""
    out = img.copy()
    h, w = out.shape[:2]

    # 1. Horizontal flip
    if rng.random() < 0.5:
        out = np.ascontiguousarray(out[:, ::-1, :])

    # 2. Random affine (rotation, scale, translation)
    angle = rng.uniform(-16.0, 16.0)
    scale = rng.uniform(0.86, 1.14)
    tx = rng.uniform(-0.07, 0.07) * w
    ty = rng.uniform(-0.07, 0.07) * h
    M = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), angle, scale)
    M[0, 2] += tx
    M[1, 2] += ty
    out = cv2.warpAffine(out, M, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)

    # 3. Photometric / CT window jitter (joint across 3 channels)
    if rng.random() < 0.85:
        alpha = rng.uniform(0.80, 1.22)  # contrast
        beta = rng.uniform(-18.0, 18.0)  # brightness
        gamma = rng.uniform(0.78, 1.28)
        f = out.astype(np.float32)
        mean = f.mean(axis=(0, 1), keepdims=True)
        f = (f - mean) * alpha + mean + beta
        f = np.clip(f, 0.0, 255.0) / 255.0
        f = np.power(f, gamma) * 255.0
        out = np.clip(f, 0.0, 255.0).astype(np.uint8)

    # 4. Random Gaussian noise
    if rng.random() < 0.35:
        sigma = rng.uniform(2.0, 9.0)
        noise = rng.normal(0.0, sigma, out.shape).astype(np.float32)
        out = np.clip(out.astype(np.float32) + noise, 0.0, 255.0).astype(np.uint8)

    # 5. Mild Gaussian blur
    if rng.random() < 0.25:
        out = cv2.GaussianBlur(out, (3, 3), sigmaX=rng.uniform(0.3, 1.0))

    # 6. Random JPEG compression artifact (web download robustness)
    if rng.random() < 0.30:
        q = int(rng.integers(38, 92))
        ok, enc = cv2.imencode(".jpg", out, [int(cv2.IMWRITE_JPEG_QUALITY), q])
        if ok:
            dec = cv2.imdecode(enc, cv2.IMREAD_COLOR)
            if dec is not None:
                out = dec

    # 7. Random small cutout (robustness to HUD reticles / annotations / text marks)
    if rng.random() < 0.25:
        ch = int(rng.uniform(0.05, 0.14) * h)
        cw = int(rng.uniform(0.05, 0.14) * w)
        y0 = int(rng.integers(0, max(1, h - ch)))
        x0 = int(rng.integers(0, max(1, w - cw)))
        fill = int(rng.choice([0, 128, 255]))
        out[y0:y0 + ch, x0:x0 + cw] = fill

    return out


class CTMultiTaskDataset(Dataset):
    def __init__(self, cache_imgs: np.ndarray, records: list, img_size: int, train: bool = False):
        self.cache_imgs = cache_imgs
        self.records = records
        self.img_size = img_size
        self.train = train
        self.rng = np.random.default_rng(SEED + (1 if train else 2))

    def __len__(self):
        return len(self.records)

    def __getitem__(self, idx):
        rec = self.records[idx]
        img = self.cache_imgs[rec["cache_idx"]]
        if self.train:
            img = augment_ct(img, self.rng)
        if img.shape[0] != self.img_size or img.shape[1] != self.img_size:
            img = cv2.resize(img, (self.img_size, self.img_size), interpolation=cv2.INTER_AREA)

        x = img.astype(np.float32) / 255.0
        x = (x - IMAGENET_MEAN) / IMAGENET_STD
        x = np.transpose(x, (2, 0, 1))  # CHW

        return (
            torch.from_numpy(x),
            torch.tensor(rec["subtype_y"], dtype=torch.long),
            torch.tensor(rec["binary_y"], dtype=torch.long),
            torch.tensor(rec["iq_y"], dtype=torch.long),
            torch.tensor(1.0 if rec["source"] == "iqoth" else 0.0, dtype=torch.float32),
        )


class MultiTaskCTModel(nn.Module):
    def __init__(self, hf_id: str, pool_mode: str = "pooler_or_mean", dropout: float = 0.3):
        super().__init__()
        self.hf_id = hf_id
        self.pool_mode = pool_mode
        cfg = AutoConfig.from_pretrained(hf_id)
        self.backbone = AutoModel.from_pretrained(hf_id, config=cfg)
        hdim = getattr(cfg, "hidden_size", None)
        if hdim is None:
            hdim = cfg.hidden_sizes[-1]
        feat_dim = hdim * 2 if pool_mode == "cls_and_mean" else hdim
        self.feat_dim = feat_dim
        self.norm = nn.LayerNorm(feat_dim)
        self.drop = nn.Dropout(dropout)
        self.head_subtype = nn.Linear(feat_dim, 4)  # Adeno, Large, Normal, Squamous
        self.head_binary = nn.Linear(feat_dim, 2)   # Normal vs Malignant (cross-hospital!)
        self.head_iqoth = nn.Linear(feat_dim, 3)    # Normal, Benign, Malignant

    def extract_features(self, pixel_values: torch.Tensor) -> torch.Tensor:
        out = self.backbone(pixel_values=pixel_values)
        if self.pool_mode == "cls_and_mean":
            seq = out.last_hidden_state
            cls_tok = seq[:, 0]
            patch_mean = seq[:, 1:].mean(dim=1)
            feat = torch.cat([cls_tok, patch_mean], dim=-1)
        else:
            if getattr(out, "pooler_output", None) is not None and out.pooler_output.ndim == 2:
                feat = out.pooler_output
            else:
                hs = out.last_hidden_state
                feat = hs.mean(dim=(-2, -1)) if hs.ndim == 4 else hs.mean(dim=1)
        return self.norm(feat)

    def forward(self, pixel_values: torch.Tensor):
        feat = self.extract_features(pixel_values)
        f = self.drop(feat)
        return self.head_subtype(f), self.head_binary(f), self.head_iqoth(f), feat


@torch.no_grad()
def evaluate_split(model, loader, device):
    model.eval()
    sub_logits, sub_y = [], []
    bin_logits, bin_y, bin_src = [], [], []
    iq_logits, iq_y = [], []

    for x, sy, by, iy, is_iq in loader:
        x = x.to(device, non_blocking=True)
        with torch.amp.autocast("cuda", enabled=(device.type == "cuda")):
            ls, lb, li, _ = model(x)
        ls = ls.float().cpu().numpy()
        lb = lb.float().cpu().numpy()
        li = li.float().cpu().numpy()
        sy = sy.numpy()
        by = by.numpy()
        iy = iy.numpy()
        is_iq = is_iq.numpy()

        ms = sy >= 0
        if ms.any():
            sub_logits.append(ls[ms])
            sub_y.append(sy[ms])
        mb = by >= 0
        if mb.any():
            bin_logits.append(lb[mb])
            bin_y.append(by[mb])
            bin_src.append(is_iq[mb])
        mi = iy >= 0
        if mi.any():
            iq_logits.append(li[mi])
            iq_y.append(iy[mi])

    def softmax_np(z):
        z = z - z.max(axis=1, keepdims=True)
        e = np.exp(z)
        return e / e.sum(axis=1, keepdims=True)

    metrics = {}
    if sub_logits:
        sl = np.vstack(sub_logits)
        sy_all = np.concatenate(sub_y)
        sp = softmax_np(sl)
        pred_s = sp.argmax(axis=1)
        metrics["chest_sub_acc"] = float(np.mean(pred_s == sy_all))
        metrics["chest_sub_f1"] = float(f1_score(sy_all, pred_s, average="macro", zero_division=0))
        metrics["chest_sub_logits"] = sl
        metrics["chest_sub_y"] = sy_all
    if bin_logits:
        bl = np.vstack(bin_logits)
        by_all = np.concatenate(bin_y)
        bs_all = np.concatenate(bin_src)
        bp = softmax_np(bl)
        pred_b = bp.argmax(axis=1)
        # Split by source
        miq = bs_all > 0.5
        mch = ~miq
        if miq.any():
            metrics["iq_bin_acc"] = float(np.mean(pred_b[miq] == by_all[miq]))
            metrics["iq_bin_f1"] = float(f1_score(by_all[miq], pred_b[miq], average="macro", zero_division=0))
            if len(np.unique(by_all[miq])) == 2:
                metrics["iq_bin_auc"] = float(roc_auc_score(by_all[miq], bp[miq, 1]))
        if mch.any():
            metrics["chest_bin_acc"] = float(np.mean(pred_b[mch] == by_all[mch]))
            metrics["chest_bin_f1"] = float(f1_score(by_all[mch], pred_b[mch], average="macro", zero_division=0))
        metrics["all_bin_acc"] = float(np.mean(pred_b == by_all))
        metrics["all_bin_f1"] = float(f1_score(by_all, pred_b, average="macro", zero_division=0))
    if iq_logits:
        il = np.vstack(iq_logits)
        iy_all = np.concatenate(iq_y)
        ip = softmax_np(il)
        pred_i = ip.argmax(axis=1)
        metrics["iq_3cls_acc"] = float(np.mean(pred_i == iy_all))
        metrics["iq_3cls_f1"] = float(f1_score(iy_all, pred_i, average="macro", zero_division=0))
    return metrics


def compute_class_weights(values, num_classes, device):
    arr = np.array([v for v in values if v >= 0], dtype=np.int64)
    counts = np.bincount(arr, minlength=num_classes).astype(np.float32)
    counts = np.maximum(counts, 1.0)
    w = counts.sum() / (num_classes * counts)
    w = np.clip(w, 0.5, 4.0)
    return torch.tensor(w, dtype=torch.float32, device=device)


def train_one_model(spec, cache_imgs, records, device):
    print("\n" + "=" * 72)
    print(f"TRAINING: {spec['tag']} ({spec['hf_id']}) | img={spec['img_size']} | epochs={spec['epochs']}")
    print("=" * 72)

    train_recs = [r for r in records if r["split"] == "train"]
    val_recs = [r for r in records if r["split"] == "val"]
    test_recs = [r for r in records if r["split"] == "test"]

    train_ds = CTMultiTaskDataset(cache_imgs, train_recs, spec["img_size"], train=True)
    val_ds = CTMultiTaskDataset(cache_imgs, val_recs, spec["img_size"], train=False)
    test_ds = CTMultiTaskDataset(cache_imgs, test_recs, spec["img_size"], train=False)

    train_loader = DataLoader(train_ds, batch_size=spec["batch_size"], shuffle=True, num_workers=0, pin_memory=True, drop_last=False)
    val_loader = DataLoader(val_ds, batch_size=spec["batch_size"] * 2, shuffle=False, num_workers=0, pin_memory=True)
    test_loader = DataLoader(test_ds, batch_size=spec["batch_size"] * 2, shuffle=False, num_workers=0, pin_memory=True)

    model = MultiTaskCTModel(spec["hf_id"], pool_mode=spec["pool"], dropout=0.30).to(device)

    w_sub = compute_class_weights([r["subtype_y"] for r in train_recs], 4, device)
    w_bin = compute_class_weights([r["binary_y"] for r in train_recs], 2, device)
    w_iq = compute_class_weights([r["iq_y"] for r in train_recs], 3, device)
    print(f"  Class weights | sub={np.round(w_sub.cpu().numpy(),2).tolist()} bin={np.round(w_bin.cpu().numpy(),2).tolist()} iq={np.round(w_iq.cpu().numpy(),2).tolist()}")

    ce_sub = nn.CrossEntropyLoss(weight=w_sub, label_smoothing=0.05, reduction="none")
    ce_bin = nn.CrossEntropyLoss(weight=w_bin, label_smoothing=0.04, reduction="none")
    ce_iq = nn.CrossEntropyLoss(weight=w_iq, label_smoothing=0.05, reduction="none")

    head_params = list(model.norm.parameters()) + list(model.head_subtype.parameters()) + list(model.head_binary.parameters()) + list(model.head_iqoth.parameters())
    optimizer = torch.optim.AdamW([
        {"params": model.backbone.parameters(), "lr": spec["lr_backbone"]},
        {"params": head_params, "lr": spec["lr_head"]},
    ], weight_decay=spec["weight_decay"])

    total_epochs = spec["epochs"]
    warmup_epochs = 2

    def lr_lambda(ep):
        if ep < warmup_epochs:
            return float(ep + 1) / float(warmup_epochs)
        progress = float(ep - warmup_epochs) / float(max(1, total_epochs - warmup_epochs))
        return 0.05 + 0.95 * 0.5 * (1.0 + math.cos(math.pi * progress))

    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, lr_lambda)
    scaler = torch.amp.GradScaler("cuda", enabled=(device.type == "cuda"))

    best_score = -1.0
    best_epoch = -1
    best_state_path = OUT_DIR / f"{spec['tag']}.pt"

    for ep in range(1, total_epochs + 1):
        t0 = time.time()
        model.train()
        loss_sum = 0.0
        n_steps = 0

        for x, sy, by, iy, is_iq in train_loader:
            x = x.to(device, non_blocking=True)
            sy = sy.to(device, non_blocking=True)
            by = by.to(device, non_blocking=True)
            iy = iy.to(device, non_blocking=True)
            is_iq = is_iq.to(device, non_blocking=True)

            optimizer.zero_grad(set_to_none=True)
            with torch.amp.autocast("cuda", enabled=(device.type == "cuda")):
                ls, lb, li, _ = model(x)
                loss = torch.tensor(0.0, device=device)

                ms = sy >= 0
                if ms.any():
                    loss = loss + 0.80 * ce_sub(ls[ms], sy[ms]).mean()

                mb = by >= 0
                if mb.any():
                    # Slight boost (1.35x) on IQ-OTH samples so cross-hospital signal dominates shortcut
                    sw = torch.where(is_iq[mb] > 0.5, 1.35, 1.0)
                    l_b = (ce_bin(lb[mb], by[mb]) * sw).sum() / sw.sum()
                    loss = loss + 1.10 * l_b

                mi = iy >= 0
                if mi.any():
                    loss = loss + 0.45 * ce_iq(li[mi], iy[mi]).mean()

            scaler.scale(loss).backward()
            scaler.unscale_(optimizer)
            torch.nn.utils.clip_grad_norm_(model.parameters(), 2.0)
            scaler.step(optimizer)
            scaler.update()

            loss_sum += float(loss.item())
            n_steps += 1

        scheduler.step()
        val_m = evaluate_split(model, val_loader, device)
        score = (
            0.45 * val_m.get("iq_bin_f1", 0.0)
            + 0.25 * val_m.get("chest_bin_f1", 0.0)
            + 0.30 * val_m.get("chest_sub_f1", 0.0)
        )
        dt = time.time() - t0
        mark = ""
        if score > best_score:
            best_score = score
            best_epoch = ep
            # Save fp16 state_dict to keep disk lean (~45-55 MB per model!)
            sd_half = {k: (v.detach().cpu().half() if v.is_floating_point() else v.detach().cpu()) for k, v in model.state_dict().items()}
            torch.save({"state_dict": sd_half, "spec": spec, "val_score": best_score, "epoch": ep}, str(best_state_path))
            mark = " *BEST*"
        print(
            f"  Ep {ep:02d}/{total_epochs:02d} ({dt:4.1f}s) loss={loss_sum/max(1,n_steps):.4f} | "
            f"VAL iq_bin_f1={val_m.get('iq_bin_f1',0)*100:5.1f}% (auc={val_m.get('iq_bin_auc',0):.3f}) "
            f"ch_bin_f1={val_m.get('chest_bin_f1',0)*100:5.1f}% ch_sub_f1={val_m.get('chest_sub_f1',0)*100:5.1f}% "
            f"iq3={val_m.get('iq_3cls_acc',0)*100:5.1f}% | score={score:.4f}{mark}"
        )

    # Load best checkpoint and evaluate on TEST
    ckpt = torch.load(str(best_state_path), map_location=device, weights_only=False)
    sd_fp32 = {k: (v.float() if v.is_floating_point() else v) for k, v in ckpt["state_dict"].items()}
    model.load_state_dict(sd_fp32)
    test_m = evaluate_split(model, test_loader, device)
    sz_mb = best_state_path.stat().st_size / 1e6
    print(f"\n  >> [{spec['tag']}] Best Ep {best_epoch} (val_score={best_score:.4f}, size={sz_mb:.1f} MB)")
    print(
        f"     TEST: iq_bin_acc={test_m.get('iq_bin_acc',0)*100:.2f}% (f1={test_m.get('iq_bin_f1',0)*100:.2f}%, auc={test_m.get('iq_bin_auc',0):.4f}) | "
        f"ch_bin_acc={test_m.get('chest_bin_acc',0)*100:.2f}% | ch_sub_acc={test_m.get('chest_sub_acc',0)*100:.2f}% (f1={test_m.get('chest_sub_f1',0)*100:.2f}%) | "
        f"iq3_acc={test_m.get('iq_3cls_acc',0)*100:.2f}%"
    )
    del model
    torch.cuda.empty_cache()
    return {
        "tag": spec["tag"],
        "best_epoch": best_epoch,
        "val_score": best_score,
        "test_iq_bin_acc": test_m.get("iq_bin_acc", 0.0),
        "test_iq_bin_auc": test_m.get("iq_bin_auc", 0.0),
        "test_ch_bin_acc": test_m.get("chest_bin_acc", 0.0),
        "test_ch_sub_acc": test_m.get("chest_sub_acc", 0.0),
        "test_ch_sub_f1": test_m.get("chest_sub_f1", 0.0),
        "test_all_bin_acc": test_m.get("all_bin_acc", 0.0),
        "size_mb": round(sz_mb, 1),
    }


def main():
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"Training device: {device} ({torch.cuda.get_device_name(0) if device.type == 'cuda' else 'CPU'})")
    cache_imgs = np.load(str(CACHE_NPY))
    with open(SPLITS_JSON, "r", encoding="utf-8") as f:
        records = json.load(f)
    print(f"Loaded cache {cache_imgs.shape}, records={len(records)}")

    summaries = []
    for spec in MODEL_SPECS:
        summaries.append(train_one_model(spec, cache_imgs, records, device))

    # Save manifest
    manifest = {
        "version": "v2_multitask_scanner_invariant",
        "models": MODEL_SPECS,
        "results": summaries,
        "classes": ["Adenocarcinoma", "Large Cell Carcinoma", "Normal (Healthy Lung)", "Squamous Cell Carcinoma"],
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    with open(OUT_DIR / "manifest.json", "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
    print("\n=== ALL 3 MODELS FINISHED ===")
    for s in summaries:
        print(f"  {s['tag']:15s}: iq_bin={s['test_iq_bin_acc']*100:5.1f}% (auc={s['test_iq_bin_auc']:.3f}) ch_bin={s['test_ch_bin_acc']*100:5.1f}% ch_sub={s['test_ch_sub_acc']*100:5.1f}% all_bin={s['test_all_bin_acc']*100:5.1f}% ({s['size_mb']} MB)")


if __name__ == "__main__":
    main()
