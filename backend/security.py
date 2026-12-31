"""
PulmoAI V2 — Production HTTP Security & Resource-Guard Helpers (stdlib + Pillow only).
All limits are configurable through environment variables with safe defaults.
No image bytes or request bodies are ever written to disk or logs.
"""

from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass
import io
import json
import os
from pathlib import Path
import threading
import time
from typing import Any, Deque, Dict, Iterator, Optional, Tuple

from PIL import Image


def _env_int(name: str, default: int, minimum: int = 0) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return max(minimum, int(raw))
    except ValueError:
        return default


def _env_float(name: str, default: float, minimum: float = 0.0) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return max(minimum, float(raw))
    except ValueError:
        return default


@dataclass(frozen=True)
class SecurityConfig:
    env: str
    allowed_origins: Tuple[str, ...]
    max_upload_bytes: int
    max_image_pixels: int
    rate_limit_per_min: int
    trusted_proxy_hops: int
    max_concurrent_inference: int
    inference_queue_timeout_sec: float
    request_timeout_sec: float

    @classmethod
    def from_env(cls) -> "SecurityConfig":
        env = os.environ.get("PULMOAI_ENV", "development").strip().lower()
        raw_origins = os.environ.get("ALLOWED_ORIGINS", "").strip()
        if raw_origins:
            origins = tuple(
                o.strip().rstrip("/")
                for o in raw_origins.split(",")
                if o.strip() and o.strip() != "*"
            )
        elif env == "production":
            # Never fall back to wildcard CORS in production.
            origins = ()
        else:
            origins = (
                "http://localhost:3000",
                "http://127.0.0.1:3000",
            )

        return cls(
            env=env,
            allowed_origins=origins,
            max_upload_bytes=_env_int("MAX_UPLOAD_BYTES", 10 * 1024 * 1024, minimum=1024),
            max_image_pixels=_env_int("MAX_IMAGE_PIXELS", 16_000_000, minimum=10_000),
            rate_limit_per_min=_env_int("RATE_LIMIT_PER_MIN", 20, minimum=0),
            trusted_proxy_hops=_env_int("TRUSTED_PROXY_HOPS", 1, minimum=0),
            max_concurrent_inference=_env_int("MAX_CONCURRENT_INFERENCE", 1, minimum=1),
            inference_queue_timeout_sec=_env_float("INFERENCE_QUEUE_TIMEOUT_SEC", 10.0, minimum=0.0),
            request_timeout_sec=_env_float("REQUEST_TIMEOUT_SEC", 60.0, minimum=5.0),
        )


class RequestGuardError(Exception):
    """Structured HTTP error with safe plain-language user message (no internals)."""

    def __init__(self, status: int, code: str, message: str, retry_after: Optional[int] = None):
        super().__init__(message)
        self.status = int(status)
        self.code = code
        self.message = message
        self.retry_after = retry_after

    def to_payload(self) -> Dict[str, Any]:
        return {
            "valid": False,
            "error": {
                "code": self.code,
                "title": self.code.replace("_", " ").title(),
                "message": self.message,
                "telemetry": {},
            },
        }


class SlidingWindowRateLimiter:
    """Thread-safe per-IP sliding 60-second window limiter with bounded stale-entry cleanup."""

    def __init__(self, limit_per_min: int, window_sec: float = 60.0, max_clients: int = 4096):
        self.limit = int(limit_per_min)
        self.window_sec = float(window_sec)
        self.max_clients = int(max_clients)
        self._hits: Dict[str, Deque[float]] = {}
        self._lock = threading.Lock()
        self._last_gc = time.monotonic()

    def allow(self, client_ip: str) -> Tuple[bool, int]:
        if self.limit <= 0:
            return True, 0
        now = time.monotonic()
        cutoff = now - self.window_sec
        with self._lock:
            if now - self._last_gc > 30.0 or len(self._hits) > self.max_clients:
                self._gc(cutoff)
                self._last_gc = now

            bucket = self._hits.get(client_ip)
            if bucket is None:
                bucket = deque()
                self._hits[client_ip] = bucket

            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= self.limit:
                oldest = bucket[0]
                retry_after = max(1, int(round(self.window_sec - (now - oldest))) + 1)
                return False, retry_after

            bucket.append(now)
            return True, 0

    def _gc(self, cutoff: float) -> None:
        empty_keys = []
        for ip, dq in self._hits.items():
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if not dq:
                empty_keys.append(ip)
        for ip in empty_keys:
            self._hits.pop(ip, None)


class ConcurrencyGate:
    """Bounded semaphore preventing parallel CPU inferences from causing OOM crashes."""

    def __init__(self, max_concurrent: int, queue_timeout_sec: float):
        self.max_concurrent = max(1, int(max_concurrent))
        self.queue_timeout_sec = max(0.0, float(queue_timeout_sec))
        self._sem = threading.BoundedSemaphore(self.max_concurrent)

    @contextmanager
    def slot(self) -> Iterator[None]:
        acquired = self._sem.acquire(timeout=self.queue_timeout_sec)
        if not acquired:
            raise RequestGuardError(
                status=503,
                code="SERVER_BUSY",
                message="The server is busy checking other scans right now. Please try again in a few seconds.",
                retry_after=3,
            )
        try:
            yield
        finally:
            self._sem.release()


