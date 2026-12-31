"""
End-to-end pytest suite for Multi-Slice & DICOM Series Upload (PulmoAI V2).
"""

from __future__ import annotations

import io
import json
import sys
import threading
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
import pydicom
from pydicom.dataset import FileDataset, FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian, CTImageStorage, generate_uid

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from backend.dicom_utils import (
    MAX_SERIES_SLICES,
    SeriesUploadError,
    apply_ct_window,
    is_dicom_bytes,
    load_series_from_uploads,
    strip_phi_metadata,
)
from backend.series_aggregator import aggregate_series_predictions


def _make_synthetic_dicom_bytes(
    gray_u8: np.ndarray,
    *,
    z_pos: float | None = None,
    slice_loc: float | None = None,
    inst_num: int | None = None,
    slope: float = 1.0,
    intercept: float = -1024.0,
    photometric: str = "MONOCHROME2",
    include_phi: bool = True,
    window_center: float | None = None,
    window_width: float | None = None,
) -> bytes:
    """Builds a valid uncompressed Explicit VR Little Endian CT DICOM completely in memory."""
    file_meta = FileMetaDataset()
    file_meta.MediaStorageSOPClassUID = CTImageStorage
    file_meta.MediaStorageSOPInstanceUID = generate_uid()
    file_meta.TransferSyntaxUID = ExplicitVRLittleEndian

    ds = FileDataset("", {}, file_meta=file_meta, preamble=b"\x00" * 128)
    ds.is_little_endian = True
    ds.is_implicit_VR = False
    ds.Modality = "CT"
    ds.SOPClassUID = CTImageStorage
    ds.SOPInstanceUID = file_meta.MediaStorageSOPInstanceUID

    if include_phi:
        ds.PatientName = "DOE^JOHN^FAKE"
        ds.PatientID = "PHI-SECRET-99999"
        ds.PatientBirthDate = "19600101"
        ds.PatientSex = "M"
        ds.InstitutionName = "Secret Memorial Hospital"
        ds.ReferringPhysicianName = "DR^SECRET^REF"
        ds.AccessionNumber = "ACC-998877"
        ds.StudyDate = "20261201"
        ds.add_new((0x0009, 0x0010), "LO", "PRIVATE_VENDOR")
        ds.add_new((0x0009, 0x1001), "LO", "PRIVATE_SECRET_VALUE")

    if z_pos is not None:
        ds.ImagePositionPatient = [0.0, 0.0, float(z_pos)]
    if slice_loc is not None:
        ds.SliceLocation = float(slice_loc)
    if inst_num is not None:
        ds.InstanceNumber = int(inst_num)
    if window_center is not None and window_width is not None:
        ds.WindowCenter = float(window_center)
        ds.WindowWidth = float(window_width)

    # Convert [0, 255] image into raw stored pixels approximating HU range [-1024, +500]
    hu = (gray_u8.astype(np.float32) / 255.0) * 1500.0 - 1024.0
    stored = np.rint((hu - intercept) / slope).astype(np.int16)
    ds.Rows, ds.Columns = stored.shape
    ds.SamplesPerPixel = 1
    ds.PhotometricInterpretation = photometric
    ds.BitsAllocated = 16
    ds.BitsStored = 16
    ds.HighBit = 15
    ds.PixelRepresentation = 1
    ds.RescaleSlope = slope
    ds.RescaleIntercept = intercept
    ds.PixelData = stored.tobytes()

    buf = io.BytesIO()
    ds.save_as(buf, write_like_original=False)
    return buf.getvalue()


