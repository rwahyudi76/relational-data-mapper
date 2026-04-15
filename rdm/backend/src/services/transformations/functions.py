"""Built-in transformation functions library.

Organized by category: String, Number, Date, Type Conversion, Null Handling.
Each function is registered via a decorator and discoverable at runtime.
"""

from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Any, Callable

import structlog

from src.errors import TransformationError

logger = structlog.get_logger(__name__)


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

class FunctionCategory(str, Enum):
    STRING = "string"
    NUMBER = "number"
    DATE = "date"
    TYPE = "type"
    NULL = "null"


class TransformFunction:
    """Metadata wrapper around an executable transformation function."""

    __slots__ = (
        "name", "category", "input_types", "output_type",
        "description", "examples", "_fn",
    )

    def __init__(
        self,
        name: str,
        category: FunctionCategory,
        input_types: list[str],
        output_type: str,
        description: str,
        examples: list[dict[str, Any]],
        fn: Callable[..., Any],
    ) -> None:
        self.name = name
        self.category = category
        self.input_types = input_types
        self.output_type = output_type
        self.description = description
        self.examples = examples
        self._fn = fn

    def execute(self, value: Any, **kwargs: Any) -> Any:
        """Execute the transformation function."""
        try:
            return self._fn(value, **kwargs)
        except TransformationError:
            raise
        except Exception as exc:
            raise TransformationError(
                f"Function '{self.name}' failed: {exc}",
                detail={"function": self.name, "input": repr(value)[:200]},
            ) from exc

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "category": self.category.value,
            "input_types": self.input_types,
            "output_type": self.output_type,
            "description": self.description,
            "examples": self.examples,
        }


class FunctionRegistry:
    """Central registry for all built-in transformation functions."""

    _instance: FunctionRegistry | None = None
    _functions: dict[str, TransformFunction]

    def __init__(self) -> None:
        self._functions = {}

    @classmethod
    def get(cls) -> FunctionRegistry:
        if cls._instance is None:
            cls._instance = cls()
            _register_all(cls._instance)
        return cls._instance

    def register(self, func: TransformFunction) -> None:
        self._functions[func.name] = func

    def lookup(self, name: str) -> TransformFunction:
        fn = self._functions.get(name)
        if fn is None:
            raise TransformationError(
                f"Unknown function '{name}'",
                detail={"available": sorted(self._functions.keys())},
            )
        return fn

    def list_all(self) -> list[TransformFunction]:
        return sorted(self._functions.values(), key=lambda f: (f.category.value, f.name))

    def list_by_category(self, category: FunctionCategory) -> list[TransformFunction]:
        return [f for f in self.list_all() if f.category == category]

    def to_dict_list(self) -> list[dict[str, Any]]:
        return [f.to_dict() for f in self.list_all()]


def _reg(
    registry: FunctionRegistry,
    name: str,
    category: FunctionCategory,
    input_types: list[str],
    output_type: str,
    description: str,
    examples: list[dict[str, Any]],
    fn: Callable[..., Any],
) -> None:
    registry.register(TransformFunction(
        name=name,
        category=category,
        input_types=input_types,
        output_type=output_type,
        description=description,
        examples=examples,
        fn=fn,
    ))


# ---------------------------------------------------------------------------
# String Functions
# ---------------------------------------------------------------------------

def _upper(value: Any, **_: Any) -> str:
    return str(value).upper()


def _lower(value: Any, **_: Any) -> str:
    return str(value).lower()


def _trim(value: Any, **_: Any) -> str:
    return str(value).strip()


def _ltrim(value: Any, **_: Any) -> str:
    return str(value).lstrip()


def _rtrim(value: Any, **_: Any) -> str:
    return str(value).rstrip()


def _pad(value: Any, *, width: int = 10, fill_char: str = " ", side: str = "right", **_: Any) -> str:
    s = str(value)
    fill = fill_char[0] if fill_char else " "
    if side == "left":
        return s.rjust(width, fill)
    if side == "center":
        return s.center(width, fill)
    return s.ljust(width, fill)


def _substring(value: Any, *, start: int = 0, length: int | None = None, **_: Any) -> str:
    s = str(value)
    end = start + length if length is not None else None
    return s[start:end]


def _replace(value: Any, *, old: str, new: str = "", **_: Any) -> str:
    return str(value).replace(old, new)


def _regex_extract(value: Any, *, pattern: str, group: int = 0, **_: Any) -> str | None:
    m = re.search(pattern, str(value))
    return m.group(group) if m else None


