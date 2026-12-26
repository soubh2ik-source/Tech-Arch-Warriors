"""
Rendering & PNG encoding helpers for Grad-CAM / LayerCAM overlays.
"""

import base64
import cv2
import numpy as np


def _ensure_rgb_u8(image: np.ndarray) -> np.ndarray:
    arr = np.clip(image, 0, 255).astype(np.uint8)
    if arr.ndim == 2:
        return np.stack([arr, arr, arr], axis=-1)
    if arr.shape[2] == 4:
        return arr[:, :, :3]
    return arr


def colorize_heatmap(heatmap_01: np.ndarray, palette: str = "turbo") -> np.ndarray:
    """Maps a [0, 1] 2D heatmap to an RGB uint8 image using Turbo or Grayscale."""
    h_u8 = np.clip(np.round(heatmap_01 * 255.0), 0, 255).astype(np.uint8)
    pal = (palette or "turbo").strip().lower()
    if pal in ("grayscale", "gray", "grey"):
        return np.stack([h_u8, h_u8, h_u8], axis=-1)
    bgr = cv2.applyColorMap(h_u8, cv2.COLORMAP_TURBO)
    return cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)


def blend_overlay(
    original_rgb_u8: np.ndarray,
    heatmap_01: np.ndarray,
    alpha: float = 0.45,
    palette: str = "turbo",
) -> np.ndarray:
    """
    Blends colorized heatmap over the original RGB image using heatmap-weighted opacity
    (zero heat stays transparent so scan anatomy and borders remain crisp).
    """
    base = _ensure_rgb_u8(original_rgb_u8).astype(np.float32)
    hmap = np.clip(heatmap_01.astype(np.float32), 0.0, 1.0)
    if hmap.shape[:2] != base.shape[:2]:
        hmap = cv2.resize(hmap, (base.shape[1], base.shape[0]), interpolation=cv2.INTER_LINEAR)
    cmap = colorize_heatmap(hmap, palette=palette).astype(np.float32)

    a = float(np.clip(alpha, 0.0, 1.0))
    # Smooth attention-weighted blend so background/un-attended tissue stays clear
    w = (a * np.clip(hmap, 0.0, 1.0))[..., None]
    out = base * (1.0 - w) + cmap * w
    return np.clip(np.round(out), 0, 255).astype(np.uint8)


def _encode_png_data_url(arr: np.ndarray) -> str:
    """Encodes a 2D grayscale or 3-channel RGB uint8 numpy array to PNG data URL."""
    if arr.ndim == 3 and arr.shape[2] == 3:
        enc_in = cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
    else:
        enc_in = arr
    ok, buf = cv2.imencode(".png", enc_in)
    if not ok:
        raise RuntimeError("Failed to encode PNG image.")
    return "data:image/png;base64," + base64.b64encode(buf.tobytes()).decode("ascii")


def encode_grayscale_png_b64(heatmap_01: np.ndarray) -> str:
    """Encodes [0, 1] heatmap to 8-bit grayscale PNG data URL."""
    h_u8 = np.clip(np.round(heatmap_01 * 255.0), 0, 255).astype(np.uint8)
    return _encode_png_data_url(h_u8)


def render_overlay_png_b64(
    original_rgb_u8: np.ndarray,
    heatmap_01: np.ndarray,
    alpha: float = 0.45,
    palette: str = "turbo",
) -> str:
    """Encodes alpha-blended heatmap overlay to RGB PNG data URL."""
    blended = blend_overlay(original_rgb_u8, heatmap_01, alpha=alpha, palette=palette)
    return _encode_png_data_url(blended)
