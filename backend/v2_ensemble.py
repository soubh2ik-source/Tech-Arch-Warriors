"""
PulmoVision AI V2 — Inference & Multi-Hospital Gatekeeper Engine
Loads the scanner-invariant multi-task Tri-Ensemble:
  1. ConvNeXt-Tiny (288x288 modern ConvNet)
  2. Swin-Tiny     (224x224 Hierarchical Shifted-Window Transformer)
  3. DINOv2-Small  (224x224 Self-Supervised Foundation Model)

Also serves the DINOv2-Small multi-hospital CT manifold centroid gatekeeper
calibrated on 1,400+ axial CT slices across multiple hospitals/scanners.
"""

import json
import os
import time
from pathlib import Path
from typing import Dict, Any, Tuple, Optional

import cv2
import numpy as np
import torch
import torch.nn as nn
from transformers import AutoModel, AutoConfig

try:
    from backend.ct_preprocess import preprocess_ct_3ch
except ImportError:
    from ct_preprocess import preprocess_ct_3ch

DEFAULT_EXPLAIN_METHOD = "gradcam"

IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
IMAGENET_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)

CLASSES = [
    "Adenocarcinoma",
    "Large Cell Carcinoma",
    "Normal (Healthy Lung)",
    "Squamous Cell Carcinoma",
]

MODEL_DISPLAY = {
    "convnext_tiny": {
        "name": "Main model (40% vote)",
        "role": "Looks at fine lung texture and small spot outlines",
    },
    "swin_tiny": {
        "name": "Second model (40% vote)",
        "role": "Looks at both lungs as a whole",
    },
    "dinov2_small": {
        "name": "Third model (20% vote)",
        "role": "Helps handle scans from different machines",
    },
}


class MultiTaskCTModel(nn.Module):
    def __init__(self, hf_id: str, pool_mode: str = "pooler_or_mean", dropout: float = 0.0):
        super().__init__()
        self.hf_id = hf_id
        self.pool_mode = pool_mode
        cfg = AutoConfig.from_pretrained(hf_id)
        # All ensemble parameters are loaded from committed .pt state dicts with strict=True,
        # so build from config JSON only (no duplicate pretrained weight download required).
        self.backbone = AutoModel.from_config(cfg)
        hdim = getattr(cfg, "hidden_size", None)
        if hdim is None:
            hdim = cfg.hidden_sizes[-1]
        feat_dim = hdim * 2 if pool_mode == "cls_and_mean" else hdim
        self.feat_dim = feat_dim
        self.norm = nn.LayerNorm(feat_dim)
        self.drop = nn.Dropout(dropout)
        self.head_subtype = nn.Linear(feat_dim, 4)
        self.head_binary = nn.Linear(feat_dim, 2)
        self.head_iqoth = nn.Linear(feat_dim, 3)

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


def resolve_device(requested: Optional[str] = None) -> torch.device:
    """Selects inference device from PULMOAI_DEVICE=auto|cpu|cuda."""
    mode = (requested or os.environ.get("PULMOAI_DEVICE", "auto")).strip().lower()
    if mode == "cpu":
        return torch.device("cpu")
    if mode == "cuda":
        if not torch.cuda.is_available():
            raise RuntimeError("PULMOAI_DEVICE=cuda was requested, but CUDA is not available.")
        return torch.device("cuda")
    if mode != "auto":
        raise ValueError(f"Unsupported PULMOAI_DEVICE '{mode}'. Use auto, cpu, or cuda.")
    return torch.device("cuda" if torch.cuda.is_available() else "cpu")


def resolve_tta_views(requested: Optional[int] = None) -> int:
    """Reads optional PULMOAI_TTA_VIEWS (1, 3, or 5; default 5 matches current behavior)."""
    if requested is None:
        raw = os.environ.get("PULMOAI_TTA_VIEWS", "5").strip()
        try:
            n = int(raw) if raw else 5
        except ValueError:
            n = 5
    else:
        n = int(requested)
    if n not in (1, 3, 5):
        return 5
    return n