def _multipart_encode(files: list[tuple[str, str, bytes, str]], fields: dict[str, str]) -> tuple[bytes, str]:
    boundary = "----PulmoAITestBoundary987654"
    parts: list[bytes] = []
    for k, v in fields.items():
        parts.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{k}"\r\n\r\n'
            f"{v}\r\n".encode("utf-8")
        )
    for field_name, fname, raw, ctype in files:
        parts.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{field_name}"; filename="{fname}"\r\n'
            f"Content-Type: {ctype}\r\n\r\n".encode("utf-8")
            + raw
            + b"\r\n"
        )
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def test_phi_stripping_removes_all_sensitive_tags():
    arr = np.full((64, 64), 100, dtype=np.uint8)
    raw = _make_synthetic_dicom_bytes(arr, z_pos=-12.5, inst_num=3, include_phi=True)
    assert is_dicom_bytes(raw) is True

    ds = pydicom.dcmread(io.BytesIO(raw))
    meta = strip_phi_metadata(ds)

    assert meta["phi_stripped"] is True
    assert meta["stripped_tag_count"] >= 8
    for forbidden in ("PatientName", "PatientID", "PatientBirthDate", "InstitutionName", "ReferringPhysicianName", "AccessionNumber", "StudyDate", "SOPInstanceUID"):
        assert forbidden not in ds
    # Private tag removed
    assert (0x0009, 0x1001) not in ds
    # Safe geometry kept
    assert meta["z_position"] == pytest.approx(-12.5)
    assert meta["instance_number"] == 3
    # Confirm zero fake PHI string appears anywhere in returned metadata dict
    meta_str = json.dumps(meta)
    for secret in ("DOE", "PHI-SECRET-99999", "Secret Memorial", "DR^SECRET", "ACC-998877", "19600101", "PRIVATE_SECRET"):
        assert secret not in meta_str


def test_ct_windowing_and_monochrome1():
    # Stored pixels representing HU = [-1350, -600, 0, 150, 400] with slope=2, intercept=-1000
    target_hu = np.array([[-1350.0, -600.0, 0.0, 150.0, 400.0]], dtype=np.float32)
    stored = (target_hu + 1000.0) / 2.0

    # Lung window: center=-600, width=1500 -> range [-1350, +150]
    lung = apply_ct_window(stored, slope=2.0, intercept=-1000.0, center=-600.0, width=1500.0, photometric_interpretation="MONOCHROME2")
    assert lung.dtype == np.uint8
    assert int(lung[0, 0]) == 0      # -1350 clipped to black
    assert int(lung[0, 1]) in (127, 128)  # -600 mid-gray
    assert int(lung[0, 3]) == 255    # +150 clipped to white
    assert int(lung[0, 4]) == 255

    # Mediastinum window: center=40, width=400 -> range [-160, +240]
    med = apply_ct_window(stored, slope=2.0, intercept=-1000.0, center=40.0, width=400.0, photometric_interpretation="MONOCHROME2")
    assert int(med[0, 1]) == 0       # -600 air black
    assert 95 <= int(med[0, 2]) <= 110  # 0 HU soft tissue
    assert int(med[0, 4]) == 255

    # MONOCHROME1 must invert intensities
    inv = apply_ct_window(stored, slope=2.0, intercept=-1000.0, center=-600.0, width=1500.0, photometric_interpretation="MONOCHROME1")
    assert np.array_equal(inv, 255 - lung)


def test_series_sorting_order_modes():
    g = np.full((32, 32), 80, dtype=np.uint8)
    # 1. ImagePositionPatient[2]
    f_ipp = [
        ("c.dcm", _make_synthetic_dicom_bytes(g, z_pos=20.0, inst_num=1)),
        ("a.dcm", _make_synthetic_dicom_bytes(g, z_pos=-10.0, inst_num=3)),
        ("b.dcm", _make_synthetic_dicom_bytes(g, z_pos=5.0, inst_num=2)),
    ]
    s_ipp, m_ipp = load_series_from_uploads(f_ipp)
    assert m_ipp["sort_method"] == "ImagePositionPatient[2]"
    assert [s.safe_meta["z_position"] for s in s_ipp] == [-10.0, 5.0, 20.0]

    # 2. InstanceNumber fallback when no z_pos/slice_loc
    f_inst = [
        ("x.dcm", _make_synthetic_dicom_bytes(g, inst_num=10)),
        ("y.dcm", _make_synthetic_dicom_bytes(g, inst_num=2)),
        ("z.dcm", _make_synthetic_dicom_bytes(g, inst_num=5)),
    ]
    s_inst, m_inst = load_series_from_uploads(f_inst)
    assert m_inst["sort_method"] == "InstanceNumber"
    assert [s.safe_meta["instance_number"] for s in s_inst] == [2, 5, 10]

    # 3. Natural filename sort for plain PNG/JPG
    dummy_png = io.BytesIO()
    Image.fromarray(g).save(dummy_png, format="PNG")
    pb = dummy_png.getvalue()
    s_nat, m_nat = load_series_from_uploads([("slice_10.png", pb), ("slice_2.png", pb), ("slice_1.png", pb)])
    assert m_nat["sort_method"] == "natural_filename"
    assert [s.filename for s in s_nat] == ["slice_1.png", "slice_2.png", "slice_10.png"]


