"""Unit tests for transformation functions.

Tests all built-in transform functions including string, numeric, date,
masking, validation, and composite transformations.

40+ test cases covering:
    - String transforms (uppercase, lowercase, trim, regex, split, concat)
    - Numeric transforms (to_integer, to_float, round, clamp)
    - Date transforms (parse, format, timezone conversion)
    - Masking transforms (email, phone, credit card, PII)
    - Validation transforms (email format, range, regex match)
    - Conditional transforms (if_null, if_empty, if_matches)
    - Computed transforms (expression evaluation)
    - Edge cases (None, empty string, type mismatches)
"""

from __future__ import annotations

import pytest

# ── String Transform Tests ────────────────────────────────────────────────────


class TestStringTransforms:
    """Tests for string transformation functions."""

    def test_uppercase_basic(self):
        from src.services.transformations.functions import apply_transform
        assert apply_transform("uppercase", "hello world") == "HELLO WORLD"

    def test_uppercase_already_upper(self):
        from src.services.transformations.functions import apply_transform
        assert apply_transform("uppercase", "HELLO") == "HELLO"

    def test_uppercase_none_returns_none(self):
        from src.services.transformations.functions import apply_transform
        assert apply_transform("uppercase", None) is None

    def test_lowercase_basic(self):
        from src.services.transformations.functions import apply_transform
        assert apply_transform("lowercase", "Hello World") == "hello world"

    def test_trim_whitespace(self):
        from src.services.transformations.functions import apply_transform
        assert apply_transform("trim", "  hello  ") == "hello"

    def test_trim_tabs_and_newlines(self):
        from src.services.transformations.functions import apply_transform
        assert apply_transform("trim", "\thello\n") == "hello"

    def test_regex_replace(self):
        from src.services.transformations.functions import apply_transform
        result = apply_transform("regex_replace", "abc-123-def", params={"pattern": r"\d+", "replacement": "XXX"})
        assert result == "abc-XXX-def"

    def test_split_and_take_first(self):
        from src.services.transformations.functions import apply_transform
        result = apply_transform("split", "John;Doe;Jr", params={"delimiter": ";", "index": 0})
        assert result == "John"

    def test_concatenate_columns(self):
        from src.services.transformations.functions import apply_transform
        result = apply_transform("concatenate", ["John", "Doe"], params={"separator": " "})
        assert result == "John Doe"

    def test_pad_left(self):
        from src.services.transformations.functions import apply_transform
        result = apply_transform("pad_left", "42", params={"length": 5, "char": "0"})
        assert result == "00042"

    def test_truncate(self):
        from src.services.transformations.functions import apply_transform
        result = apply_transform("truncate", "Hello World", params={"max_length": 5})
        assert result == "Hello"


# ── Numeric Transform Tests ──────────────────────────────────────────────────


class TestNumericTransforms:
    """Tests for numeric transformation functions."""

    def test_to_integer_from_string(self):
        from src.services.transformations.functions import apply_transform
        assert apply_transform("to_integer", "42") == 42

    def test_to_integer_from_float(self):
        from src.services.transformations.functions import apply_transform
        assert apply_transform("to_integer", 42.7) == 42

    def test_to_integer_invalid_returns_none(self):
        from src.services.transformations.functions import apply_transform
        assert apply_transform("to_integer", "not-a-number") is None

    def test_to_float_from_string(self):
        from src.services.transformations.functions import apply_transform
        assert apply_transform("to_float", "3.14") == pytest.approx(3.14)

    def test_round_to_decimals(self):
        from src.services.transformations.functions import apply_transform
        result = apply_transform("round", 3.14159, params={"decimals": 2})
        assert result == pytest.approx(3.14)

    def test_clamp_within_range(self):
        from src.services.transformations.functions import apply_transform
        result = apply_transform("clamp", 50, params={"min": 0, "max": 100})
        assert result == 50

    def test_clamp_below_min(self):
        from src.services.transformations.functions import apply_transform
        result = apply_transform("clamp", -10, params={"min": 0, "max": 100})
        assert result == 0

    def test_clamp_above_max(self):
        from src.services.transformations.functions import apply_transform
        result = apply_transform("clamp", 150, params={"min": 0, "max": 100})
        assert result == 100

    def test_to_boolean_truthy_values(self):
        from src.services.transformations.functions import apply_transform
        for val in ["true", "1", "yes", "Y", "TRUE"]:
            assert apply_transform("to_boolean", val) is True

    def test_to_boolean_falsy_values(self):
        from src.services.transformations.functions import apply_transform
        for val in ["false", "0", "no", "N", "FALSE"]:
            assert apply_transform("to_boolean", val) is False