def _concat(value: Any, *, parts: list[str] | None = None, separator: str = "", **_: Any) -> str:
    items = [str(value)]
    if parts:
        items.extend(parts)
    return separator.join(items)


def _split(value: Any, *, separator: str = ",", index: int | None = None, **_: Any) -> Any:
    parts = str(value).split(separator)
    if index is not None:
        return parts[index] if 0 <= index < len(parts) else None
    return parts


def _slugify(value: Any, **_: Any) -> str:
    s = str(value).lower().strip()
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")
    s = re.sub(r"[^\w\s-]", "", s)
    return re.sub(r"[-\s]+", "-", s).strip("-")


def _title_case(value: Any, **_: Any) -> str:
    return str(value).title()


# ---------------------------------------------------------------------------
# Number Functions
# ---------------------------------------------------------------------------

def _round_num(value: Any, *, decimals: int = 0, **_: Any) -> float:
    return round(float(value), decimals)


def _floor(value: Any, **_: Any) -> int:
    return math.floor(float(value))


def _ceil(value: Any, **_: Any) -> int:
    return math.ceil(float(value))


def _parse_int(value: Any, *, base: int = 10, **_: Any) -> int:
    if isinstance(value, float):
        return int(value)
    s = str(value).strip()
    # Remove commas / dots used as thousands separators
    cleaned = re.sub(r"[^\d\-+]", "", s) if base == 10 else s
    return int(cleaned, base)


def _parse_float(value: Any, **_: Any) -> float:
    s = str(value).strip().replace(",", "")
    return float(s)


def _abs_num(value: Any, **_: Any) -> float:
    return abs(float(value))


def _clamp(value: Any, *, min_val: float | None = None, max_val: float | None = None, **_: Any) -> float:
    v = float(value)
    if min_val is not None:
        v = max(v, min_val)
    if max_val is not None:
        v = min(v, max_val)
    return v


def _format_number(
    value: Any,
    *,
    decimals: int = 2,
    thousands_sep: str = ",",
    decimal_sep: str = ".",
    **_: Any,
) -> str:
    v = float(value)
    formatted = f"{v:,.{decimals}f}"
    if thousands_sep != "," or decimal_sep != ".":
        formatted = formatted.replace(",", "\x00").replace(".", decimal_sep).replace("\x00", thousands_sep)
    return formatted


# ---------------------------------------------------------------------------
# Date Functions
# ---------------------------------------------------------------------------

_DATE_FORMATS = [
    "%Y-%m-%dT%H:%M:%S.%f%z",
    "%Y-%m-%dT%H:%M:%S%z",
    "%Y-%m-%dT%H:%M:%S.%f",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d",
    "%m/%d/%Y %H:%M:%S",
    "%m/%d/%Y",
    "%d/%m/%Y %H:%M:%S",
    "%d/%m/%Y",
    "%d-%b-%Y",
    "%B %d, %Y",
    "%b %d, %Y",
]


def _parse_date(value: Any, *, format: str | None = None, **_: Any) -> datetime:
    if isinstance(value, datetime):
        return value
    s = str(value).strip()
    if format:
        return datetime.strptime(s, format)
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    raise TransformationError(
        f"Cannot parse date: '{s}'",
        detail={"value": s, "tried_formats": len(_DATE_FORMATS)},
    )


def _format_date(value: Any, *, format: str = "%Y-%m-%d", **_: Any) -> str:
    dt = _parse_date(value)
    return dt.strftime(format)


def _extract_year(value: Any, **_: Any) -> int:
    return _parse_date(value).year


def _extract_month(value: Any, **_: Any) -> int:
    return _parse_date(value).month


def _extract_day(value: Any, **_: Any) -> int:
    return _parse_date(value).day


def _extract_hour(value: Any, **_: Any) -> int:
    return _parse_date(value).hour


def _add_days(value: Any, *, days: int = 0, **_: Any) -> datetime:
    return _parse_date(value) + timedelta(days=days)


def _diff_days(value: Any, *, other: str, **_: Any) -> int:
    d1 = _parse_date(value)
    d2 = _parse_date(other)
    return (d1 - d2).days


