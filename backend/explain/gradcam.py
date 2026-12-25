"""
PulmoAI V2 — Grad-CAM & LayerCAM Explainer for ConvNeXt-Tiny
Wraps the already-loaded ConvNeXt-Tiny instance in V2EnsembleEngine without loading
a second copy of the weights. Runs strictly in fp32 with autocast disabled, eval mode,
temporary forward/backward hooks removed in finally, and a threading.Lock for safety.
"""

import io
import threading
import time
from typing import Dict, Any, Tuple, Optional, Union
from pathlib import Path

import cv2
import numpy as np
import torch
from PIL import Image

try:
    from backend.ct_preprocess import preprocess_ct_3ch, PreprocessTransform
    from backend.v2_ensemble import IMAGENET_MEAN, IMAGENET_STD, CLASSES
except ImportError:
    from ct_preprocess import preprocess_ct_3ch, PreprocessTransform
    from v2_ensemble import IMAGENET_MEAN, IMAGENET_STD, CLASSES

from .lung_mask import compute_lung_focus
from .render import encode_grayscale_png_b64, render_overlay_png_b64

# Default method is confirmed/updated empirically in Phase 4 (evaluate_gradcam.py)
DEFAULT_EXPLAIN_METHOD = "gradcam"

SUPPORTED_METHODS = ("gradcam", "layercam")

SUBTYPE_ALIASES = {
    "adenocarcinoma": 0,
    "adeno": 0,
    "large cell carcinoma": 1,
    "large_cell": 1,
    "large cell": 1,
    "large": 1,
    "normal (healthy lung)": 2,
    "normal": 2,
    "healthy": 2,
    "squamous cell carcinoma": 3,
    "squamous_cell": 3,
    "squamous cell": 3,
    "squamous": 3,
}


def inverse_map_to_original(cam_canvas: np.ndarray, transform: PreprocessTransform) -> np.ndarray:
    """
    Maps a heatmap from the padded square model canvas (target_size x target_size)
    back into the original uploaded image's pixel space (orig_h x orig_w).
    Everything outside analysis_box is strictly zero.
    """
    y_pad0 = transform.pad_y0
    x_pad0 = transform.pad_x0
    nh = transform.resized_h
    nw = transform.resized_w

    inner = cam_canvas[y_pad0:y_pad0 + nh, x_pad0:x_pad0 + nw]
    x0, y0, x1, y1 = transform.analysis_box
    cw = max(1, x1 - x0)
    ch = max(1, y1 - y0)

    interp = cv2.INTER_CUBIC if (cw > nw or ch > nh) else cv2.INTER_AREA
    restored = cv2.resize(inner.astype(np.float32), (cw, ch), interpolation=interp)
    restored = np.clip(restored, 0.0, 1.0)

    out = np.zeros((transform.orig_h, transform.orig_w), dtype=np.float32)
    out[y0:y1, x0:x1] = restored
    return out


def _decode_rgb_u8(image_input: Union[bytes, str, Path, Image.Image, np.ndarray]) -> np.ndarray:
    if isinstance(image_input, (str, Path)):
        return np.array(Image.open(str(image_input)).convert("RGB"), dtype=np.uint8)
    if isinstance(image_input, bytes):
        return np.array(Image.open(io.BytesIO(image_input)).convert("RGB"), dtype=np.uint8)
    if isinstance(image_input, Image.Image):
        return np.array(image_input.convert("RGB"), dtype=np.uint8)
    if isinstance(image_input, np.ndarray):
        arr = np.clip(image_input, 0, 255).astype(np.uint8)
        if arr.ndim == 2:
            return np.stack([arr, arr, arr], axis=-1)
        return arr[:, :, :3]
    raise ValueError(f"Unsupported image input type: {type(image_input)}")


def resolve_target(
    target: str,
    bin_logits: torch.Tensor,
    sub_logits: torch.Tensor,
    predicted_class: Optional[str] = None,
) -> Tuple[torch.Tensor, Dict[str, Any]]:
    """
    Resolves target selector string into (target_logit_scalar, metadata_dict).
    Supported:
      - 'auto': matches final ensemble decision via head_binary
      - 'malignant': head_binary index 1
      - 'normal': head_binary index 0
      - 'subtype:<ClassName>': head_subtype index 0..3
    """
    raw = (target or "auto").strip()
    low = raw.lower()

    p_bin = torch.softmax(bin_logits, dim=-1)[0]
    p_sub = torch.softmax(sub_logits, dim=-1)[0]

    if low == "auto":
        if predicted_class is not None:
            is_normal = "normal" in predicted_class.lower()
        else:
            is_normal = int(torch.argmax(p_bin).item()) == 0
        idx = 0 if is_normal else 1
        cls_name = "Normal" if is_normal else "Malignant"
        return bin_logits[0, idx], {
            "head": "head_binary",
            "class": cls_name,
            "requested": "auto",
            "probability": round(float(p_bin[idx].item()), 6),
        }

    if low == "malignant":
        return bin_logits[0, 1], {
            "head": "head_binary",
            "class": "Malignant",
            "requested": "malignant",
            "probability": round(float(p_bin[1].item()), 6),
        }

    if low == "normal":
        return bin_logits[0, 0], {
            "head": "head_binary",
            "class": "Normal",
            "requested": "normal",
            "probability": round(float(p_bin[0].item()), 6),
        }

    if low.startswith("subtype:"):
        sub_name = low.split(":", 1)[1].strip()
        if sub_name not in SUBTYPE_ALIASES:
            raise ValueError(f"Unknown subtype target '{raw}'. Valid: {CLASSES}")
        idx = SUBTYPE_ALIASES[sub_name]
        return sub_logits[0, idx], {
            "head": "head_subtype",
            "class": CLASSES[idx],
            "requested": raw,
            "probability": round(float(p_sub[idx].item()), 6),
        }

    raise ValueError(f"Invalid explain target '{target}'. Use auto, malignant, normal, or subtype:<ClassName>.")