def extract_client_ip(headers: Any, client_address: Tuple[str, int], trusted_proxy_hops: int) -> str:
    """
    Extracts client IP safely. When behind N trusted proxies, reads the Nth entry from
    the right of X-Forwarded-For so spoofed leftmost values cannot bypass rate limits.
    """
    remote_ip = str(client_address[0]) if client_address else "unknown"
    if trusted_proxy_hops <= 0:
        return remote_ip
    xff = headers.get("X-Forwarded-For") if headers else None
    if not xff:
        return remote_ip
    parts = [p.strip() for p in str(xff).split(",") if p.strip()]
    if not parts:
        return remote_ip
    idx = max(0, len(parts) - trusted_proxy_hops)
    return parts[idx][:64]


def get_allowed_cors_origin(origin: Optional[str], config: SecurityConfig) -> Optional[str]:
    """Returns exact matched Origin when permitted, or None (never wildcard in production)."""
    if not origin:
        return None
    normalized = origin.strip().rstrip("/")
    if normalized in config.allowed_origins:
        return normalized
    return None


def read_json_body_limited(rfile: Any, headers: Any, max_bytes: int) -> Dict[str, Any]:
    """
    Enforces Content-Type: application/json (415) and MAX_UPLOAD_BYTES (413)
    BEFORE buffering the entire request body into memory.
    """
    content_type = (headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
    if content_type != "application/json":
        raise RequestGuardError(
            status=415,
            code="UNSUPPORTED_MEDIA_TYPE",
            message="Please send the scan using a valid JSON request.",
        )

    raw_len = headers.get("Content-Length")
    if raw_len is None:
        raise RequestGuardError(
            status=411,
            code="LENGTH_REQUIRED",
            message="Request size could not be checked. Please try uploading again.",
        )
    try:
        content_length = int(raw_len)
    except ValueError as exc:
        raise RequestGuardError(
            status=400,
            code="BAD_REQUEST",
            message="The request header was invalid. Please try again.",
        ) from exc

    if content_length < 0:
        raise RequestGuardError(
            status=400,
            code="BAD_REQUEST",
            message="The request size was invalid. Please try again.",
        )
    if content_length > max_bytes:
        mb = max_bytes / (1024 * 1024)
        raise RequestGuardError(
            status=413,
            code="PAYLOAD_TOO_LARGE",
            message=f"This image is too large to check (limit is {mb:.0f} MB including encoding). Please upload a smaller PNG or JPG scan.",
        )

    # Read at most content_length bytes in chunks and fail early if stream lies.
    remaining = content_length
    chunks = []
    while remaining > 0:
        chunk = rfile.read(min(remaining, 65536))
        if not chunk:
            break
        chunks.append(chunk)
        remaining -= len(chunk)

    body = b"".join(chunks)
    if len(body) > max_bytes:
        raise RequestGuardError(
            status=413,
            code="PAYLOAD_TOO_LARGE",
            message="This image is too large to check. Please upload a smaller PNG or JPG scan.",
        )

    try:
        parsed = json.loads(body.decode("utf-8"))
    except Exception as exc:
        raise RequestGuardError(
            status=400,
            code="INVALID_JSON",
            message="We could not read the uploaded request. Please try again.",
        ) from exc

    if not isinstance(parsed, dict):
        raise RequestGuardError(
            status=400,
            code="BAD_REQUEST",
            message="The request body must be a JSON object.",
        )
    return parsed


def check_image_header_safe(image_bytes: bytes, max_pixels: int) -> None:
    """
    Peeks image dimensions from the file header BEFORE decoding full pixel buffers,
    blocking decompression bombs without risking out-of-memory spikes.
    """
    if not image_bytes:
        raise RequestGuardError(
            status=400,
            code="EMPTY_IMAGE",
            message="No image data was received. Please choose a CT image and try again.",
        )

    prev_limit = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = max_pixels
    try:
        with Image.open(io.BytesIO(image_bytes)) as im:
            w, h = im.size
            if w <= 0 or h <= 0 or (w * h) > max_pixels:
                raise RequestGuardError(
                    status=422,
                    code="IMAGE_TOO_LARGE",
                    message=(
                        f"This image resolution ({w}x{h}) is too large to safely process "
                        f"(maximum {max_pixels:,} pixels). Please upload a smaller chest CT image."
                    ),
                )
    except RequestGuardError:
        raise
    except Image.DecompressionBombError as exc:
        raise RequestGuardError(
            status=422,
            code="IMAGE_TOO_LARGE",
            message="This image expands to too many pixels and was blocked for safety. Please upload a normal-sized chest CT PNG or JPG.",
        ) from exc
    except Exception as exc:
        # Let downstream validator emit the standard CORRUPT_FILE 422 payload.
        _ = exc
    finally:
        Image.MAX_IMAGE_PIXELS = prev_limit


def resolve_sample_path(samples_dir: Path, sample_rel: str) -> Optional[Path]:
    """Safely resolves a requested /samples/<file> path without allowing directory traversal."""
    rel = sample_rel.strip().lstrip("/").split("?", 1)[0]
    if rel.startswith("samples/"):
        rel = rel[len("samples/"):]
    if not rel or ".." in rel or "/" in rel or "\\" in rel:
        return None
    root_resolved = samples_dir.resolve()
    candidate = (root_resolved / rel).resolve()
    try:
        candidate.relative_to(root_resolved)
    except ValueError:
        return None
    return candidate if candidate.is_file() else None
