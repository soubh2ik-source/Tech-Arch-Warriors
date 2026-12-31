"""
PulmoAI V2 — Safe In-Memory DICOM Ingestion, PHI Stripping, CT Windowing & Series Sorting.

Guarantees:
  - Strict PHI stripping in memory BEFORE any logging, response, or downstream pass.
  - Zero disk writes for uploaded files or de-identified slices.
  - Zip-slip protection, uncompressed size limit, and MAX_SERIES_SLICES cap.
  - Deterministic anatomical ordering (ImagePositionPatient[2] -> SliceLocation ->
    InstanceNumber -> natural filename order).
"""

from __future__ import annotations

import base64
import io
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image

try:
    import pydicom
    from pydicom.dataset import Dataset
    from pydicom.multival import MultiValue
    PYDICOM_AVAILABLE = True
except Exception:  # pragma: no cover
    pydicom = None  # type: ignore
    Dataset = Any  # type: ignore
    MultiValue = tuple  # type: ignore
    PYDICOM_AVAILABLE = False

MAX_SERIES_SLICES = 250
MAX_UNCOMPRESSED_ZIP_BYTES = 200 * 1024 * 1024  # 200 MB
MAX_SINGLE_FILE_BYTES = 50 * 1024 * 1024        # 50 MB

WINDOW_PRESETS: Dict[str, Tuple[float, float]] = {
    "lung": (-600.0, 1500.0),
    "mediastinum": (40.0, 400.0),
}

# Comprehensive list of patient, institution, personnel, date/time, and UID PHI tags
PHI_TAG_NAMES = (
    "PatientName",
    "PatientID",
    "IssuerOfPatientID",
    "PatientBirthDate",
    "PatientBirthTime",
    "PatientBirthName",
    "PatientMotherBirthName",
    "PatientSex",
    "PatientAge",
    "PatientSize",
    "PatientWeight",
    "PatientAddress",
    "PatientTelephoneNumbers",
    "PatientComments",
    "PatientInstitutionResidence",
    "CurrentPatientLocation",
    "EthnicGroup",
    "Occupation",
    "AdditionalPatientHistory",
    "MedicalAlerts",
    "Allergies",
    "PregnancyStatus",
    "SmokingStatus",
    "MedicalRecordLocator",
    "MilitaryRank",
    "BranchOfService",
    "RegionOfResidence",
    "CountryOfResidence",
    "OtherPatientIDs",
    "OtherPatientIDsSequence",
    "OtherPatientNames",
    "InstitutionName",
    "InstitutionAddress",
    "InstitutionalDepartmentName",
    "ReferringPhysicianName",
    "ReferringPhysicianAddress",
    "ReferringPhysicianTelephoneNumbers",
    "PerformingPhysicianName",
    "PhysiciansOfRecord",
    "NameOfPhysiciansReadingStudy",
    "RequestingPhysician",
    "RequestingService",
    "OperatorsName",
    "AccessionNumber",
    "StudyID",
    "StudyDate",
    "SeriesDate",
    "AcquisitionDate",
    "ContentDate",
    "OverlayDate",
    "CurveDate",
    "StudyTime",
    "SeriesTime",
    "AcquisitionTime",
    "ContentTime",
    "StudyDescription",
    "StationName",
    "DeviceSerialNumber",
    "StudyInstanceUID",
    "SeriesInstanceUID",
    "SOPInstanceUID",
    "FrameOfReferenceUID",
)

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
DICOM_EXTENSIONS = {".dcm", ".dicom"}