class ConvNeXtCAMExplainer:
    """
    Thread-safe Grad-CAM / LayerCAM wrapper around an already-loaded ConvNeXt-Tiny MultiTaskCTModel.
    """

    def __init__(
        self,
        model: torch.nn.Module,
        img_size: int = 288,
        device: Optional[torch.device] = None,
        lock: Optional[threading.Lock] = None,
    ):
        self.model = model
        self.img_size = int(img_size)
        self.device = device or next(model.parameters()).device
        self._lock = lock or threading.Lock()
        self.model_name = "convnext_tiny"

    def _get_target_module(self, method: str) -> torch.nn.Module:
        stages = self.model.backbone.encoder.stages
        if method == "gradcam":
            return stages[3]  # Final stage: (1, 768, 9, 9) at 288px
        if method == "layercam":
            return stages[2]  # Stage 3: (1, 384, 18, 18) at 288px
        raise ValueError(f"Unsupported explain method '{method}'. Expected one of {SUPPORTED_METHODS}.")

    def _preprocess_tensor(self, proc_u8: np.ndarray) -> torch.Tensor:
        x = (proc_u8.astype(np.float32) / 255.0 - IMAGENET_MEAN) / IMAGENET_STD
        x = np.transpose(x, (2, 0, 1))
        return torch.from_numpy(x[None]).to(device=self.device, dtype=torch.float32)

    def _compute_cam_from_tensor(
        self,
        proc_u8: np.ndarray,
        body_mask_canvas: np.ndarray,
        target: str = "auto",
        method: str = DEFAULT_EXPLAIN_METHOD,
        predicted_class: Optional[str] = None,
        smooth_sigma: float = 1.0,
    ) -> Tuple[np.ndarray, float, Dict[str, Any]]:
        """
        Runs a single fp32 forward+backward pass with hooks attached in try/finally.
        Returns (cam_288_01, raw_peak, target_meta).
        """
        method_l = (method or DEFAULT_EXPLAIN_METHOD).strip().lower()
        target_module = self._get_target_module(method_l)

        captured_act: Dict[str, torch.Tensor] = {}
        captured_grad: Dict[str, torch.Tensor] = {}

        def fwd_hook(_mod, _inp, out):
            tensor = out[0] if isinstance(out, (tuple, list)) else out
            captured_act["val"] = tensor

        def bwd_hook(_mod, _grad_in, grad_out):
            tensor = grad_out[0] if isinstance(grad_out, (tuple, list)) else grad_out
            captured_grad["val"] = tensor

        with self._lock:
            was_training = self.model.training
            self.model.eval()
            h_fwd = target_module.register_forward_hook(fwd_hook)
            h_bwd = target_module.register_full_backward_hook(bwd_hook)
            try:
                with torch.enable_grad():
                    with torch.amp.autocast("cuda", enabled=False):
                        x = self._preprocess_tensor(proc_u8).requires_grad_(True)
                        ls, lb, _li, _feat = self.model(x)
                        score, target_meta = resolve_target(target, lb, ls, predicted_class=predicted_class)
                        self.model.zero_grad(set_to_none=True)
                        score.backward()

                if "val" not in captured_act or "val" not in captured_grad:
                    raise RuntimeError(f"CAM hooks did not capture activations/gradients for method='{method_l}'.")

                act = captured_act["val"].detach().float()[0].cpu().numpy()   # (C, H, W)
                grad = captured_grad["val"].detach().float()[0].cpu().numpy() # (C, H, W)
            finally:
                h_fwd.remove()
                h_bwd.remove()
                self.model.zero_grad(set_to_none=True)
                captured_act.clear()
                captured_grad.clear()
                if was_training:
                    self.model.train()

        if method_l == "gradcam":
            weights = np.mean(grad, axis=(1, 2), keepdims=True)
            cam = np.sum(weights * act, axis=0)
        else:
            # LayerCAM: element-wise positive gradient weighting
            cam = np.sum(np.maximum(grad, 0.0) * act, axis=0)

        cam = np.maximum(cam, 0.0).astype(np.float32)
        raw_peak = float(np.max(cam)) if cam.size else 0.0

        # Bicubic upsample to model input size
        cam_up = cv2.resize(cam, (self.img_size, self.img_size), interpolation=cv2.INTER_CUBIC)
        cam_up = np.maximum(cam_up, 0.0)

        # Light Gaussian smoothing
        if smooth_sigma > 0.0:
            cam_up = cv2.GaussianBlur(cam_up, (0, 0), sigmaX=smooth_sigma, sigmaY=smooth_sigma)

        # Zero outside body mask so heat cannot sit on borders
        bm = body_mask_canvas.astype(bool)
        cam_up = np.where(bm, cam_up, 0.0)

        # Per-image min-max normalization inside body mask to [0, 1]
        if np.any(bm):
            vals = cam_up[bm]
            vmin = float(np.min(vals))
            vmax = float(np.max(vals))
            if vmax - vmin > 1e-8:
                normed = (cam_up - vmin) / (vmax - vmin)
                cam_288 = np.where(bm, np.clip(normed, 0.0, 1.0), 0.0).astype(np.float32)
            else:
                cam_288 = np.zeros_like(cam_up, dtype=np.float32)
        else:
            cam_288 = np.zeros_like(cam_up, dtype=np.float32)

        return cam_288, raw_peak, target_meta

    def explain_preprocessed(
        self,
        proc_u8: np.ndarray,
        body_mask_canvas: Optional[np.ndarray] = None,
        target: str = "auto",
        method: str = DEFAULT_EXPLAIN_METHOD,
        predicted_class: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Fast helper for evaluation scripts operating directly on cached 288x288x3 arrays."""
        if body_mask_canvas is None:
            body_mask_canvas = proc_u8[:, :, 0] > 0
        cam_288, raw_peak, target_meta = self._compute_cam_from_tensor(
            proc_u8=proc_u8,
            body_mask_canvas=body_mask_canvas,
            target=target,
            method=method,
            predicted_class=predicted_class,
        )
        lung_focus, lung_mask = compute_lung_focus(cam_288, proc_u8[:, :, 0], body_mask_canvas)
        return {
            "cam_288": cam_288,
            "raw_peak": raw_peak,
            "target": target_meta,
            "lung_focus": lung_focus,
            "lung_mask_288": lung_mask,
        }

    def explain_bytes(
        self,
        image_input: Union[bytes, str, Path, Image.Image, np.ndarray],
        target: str = "auto",
        method: str = DEFAULT_EXPLAIN_METHOD,
        predicted_class: Optional[str] = None,
        palette: str = "turbo",
        alpha: float = 0.45,
    ) -> Dict[str, Any]:
        """
        End-to-end in-memory explainability pass: preprocesses canonical view, runs
        ConvNeXt-Tiny CAM, inverse-maps to original pixel space, computes approximate
        lung focus, and returns API-ready JSON payload (never writes image to disk).
        """
        t0 = time.perf_counter()
        orig_rgb = _decode_rgb_u8(image_input)
        proc_u8, transform = preprocess_ct_3ch(
            orig_rgb, target_size=self.img_size, return_transform=True
        )

        cam_288, raw_peak, target_meta = self._compute_cam_from_tensor(
            proc_u8=proc_u8,
            body_mask_canvas=transform.body_mask_canvas,
            target=target,
            method=method,
            predicted_class=predicted_class,
        )

        cam_orig = inverse_map_to_original(cam_288, transform)
        lung_focus, _lung_mask = compute_lung_focus(
            cam_288, proc_u8[:, :, 0], transform.body_mask_canvas
        )

        heatmap_b64 = encode_grayscale_png_b64(cam_orig)
        overlay_b64 = render_overlay_png_b64(orig_rgb, cam_orig, alpha=alpha, palette=palette)
        latency_ms = int(round((time.perf_counter() - t0) * 1000.0))

        return {
            "method": (method or DEFAULT_EXPLAIN_METHOD).strip().lower(),
            "model": self.model_name,
            "target": target_meta,
            "heatmap_png_b64": heatmap_b64,
            "overlay_png_b64": overlay_b64,
            "analysis_box": transform.to_analysis_box_dict(),
            "image_size": {"width": int(transform.orig_w), "height": int(transform.orig_h)},
            "raw_peak": round(raw_peak, 6),
            "lung_focus": lung_focus,
            "notes": [
                "Heatmap intensities are min-max normalized relative within this scan.",
                "Generated from ConvNeXt-Tiny (40% of ensemble vote) on the canonical non-TTA view.",
                "Lung-focus score uses an approximate classical threshold-based lung mask.",
                "Not a lesion segmentation and not diagnostic evidence. Research use only.",
            ],
            "latency_ms": latency_ms,
        }
