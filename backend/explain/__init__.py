"""
PulmoAI V2 — Explainability Package (Grad-CAM & LayerCAM)
Provides approximate classical lung masking, gradient-weighted activation maps
for ConvNeXt-Tiny, and PNG/colormap rendering helpers.
"""

from .gradcam import ConvNeXtCAMExplainer, inverse_map_to_original, DEFAULT_EXPLAIN_METHOD
from .lung_mask import compute_approximate_lung_mask, compute_lung_focus
from .render import encode_grayscale_png_b64, render_overlay_png_b64, colorize_heatmap

__all__ = [
    "ConvNeXtCAMExplainer",
    "inverse_map_to_original",
    "DEFAULT_EXPLAIN_METHOD",
    "compute_approximate_lung_mask",
    "compute_lung_focus",
    "encode_grayscale_png_b64",
    "render_overlay_png_b64",
    "colorize_heatmap",
]
