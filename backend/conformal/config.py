"""
Fingerprint calculation and config persistence for conformal prediction sets.
Any change to model weights, TTA views, ensemble weights, fusion thresholds,
temperature scaling, preprocessing version, or class order changes the SHA-256
fingerprint and forces the runtime module to report 'unavailable'.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from .scores import CLASSES

DEFAULT_CONFORMAL_CONFIG_PATH = (
    Path(__file__).resolve().parent.parent / "models" / "ensemble_v2" / "conformal_config.json"
)
PREPROCESSING_VERSION = "ct_preprocess_3ch_v2"
BACKBONE_TAGS = ("convnext_tiny", "swin_tiny", "dinov2_small")

_HASH_CACHE: Dict[Tuple[str, int, int], str] = {}


def _sha256_file_cached(path: Path) -> str:
    st = path.stat()
    key = (str(path.resolve()), int(st.st_mtime_ns), int(st.st_size))
    if key in _HASH_CACHE:
        return _HASH_CACHE[key]
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    digest = h.hexdigest()
    _HASH_CACHE[key] = digest
    return digest


def compute_model_fingerprint(
    models_dir: Path,
    tta_views: int,
    calibration: Optional[Dict[str, Any]],
    triage_config: Optional[Dict[str, Any]] = None,
    classes: Optional[list[str]] = None,
) -> str:
    """Computes a deterministic SHA-256 fingerprint of the active inference stack."""
    md = Path(models_dir)
    weight_hashes: Dict[str, str] = {}
    for tag in BACKBONE_TAGS:
        p = md / f"{tag}.pt"
        if p.exists():
            weight_hashes[f"{tag}.pt"] = _sha256_file_cached(p)
        else:
            weight_hashes[f"{tag}.pt"] = "MISSING"

    cal = calibration or {}
    t_cal = (triage_config or {}).get("calibration", {})
    raw_weights = cal.get("weights", {})
    canonical = {
        "weights_sha256": weight_hashes,
        "preprocessing_version": PREPROCESSING_VERSION,
        "classes": list(classes or CLASSES),
        "tta_views": int(tta_views),
        "ensemble_weights": {k: round(float(v), 8) for k, v in sorted(raw_weights.items())},
        "malig_threshold": round(float(cal.get("malig_threshold", 0.5)), 8),
        "iq_blend": round(float(cal.get("iq_blend", 0.0)), 8),
        "binary_temperature_used": round(float(t_cal.get("binary_temperature_used", 1.0)), 8),
        "subtype_temperature_used": round(float(t_cal.get("subtype_temperature_used", 1.0)), 8),
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def load_conformal_config(path: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """Loads conformal_config.json safely; returns None if missing or malformed."""
    cfg_path = Path(path) if path is not None else DEFAULT_CONFORMAL_CONFIG_PATH
    try:
        if not cfg_path.exists():
            return None
        with open(cfg_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        required = ("version", "method", "mode", "quantiles", "fingerprint", "classes")
        if not isinstance(data, dict) or any(k not in data for k in required):
            return None
        if not isinstance(data["quantiles"], list) or len(data["quantiles"]) != len(data["classes"]):
            return None
        return data
    except Exception:
        return None


def save_conformal_config(data: Dict[str, Any], path: Optional[Path] = None) -> Path:
    cfg_path = Path(path) if path is not None else DEFAULT_CONFORMAL_CONFIG_PATH
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    with open(cfg_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    return cfg_path