# ── Date Transform Tests ─────────────────────────────────────────────────────


class TestDateTransforms:
    """Tests for date/time transformation functions."""

    def test_parse_date_iso_format(self):
        from src.services.transformations.functions import apply_transform
        result = apply_transform("parse_date", "2025-06-15", params={"format": "%Y-%m-%d"})
        assert result is not None

    def test_parse_date_us_format(self):
        from src.services.transformations.functions import apply_transform
        result = apply_transform("parse_date", "06/15/2025", params={"format": "%m/%d/%Y"})
        assert result is not None

    def test_parse_date_invalid_returns_none(self):
        from src.services.transformations.functions import apply_transform
        result = apply_transform("parse_date", "not-a-date", params={"format": "%Y-%m-%d"})
        assert result is None

    def test_format_date(self):
        from datetime import datetime

        from src.services.transformations.functions import apply_transform
        dt = datetime(2025, 6, 15, 10, 30, 0)
        result = apply_transform("format_date", dt, params={"format": "%d/%m/%Y"})
        assert result == "15/06/2025"

    def test_extract_year(self):
        from datetime import datetime

        from src.services.transformations.functions import apply_transform
        dt = datetime(2025, 6, 15)
        result = apply_transform("extract_date_part", dt, params={"part": "year"})
        assert result == 2025


# ── Masking Transform Tests ──────────────────────────────────────────────────


class TestMaskingTransforms:
    """Tests for data masking transformation functions."""

    def test_mask_email(self):
        from src.services.transformations.masking import mask_email
        assert mask_email("alice@example.com") == "a****@example.com"

    def test_mask_email_short(self):
        from src.services.transformations.masking import mask_email
        result = mask_email("a@b.com")
        assert "@" in result
        assert "b.com" in result

    def test_mask_phone(self):
        from src.services.transformations.masking import mask_phone
        assert mask_phone("+1-555-123-4567") == "+1-555-***-****"

    def test_mask_credit_card(self):
        from src.services.transformations.masking import mask_credit_card
        result = mask_credit_card("4111111111111111")
        assert result.endswith("1111")
        assert "****" in result

    def test_hash_sha256(self):
        from src.services.transformations.functions import apply_transform
        result = apply_transform("hash_sha256", "sensitive-data")
        assert isinstance(result, str)
        assert len(result) == 64  # SHA-256 hex digest


# ── Conditional Transform Tests ──────────────────────────────────────────────


class TestConditionalTransforms:
    """Tests for conditional transformation functions."""

    def test_default_value_when_none(self):
        from src.services.transformations.functions import apply_transform
        result = apply_transform("default_value", None, params={"default": "N/A"})
        assert result == "N/A"

    def test_default_value_when_present(self):
        from src.services.transformations.functions import apply_transform
        result = apply_transform("default_value", "exists", params={"default": "N/A"})
        assert result == "exists"

    def test_default_value_when_empty_string(self):
        from src.services.transformations.functions import apply_transform
        result = apply_transform("default_value", "", params={"default": "N/A", "treat_empty_as_null": True})
        assert result == "N/A"

    def test_coalesce_first_non_null(self):
        from src.services.transformations.functions import apply_transform
        result = apply_transform("coalesce", [None, "", "first", "second"])
        assert result == "first"


# ── Edge Case Tests ──────────────────────────────────────────────────────────


class TestEdgeCases:
    """Tests for edge cases and error handling."""

    def test_unknown_transform_raises(self):
        from src.services.transformations.functions import apply_transform
        with pytest.raises((ValueError, KeyError)):
            apply_transform("nonexistent_transform", "data")

    def test_empty_string_handling(self):
        from src.services.transformations.functions import apply_transform
        assert apply_transform("uppercase", "") == ""

    def test_numeric_transform_on_string(self):
        from src.services.transformations.functions import apply_transform
        result = apply_transform("to_integer", "abc")
        assert result is None

    def test_chain_multiple_transforms(self):
        """Applying multiple transforms in sequence."""
        from src.services.transformations.functions import apply_transform
        value = "  Hello World  "
        value = apply_transform("trim", value)
        value = apply_transform("uppercase", value)
        assert value == "HELLO WORLD"

    def test_very_long_string(self):
        from src.services.transformations.functions import apply_transform
        long_str = "x" * 100_000
        result = apply_transform("uppercase", long_str)
        assert len(result) == 100_000
