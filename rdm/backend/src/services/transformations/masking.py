"""Data masking transformations for PII protection.

Supported masking types:
- mask_email: j***@g.com
- mask_phone: ***-***-1234
- hash_value: SHA-256 hash
- redact: replace with [REDACTED]
- randomize: replace with random value of same type
"""

from __future__ import annotations

import hashlib
import random
import re
import string
from datetime import datetime, timezone
from typing import Any

import structlog

from src.errors import TransformationError

logger = structlog.get_logger(__name__)


def mask_email(value: Any, *, mask_char: str = "*", show_domain_tld: bool = True, **_: Any) -> str:
    """Mask an email address: john.doe@gmail.com -> j***@g***.com"""
    s = str(value).strip()
    if "@" not in s:
        return mask_char * len(s)

    local, domain = s.rsplit("@", 1)

    # Mask local part: keep first char
    if len(local) > 1:
        masked_local = local[0] + mask_char * 3
    else:
        masked_local = mask_char * 3

    # Mask domain: keep first char and TLD
    if show_domain_tld and "." in domain:
        domain_parts = domain.rsplit(".", 1)
        if len(domain_parts[0]) > 1:
            masked_domain = domain_parts[0][0] + mask_char * 3 + "." + domain_parts[1]
        else:
            masked_domain = mask_char * 3 + "." + domain_parts[1]
    else:
        masked_domain = domain[0] + mask_char * 3 if domain else mask_char * 3

    return f"{masked_local}@{masked_domain}"


def mask_phone(value: Any, *, mask_char: str = "*", visible_digits: int = 4, **_: Any) -> str:
    """Mask a phone number, showing only the last N digits.

    +1-555-123-4567 -> ***-***-4567
    """
    s = str(value).strip()
    digits = re.sub(r"[^\d]", "", s)

    if len(digits) <= visible_digits:
        return s

    # Mask all but last visible_digits
    masked_digits = mask_char * (len(digits) - visible_digits) + digits[-visible_digits:]

    # Reconstruct with original formatting
    result = []
    digit_idx = 0
    for ch in s:
        if ch.isdigit():
            if digit_idx < len(masked_digits):
                result.append(masked_digits[digit_idx])
            digit_idx += 1
        else:
            result.append(ch)

    return "".join(result)


def hash_value(value: Any, *, algorithm: str = "sha256", salt: str = "", **_: Any) -> str:
    """Replace value with a cryptographic hash."""
    supported = {"sha256", "sha512", "md5", "sha1"}
    if algorithm not in supported:
        raise TransformationError(
            f"Unsupported hash algorithm: {algorithm}",
            detail={"supported": sorted(supported)},
        )
    s = salt + str(value)
    h = hashlib.new(algorithm, s.encode("utf-8"))
    return h.hexdigest()


def redact(value: Any, *, replacement: str = "[REDACTED]", **_: Any) -> str:
    """Replace entire value with a redaction marker."""
    return replacement


def randomize(value: Any, *, seed: int | None = None, **_: Any) -> Any:
    """Replace value with a random value of the same type.

    - str  -> random string of same length
    - int  -> random int in same magnitude range
    - float -> random float in same magnitude range
    - bool -> random bool
    - date -> random date within +/- 365 days of epoch
    """
    rng = random.Random(seed) if seed is not None else random.Random()

    if value is None:
        return None

    if isinstance(value, bool):
        return rng.choice([True, False])

    if isinstance(value, int):
        magnitude = max(abs(value), 1)
        return rng.randint(-magnitude, magnitude)

    if isinstance(value, float):
        magnitude = max(abs(value), 1.0)
        return round(rng.uniform(-magnitude, magnitude), 4)

    if isinstance(value, datetime):
        offset_days = rng.randint(-365, 365)
        base = datetime(2020, 1, 1, tzinfo=timezone.utc)
        from datetime import timedelta
        return base + timedelta(days=offset_days)

    # Default: string
    s = str(value)
    length = len(s)
    chars = string.ascii_letters + string.digits
    return "".join(rng.choice(chars) for _ in range(length))


# ---------------------------------------------------------------------------
# Partial masking utility
# ---------------------------------------------------------------------------

def partial_mask(
    value: Any,
    *,
    mask_char: str = "*",
    show_first: int = 1,
    show_last: int = 1,
    **_: Any,
) -> str:
    """Generic partial masking: show first N and last N characters."""
    s = str(value)
    if len(s) <= show_first + show_last:
        return mask_char * len(s)
    return s[:show_first] + mask_char * (len(s) - show_first - show_last) + s[-show_last:]


# ---------------------------------------------------------------------------
# Registry & dispatcher
# ---------------------------------------------------------------------------

_MASK_FUNCTIONS: dict[str, Any] = {
    "mask_email": mask_email,
    "mask_phone": mask_phone,
    "hash_value": hash_value,
    "redact": redact,
    "randomize": randomize,
    "partial_mask": partial_mask,
}


def apply_mask(value: Any, mask_type: str, **kwargs: Any) -> Any:
    """Apply a masking function by name."""
    fn = _MASK_FUNCTIONS.get(mask_type)
    if fn is None:
        raise TransformationError(
            f"Unknown mask type: '{mask_type}'",
            detail={"available": sorted(_MASK_FUNCTIONS.keys())},
        )
    return fn(value, **kwargs)


def list_mask_types() -> list[dict[str, str]]:
    """Return available masking types with descriptions."""
    descriptions = {
        "mask_email": "Mask email address (j***@g***.com)",
        "mask_phone": "Mask phone number showing last N digits",
        "hash_value": "Replace with SHA-256 hash (configurable algorithm)",
        "redact": "Replace with [REDACTED] marker",
        "randomize": "Replace with random value of same type",
        "partial_mask": "Show first N and last N characters",
    }
    return [
        {"name": name, "description": descriptions.get(name, "")}
        for name in sorted(_MASK_FUNCTIONS.keys())
    ]