def test_zip_slip_and_max_slice_guards():
    # Zip-slip traversal rejected
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("../evil.dcm", b"not_safe")
    with pytest.raises(SeriesUploadError) as exc_info:
        load_series_from_uploads([("bad.zip", buf.getvalue())])
    assert exc_info.value.code == "UNSAFE_ZIP_PATH"

    # MAX_SERIES_SLICES enforced
    dummy_png = io.BytesIO()
    Image.fromarray(np.zeros((16, 16), dtype=np.uint8)).save(dummy_png, format="PNG")
    pb = dummy_png.getvalue()
    too_many = [(f"s_{i}.png", pb) for i in range(MAX_SERIES_SLICES + 1)]
    with pytest.raises(SeriesUploadError) as exc_info2:
        load_series_from_uploads(too_many)
    assert exc_info2.value.code == "TOO_MANY_SLICES"


def _mk_slice(idx: int, p_norm: float, p_adeno: float, state: str = "confident") -> dict:
    rem = max(0.0, 1.0 - p_norm - p_adeno)
    return {
        "slice_index": idx,
        "status": "valid",
        "probabilities": {
            "Adenocarcinoma": p_adeno,
            "Large Cell Carcinoma": rem * 0.5,
            "Normal (Healthy Lung)": p_norm,
            "Squamous Cell Carcinoma": rem * 0.5,
        },
        "malignancy_prob": 1.0 - p_norm,
        "confidence_triage": {"triage_state": state, "reasons": [], "detection": {"high_threshold": 0.85, "refer_threshold": 0.75}, "config_version": "1.0.0"},
    }


def test_series_aggregator_rolling_3slice_and_triage():
    # Single noisy outlier slice (0.95) surrounded by healthy slices (0.05) -> rolling mean = 0.35 < 0.50 -> Normal!
    outlier_series = [
        _mk_slice(0, 0.95, 0.03),
        _mk_slice(1, 0.95, 0.03),
        _mk_slice(2, 0.05, 0.90),  # single noisy outlier
        _mk_slice(3, 0.95, 0.03),
        _mk_slice(4, 0.95, 0.03),
    ]
    res_norm = aggregate_series_predictions(outlier_series, malig_threshold=0.50, window_size=3)
    assert res_norm["predicted_class"] == "Normal (Healthy Lung)"
    assert res_norm["malignancy_score"] == pytest.approx(0.35, abs=1e-4)
    assert res_norm["aggregation_method"] == "rolling_3slice_peak_fusion"

    # Multi-slice tumor across 3 contiguous slices -> detected as Adenocarcinoma & peak refer escalates patient triage!
    tumor_series = [
        _mk_slice(0, 0.95, 0.03, "confident"),
        _mk_slice(1, 0.20, 0.72, "confident"),
        _mk_slice(2, 0.08, 0.85, "refer_to_radiologist"),
        _mk_slice(3, 0.12, 0.78, "review_recommended"),
        _mk_slice(4, 0.95, 0.03, "confident"),
    ]
    res_mal = aggregate_series_predictions(tumor_series, malig_threshold=0.50, window_size=3)
    assert res_mal["predicted_class"] == "Adenocarcinoma"
    assert res_mal["peak_slice_index"] == 2
    assert res_mal["malignancy_score"] > 0.85
    assert res_mal["triage_summary"]["triage_state"] == "refer_to_radiologist"
    assert res_mal["triage_summary"]["slice_counts"]["refer_to_radiologist"] == 1


