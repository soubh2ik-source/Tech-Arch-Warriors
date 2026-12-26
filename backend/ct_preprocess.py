"""
PulmoVision AI — Scanner-Invariant Axial CT Preprocessing Pipeline
Shared identically by training and live inference to eliminate scanner/windowing
shortcuts, web borders, and background-color bias.

Produces a 3-channel medical representation (uint8 HxWx3):
  - Ch 0: Body-masked robust percentile normalized CT (p2 -> 0, p90 -> 210, exterior -> 0)
  - Ch 1: CLAHE-enhanced normalized CT inside body mask (sharpens GGO & spiculation)
  - Ch 2: Lung-parenchyma contrast window (Ch 0 stretched from [0, 160] -> [0, 255])
"""

from dataclasses import dataclass
from typing import Tuple, Union, Dict, Any
from pathlib import Path
import io

import cv2
import numpy as np
from PIL import Image


@dataclass
class PreprocessTransform:
    """Tracks exact geometric mapping from original uploaded image to square model canvas."""
    orig_h: int
    orig_w: int
    strip_box: Tuple[int, int, int, int]      # (x0, y0, x1, y1) in original pixels
    crop_box: Tuple[int, int, int, int]       # (x0, y0, x1, y1) in stripped pixels
    analysis_box: Tuple[int, int, int, int]   # (x0, y0, x1, y1) in original pixels
    cropped_h: int
    cropped_w: int
    target_size: int
    scale: float
    resized_h: int
    resized_w: int
    pad_x0: int
    pad_y0: int
    body_mask_canvas: np.ndarray              # (target_size, target_size) bool

    def to_analysis_box_dict(self) -> Dict[str, int]:
        x0, y0, x1, y1 = self.analysis_box
        return {"x0": int(x0), "y0": int(y0), "x1": int(x1), "y1": int(y1)}


def _to_grayscale_u8(image_input: Union[str, Path, bytes, Image.Image, np.ndarray]) -> np.ndarray:
    """Decodes arbitrary image input to single-channel uint8 grayscale array."""
    if isinstance(image_input, (str, Path)):
        pil = Image.open(str(image_input)).convert("L")
        return np.array(pil, dtype=np.uint8)
    elif isinstance(image_input, bytes):
        pil = Image.open(io.BytesIO(image_input)).convert("L")
        return np.array(pil, dtype=np.uint8)
    elif isinstance(image_input, Image.Image):
        return np.array(image_input.convert("L"), dtype=np.uint8)
    elif isinstance(image_input, np.ndarray):
        arr = image_input
        if arr.ndim == 3:
            if arr.shape[2] == 4:
                arr = cv2.cvtColor(arr.astype(np.uint8), cv2.COLOR_RGBA2GRAY)
            else:
                arr = cv2.cvtColor(arr.astype(np.uint8), cv2.COLOR_RGB2GRAY)
        return np.clip(arr, 0, 255).astype(np.uint8)
    raise ValueError(f"Unsupported image type: {type(image_input)}")