def _to_epoch(value: Any, **_: Any) -> float:
    dt = _parse_date(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def _from_epoch(value: Any, **_: Any) -> datetime:
    return datetime.fromtimestamp(float(value), tz=timezone.utc)


# ---------------------------------------------------------------------------
# Type Conversion Functions
# ---------------------------------------------------------------------------

def _to_string(value: Any, **_: Any) -> str:
    if value is None:
        return ""
    return str(value)


def _to_int(value: Any, **_: Any) -> int:
    if isinstance(value, bool):
        return 1 if value else 0
    return int(float(str(value).strip().replace(",", "")))


def _to_float(value: Any, **_: Any) -> float:
    return float(str(value).strip().replace(",", ""))


def _to_bool(value: Any, **_: Any) -> bool:
    if isinstance(value, bool):
        return value
    s = str(value).strip().lower()
    if s in ("true", "1", "yes", "y", "on"):
        return True
    if s in ("false", "0", "no", "n", "off", ""):
        return False
    raise TransformationError(f"Cannot convert '{value}' to bool")


def _to_date(value: Any, *, format: str | None = None, **_: Any) -> datetime:
    return _parse_date(value, format=format)


def _to_json(value: Any, **_: Any) -> Any:
    import json
    if isinstance(value, str):
        return json.loads(value)
    return value


# ---------------------------------------------------------------------------
# Null Handling Functions
# ---------------------------------------------------------------------------

def _coalesce(value: Any, *, default: Any = "", **_: Any) -> Any:
    return value if value is not None else default


def _if_null(value: Any, *, replacement: Any, **_: Any) -> Any:
    return replacement if value is None else value


def _null_if(value: Any, *, condition_value: Any, **_: Any) -> Any:
    return None if value == condition_value else value


def _is_null(value: Any, **_: Any) -> bool:
    return value is None


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

def _register_all(r: FunctionRegistry) -> None:
    """Register every built-in function."""

    S = FunctionCategory.STRING
    N = FunctionCategory.NUMBER
    D = FunctionCategory.DATE
    T = FunctionCategory.TYPE
    NL = FunctionCategory.NULL

    # -- String --
    _reg(r, "upper", S, ["string"], "string", "Convert to uppercase",
         [{"input": "hello", "output": "HELLO"}], _upper)
    _reg(r, "lower", S, ["string"], "string", "Convert to lowercase",
         [{"input": "HELLO", "output": "hello"}], _lower)
    _reg(r, "trim", S, ["string"], "string", "Remove leading and trailing whitespace",
         [{"input": "  hello  ", "output": "hello"}], _trim)
    _reg(r, "ltrim", S, ["string"], "string", "Remove leading whitespace",
         [{"input": "  hello", "output": "hello"}], _ltrim)
    _reg(r, "rtrim", S, ["string"], "string", "Remove trailing whitespace",
         [{"input": "hello  ", "output": "hello"}], _rtrim)
    _reg(r, "pad", S, ["string"], "string",
         "Pad string to width with fill character (side: left|right|center)",
         [{"input": "42", "kwargs": {"width": 5, "fill_char": "0", "side": "left"}, "output": "00042"}], _pad)
    _reg(r, "substring", S, ["string"], "string", "Extract substring by start position and length",
         [{"input": "hello world", "kwargs": {"start": 0, "length": 5}, "output": "hello"}], _substring)
    _reg(r, "replace", S, ["string"], "string", "Replace occurrences of a substring",
         [{"input": "foo-bar", "kwargs": {"old": "-", "new": "_"}, "output": "foo_bar"}], _replace)
    _reg(r, "regex_extract", S, ["string"], "string", "Extract first regex match",
         [{"input": "order-123", "kwargs": {"pattern": r"\d+"}, "output": "123"}], _regex_extract)
    _reg(r, "concat", S, ["string"], "string", "Concatenate value with additional parts",
         [{"input": "hello", "kwargs": {"parts": [" ", "world"], "separator": ""}, "output": "hello world"}], _concat)
    _reg(r, "split", S, ["string"], "list|string", "Split string by separator, optionally return index",
         [{"input": "a,b,c", "kwargs": {"separator": ","}, "output": ["a", "b", "c"]}], _split)
    _reg(r, "slugify", S, ["string"], "string", "Convert to URL-friendly slug",
         [{"input": "Hello World!", "output": "hello-world"}], _slugify)
    _reg(r, "title_case", S, ["string"], "string", "Convert to Title Case",
         [{"input": "hello world", "output": "Hello World"}], _title_case)

    # -- Number --
    _reg(r, "round", N, ["number"], "number", "Round to specified decimal places",
         [{"input": 3.14159, "kwargs": {"decimals": 2}, "output": 3.14}], _round_num)
    _reg(r, "floor", N, ["number"], "integer", "Round down to nearest integer",
         [{"input": 3.7, "output": 3}], _floor)
    _reg(r, "ceil", N, ["number"], "integer", "Round up to nearest integer",
         [{"input": 3.2, "output": 4}], _ceil)
    _reg(r, "parse_int", N, ["string", "number"], "integer", "Parse value to integer",
         [{"input": "42", "output": 42}], _parse_int)
    _reg(r, "parse_float", N, ["string", "number"], "float", "Parse value to float",
         [{"input": "3.14", "output": 3.14}], _parse_float)
    _reg(r, "abs", N, ["number"], "number", "Absolute value",
         [{"input": -5, "output": 5.0}], _abs_num)
    _reg(r, "clamp", N, ["number"], "number", "Clamp value between min and max",
         [{"input": 15, "kwargs": {"min_val": 0, "max_val": 10}, "output": 10.0}], _clamp)
    _reg(r, "format_number", N, ["number"], "string", "Format number with separators",
         [{"input": 1234567.89, "kwargs": {"decimals": 2}, "output": "1,234,567.89"}], _format_number)

    # -- Date --
    _reg(r, "parse_date", D, ["string", "datetime"], "datetime", "Parse string to datetime (auto-detect format)",
         [{"input": "2024-01-15", "output": "2024-01-15T00:00:00"}], _parse_date)
    _reg(r, "format_date", D, ["datetime", "string"], "string", "Format datetime to string",
         [{"input": "2024-01-15", "kwargs": {"format": "%B %d, %Y"}, "output": "January 15, 2024"}], _format_date)
    _reg(r, "extract_year", D, ["datetime", "string"], "integer", "Extract year from date",
         [{"input": "2024-01-15", "output": 2024}], _extract_year)
    _reg(r, "extract_month", D, ["datetime", "string"], "integer", "Extract month from date",
         [{"input": "2024-01-15", "output": 1}], _extract_month)
    _reg(r, "extract_day", D, ["datetime", "string"], "integer", "Extract day from date",
         [{"input": "2024-01-15", "output": 15}], _extract_day)
    _reg(r, "extract_hour", D, ["datetime", "string"], "integer", "Extract hour from datetime",
         [{"input": "2024-01-15 14:30:00", "output": 14}], _extract_hour)
    _reg(r, "add_days", D, ["datetime", "string"], "datetime", "Add days to a date",
         [{"input": "2024-01-15", "kwargs": {"days": 10}, "output": "2024-01-25T00:00:00"}], _add_days)
    _reg(r, "diff_days", D, ["datetime", "string"], "integer", "Calculate day difference between two dates",
         [{"input": "2024-01-15", "kwargs": {"other": "2024-01-10"}, "output": 5}], _diff_days)
    _reg(r, "to_epoch", D, ["datetime", "string"], "float", "Convert datetime to Unix epoch seconds",
         [{"input": "2024-01-01T00:00:00", "output": 1704067200.0}], _to_epoch)
    _reg(r, "from_epoch", D, ["number"], "datetime", "Convert Unix epoch to datetime (UTC)",
         [{"input": 1704067200, "output": "2024-01-01T00:00:00+00:00"}], _from_epoch)

    # -- Type Conversion --
    _reg(r, "to_string", T, ["any"], "string", "Convert value to string",
         [{"input": 42, "output": "42"}], _to_string)
    _reg(r, "to_int", T, ["string", "number", "bool"], "integer", "Convert value to integer",
         [{"input": "42", "output": 42}], _to_int)
    _reg(r, "to_float", T, ["string", "number"], "float", "Convert value to float",
         [{"input": "3.14", "output": 3.14}], _to_float)
    _reg(r, "to_bool", T, ["string", "number", "bool"], "boolean", "Convert value to boolean",
         [{"input": "yes", "output": True}], _to_bool)
    _reg(r, "to_date", T, ["string"], "datetime", "Convert string to datetime",
         [{"input": "2024-01-15", "output": "2024-01-15T00:00:00"}], _to_date)
    _reg(r, "to_json", T, ["string"], "any", "Parse JSON string to object",
         [{"input": '{"a":1}', "output": {"a": 1}}], _to_json)

    # -- Null Handling --
    _reg(r, "coalesce", NL, ["any"], "any", "Return value if not None, else default",
         [{"input": None, "kwargs": {"default": "N/A"}, "output": "N/A"}], _coalesce)
    _reg(r, "if_null", NL, ["any"], "any", "Replace None with specified replacement",
         [{"input": None, "kwargs": {"replacement": 0}, "output": 0}], _if_null)
    _reg(r, "null_if", NL, ["any"], "any", "Return None if value equals condition_value",
         [{"input": "", "kwargs": {"condition_value": ""}, "output": None}], _null_if)
    _reg(r, "is_null", NL, ["any"], "boolean", "Check if value is None",
         [{"input": None, "output": True}], _is_null)