def make_tta_views(img_rgb_u8: np.ndarray, num_views: int = 5) -> np.ndarray:
    """Produces deterministic geometric & contrast TTA views (1, 3, or 5) from 3ch CT."""
    if num_views <= 1:
        return img_rgb_u8[None]
    h, w = img_rgb_u8.shape[:2]
    v1 = img_rgb_u8
    v2 = np.ascontiguousarray(img_rgb_u8[:, ::-1, :])
    ch, cw = int(h * 0.92), int(w * 0.92)
    sy, sx = (h - ch) // 2, (w - cw) // 2
    v3 = cv2.resize(img_rgb_u8[sy:sy + ch, sx:sx + cw], (w, h), interpolation=cv2.INTER_LINEAR)
    if num_views == 3:
        return np.stack([v1, v2, v3], axis=0)
    f = img_rgb_u8.astype(np.float32)
    mean = f.mean(axis=(0, 1), keepdims=True)
    v4 = np.clip((f - mean) * 1.12 + mean, 0.0, 255.0).astype(np.uint8)
    v5 = np.clip((f - mean) * 0.88 + mean, 0.0, 255.0).astype(np.uint8)
    return np.stack([v1, v2, v3, v4, v5], axis=0)


def to_tensor_batch(imgs_u8: np.ndarray, target_size: int, device: torch.device) -> torch.Tensor:
    out = []
    for im in imgs_u8:
        if im.shape[0] != target_size or im.shape[1] != target_size:
            im = cv2.resize(im, (target_size, target_size), interpolation=cv2.INTER_AREA)
        x = (im.astype(np.float32) / 255.0 - IMAGENET_MEAN) / IMAGENET_STD
        out.append(np.transpose(x, (2, 0, 1)))
    return torch.from_numpy(np.stack(out, axis=0)).to(device)


def _softmax_np(z: np.ndarray) -> np.ndarray:
    z = z - np.max(z, axis=-1, keepdims=True)
    e = np.exp(z)
    return e / np.sum(e, axis=-1, keepdims=True)


def fuse_binary_and_subtype(
    p_bin: np.ndarray,
    p_sub: np.ndarray,
    p_iq: Optional[np.ndarray] = None,
    malig_threshold: float = 0.50,
    iq_blend: float = 0.25,
) -> np.ndarray:
    """
    Combines cross-hospital binary Normal-vs-Malignant probability with 4-class subtype distribution.
    Optionally blends IQ-OTH head's P(Normal) vs P(Abnormal) for additional cross-scanner stability.
    """
    p_mal = float(p_bin[1])
    if p_iq is not None and iq_blend > 0.0:
        # IQ-OTH head: [Normal, Benign, Malignant] -> P(Normal) = p_iq[0], P(Non-normal) = 1 - p_iq[0]
        p_iq_abn = float(1.0 - p_iq[0])
        p_mal = (1.0 - iq_blend) * p_mal + iq_blend * p_iq_abn

    # Smooth probability recalibration around malig_threshold -> 0.50
    t = float(np.clip(malig_threshold, 0.20, 0.80))
    eps = 1e-6
    p_mal_c = float(np.clip(p_mal, eps, 1.0 - eps))
    logit = np.log(p_mal_c / (1.0 - p_mal_c)) - np.log(t / (1.0 - t))
    p_mal_cal = float(1.0 / (1.0 + np.exp(-logit)))
    p_norm_cal = 1.0 - p_mal_cal

    # Distribute malignant probability across [Adeno, Large, Squamous]
    c_scores = np.array([p_sub[0], p_sub[1], p_sub[3]], dtype=np.float64)
    c_sum = float(c_scores.sum())
    if c_sum < 1e-8:
        c_dist = np.array([1.0 / 3.0, 1.0 / 3.0, 1.0 / 3.0])
    else:
        c_dist = c_scores / c_sum

    fused = np.array([
        p_mal_cal * c_dist[0],
        p_mal_cal * c_dist[1],
        p_norm_cal,
        p_mal_cal * c_dist[2],
    ], dtype=np.float64)
    return fused / np.sum(fused)