class SeriesUploadError(ValueError):
    """Raised when an uploaded series/archive violates safety or format rules."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class SeriesSlice:
    index_raw: int
    filename: str
    source_type: str  # "dicom" | "image"
    image_bytes: Optional[bytes]  # PNG bytes for valid decoded slice; None if decode failed
    safe_meta: Dict[str, Any] = field(default_factory=dict)
    sort_key: Tuple[int, float, List[Any]] = field(default_factory=lambda: (3, 0.0, []))
    decode_error: Optional[Tuple[str, str]] = None  # (code, message) if decode failed

    def make_preview_b64(self, max_side: int = 320, jpeg_quality: int = 80) -> Optional[str]:
        if not self.image_bytes:
            return None
        try:
            pil = Image.open(io.BytesIO(self.image_bytes)).convert("L")
            w, h = pil.size
            if max(w, h) > max_side:
                scale = max_side / float(max(w, h))
                pil = pil.resize((max(1, int(round(w * scale))), max(1, int(round(h * scale)))), Image.Resampling.BILINEAR)
            buf = io.BytesIO()
            pil.convert("RGB").save(buf, format="JPEG", quality=jpeg_quality)
            return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("utf-8")
        except Exception:
            return None


def _natural_key(name: str) -> List[Any]:
    parts = re.split(r"(\d+)", name.lower())
    out: List[Any] = []
    for p in parts:
        if p.isdigit():
            out.append((0, int(p)))
        elif p:
            out.append((1, p))
    return out


def _safe_float(val: Any) -> Optional[float]:
    if val is None:
        return None
    if isinstance(val, (MultiValue, list, tuple)):
        if len(val) == 0:
            return None
        val = val[0]
    try:
        f = float(val)
        return f if np.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _safe_int(val: Any) -> Optional[int]:
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def _sanitize_display_name(raw_name: str, fallback_idx: int) -> str:
    """Keeps only safe basename characters; never leaks directory paths."""
    base = PurePosixPath(raw_name.replace("\\", "/")).name
    base = re.sub(r"[^A-Za-z0-9._-]", "_", base).strip("._")
    return base[:80] if base else f"slice_{fallback_idx + 1}"


def is_dicom_bytes(data: bytes) -> bool:
    """Fast check for DICOM preamble ('DICM' at offset 128) or valid DICOM header."""
    if not data or len(data) < 32:
        return False
    if len(data) >= 132 and data[128:132] == b"DICM":
        return True
    if not PYDICOM_AVAILABLE:
        return False
    # Common image magic bytes shortcut (avoid parsing PNG/JPEG/ZIP as DICOM)
    if data[:8] == b"\x89PNG\r\n\x1a\n" or data[:3] == b"\xff\xd8\xff" or data[:4] == b"PK\x03\x04" or data[:4] == b"RIFF":
        return False
    try:
        ds = pydicom.dcmread(io.BytesIO(data), stop_before_pixels=True, force=True)
        has_shape = ("Rows" in ds and "Columns" in ds)
        has_mod = "Modality" in ds
        has_sop = "SOPClassUID" in ds
        return bool((has_shape and (has_mod or has_sop)) or (has_mod and has_sop))
    except Exception:
        return False


def strip_phi_metadata(ds: Dataset) -> Dict[str, Any]:
    """
    Strictly deletes PHI tags, all PN (Person Name) VR tags, and all private tags in memory.
    Returns ONLY sanitized geometric/acquisition metadata.
    """
    stripped = 0

    # 1. Remove private vendor tags first
    try:
        before_n = len(ds)
        ds.remove_private_tags()
        stripped += max(0, before_n - len(ds))
    except Exception:
        pass

    # 2. Delete known PHI keywords
    for tag_name in PHI_TAG_NAMES:
        if tag_name in ds:
            try:
                del ds[tag_name]
                stripped += 1
            except Exception:
                pass

    # 3. Defense-in-depth: remove any remaining tag whose VR is PN (Person Name)
    pn_tags = []
    for elem in ds:
        if getattr(elem, "VR", None) == "PN":
            pn_tags.append(elem.tag)
    for t in pn_tags:
        try:
            del ds[t]
            stripped += 1
        except Exception:
            pass

    # Extract ONLY non-PHI geometric/acquisition fields
    ipp = getattr(ds, "ImagePositionPatient", None)
    z_pos: Optional[float] = None
    if ipp is not None and len(ipp) >= 3:
        z_pos = _safe_float(ipp[2])

    ps = getattr(ds, "PixelSpacing", None)
    pixel_spacing: Optional[List[float]] = None
    if ps is not None and len(ps) >= 2:
        p0, p1 = _safe_float(ps[0]), _safe_float(ps[1])
        if p0 is not None and p1 is not None:
            pixel_spacing = [round(p0, 4), round(p1, 4)]

    safe_meta: Dict[str, Any] = {
        "instance_number": _safe_int(getattr(ds, "InstanceNumber", None)),
        "slice_location": _safe_float(getattr(ds, "SliceLocation", None)),
        "z_position": round(z_pos, 4) if z_pos is not None else None,
        "slice_thickness": _safe_float(getattr(ds, "SliceThickness", None)),
        "rows": _safe_int(getattr(ds, "Rows", None)),
        "columns": _safe_int(getattr(ds, "Columns", None)),
        "pixel_spacing": pixel_spacing,
        "window_center_tag": _safe_float(getattr(ds, "WindowCenter", None)),
        "window_width_tag": _safe_float(getattr(ds, "WindowWidth", None)),
        "photometric_interpretation": str(getattr(ds, "PhotometricInterpretation", "MONOCHROME2")).upper(),
        "phi_stripped": True,
        "stripped_tag_count": stripped,
    }
    return safe_meta


def resolve_window_params(window_preset: str, safe_meta: Optional[Dict[str, Any]] = None) -> Tuple[float, float, str]:
    preset = (window_preset or "lung").strip().lower()
    if preset == "auto" and safe_meta:
        wc = safe_meta.get("window_center_tag")
        ww = safe_meta.get("window_width_tag")
        if wc is not None and ww is not None and ww > 1.0:
            return float(wc), float(ww), "auto"
        return WINDOW_PRESETS["lung"][0], WINDOW_PRESETS["lung"][1], "lung"
    if preset in WINDOW_PRESETS:
        return WINDOW_PRESETS[preset][0], WINDOW_PRESETS[preset][1], preset
    return WINDOW_PRESETS["lung"][0], WINDOW_PRESETS["lung"][1], "lung"


def apply_ct_window(
    pixel_array: np.ndarray,
    slope: float = 1.0,
    intercept: float = 0.0,
    center: float = -600.0,
    width: float = 1500.0,
    photometric_interpretation: str = "MONOCHROME2",
) -> np.ndarray:
    """
    Converts raw CT pixel intensities to Hounsfield Units (HU) and applies linear CT windowing.
    Handles MONOCHROME1 inversion so air is dark and dense tissue/bone is bright.
    Returns uint8 array in [0, 255].
    """
    w = max(1.0, float(width))
    hu = pixel_array.astype(np.float32) * float(slope) + float(intercept)
    lo = float(center) - w / 2.0
    hi = float(center) + w / 2.0
    scaled = (np.clip(hu, lo, hi) - lo) / w * 255.0
    out = np.clip(np.rint(scaled), 0, 255).astype(np.uint8)
    if str(photometric_interpretation).upper() == "MONOCHROME1":
        out = (255 - out).astype(np.uint8)
    return out


def _encode_gray_png(arr_u8: np.ndarray) -> bytes:
    if arr_u8.ndim == 3:
        if arr_u8.shape[2] == 1:
            arr_u8 = arr_u8[:, :, 0]
        else:
            arr_u8 = cv2.cvtColor(arr_u8, cv2.COLOR_RGB2GRAY)
    buf = io.BytesIO()
    Image.fromarray(arr_u8, mode="L").save(buf, format="PNG")
    return buf.getvalue()


def _decode_dicom_slice(index_raw: int, filename: str, raw_bytes: bytes, window_preset: str) -> SeriesSlice:
    if not PYDICOM_AVAILABLE:
        return SeriesSlice(
            index_raw=index_raw,
            filename=filename,
            source_type="dicom",
            image_bytes=None,
            safe_meta={"phi_stripped": True, "stripped_tag_count": 0},
            sort_key=(3, float(index_raw), _natural_key(filename)),
            decode_error=("DICOM_UNSUPPORTED", "Server is missing pydicom dependency for .dcm files."),
        )

    try:
        ds = pydicom.dcmread(io.BytesIO(raw_bytes), force=True)
    except Exception as exc:
        return SeriesSlice(
            index_raw=index_raw,
            filename=filename,
            source_type="dicom",
            image_bytes=None,
            safe_meta={"phi_stripped": True, "stripped_tag_count": 0},
            sort_key=(3, float(index_raw), _natural_key(filename)),
            decode_error=("CORRUPT_DICOM", f"Unable to parse DICOM file: {type(exc).__name__}"),
        )

    # ALWAYS strip PHI immediately before accessing pixel data or logging anything
    safe_meta = strip_phi_metadata(ds)

    try:
        px = ds.pixel_array
    except Exception as exc:
        ts_uid = str(getattr(getattr(ds, "file_meta", None), "TransferSyntaxUID", "unknown"))
        msg = (
            f"Unable to decode DICOM pixel data (transfer syntax {ts_uid}). "
            "If this file uses JPEG/JPEG2000 compression, install optional pylibjpeg and pylibjpeg-libjpeg."
        )
        if "handler" not in str(exc).lower() and "pylibjpeg" not in str(exc).lower() and "gdcm" not in str(exc).lower():
            msg = f"Unable to decode DICOM pixel data: {type(exc).__name__}"
        return SeriesSlice(
            index_raw=index_raw,
            filename=filename,
            source_type="dicom",
            image_bytes=None,
            safe_meta=safe_meta,
            sort_key=_compute_sort_key(safe_meta, filename),
            decode_error=("DICOM_DECODE_FAILED", msg),
        )

    if px.ndim == 3 and px.shape[0] > 1 and px.shape[-1] not in (3, 4):
        # Multi-frame DICOM: take middle frame fallback only if unexpected; caller prefers single-slice DICOMs
        px = px[px.shape[0] // 2]
    elif px.ndim == 3 and px.shape[-1] in (3, 4):
        px = cv2.cvtColor(px[:, :, :3].astype(np.uint8), cv2.COLOR_RGB2GRAY)

    slope = _safe_float(getattr(ds, "RescaleSlope", None))
    intercept = _safe_float(getattr(ds, "RescaleIntercept", None))
    slope = 1.0 if slope is None else slope
    intercept = 0.0 if intercept is None else intercept

    center, width, applied_preset = resolve_window_params(window_preset, safe_meta)
    safe_meta["window_preset_applied"] = applied_preset
    safe_meta["window_center_applied"] = center
    safe_meta["window_width_applied"] = width
    safe_meta["rescale_slope"] = slope
    safe_meta["rescale_intercept"] = intercept

    windowed_u8 = apply_ct_window(
        px,
        slope=slope,
        intercept=intercept,
        center=center,
        width=width,
        photometric_interpretation=safe_meta.get("photometric_interpretation", "MONOCHROME2"),
    )
    png_bytes = _encode_gray_png(windowed_u8)
    safe_meta["rows"] = int(windowed_u8.shape[0])
    safe_meta["columns"] = int(windowed_u8.shape[1])

    return SeriesSlice(
        index_raw=index_raw,
        filename=filename,
        source_type="dicom",
        image_bytes=png_bytes,
        safe_meta=safe_meta,
        sort_key=_compute_sort_key(safe_meta, filename),
    )


def _compute_sort_key(safe_meta: Dict[str, Any], filename: str) -> Tuple[int, float, List[Any]]:
    nk = _natural_key(filename)
    if safe_meta.get("z_position") is not None:
        return (0, float(safe_meta["z_position"]), nk)
    if safe_meta.get("slice_location") is not None:
        return (1, float(safe_meta["slice_location"]), nk)
    if safe_meta.get("instance_number") is not None:
        return (2, float(safe_meta["instance_number"]), nk)
    return (3, 0.0, nk)


def _is_safe_zip_member(member_name: str) -> bool:
    norm = member_name.replace("\\", "/")
    if norm.startswith("/") or norm.startswith("\\"):
        return False
    if len(norm) >= 2 and norm[1] == ":":
        return False
    p = PurePosixPath(norm)
    if ".." in p.parts:
        return False
    # Skip macOS metadata folders & hidden dotfiles
    if any(part == "__MACOSX" or part.startswith("._") for part in p.parts):
        return False
    if not p.name or p.name.startswith("."):
        return False
    return True


def _expand_uploads(files: List[Tuple[str, bytes]]) -> List[Tuple[str, bytes]]:
    """Expands any .zip uploads securely with zip-slip, uncompressed-size, and slice-count guards."""
    expanded: List[Tuple[str, bytes]] = []
    total_uncompressed = 0

    for raw_name, data in files:
        if len(data) > MAX_SINGLE_FILE_BYTES and not raw_name.lower().endswith(".zip"):
            raise SeriesUploadError("FILE_TOO_LARGE", f"File exceeds the {MAX_SINGLE_FILE_BYTES // (1024 * 1024)} MB per-file limit.")

        ext = PurePosixPath(raw_name.replace("\\", "/")).suffix.lower()
        is_zip = ext == ".zip" or (len(data) >= 4 and data[:4] == b"PK\x03\x04")
        if is_zip:
            try:
                zf = zipfile.ZipFile(io.BytesIO(data), "r")
            except Exception as exc:
                raise SeriesUploadError("CORRUPT_ZIP", f"Unable to open zip archive: {type(exc).__name__}")
            with zf:
                for info in zf.infolist():
                    if info.is_dir():
                        continue
                    if not _is_safe_zip_member(info.filename):
                        raise SeriesUploadError("UNSAFE_ZIP_PATH", "Zip archive contains an unsafe path traversal entry and was rejected.")
                    total_uncompressed += int(info.file_size)
                    if total_uncompressed > MAX_UNCOMPRESSED_ZIP_BYTES:
                        raise SeriesUploadError(
                            "ZIP_TOO_LARGE",
                            f"Uncompressed archive size exceeds the {MAX_UNCOMPRESSED_ZIP_BYTES // (1024 * 1024)} MB limit.",
                        )
                    member_ext = PurePosixPath(info.filename.replace("\\", "/")).suffix.lower()
                    if member_ext in DICOM_EXTENSIONS or member_ext in IMAGE_EXTENSIONS or member_ext == "":
                        member_bytes = zf.read(info)
                        if member_ext == "" and not is_dicom_bytes(member_bytes):
                            continue
                        expanded.append((info.filename, member_bytes))
                        if len(expanded) > MAX_SERIES_SLICES:
                            raise SeriesUploadError(
                                "TOO_MANY_SLICES",
                                f"Upload exceeds the maximum of {MAX_SERIES_SLICES} slices per series.",
                            )
        else:
            expanded.append((raw_name, data))
            if len(expanded) > MAX_SERIES_SLICES:
                raise SeriesUploadError(
                    "TOO_MANY_SLICES",
                    f"Upload exceeds the maximum of {MAX_SERIES_SLICES} slices per series.",
                )

    return expanded


def determine_sort_method(slices: List[SeriesSlice]) -> str:
    if not slices:
        return "none"
    tiers = {s.sort_key[0] for s in slices}
    if tiers == {0}:
        return "ImagePositionPatient[2]"
    if tiers == {1}:
        return "SliceLocation"
    if tiers == {2}:
        return "InstanceNumber"
    if 0 in tiers or 1 in tiers or 2 in tiers:
        return "mixed_dicom_geometry_and_filename"
    return "natural_filename"


def load_series_from_uploads(
    files: List[Tuple[str, bytes]],
    window_preset: str = "lung",
) -> Tuple[List[SeriesSlice], Dict[str, Any]]:
    """
    Loads, PHI-strips, windows, and anatomically sorts an uploaded single DICOM,
    multi-slice image/DICOM upload, or ZIP archive completely in memory.
    """
    if not files:
        raise SeriesUploadError("NO_FILES", "No files were uploaded.")

    expanded = _expand_uploads(files)
    if not expanded:
        raise SeriesUploadError("NO_SUPPORTED_SLICES", "No supported .dcm, .png, .jpg, or .webp slices were found.")

    out: List[SeriesSlice] = []
    for idx, (raw_name, data) in enumerate(expanded):
        safe_name = _sanitize_display_name(raw_name, idx)
        ext = PurePosixPath(safe_name).suffix.lower()
        if ext in DICOM_EXTENSIONS or (ext not in IMAGE_EXTENSIONS and is_dicom_bytes(data)):
            out.append(_decode_dicom_slice(idx, safe_name, data, window_preset))
        elif ext in IMAGE_EXTENSIONS:
            out.append(
                SeriesSlice(
                    index_raw=idx,
                    filename=safe_name,
                    source_type="image",
                    image_bytes=data,
                    safe_meta={
                        "window_preset_applied": "source_image",
                        "phi_stripped": True,
                        "stripped_tag_count": 0,
                    },
                    sort_key=(3, 0.0, _natural_key(safe_name)),
                )
            )
        else:
            out.append(
                SeriesSlice(
                    index_raw=idx,
                    filename=safe_name,
                    source_type="image",
                    image_bytes=None,
                    safe_meta={"phi_stripped": True, "stripped_tag_count": 0},
                    sort_key=(3, 0.0, _natural_key(safe_name)),
                    decode_error=("UNSUPPORTED_FORMAT", f"Unsupported file extension '{ext or 'none'}'."),
                )
            )

    out.sort(key=lambda s: s.sort_key)
    total_stripped = sum(int(s.safe_meta.get("stripped_tag_count", 0)) for s in out)
    dicom_count = sum(1 for s in out if s.source_type == "dicom")
    meta = {
        "phi_anonymized": True,
        "total_stripped_tags": total_stripped,
        "dicom_slice_count": dicom_count,
        "image_slice_count": len(out) - dicom_count,
        "sort_method": determine_sort_method(out),
        "window_preset_requested": (window_preset or "lung").strip().lower(),
    }
    return out, meta
