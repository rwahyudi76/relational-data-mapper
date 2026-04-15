"""Geocoding utilities — address normalization and coordinate extraction.

This is a placeholder implementation using regex-based parsing.
For production, integrate with a real geocoding API (Google Maps, Mapbox, etc.).
"""

from __future__ import annotations

import re
from typing import Any

import structlog

from src.errors import TransformationError

logger = structlog.get_logger(__name__)


# ---------------------------------------------------------------------------
# Address normalization
# ---------------------------------------------------------------------------

# Common US street abbreviations
_STREET_ABBREVS: dict[str, str] = {
    "st": "Street",
    "st.": "Street",
    "str": "Street",
    "ave": "Avenue",
    "ave.": "Avenue",
    "av": "Avenue",
    "blvd": "Boulevard",
    "blvd.": "Boulevard",
    "dr": "Drive",
    "dr.": "Drive",
    "ln": "Lane",
    "ln.": "Lane",
    "rd": "Road",
    "rd.": "Road",
    "ct": "Court",
    "ct.": "Court",
    "pl": "Place",
    "pl.": "Place",
    "cir": "Circle",
    "cir.": "Circle",
    "pkwy": "Parkway",
    "hwy": "Highway",
    "sq": "Square",
    "trl": "Trail",
    "way": "Way",
}

# Direction abbreviations
_DIRECTION_ABBREVS: dict[str, str] = {
    "n": "North",
    "n.": "North",
    "s": "South",
    "s.": "South",
    "e": "East",
    "e.": "East",
    "w": "West",
    "w.": "West",
    "ne": "Northeast",
    "nw": "Northwest",
    "se": "Southeast",
    "sw": "Southwest",
}

# Unit type abbreviations
_UNIT_ABBREVS: dict[str, str] = {
    "apt": "Apartment",
    "apt.": "Apartment",
    "ste": "Suite",
    "ste.": "Suite",
    "fl": "Floor",
    "fl.": "Floor",
    "rm": "Room",
    "rm.": "Room",
    "bldg": "Building",
    "bldg.": "Building",
    "#": "Unit",
}


def normalize_address(
    value: Any,
    *,
    expand_abbreviations: bool = True,
    title_case: bool = True,
    strip_extra_whitespace: bool = True,
    **_: Any,
) -> str:
    """Normalize an address string.

    - Expands common abbreviations (St -> Street, Ave -> Avenue)
    - Normalizes whitespace
    - Applies title case
    """
    s = str(value).strip()

    if strip_extra_whitespace:
        s = re.sub(r"\s+", " ", s)

    if expand_abbreviations:
        words = s.split()
        normalized: list[str] = []
        for word in words:
            lower = word.lower()
            # Check street abbreviations
            if lower in _STREET_ABBREVS:
                normalized.append(_STREET_ABBREVS[lower])
            elif lower in _DIRECTION_ABBREVS:
                normalized.append(_DIRECTION_ABBREVS[lower])
            elif lower in _UNIT_ABBREVS:
                normalized.append(_UNIT_ABBREVS[lower])
            else:
                normalized.append(word)
        s = " ".join(normalized)

    if title_case:
        s = s.title()

    return s


def parse_address_components(value: Any, **_: Any) -> dict[str, str | None]:
    """Extract address components using regex heuristics.

    Returns a dict with keys: street_number, street_name, unit,
    city, state, zip_code, country.
    """
    s = str(value).strip()
    result: dict[str, str | None] = {
        "street_number": None,
        "street_name": None,
        "unit": None,
        "city": None,
        "state": None,
        "zip_code": None,
        "country": None,
    }

    # US ZIP code
    zip_match = re.search(r"\b(\d{5}(?:-\d{4})?)\b", s)
    if zip_match:
        result["zip_code"] = zip_match.group(1)
        s = s[:zip_match.start()].strip().rstrip(",").strip()

    # US state abbreviation (2-letter at end or before zip)
    state_match = re.search(r",?\s*([A-Z]{2})\s*$", s)
    if state_match:
        result["state"] = state_match.group(1)
        s = s[:state_match.start()].strip().rstrip(",").strip()

    # Split by comma for remaining components
    parts = [p.strip() for p in s.split(",")]

    if len(parts) >= 2:
        # Last part is likely city
        result["city"] = parts[-1].strip()
        street_part = ", ".join(parts[:-1])
    elif len(parts) == 1:
        street_part = parts[0]
    else:
        street_part = s

    # Street number
    num_match = re.match(r"^(\d+[A-Za-z]?)\s+", street_part)
    if num_match:
        result["street_number"] = num_match.group(1)
        street_part = street_part[num_match.end():]

    # Unit/apartment
    unit_match = re.search(
        r"(?:apt\.?|suite|ste\.?|unit|#|fl\.?|floor)\s*[#]?\s*(\S+)",
        street_part,
        re.IGNORECASE,
    )
    if unit_match:
        result["unit"] = unit_match.group(1)
        street_part = street_part[:unit_match.start()].strip()

    result["street_name"] = street_part.strip() or None

    return result


