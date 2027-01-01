"""File validation, path safety, sanitization, and basic malware checks."""
from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Tuple

from .config import ALLOWED_EXTENSIONS, MAX_UPLOAD_SIZE_BYTES, UPLOAD_DIR


# Suspicious script markers inside PDFs or text uploads (heuristic screening only)
_SUSPICIOUS_PDF_MARKERS = (
    b"/JavaScript",
    b"/JS ",
    b"/JS(",
    b"/Launch",
    b"/EmbeddedFile",
    b"/OpenAction",
    b"/AA ",
)

_IMAGE_SIGNATURES = {
    ".png": [b"\x89PNG\r\n\x1a\n"],
    ".jpg": [b"\xff\xd8\xff"],
    ".jpeg": [b"\xff\xd8\xff"],
    ".webp": [b"RIFF"],
}


def sanitize_filename(filename: str) -> str:
    """Return a clean, display-safe filename without path traversal segments."""
    base = Path(filename or "document.pdf").name
    base = re.sub(r"[^A-Za-z0-9._\-\s()]+", "_", base).strip()
    base = re.sub(r"\s+", " ", base)
    if not base or base in {".", ".."}:
        base = "document.pdf"
    if len(base) > 120:
        stem = Path(base).stem[:100]
        ext = Path(base).suffix[:12]
        base = f"{stem}{ext}"
    return base


def normalize_phone(phone: str) -> str:
    """Normalize customer phone numbers into digits-only E.164-like form (e.g. 919876543210)."""
    digits = re.sub(r"\D+", "", phone or "")
    if len(digits) == 10:
        digits = "91" + digits
    return digits or "unknown"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def safe_storage_path(directory: Path, filename: str) -> Path:
    """Ensure resolved path stays strictly inside directory."""
    resolved_dir = directory.resolve()
    target = (resolved_dir / filename).resolve()
    if resolved_dir not in target.parents and target != resolved_dir:
        raise ValueError("Unsafe file path detected.")
    return target


def validate_and_scan_upload(filename: str, data: bytes) -> Tuple[bool, str, str, list[str]]:
    """
    Validate file type, size, magic bytes, and perform lightweight security checks.
    Returns: (is_safe, error_message, ext, warnings)
    """
    warnings: list[str] = []
    if not data:
        return False, "Uploaded file is empty (0 bytes).", "", warnings
    if len(data) > MAX_UPLOAD_SIZE_BYTES:
        mb = MAX_UPLOAD_SIZE_BYTES // (1024 * 1024)
        return False, f"File exceeds maximum allowed size of {mb} MB.", "", warnings

    clean_name = sanitize_filename(filename)
    ext = Path(clean_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        allowed = ", ".join(sorted(ALLOWED_EXTENSIONS))
        return False, f"Unsupported file type '{ext or 'none'}'. Supported types: {allowed}.", ext, warnings

    # Magic byte validation
    if ext == ".pdf":
        header = data[:1024]
        if b"%PDF-" not in header:
            return False, "Invalid PDF file signature. The file may be corrupted or renamed.", ext, warnings
        # Check PDF heuristic markers (warn instead of rejecting harmless links, reject Launch executables)
        for marker in _SUSPICIOUS_PDF_MARKERS:
            if marker in data:
                label = marker.decode("ascii", errors="ignore").strip()
                if label in {"/Launch"}:
                    return False, "PDF rejected: contains potentially dangerous /Launch action.", ext, warnings
                warnings.append(f"PDF contains {label} marker; rendered safely as static pages only.")
    elif ext in _IMAGE_SIGNATURES:
        sigs = _IMAGE_SIGNATURES[ext]
        if not any(data.startswith(sig) for sig in sigs):
            return False, f"Invalid image signature for {ext} file.", ext, warnings
        if ext == ".webp" and data[8:12] != b"WEBP":
            return False, "Invalid WEBP image header.", ext, warnings
    elif ext == ".txt":
        # Reject binary blobs disguised as .txt
        sample = data[:4096]
        if b"\x00" in sample:
            return False, "Text file appears to contain binary content.", ext, warnings

    return True, "", ext, warnings


def run_optional_antivirus_scan(file_path: Path) -> Tuple[bool, str]:
    """Run ClamAV (`clamscan`) if installed on the shop PC; otherwise report heuristic-only scan."""
    clam = shutil.which("clamscan")
    if not clam:
        return True, "heuristic_only"
    try:
        proc = subprocess.run(
            [clam, "--no-summary", str(file_path)],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        if proc.returncode == 1:
            return False, f"Malware detected: {proc.stdout.strip()}"
        if proc.returncode == 0:
            return True, "clamav_clean"
        return True, "clamav_unavailable"
    except Exception:
        return True, "clamav_error_skipped"


def store_customer_file(filename: str, data: bytes, job_code: str) -> Tuple[Path, str, str]:
    """Save validated upload under an isolated, non-executable filename."""
    clean_name = sanitize_filename(filename)
    ext = Path(clean_name).suffix.lower()
    token = uuid.uuid4().hex[:10]
    stored_name = f"{job_code}_{token}{ext}"
    path = safe_storage_path(UPLOAD_DIR, stored_name)
    path.write_bytes(data)
    return path, stored_name, sha256_bytes(data)
