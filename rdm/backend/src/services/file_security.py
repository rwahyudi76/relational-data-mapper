"""File upload security.

Magic bytes validation, file type whitelisting, filename sanitization,
and size validation for uploaded files.
"""

from __future__ import annotations

import os
import re
from typing import Any

import structlog

from src.config import get_settings
from src.errors import ValidationError

logger = structlog.get_logger(__name__)

# ── Magic bytes signatures ────────────────────────────────────────────────

MAGIC_SIGNATURES: dict[str, list[tuple[bytes, int]]] = {
    # (signature_bytes, offset)
    "xlsx": [
        (b"PK\x03\x04", 0),  # ZIP archive (OOXML container)
    ],
    "csv": [],  # CSV has no magic bytes — validated by content parsing
    "json": [],  # JSON has no magic bytes — validated by content parsing
    "xml": [
        (b"<?xml", 0),
        (b"\xef\xbb\xbf<?xml", 0),  # UTF-8 BOM + XML declaration
    ],
}

# Allowed file extensions (lowercase, without dot)
ALLOWED_EXTENSIONS: set[str] = {"csv", "xlsx", "json", "xml"}

# Allowed MIME types
ALLOWED_MIME_TYPES: set[str] = {
    "text/csv",
    "text/plain",
    "application/csv",
    "application/vnd.ms-excel",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/json",
    "text/json",
    "application/xml",
    "text/xml",
}

# Characters forbidden in filenames
_UNSAFE_FILENAME_RE = re.compile(r"[^\w\s\-.]")
_TRAVERSAL_RE = re.compile(r"\.\.")
_MULTI_DOT_RE = re.compile(r"\.{2,}")


def validate_file_extension(filename: str) -> str:
    """Validate and extract the file extension.

    Returns:
        Lowercase extension without dot.

    Raises:
        ValidationError if extension is not allowed.
    """
    if not filename:
        raise ValidationError(
            message="Filename is empty",
            error_code="RDM-5070",
        )

    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""

    if ext not in ALLOWED_EXTENSIONS:
        raise ValidationError(
            message=f"File type '.{ext}' not allowed. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
            error_code="RDM-5071",
        )

    return ext


def validate_mime_type(content_type: str | None) -> None:
    """Validate that the MIME type is allowed.

    Raises:
        ValidationError if MIME type is not whitelisted.
    """
    if not content_type:
        return  # Some clients don't send content-type — skip

    # Normalize: strip parameters (e.g. "text/csv; charset=utf-8" -> "text/csv")
    mime = content_type.split(";")[0].strip().lower()

    if mime not in ALLOWED_MIME_TYPES:
        raise ValidationError(
            message=f"MIME type '{mime}' not allowed",
            error_code="RDM-5072",
        )


def validate_magic_bytes(content: bytes, extension: str) -> None:
    """Validate file content against expected magic byte signatures.

    For CSV and JSON (no magic bytes), this is a no-op.
    For XLSX and XML, verifies the file starts with expected bytes.

    Raises:
        ValidationError if magic bytes don't match.
    """
    signatures = MAGIC_SIGNATURES.get(extension, [])

    if not signatures:
        # No magic bytes to check (CSV, JSON)
        return

    for magic_bytes, offset in signatures:
        if content[offset: offset + len(magic_bytes)] == magic_bytes:
            return  # Match found

    raise ValidationError(
        message=f"File content does not match expected '{extension}' format (magic bytes mismatch)",
        error_code="RDM-5073",
    )


def validate_file_size(content_length: int, max_size_mb: int | None = None) -> None:
    """Validate file size.

    Args:
        content_length: Size in bytes.
        max_size_mb: Override max size; defaults to config MAX_UPLOAD_SIZE_MB.

    Raises:
        ValidationError if file exceeds limit.
    """
    if max_size_mb is None:
        settings = get_settings()
        max_size_mb = settings.MAX_UPLOAD_SIZE_MB

    max_bytes = max_size_mb * 1024 * 1024

    if content_length > max_bytes:
        raise ValidationError(
            message=f"File size ({content_length:,} bytes) exceeds maximum ({max_size_mb}MB)",
            error_code="RDM-5074",
        )

    if content_length == 0:
        raise ValidationError(
            message="File is empty (0 bytes)",
            error_code="RDM-5075",
        )


def sanitize_filename(filename: str) -> str:
    """Sanitize a filename to prevent path traversal and injection.

    - Removes directory components
    - Replaces unsafe characters
    - Limits length
    - Prevents double extensions that could bypass filters

    Returns:
        Sanitized filename.
    """
    if not filename:
        return "unnamed_file"

    # Strip directory components
    name = os.path.basename(filename)

    # Remove null bytes
    name = name.replace("\x00", "")

    # Prevent path traversal
    name = _TRAVERSAL_RE.sub("", name)

    # Replace unsafe characters with underscore
    name = _UNSAFE_FILENAME_RE.sub("_", name)

    # Collapse multiple dots
    name = _MULTI_DOT_RE.sub(".", name)

    # Strip leading/trailing dots and spaces
    name = name.strip(". ")

    # Limit length (preserve extension)
    if len(name) > 255:
        base, ext = os.path.splitext(name)
        name = base[:255 - len(ext)] + ext

    if not name:
        return "unnamed_file"

    return name


def validate_upload(
    filename: str,
    content: bytes,
    content_type: str | None = None,
) -> dict[str, Any]:
    """Run all security validations on an uploaded file.

    Returns:
        Dict with 'safe_filename', 'extension', 'size_bytes'.

    Raises:
        ValidationError on any validation failure.
    """
    # 1. Sanitize filename
    safe_name = sanitize_filename(filename)

    # 2. Validate extension
    ext = validate_file_extension(safe_name)

    # 3. Validate MIME type
    validate_mime_type(content_type)

    # 4. Validate size
    validate_file_size(len(content))

    # 5. Validate magic bytes
    validate_magic_bytes(content, ext)

    logger.info(
        "file_upload_validated",
        filename=safe_name,
        extension=ext,
        size_bytes=len(content),
    )

    return {
        "safe_filename": safe_name,
        "extension": ext,
        "size_bytes": len(content),
    }