class V2EnsembleEngine:
    def __init__(self, models_dir: Path):
        self.models_dir = Path(models_dir)
        self.device = resolve_device()
        self.tta_views = resolve_tta_views()
        self.ready = False
        if self.device.type == "cpu":
            raw_threads = os.environ.get("PULMOAI_CPU_THREADS", "0").strip()
            try:
                n_threads = int(raw_threads) if raw_threads else 0
            except ValueError:
                n_threads = 0
            if n_threads > 0:
                torch.set_num_threads(n_threads)
                print(f"[V2 Ensemble] Configured PyTorch CPU threads={n_threads}.")
        self.models: Dict[str, MultiTaskCTModel] = {}
        self.specs: Dict[str, Dict[str, Any]] = {}
        self.calibration: Dict[str, Any] = {
            "weights": {"convnext_tiny": 0.35, "swin_tiny": 0.30, "dinov2_small": 0.35},
            "malig_threshold": 0.50,
            "iq_blend": 0.25,
            "ood_threshold": 0.65,
        }
        self.dino_centroid: Optional[np.ndarray] = None
        self.gatekeeper_backbone: Optional[AutoModel] = None
        self.gatekeeper_threshold: float = 0.522
        self.triage_config: Optional[Dict[str, Any]] = None
        self.benign_config: Optional[Dict[str, Any]] = None
        self.conformal_config: Optional[Dict[str, Any]] = None
        self.conformal_fingerprint: Optional[str] = None
        self.model_fingerprint: Optional[str] = None
        self.explainer = None
        self._load_all()

    def _load_all(self):
        cal_path = self.models_dir / "calibration.json"
        if cal_path.exists():
            with open(cal_path, "r", encoding="utf-8") as f:
                self.calibration.update(json.load(f))

        manifest_path = self.models_dir / "manifest.json"
        if not manifest_path.exists():
            raise FileNotFoundError(f"Missing V2 manifest: {manifest_path}")
        with open(manifest_path, "r", encoding="utf-8") as f:
            manifest = json.load(f)

        for spec in manifest["models"]:
            tag = spec["tag"]
            ckpt_path = self.models_dir / f"{tag}.pt"
            if not ckpt_path.exists():
                continue
            ckpt = torch.load(str(ckpt_path), map_location="cpu", weights_only=False)
            model = MultiTaskCTModel(spec["hf_id"], pool_mode=spec["pool"], dropout=0.0)
            sd_fp32 = {k: (v.float() if v.is_floating_point() else v) for k, v in ckpt["state_dict"].items()}
            model.load_state_dict(sd_fp32, strict=True)
            model.to(self.device).eval()
            self.models[tag] = model
            self.specs[tag] = spec
            print(f"[V2 Ensemble] Loaded {tag} on {self.device} from {ckpt_path.name}")

        frozen_c_path = self.models_dir / "dinov2_frozen_centroid.npy"
        frozen_s_path = self.models_dir / "dinov2_frozen_stats.json"
        if frozen_c_path.exists():
            c = np.load(str(frozen_c_path)).astype(np.float32)
            self.dino_centroid = c / max(1e-8, float(np.linalg.norm(c)))
            if frozen_s_path.exists():
                with open(frozen_s_path, "r", encoding="utf-8") as f:
                    st = json.load(f)
                    self.gatekeeper_threshold = float(st.get("threshold", 0.522))
            self.gatekeeper_backbone = AutoModel.from_pretrained("facebook/dinov2-small").to(self.device).eval()
            print(f"[V2 Gatekeeper] Loaded FROZEN DINOv2-Small CT centroid ({c.shape[0]}-dim, thr={self.gatekeeper_threshold:.3f})")

        # Pre-warm all backbones + gatekeeper so the first user request is fast
        if self.models:
            dummy = torch.zeros((1, 3, 224, 224), dtype=torch.float32, device=self.device)
            with torch.inference_mode():
                for tag, m in self.models.items():
                    sz = self.specs[tag]["img_size"]
                    d = dummy if sz == 224 else torch.zeros((1, 3, sz, sz), dtype=torch.float32, device=self.device)
                    with torch.amp.autocast("cuda", enabled=(self.device.type == "cuda")):
                        m(d)
                if self.gatekeeper_backbone is not None:
                    with torch.amp.autocast("cuda", enabled=(self.device.type == "cuda")):
                        self.gatekeeper_backbone(pixel_values=dummy)
            print(f"[V2 Ensemble] Pre-warmed {len(self.models)}/3 backbones + gatekeeper on {self.device} (tta_views={self.tta_views}).")

        self.reload_triage_config()
        self.reload_benign_config()
        self.reload_conformal_config()
        try:
            from backend.decision import compute_model_fingerprint
        except ImportError:
            from decision import compute_model_fingerprint
        self.model_fingerprint = compute_model_fingerprint(
            models_dir=self.models_dir,
            tta_views=self.tta_views,
            calibration=self.calibration,
            classes=CLASSES,
        )
        print(f"[V2 Decision] Active model fingerprint: {self.model_fingerprint[:12]}...")

        if "convnext_tiny" in self.models:
            try:
                from backend.explain import ConvNeXtCAMExplainer, DEFAULT_EXPLAIN_METHOD as _def_m
            except ImportError:
                from explain import ConvNeXtCAMExplainer, DEFAULT_EXPLAIN_METHOD as _def_m
            global DEFAULT_EXPLAIN_METHOD
            DEFAULT_EXPLAIN_METHOD = _def_m
            cn_size = int(self.specs["convnext_tiny"].get("img_size", 288))
            self.explainer = ConvNeXtCAMExplainer(
                self.models["convnext_tiny"],
                img_size=cn_size,
                device=self.device,
            )
            print(f"[V2 Explain] Wrapped ConvNeXt-Tiny ({cn_size}px) for Grad-CAM / LayerCAM (default={DEFAULT_EXPLAIN_METHOD}).")

        self.ready = True

    def reload_triage_config(self, path: Optional[Path] = None) -> Optional[Dict[str, Any]]:
        try:
            from backend.confidence.triage import load_triage_config
        except ImportError:
            from confidence.triage import load_triage_config
        cfg_path = Path(path) if path is not None else (self.models_dir / "triage_config.json")
        self.triage_config = load_triage_config(cfg_path)
        if self.triage_config is not None:
            print(f"[V2 Triage] Loaded triage_config v{self.triage_config.get('version', 'unknown')} from {cfg_path.name}")
        else:
            print(f"[V2 Triage] Note: triage config not found at {cfg_path.name}; triage_state will report 'unavailable'.")
        return self.triage_config

    def reload_benign_config(self, path: Optional[Path] = None) -> Optional[Dict[str, Any]]:
        try:
            from backend.benign.check import load_benign_config, resolve_benign_mode
        except ImportError:
            from benign.check import load_benign_config, resolve_benign_mode
        cfg_path = Path(path) if path is not None else (self.models_dir / "benign_config.json")
        self.benign_config = load_benign_config(cfg_path)
        mode = resolve_benign_mode(self.benign_config)
        print(f"[V2 Benign] Loaded config={cfg_path.name if self.benign_config else 'missing'} -> mode='{mode}'.")
        return self.benign_config

    def reload_conformal_config(self, path: Optional[Path] = None) -> Optional[Dict[str, Any]]:
        try:
            from backend.conformal.config import compute_model_fingerprint, load_conformal_config
        except ImportError:
            from conformal.config import compute_model_fingerprint, load_conformal_config
        cfg_path = Path(path) if path is not None else (self.models_dir / "conformal_config.json")
        self.conformal_config = load_conformal_config(cfg_path)
        self.conformal_fingerprint = compute_model_fingerprint(
            models_dir=self.models_dir,
            tta_views=self.tta_views,
            calibration=self.calibration,
            triage_config=self.triage_config,
            classes=CLASSES,
        )
        if self.conformal_config is None:
            print(f"[V2 Conformal] Note: conformal config not found at {cfg_path.name}; prediction_set will report 'unavailable'.")
        elif str(self.conformal_config.get("fingerprint")) != str(self.conformal_fingerprint):
            print("[V2 Conformal] WARNING: fingerprint mismatch! prediction_set will report 'unavailable'.")
        else:
            print(
                f"[V2 Conformal] Loaded conformal_config v{self.conformal_config.get('version', 'unknown')} "
                f"({self.conformal_config.get('selected_name', self.conformal_config.get('method'))}, fingerprint matched)."
            )
        return self.conformal_config

    @torch.inference_mode()
    def check_ood_dinov2(self, image_bytes: bytes) -> Tuple[bool, Dict[str, Any]]:
        """Runs fast single-pass FROZEN DINOv2-Small CT manifold similarity check on preprocessed image."""
        t0 = time.perf_counter()
        if self.gatekeeper_backbone is None or self.dino_centroid is None:
            return True, {"tier2_skipped": True}

        proc = preprocess_ct_3ch(image_bytes, target_size=224)
        x = to_tensor_batch(proc[None], 224, self.device)
        with torch.amp.autocast("cuda", enabled=(self.device.type == "cuda")):
            h = self.gatekeeper_backbone(pixel_values=x).last_hidden_state[:, 0]
        vec = h.float().cpu().numpy()[0]
        vec = vec / max(1e-8, float(np.linalg.norm(vec)))
        cos = float(np.dot(vec, self.dino_centroid))
        thr = float(self.gatekeeper_threshold)
        dt = (time.perf_counter() - t0) * 1000.0
        return (cos >= thr), {
            "tier2_valid": cos >= thr,
            "cosine_similarity": round(cos, 4),
            "ood_threshold": round(thr, 3),
            "gatekeeper_backbone": "Frozen DINOv2-Small (multi-hospital, 1400 CT scans)",
            "tier2_latency_ms": round(dt, 2),
        }

    @torch.inference_mode()
    def predict(self, image_bytes: bytes, use_tta: bool = True, return_details: bool = False) -> Dict[str, Any]:
        """Runs scanner-invariant 3-channel preprocessing + multi-backbone TTA inference."""
        t0 = time.perf_counter()
        proc_288 = preprocess_ct_3ch(image_bytes, target_size=288)
        n_req = self.tta_views if use_tta else 1
        views = make_tta_views(proc_288, num_views=n_req)
        n_views = int(views.shape[0])

        weights = self.calibration.get("weights", {})
        malig_thr = float(self.calibration.get("malig_threshold", 0.50))
        iq_blend = float(self.calibration.get("iq_blend", 0.25))

        w_sum = 0.0
        ens_sub = np.zeros(4, dtype=np.float64)
        ens_bin = np.zeros(2, dtype=np.float64)
        ens_iq = np.zeros(3, dtype=np.float64)
        ens_sub_v = np.zeros((n_views, 4), dtype=np.float64)
        ens_bin_v = np.zeros((n_views, 2), dtype=np.float64)
        ens_iq_v = np.zeros((n_views, 3), dtype=np.float64)
        backbone_breakdown = {}
        member_probs = {}

        for tag, model in self.models.items():
            spec = self.specs[tag]
            w = float(weights.get(tag, 1.0 / max(1, len(self.models))))
            x = to_tensor_batch(views, spec["img_size"], self.device)
            with torch.amp.autocast("cuda", enabled=(self.device.type == "cuda")):
                ls, lb, li, _ = model(x)
            p_sub_v = _softmax_np(ls.float().cpu().numpy())
            p_bin_v = _softmax_np(lb.float().cpu().numpy())
            p_iq_v = _softmax_np(li.float().cpu().numpy())
            p_sub = p_sub_v.mean(axis=0)
            p_bin = p_bin_v.mean(axis=0)
            p_iq = p_iq_v.mean(axis=0)

            ens_sub += w * p_sub
            ens_bin += w * p_bin
            ens_iq += w * p_iq
            if return_details:
                ens_sub_v += w * p_sub_v
                ens_bin_v += w * p_bin_v
                ens_iq_v += w * p_iq_v
                member_probs[tag] = {
                    "p_bin": p_bin.tolist(),
                    "p_sub": p_sub.tolist(),
                    "p_iq": p_iq.tolist(),
                }
            w_sum += w

            m_probs = fuse_binary_and_subtype(p_bin, p_sub, p_iq, malig_thr, iq_blend)
            top_i = int(np.argmax(m_probs))
            meta_info = MODEL_DISPLAY.get(tag, {"name": tag, "role": "Backbone"})
            backbone_breakdown[tag] = {
                "name": meta_info["name"],
                "ensemble_weight": round(w, 3),
                "top_class": CLASSES[top_i],
                "confidence": float(m_probs[top_i]),
                "role": meta_info["role"],
                "p_normal": float(p_bin[0]),
                "p_malignant": float(p_bin[1]),
            }

        ens_sub /= max(1e-8, w_sum)
        ens_bin /= max(1e-8, w_sum)
        ens_iq /= max(1e-8, w_sum)

        final_probs = fuse_binary_and_subtype(ens_bin, ens_sub, ens_iq, malig_thr, iq_blend)
        dt_ms = int((time.perf_counter() - t0) * 1000)

        out = {
            "probabilities": final_probs.tolist(),
            "p_bin": ens_bin.tolist(),
            "p_sub": ens_sub.tolist(),
            "p_iq": ens_iq.tolist(),
            "backbones_v2": backbone_breakdown,
            "latency_ms": dt_ms,
            "device": str(self.device),
        }
        if return_details:
            ens_sub_v /= max(1e-8, w_sum)
            ens_bin_v /= max(1e-8, w_sum)
            ens_iq_v /= max(1e-8, w_sum)
            view_fused = np.stack(
                [fuse_binary_and_subtype(ens_bin_v[v], ens_sub_v[v], ens_iq_v[v], malig_thr, iq_blend) for v in range(n_views)],
                axis=0,
            )
            out["member_probs"] = member_probs
            out["view_probs_fused"] = view_fused
        return out

    def explain(
        self,
        image_bytes: bytes,
        target: str = "auto",
        method: Optional[str] = None,
        predicted_class: Optional[str] = None,
        palette: str = "turbo",
        alpha: float = 0.45,
    ) -> Dict[str, Any]:
        """Generates Grad-CAM / LayerCAM explanation using the already-loaded ConvNeXt-Tiny."""
        if self.explainer is None:
            raise RuntimeError("ConvNeXt-Tiny explainer is not initialized.")

        req_target = (target or "auto").strip()
        resolved_pred_class = predicted_class
        if req_target.lower() == "auto" and not resolved_pred_class:
            # Match the final ensemble decision (not just ConvNeXt-Tiny alone)
            pred = self.predict(image_bytes, use_tta=True)
            resolved_pred_class = CLASSES[int(np.argmax(pred["probabilities"]))]

        chosen_method = (method or DEFAULT_EXPLAIN_METHOD).strip().lower()
        return self.explainer.explain_bytes(
            image_bytes,
            target=req_target,
            method=chosen_method,
            predicted_class=resolved_pred_class,
            palette=palette,
            alpha=alpha,
        )