def strip_uniform_borders(
    gray: np.ndarray,
    return_box: bool = False,
) -> Union[Tuple[np.ndarray, float], Tuple[np.ndarray, float, Tuple[int, int, int, int]]]:
    """
    Removes uniform outer padding/borders (black, gray, or white web margins)
    and estimates the exterior corner background intensity.
    """
    h, w = gray.shape
    p = max(4, min(16, min(h, w) // 20))
    corners = np.concatenate([
        gray[:p, :p].ravel(),
        gray[:p, -p:].ravel(),
        gray[-p:, :p].ravel(),
        gray[-p:, -p:].ravel(),
    ])
    bg_val = float(np.median(corners))

    # Row/col belongs to content if enough pixels differ noticeably from bg_val
    row_diff_frac = np.mean(np.abs(gray.astype(np.float32) - bg_val) > 14.0, axis=1)
    col_diff_frac = np.mean(np.abs(gray.astype(np.float32) - bg_val) > 14.0, axis=0)
    row_std = np.std(gray.astype(np.float32), axis=1)
    col_std = np.std(gray.astype(np.float32), axis=0)

    valid_rows = np.where((row_diff_frac > 0.04) & (row_std > 6.0))[0]
    valid_cols = np.where((col_diff_frac > 0.04) & (col_std > 6.0))[0]

    if len(valid_rows) >= max(48, int(h * 0.30)) and len(valid_cols) >= max(48, int(w * 0.30)):
        y0, y1 = int(valid_rows[0]), int(valid_rows[-1]) + 1
        x0, x1 = int(valid_cols[0]), int(valid_cols[-1]) + 1
        # Add small breathing margin only for dark-background scans; strip tight for light/gray borders
        if bg_val < 38.0:
            pad_y = max(2, int((y1 - y0) * 0.02))
            pad_x = max(2, int((x1 - x0) * 0.02))
            y0 = max(0, y0 - pad_y)
            y1 = min(h, y1 + pad_y)
            x0 = max(0, x0 - pad_x)
            x1 = min(w, x1 + pad_x)
        else:
            # Trim 2px inward on light/gray borders to remove hairline frame artifacts
            if (y1 - y0) > 80 and (x1 - x0) > 80:
                y0 += 2
                y1 -= 2
                x0 += 2
                x1 -= 2
        if (y1 - y0) >= 64 and (x1 - x0) >= 64:
            cropped = gray[y0:y1, x0:x1]
            # Re-check border background median after stripping outer padding
            p2 = max(3, min(12, min(cropped.shape) // 24))
            c2 = np.concatenate([
                cropped[:p2, :p2].ravel(),
                cropped[:p2, -p2:].ravel(),
                cropped[-p2:, :p2].ravel(),
                cropped[-p2:, -p2:].ravel(),
            ])
            bg_val = float(np.median(c2))
            if return_box:
                return cropped, bg_val, (x0, y0, x1, y1)
            return cropped, bg_val

    if return_box:
        return gray, bg_val, (0, 0, w, h)
    return gray, bg_val


def extract_filled_body_mask(gray: np.ndarray, bg_val: float) -> np.ndarray:
    """
    Finds the thoracic body silhouette (largest foreground contour) and fills
    interior holes so dark lung airspaces remain included inside the body mask,
    while exterior background/scanner borders are zeroed out.
    """
    h, w = gray.shape
    gf = gray.astype(np.float32)

    if bg_val < 38.0:
        # Standard dark-background CT
        thresh = max(14.0, bg_val + 14.0)
        fg = (gf > thresh).astype(np.uint8) * 255
    else:
        # Light/gray-background CT (e.g., web export / screenshot / gray padded PNG)
        fg = (np.abs(gf - bg_val) > 16.0).astype(np.uint8) * 255

    # Clean tiny scanner table speckles / text artifacts
    k_open = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    k_close = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))
    fg = cv2.morphologyEx(fg, cv2.MORPH_OPEN, k_open)
    fg = cv2.morphologyEx(fg, cv2.MORPH_CLOSE, k_close)

    contours, _ = cv2.findContours(fg, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return np.ones((h, w), dtype=bool)

    # Keep the largest connected component (the thorax); also keep secondary components
    # only if they are huge (>= 25% of largest, e.g., separated lung halves in tight crop)
    areas = [cv2.contourArea(c) for c in contours]
    max_area = max(areas)
    total_area = float(h * w)
    if max_area < 0.08 * total_area:
        return np.ones((h, w), dtype=bool)

    mask = np.zeros((h, w), dtype=np.uint8)
    for c, area in zip(contours, areas):
        if area >= max(0.08 * total_area, 0.25 * max_area):
            cv2.drawContours(mask, [c], -1, 255, thickness=cv2.FILLED)

    # Slight dilation so pleural edges / chest wall margins are never clipped
    k_dil = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
    mask = cv2.dilate(mask, k_dil, iterations=1)
    return mask > 0


def crop_to_mask(
    arr: np.ndarray,
    mask: np.ndarray,
    margin_frac: float = 0.03,
    return_box: bool = False,
) -> Union[Tuple[np.ndarray, np.ndarray], Tuple[np.ndarray, np.ndarray, Tuple[int, int, int, int]]]:
    """Tightly crops grayscale image & mask around the thoracic body bounding box."""
    ys, xs = np.where(mask)
    h, w = arr.shape
    if len(ys) < 100:
        if return_box:
            return arr, mask, (0, 0, w, h)
        return arr, mask
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    x0, x1 = int(xs.min()), int(xs.max()) + 1
    my = max(2, int((y1 - y0) * margin_frac))
    mx = max(2, int((x1 - x0) * margin_frac))
    y0, y1 = max(0, y0 - my), min(h, y1 + my)
    x0, x1 = max(0, x0 - mx), min(w, x1 + mx)
    if (y1 - y0) < 48 or (x1 - x0) < 48:
        if return_box:
            return arr, mask, (0, 0, w, h)
        return arr, mask
    if return_box:
        return arr[y0:y1, x0:x1], mask[y0:y1, x0:x1], (x0, y0, x1, y1)
    return arr[y0:y1, x0:x1], mask[y0:y1, x0:x1]


def pad_and_resize_square(
    img_rgb: np.ndarray,
    size: int = 288,
    return_geometry: bool = False,
) -> Union[np.ndarray, Tuple[np.ndarray, Tuple[float, int, int, int, int]]]:
    """Aspect-preserving black-padded square resize."""
    h, w = img_rgb.shape[:2]
    scale = float(size) / float(max(h, w))
    nh = max(1, int(round(h * scale)))
    nw = max(1, int(round(w * scale)))
    interp = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_CUBIC
    resized = cv2.resize(img_rgb, (nw, nh), interpolation=interp)

    canvas = np.zeros((size, size, 3), dtype=img_rgb.dtype)
    y0 = (size - nh) // 2
    x0 = (size - nw) // 2
    canvas[y0:y0 + nh, x0:x0 + nw] = resized
    if return_geometry:
        return canvas, (scale, nh, nw, x0, y0)
    return canvas


def _pad_and_resize_mask(mask: np.ndarray, size: int, nh: int, nw: int, x0: int, y0: int) -> np.ndarray:
    resized = cv2.resize(mask.astype(np.uint8) * 255, (nw, nh), interpolation=cv2.INTER_NEAREST)
    canvas = np.zeros((size, size), dtype=np.uint8)
    canvas[y0:y0 + nh, x0:x0 + nw] = resized
    return canvas > 0


def preprocess_ct_3ch(
    image_input: Union[str, Path, bytes, Image.Image, np.ndarray],
    target_size: int = 288,
    return_preview: bool = False,
    return_transform: bool = False,
) -> Union[np.ndarray, Tuple[np.ndarray, PreprocessTransform]]:
    """
    Canonical scanner-invariant axial CT preprocessing -> (target_size, target_size, 3) uint8.
    When return_transform=True, also returns a PreprocessTransform recording exact geometry
    for inverse-mapping heatmaps back into original uploaded pixel coordinates.
    """
    gray = _to_grayscale_u8(image_input)
    orig_h, orig_w = gray.shape
    stripped, bg_val, strip_box = strip_uniform_borders(gray, return_box=True)
    mask = extract_filled_body_mask(stripped, bg_val)
    cropped, cropped_mask, crop_box = crop_to_mask(stripped, mask, margin_frac=0.03, return_box=True)

    sx0, sy0, _, _ = strip_box
    cx0, cy0, cx1, cy1 = crop_box
    analysis_box = (sx0 + cx0, sy0 + cy0, sx0 + cx1, sy0 + cy1)

    # Check if image looks truly inverted (rare; white/light air background inside lungs is NOT
    # touched because extract_filled_body_mask already separated exterior border).
    body_pixels = cropped[cropped_mask].astype(np.float32)
    if body_pixels.size < 100:
        body_pixels = cropped.astype(np.float32).ravel()

    # Robust body-masked anchoring: maps lung air -> 0, soft-tissue/chest-wall (p90) -> 210
    lo = float(np.percentile(body_pixels, 2.0))
    hi = float(np.percentile(body_pixels, 90.0))
    if hi - lo < 15.0:
        lo = float(np.min(body_pixels))
        hi = float(np.max(body_pixels))
    denom = max(1.0, hi - lo)

    norm = np.clip((cropped.astype(np.float32) - lo) / denom * 210.0, 0.0, 255.0)
    norm_u8 = np.where(cropped_mask, norm, 0.0).astype(np.uint8)

    if return_preview:
        preview, (scale, nh, nw, px0, py0) = pad_and_resize_square(
            np.stack([norm_u8, norm_u8, norm_u8], axis=-1), target_size, return_geometry=True
        )
        if return_transform:
            bm_canvas = _pad_and_resize_mask(cropped_mask, target_size, nh, nw, px0, py0)
            return preview, PreprocessTransform(
                orig_h=orig_h, orig_w=orig_w, strip_box=strip_box, crop_box=crop_box,
                analysis_box=analysis_box, cropped_h=cropped.shape[0], cropped_w=cropped.shape[1],
                target_size=target_size, scale=scale, resized_h=nh, resized_w=nw,
                pad_x0=px0, pad_y0=py0, body_mask_canvas=bm_canvas,
            )
        return preview

    # Channel 1: CLAHE inside body (sharpens GGO, spiculation, fine bronchial structure)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    ch1 = np.where(cropped_mask, clahe.apply(norm_u8), 0).astype(np.uint8)

    # Channel 2: Smooth gamma-lifted lung window (boosts aerated parenchyma without clipping pleural masses)
    ch2_f = np.power(np.clip(norm_u8.astype(np.float32) / 255.0, 0.0, 1.0), 0.65) * 255.0
    ch2 = np.where(cropped_mask, ch2_f, 0.0).astype(np.uint8)

    stacked = np.stack([norm_u8, ch1, ch2], axis=-1)
    canvas, (scale, nh, nw, px0, py0) = pad_and_resize_square(stacked, target_size, return_geometry=True)
    if return_transform:
        bm_canvas = _pad_and_resize_mask(cropped_mask, target_size, nh, nw, px0, py0)
        return canvas, PreprocessTransform(
            orig_h=orig_h, orig_w=orig_w, strip_box=strip_box, crop_box=crop_box,
            analysis_box=analysis_box, cropped_h=cropped.shape[0], cropped_w=cropped.shape[1],
            target_size=target_size, scale=scale, resized_h=nh, resized_w=nw,
            pad_x0=px0, pad_y0=py0, body_mask_canvas=bm_canvas,
        )
    return canvas
