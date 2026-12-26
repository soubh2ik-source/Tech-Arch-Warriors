"""
Approximate classical thoracic lung-parenchyma mask & lung-focus metric.

IMPORTANT: This is an APPROXIMATE heuristic lung mask derived from dark air-filled
regions inside the body mask. It is NOT a trained segmentation model and must always
be labelled approximate in API responses, UI tooltips, reports, and documentation.
"""

from typing import Dict, Any, Tuple, Optional

import cv2
import numpy as np
from scipy.ndimage import binary_fill_holes


def compute_approximate_lung_mask(
    norm_ct_u8: np.ndarray,
    body_mask: np.ndarray,
    min_component_frac: float = 0.015,
    min_area_frac: float = 0.08,
    max_area_frac: float = 0.72,
) -> Tuple[np.ndarray, Dict[str, Any]]:
    """
    Computes an approximate lung mask inside the filled body mask:
      1. Threshold dark (air-filled) pixels inside body_mask via clamped Otsu threshold.
      2. Drop connected components touching the image border or exterior (~body_mask).
      3. Keep up to the two largest remaining interior components (>= min_component_frac of body).
      4. Fill internal holes (vessels, nodules) and apply light morphological cleanup.
      5. Quality-gate lung_area_fraction into [min_area_frac, max_area_frac] with >= 1 component.

    Returns (lung_mask_bool, info_dict).
    """
    h, w = norm_ct_u8.shape
    bm = body_mask.astype(bool)
    body_area = int(np.sum(bm))

    if body_area < 200:
        return np.zeros((h, w), dtype=bool), {
            "quality": "low",
            "reason": "body_mask_too_small",
            "lung_area_fraction": 0.0,
            "num_components": 0,
            "threshold": None,
            "approximate": True,
        }

    # Otsu threshold on body pixels, clamped so air/tissue separation stays stable
    body_vals = norm_ct_u8[bm]
    otsu_thr, _ = cv2.threshold(body_vals.reshape(-1, 1), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    thr = float(np.clip(otsu_thr, 50.0, 125.0))

    # Candidate dark pixels inside body
    dark = bm & (norm_ct_u8.astype(np.float32) < thr)
    dark_u8 = dark.astype(np.uint8) * 255

    # Slight open to break 1-px bridges connecting exterior background to lung air
    k_break = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    dark_u8 = cv2.morphologyEx(dark_u8, cv2.MORPH_OPEN, k_break)

    # Identify exterior/border zone (image borders + dilated complement of body_mask)
    exterior = ~bm
    k_ext = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    ext_zone = cv2.dilate(exterior.astype(np.uint8), k_ext, iterations=1) > 0
    ext_zone[0, :] = True
    ext_zone[-1, :] = True
    ext_zone[:, 0] = True
    ext_zone[:, -1] = True

    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats((dark_u8 > 0).astype(np.uint8), connectivity=8)

    candidates = []
    min_comp_px = max(25, int(body_area * min_component_frac))
    for lbl in range(1, num_labels):
        comp_area = int(stats[lbl, cv2.CC_STAT_AREA])
        if comp_area < min_comp_px:
            continue
        comp_mask = labels == lbl
        # Drop any component connected to outside or image border
        if np.any(comp_mask & ext_zone):
            continue
        candidates.append((comp_area, lbl))

    # Keep the two largest interior components (left & right lungs, or 1 if merged/single)
    candidates.sort(key=lambda x: x[0], reverse=True)
    kept = candidates[:2]

    if not kept:
        return np.zeros((h, w), dtype=bool), {
            "quality": "low",
            "reason": "no_interior_lung_components",
            "lung_area_fraction": 0.0,
            "num_components": 0,
            "threshold": round(thr, 1),
            "approximate": True,
        }

    lung_mask = np.zeros((h, w), dtype=bool)
    for _, lbl in kept:
        lung_mask |= labels == lbl

    # Fill holes (internal pulmonary vessels, nodules, consolidations)
    lung_mask = binary_fill_holes(lung_mask)

    # Morphological cleanup: smooth jagged pleural contours and fill narrow bays
    k_close = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
    k_open = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    lm_u8 = cv2.morphologyEx(lung_mask.astype(np.uint8) * 255, cv2.MORPH_CLOSE, k_close)
    lm_u8 = cv2.morphologyEx(lm_u8, cv2.MORPH_OPEN, k_open)
    lung_mask = binary_fill_holes(lm_u8 > 0) & bm

    lung_area = int(np.sum(lung_mask))
    lung_area_fraction = float(lung_area) / float(body_area)

    if lung_area_fraction < min_area_frac:
        quality = "low"
        reason = "lung_area_below_plausible_range"
    elif lung_area_fraction > max_area_frac:
        quality = "low"
        reason = "lung_area_above_plausible_range"
    else:
        quality = "ok"
        reason = "passed"

    return lung_mask, {
        "quality": quality,
        "reason": reason,
        "lung_area_fraction": round(lung_area_fraction, 4),
        "num_components": len(kept),
        "threshold": round(thr, 1),
        "approximate": True,
    }


def compute_lung_focus(
    heatmap_01: np.ndarray,
    norm_ct_u8: np.ndarray,
    body_mask: np.ndarray,
) -> Tuple[Dict[str, Any], np.ndarray]:
    """
    Computes the share of heatmap mass inside the approximate lung mask.
    If mask quality is 'low', score is set to None and must not be reported as valid.

    Returns (lung_focus_dict, lung_mask_bool).
    """
    lung_mask, mask_info = compute_approximate_lung_mask(norm_ct_u8, body_mask)

    if mask_info["quality"] != "ok":
        return {
            "score": None,
            "lung_area_fraction": mask_info["lung_area_fraction"],
            "quality": "low",
            "reason": mask_info["reason"],
            "num_components": mask_info["num_components"],
            "approximate": True,
        }, lung_mask

    hmap = np.clip(heatmap_01.astype(np.float64), 0.0, None) * body_mask.astype(np.float64)
    total_mass = float(np.sum(hmap))
    if total_mass <= 1e-12:
        return {
            "score": None,
            "lung_area_fraction": mask_info["lung_area_fraction"],
            "quality": "low",
            "reason": "empty_heatmap_mass",
            "num_components": mask_info["num_components"],
            "approximate": True,
        }, lung_mask

    in_lung_mass = float(np.sum(hmap[lung_mask]))
    score: Optional[float] = float(in_lung_mass / total_mass)

    return {
        "score": round(score, 4),
        "lung_area_fraction": mask_info["lung_area_fraction"],
        "quality": "ok",
        "reason": "passed",
        "num_components": mask_info["num_components"],
        "approximate": True,
    }, lung_mask