def test_predict_series_endpoint_end_to_end_and_health_flags():
    from backend import api_server
    from http.server import HTTPServer

    if api_server.V2_ENGINE is None:
        api_server.init_models()

    httpd = HTTPServer(("127.0.0.1", 0), api_server.MedicalApiHandler)
    port = httpd.server_address[1]
    thr = threading.Thread(target=httpd.serve_forever, daemon=True)
    thr.start()
    try:
        # 1. /api/health additive flags
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=10) as resp:
            h = json.loads(resp.read().decode("utf-8"))
        assert h["dicom_supported"] is True
        assert h["multi_slice_supported"] is True
        assert h["max_series_slices"] == MAX_SERIES_SLICES

        # 2. Mixed series: 2 real CT slices (1 as synthetic PHI-tagged DICOM, 1 PNG) + 1 OOD color RGB image
        adeno_img = np.array(Image.open(REPO_ROOT / "frontend/public/samples/adenocarcinoma.png").convert("L"), dtype=np.uint8)
        dcm_bytes = _make_synthetic_dicom_bytes(adeno_img, z_pos=10.0, inst_num=2, include_phi=True)
        norm_bytes = (REPO_ROOT / "frontend/public/samples/normal_lung.png").read_bytes()

        rgb_buf = io.BytesIO()
        rgb_arr = np.zeros((256, 256, 3), dtype=np.uint8)
        rgb_arr[:, :, 0] = 240
        rgb_arr[:, :, 2] = 10
        Image.fromarray(rgb_arr).save(rgb_buf, format="PNG")
        ood_bytes = rgb_buf.getvalue()

        body, ctype = _multipart_encode(
            [
                ("files", "slice_02.dcm", dcm_bytes, "application/dicom"),
                ("files", "slice_01.png", norm_bytes, "image/png"),
                ("files", "ood_color.png", ood_bytes, "image/png"),
            ],
            {"window_preset": "lung", "include_thumbnails": "true"},
        )
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/predict_series",
            data=body,
            headers={"Content-Type": ctype},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=60) as resp:
            assert resp.status == 200
            raw_json = resp.read().decode("utf-8")
            payload = json.loads(raw_json)

        assert payload["phi_anonymized"] is True
        assert payload["total_stripped_tags"] >= 8
        assert payload["patient_result"]["total_slice_count"] == 3
        assert payload["patient_result"]["valid_slice_count"] == 2
        assert payload["patient_result"]["rejected_slice_count"] == 1
        # Zero PHI leaked anywhere in JSON response
        for secret in ("DOE^JOHN", "PHI-SECRET-99999", "Secret Memorial", "DR^SECRET", "ACC-998877"):
            assert secret not in raw_json

        # Confirm rejected slice flagged cleanly
        rej = [s for s in payload["slices"] if s["status"] == "rejected"]
        assert len(rej) == 1
        assert rej[0]["rejection_code"] == "NON_GRAYSCALE_IMAGE"

        # 3. All-OOD series -> HTTP 422 NO_VALID_CT_SLICES
        body_bad, ctype_bad = _multipart_encode(
            [("files", "ood_only.png", ood_bytes, "image/png")],
            {"window_preset": "lung"},
        )
        req_bad = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/predict_series",
            data=body_bad,
            headers={"Content-Type": ctype_bad},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as http_err:
            urllib.request.urlopen(req_bad, timeout=30)
        assert http_err.value.code == 422
        err_json = json.loads(http_err.value.read().decode("utf-8"))
        assert err_json["error"]["code"] == "NO_VALID_CT_SLICES"
    finally:
        httpd.shutdown()
        httpd.server_close()
        thr.join(timeout=5)
