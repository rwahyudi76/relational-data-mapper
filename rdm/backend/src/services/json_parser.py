"""JSON file parser.

Flatten nested JSON objects and extract arrays using JSON path expressions.
"""

from __future__ import annotations

import json
from typing import Any

import structlog

from src.errors import ValidationError

logger = structlog.get_logger(__name__)


def parse_json(
    content: bytes,
    json_path: str | None = None,
    max_preview_rows: int = 500,
) -> dict[str, Any]:
    """Parse JSON file and flatten to tabular format.

    Args:
        content: Raw JSON bytes.
        json_path: Dot-notation path to the data array (e.g. "data.results").
        max_preview_rows: Maximum rows to return.

    Returns:
        Dict with 'headers', 'rows', 'total_rows', 'json_paths_found'.
    """
    try:
        data = json.loads(content)
    except json.JSONDecodeError as exc:
        raise ValidationError(
            message=f"Invalid JSON: {exc}",
            error_code="RDM-5040",
        ) from exc

    # Navigate to the target path
    target = data
    if json_path:
        target = _resolve_json_path(data, json_path)

    # Determine structure and flatten
    if isinstance(target, list):
        records = target
    elif isinstance(target, dict):
        # Single object — wrap in list
        records = [target]
    else:
        raise ValidationError(
            message=f"JSON path resolved to {type(target).__name__}, expected array or object",
            error_code="RDM-5041",
        )

    if not records:
        return {"headers": [], "rows": [], "total_rows": 0, "json_paths_found": _discover_paths(data)}

    # Flatten each record
    flat_records = [_flatten_dict(r) if isinstance(r, dict) else {"value": r} for r in records]

    # Collect all unique keys as headers
    all_keys: list[str] = []
    seen_keys: set[str] = set()
    for rec in flat_records:
        for key in rec:
            if key not in seen_keys:
                all_keys.append(key)
                seen_keys.add(key)

    total_rows = len(flat_records)
    preview = flat_records[:max_preview_rows]

    # Build row arrays matching header order
    rows = [
        [rec.get(key) for key in all_keys]
        for rec in preview
    ]

    logger.info("json_parsed", total_rows=total_rows, columns=len(all_keys))

    return {
        "headers": all_keys,
        "rows": rows,
        "total_rows": total_rows,
        "column_count": len(all_keys),
        "json_paths_found": _discover_paths(data),
    }


def _resolve_json_path(data: Any, path: str) -> Any:
    """Resolve a dot-notation JSON path.

    Supports:
        "data.results"       -> data["results"]
        "data.items[0]"      -> data["items"][0]
        "response.data[*]"   -> data["data"] (returns the array itself)
    """
    current = data

    for segment in path.split("."):
        # Check for array indexing: "items[0]" or "items[*]"
        if "[" in segment:
            key, idx_str = segment.split("[", 1)
            idx_str = idx_str.rstrip("]")

            if key:
                if isinstance(current, dict) and key in current:
                    current = current[key]
                else:
                    raise ValidationError(
                        message=f"JSON path segment '{key}' not found",
                        error_code="RDM-5042",
                    )

            if idx_str == "*":
                # Return the array as-is
                pass
            elif idx_str.isdigit():
                idx = int(idx_str)
                if isinstance(current, list) and idx < len(current):
                    current = current[idx]
                else:
                    raise ValidationError(
                        message=f"Array index [{idx}] out of bounds",
                        error_code="RDM-5043",
                    )
        else:
            if isinstance(current, dict) and segment in current:
                current = current[segment]
            else:
                raise ValidationError(
                    message=f"JSON path segment '{segment}' not found",
                    error_code="RDM-5042",
                )

    return current


def _flatten_dict(
    obj: dict[str, Any],
    parent_key: str = "",
    separator: str = ".",
) -> dict[str, Any]:
    """Recursively flatten a nested dict.

    Example:
        {"a": {"b": 1, "c": [2,3]}} -> {"a.b": 1, "a.c": [2,3]}
    """
    items: list[tuple[str, Any]] = []

    for key, value in obj.items():
        new_key = f"{parent_key}{separator}{key}" if parent_key else key

        if isinstance(value, dict):
            items.extend(_flatten_dict(value, new_key, separator).items())
        elif isinstance(value, list):
            # If list of dicts, flatten each with index
            if value and isinstance(value[0], dict):
                for i, item in enumerate(value):
                    items.extend(
                        _flatten_dict(item, f"{new_key}[{i}]", separator).items()
                    )
            else:
                # Primitive list — store as-is
                items.append((new_key, value))
        else:
            items.append((new_key, value))

    return dict(items)


def _discover_paths(
    data: Any,
    prefix: str = "",
    max_depth: int = 5,
) -> list[str]:
    """Discover available JSON paths for arrays in the data.

    Returns paths that point to arrays of objects (likely data tables).
    """
    if max_depth <= 0:
        return []

    paths: list[str] = []

    if isinstance(data, dict):
        for key, value in data.items():
            current_path = f"{prefix}.{key}" if prefix else key
            if isinstance(value, list):
                if value and isinstance(value[0], dict):
                    paths.append(current_path)
                # Also check nested arrays
                for item in value[:1]:  # Only check first element
                    if isinstance(item, dict):
                        paths.extend(_discover_paths(item, current_path, max_depth - 1))
            elif isinstance(value, dict):
                paths.extend(_discover_paths(value, current_path, max_depth - 1))

    return paths