# ---------------------------------------------------------------------------
# Coordinate extraction
# ---------------------------------------------------------------------------

def extract_coordinates(value: Any, **_: Any) -> dict[str, float | None]:
    """Extract latitude/longitude from a string.

    Supports formats:
    - "40.7128, -74.0060"
    - "(40.7128, -74.0060)"
    - "lat: 40.7128, lng: -74.0060"
    - "40.7128N 74.0060W"
    - "40°42'46\"N 74°0'22\"W" (DMS)
    """
    s = str(value).strip()
    result: dict[str, float | None] = {"latitude": None, "longitude": None}

    # Try decimal degrees: "40.7128, -74.0060" or "(40.7128, -74.0060)"
    decimal_pattern = re.compile(
        r"[(\s]*(-?\d+\.?\d*)\s*[,\s]+\s*(-?\d+\.?\d*)\s*[)\s]*"
    )
    m = decimal_pattern.search(s)
    if m:
        lat, lng = float(m.group(1)), float(m.group(2))
        if -90 <= lat <= 90 and -180 <= lng <= 180:
            result["latitude"] = lat
            result["longitude"] = lng
            return result

    # Try "lat: X, lng: Y" format
    labeled_pattern = re.compile(
        r"lat(?:itude)?[:\s]+(-?\d+\.?\d*)\s*[,;]\s*"
        r"(?:lng|lon|longitude)[:\s]+(-?\d+\.?\d*)",
        re.IGNORECASE,
    )
    m = labeled_pattern.search(s)
    if m:
        result["latitude"] = float(m.group(1))
        result["longitude"] = float(m.group(2))
        return result

    # Try cardinal direction format: "40.7128N 74.0060W"
    cardinal_pattern = re.compile(
        r"(\d+\.?\d*)\s*([NSEW])\s+(\d+\.?\d*)\s*([NSEW])",
        re.IGNORECASE,
    )
    m = cardinal_pattern.search(s)
    if m:
        val1, dir1, val2, dir2 = m.groups()
        lat, lng = _parse_cardinal(float(val1), dir1, float(val2), dir2)
        result["latitude"] = lat
        result["longitude"] = lng
        return result

    # Try DMS (Degrees Minutes Seconds): 40°42'46"N 74°0'22"W
    dms_pattern = re.compile(
        r"(\d+)[°]\s*(\d+)['\u2032]?\s*(\d+\.?\d*)[\"'\u2033]?\s*([NSEW])\s+"
        r"(\d+)[°]\s*(\d+)['\u2032]?\s*(\d+\.?\d*)[\"'\u2033]?\s*([NSEW])",
        re.IGNORECASE,
    )
    m = dms_pattern.search(s)
    if m:
        d1, m1, s1, dir1 = int(m.group(1)), int(m.group(2)), float(m.group(3)), m.group(4)
        d2, m2, s2, dir2 = int(m.group(5)), int(m.group(6)), float(m.group(7)), m.group(8)
        v1 = d1 + m1 / 60 + s1 / 3600
        v2 = d2 + m2 / 60 + s2 / 3600
        lat, lng = _parse_cardinal(v1, dir1, v2, dir2)
        result["latitude"] = round(lat, 6)
        result["longitude"] = round(lng, 6)
        return result

    logger.warning("coordinate_extraction_failed", value=s[:100])
    return result


def _parse_cardinal(val1: float, dir1: str, val2: float, dir2: str) -> tuple[float, float]:
    """Parse cardinal direction values into signed lat/lng."""
    dir1 = dir1.upper()
    dir2 = dir2.upper()

    if dir1 in ("N", "S"):
        lat = val1 if dir1 == "N" else -val1
        lng = val2 if dir2 == "E" else -val2
    else:
        lng = val1 if dir1 == "E" else -val1
        lat = val2 if dir2 == "N" else -val2

    return lat, lng


def format_coordinates(
    latitude: float,
    longitude: float,
    *,
    format: str = "decimal",
    **_: Any,
) -> str:
    """Format coordinates to a string representation.

    Formats: "decimal", "dms" (degrees-minutes-seconds), "cardinal"
    """
    if format == "decimal":
        return f"{latitude:.6f}, {longitude:.6f}"

    if format == "cardinal":
        lat_dir = "N" if latitude >= 0 else "S"
        lng_dir = "E" if longitude >= 0 else "W"
        return f"{abs(latitude):.6f}{lat_dir} {abs(longitude):.6f}{lng_dir}"

    if format == "dms":
        lat_str = _decimal_to_dms(latitude, "N", "S")
        lng_str = _decimal_to_dms(longitude, "E", "W")
        return f"{lat_str} {lng_str}"

    raise TransformationError(f"Unknown coordinate format: '{format}'")


def _decimal_to_dms(value: float, pos_dir: str, neg_dir: str) -> str:
    direction = pos_dir if value >= 0 else neg_dir
    value = abs(value)
    degrees = int(value)
    minutes_float = (value - degrees) * 60
    minutes = int(minutes_float)
    seconds = (minutes_float - minutes) * 60
    return f"{degrees}\u00b0{minutes}'{seconds:.1f}\"{direction}"
