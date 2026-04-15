"""AI Transformation Assistant — detects data patterns and suggests transforms.

Analyzes source data for mixed formats, inconsistent casing, encoding
issues, and other patterns. Suggests transformation chains per column.

Usage:
    assistant = TransformationAssistant(llm_client)
    suggestions = await assistant.suggest(source_data, column_name="address")
"""

from __future__ import annotations

import json
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Protocol

import structlog

logger = structlog.get_logger(__name__)


class LLMClient(Protocol):
    async def complete(self, prompt: str, *, max_tokens: int = 2000) -> str: ...


# ── Data Classes ──────────────────────────────────────────────────────────


@dataclass
class DataPattern:
    """A detected data pattern in a column."""

    pattern_type: str  # "mixed_case", "date_format", "encoding", etc.
    description: str
    affected_count: int = 0
    affected_percentage: float = 0.0
    sample_values: list[str] = field(default_factory=list)


@dataclass
class TransformSuggestion:
    """A suggested transformation for a column."""

    column: str
    transform_type: str
    config: dict[str, Any] = field(default_factory=dict)
    reason: str = ""
    priority: int = 1  # 1 = highest
    before_sample: str = ""
    after_sample: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "column": self.column,
            "transform_type": self.transform_type,
            "config": self.config,
            "reason": self.reason,
            "priority": self.priority,
            "before_sample": self.before_sample,
            "after_sample": self.after_sample,
        }


@dataclass
class TransformationAnalysis:
    """Aggregate analysis result for transformation suggestions."""

    column: str
    patterns_detected: list[DataPattern] = field(default_factory=list)
    suggested_chain: list[TransformSuggestion] = field(default_factory=list)
    processing_time_ms: float = 0.0
    method: str = "heuristic"

    def to_dict(self) -> dict[str, Any]:
        return {
            "column": self.column,
            "patterns_detected": [
                {
                    "pattern_type": p.pattern_type,
                    "description": p.description,
                    "affected_count": p.affected_count,
                    "affected_percentage": round(p.affected_percentage, 2),
                    "sample_values": p.sample_values[:5],
                }
                for p in self.patterns_detected
            ],
            "suggested_chain": [s.to_dict() for s in self.suggested_chain],
            "processing_time_ms": round(self.processing_time_ms, 2),
            "method": self.method,
        }


@dataclass
class TransformationSuggestionResult:
    """Result containing analyses for multiple columns."""

    columns: list[TransformationAnalysis] = field(default_factory=list)
    total_suggestions: int = 0
    processing_time_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "columns": [c.to_dict() for c in self.columns],
            "total_suggestions": self.total_suggestions,
            "processing_time_ms": round(self.processing_time_ms, 2),
        }


# ── Transformation Assistant ─────────────────────────────────────────────


class TransformationAssistant:
    """Detects data patterns and suggests transformation chains."""

    def __init__(self, llm_client: LLMClient | None = None) -> None:
        self._llm = llm_client

    async def suggest(
        self,
        source_data: list[dict[str, Any]],
        columns: list[str] | None = None,
    ) -> TransformationSuggestionResult:
        """Analyze columns and suggest transformations."""
        start = time.monotonic()
        result = TransformationSuggestionResult()

        if not source_data:
            return result

        target_columns = columns or list(source_data[0].keys())

        for col in target_columns:
            values = [row.get(col) for row in source_data if col in row]
            analysis = await self._analyze_column(col, values)
            result.columns.append(analysis)
            result.total_suggestions += len(analysis.suggested_chain)

        result.processing_time_ms = (time.monotonic() - start) * 1000
        return result

    async def _analyze_column(
        self, column: str, values: list[Any]
    ) -> TransformationAnalysis:
        """Analyze a single column and suggest transformations."""
        start = time.monotonic()
        analysis = TransformationAnalysis(column=column)

        str_values = [str(v) for v in values if v is not None]
        if not str_values:
            analysis.processing_time_ms = (time.monotonic() - start) * 1000
            return analysis

        total = len(str_values)

        # Detect patterns
        analysis.patterns_detected = self._detect_patterns(str_values, total)

        # Generate suggestions based on patterns
        analysis.suggested_chain = self._generate_suggestions(
            column, str_values, analysis.patterns_detected
        )

        # Try LLM enhancement if available
        if self._llm and analysis.patterns_detected:
            try:
                llm_suggestions = await self._enhance_with_llm(
                    column, str_values[:20], analysis.patterns_detected
                )
                if llm_suggestions:
                    analysis.suggested_chain = llm_suggestions
                    analysis.method = "llm"
            except Exception as exc:
                logger.debug("llm_transform_enhance_failed", error=str(exc))

        analysis.processing_time_ms = (time.monotonic() - start) * 1000
        return analysis

    def _detect_patterns(
        self, values: list[str], total: int
    ) -> list[DataPattern]:
        """Detect data quality patterns in a list of string values."""
        patterns: list[DataPattern] = []

        # Mixed case detection
        upper_count = sum(1 for v in values if v == v.upper() and v != v.lower())
        lower_count = sum(1 for v in values if v == v.lower() and v != v.upper())
        mixed_count = total - upper_count - lower_count
        if mixed_count > 0 and (upper_count > 0 or lower_count > 0):
            patterns.append(
                DataPattern(
                    pattern_type="mixed_case",
                    description=f"Mixed casing: {upper_count} uppercase, {lower_count} lowercase, {mixed_count} mixed",
                    affected_count=mixed_count,
                    affected_percentage=(mixed_count / total) * 100,
                    sample_values=[v for v in values if v != v.upper() and v != v.lower()][:5],
                )
            )

        # Leading/trailing whitespace
        whitespace_count = sum(1 for v in values if v != v.strip())
        if whitespace_count > 0:
            patterns.append(
                DataPattern(
                    pattern_type="whitespace",
                    description=f"{whitespace_count} values have leading/trailing whitespace",
                    affected_count=whitespace_count,
                    affected_percentage=(whitespace_count / total) * 100,
                    sample_values=[repr(v) for v in values if v != v.strip()][:5],
                )
            )

        # Mixed date formats
        date_patterns = self._detect_date_formats(values)
        if len(date_patterns) > 1:
            patterns.append(
                DataPattern(
                    pattern_type="mixed_date_format",
                    description=f"Multiple date formats detected: {', '.join(date_patterns.keys())}",
                    affected_count=sum(date_patterns.values()),
                    affected_percentage=100.0,
                    sample_values=[v for v in values if self._looks_like_date(v)][:5],
                )
            )

        # Encoding issues
        encoding_issues = sum(
            1 for v in values if any(ord(c) > 127 and not c.isalpha() for c in v)
        )
        if encoding_issues > 0:
            patterns.append(
                DataPattern(
                    pattern_type="encoding_issues",
                    description=f"{encoding_issues} values may have encoding problems",
                    affected_count=encoding_issues,
                    affected_percentage=(encoding_issues / total) * 100,
                    sample_values=[
                        v for v in values
                        if any(ord(c) > 127 and not c.isalpha() for c in v)
                    ][:5],
                )
            )

        # Empty strings
        empty_count = sum(1 for v in values if v.strip() == "")
        if empty_count > 0:
            patterns.append(
                DataPattern(
                    pattern_type="empty_strings",
                    description=f"{empty_count} empty or whitespace-only values",
                    affected_count=empty_count,
                    affected_percentage=(empty_count / total) * 100,
                )
            )

        # Duplicate values
        value_counts = Counter(values)
        duplicates = {v: c for v, c in value_counts.items() if c > 1}
        if duplicates:
            dup_total = sum(c - 1 for c in duplicates.values())
            patterns.append(
                DataPattern(
                    pattern_type="duplicates",
                    description=f"{len(duplicates)} distinct values have duplicates ({dup_total} extra)",
                    affected_count=dup_total,
                    affected_percentage=(dup_total / total) * 100,
                    sample_values=list(duplicates.keys())[:5],
                )
            )

        return patterns

    def _generate_suggestions(
        self,
        column: str,
        values: list[str],
        patterns: list[DataPattern],
    ) -> list[TransformSuggestion]:
        """Generate transformation suggestions based on detected patterns."""
        suggestions: list[TransformSuggestion] = []
        priority = 1

        for pattern in patterns:
            if pattern.pattern_type == "whitespace":
                sample = pattern.sample_values[0] if pattern.sample_values else ""
                suggestions.append(
                    TransformSuggestion(
                        column=column,
                        transform_type="trim",
                        reason="Remove leading/trailing whitespace",
                        priority=priority,
                        before_sample=sample,
                        after_sample=sample.strip() if sample else "",
                    )
                )
                priority += 1

            elif pattern.pattern_type == "mixed_case":
                sample = pattern.sample_values[0] if pattern.sample_values else ""
                suggestions.append(
                    TransformSuggestion(
                        column=column,
                        transform_type="lowercase",
                        reason="Standardize casing to lowercase",
                        priority=priority,
                        before_sample=sample,
                        after_sample=sample.lower() if sample else "",
                    )
                )
                priority += 1

            elif pattern.pattern_type == "mixed_date_format":
                suggestions.append(
                    TransformSuggestion(
                        column=column,
                        transform_type="date_normalize",
                        config={"target_format": "YYYY-MM-DD"},
                        reason="Standardize date format to ISO 8601",
                        priority=priority,
                    )
                )
                priority += 1

            elif pattern.pattern_type == "empty_strings":
                suggestions.append(
                    TransformSuggestion(
                        column=column,
                        transform_type="null_if_empty",
                        reason="Convert empty strings to NULL",
                        priority=priority,
                        before_sample='""',
                        after_sample="NULL",
                    )
                )
                priority += 1

            elif pattern.pattern_type == "encoding_issues":
                suggestions.append(
                    TransformSuggestion(
                        column=column,
                        transform_type="fix_encoding",
                        config={"target_encoding": "utf-8"},
                        reason="Fix character encoding issues",
                        priority=priority,
                    )
                )
                priority += 1

        return suggestions

    async def _enhance_with_llm(
        self,
        column: str,
        sample_values: list[str],
        patterns: list[DataPattern],
    ) -> list[TransformSuggestion] | None:
        """Use LLM to generate better transformation suggestions."""
        assert self._llm is not None

        pattern_desc = "\n".join(
            f"- {p.pattern_type}: {p.description}" for p in patterns
        )
        sample_str = json.dumps(sample_values[:10])

        prompt = f"""Analyze this column data and suggest transformations.

Column: {column}
Sample values: {sample_str}
Detected patterns:
{pattern_desc}

Respond with a JSON array of transformation steps in order:
[{{"transform_type": "...", "config": {{}}, "reason": "..."}}]
"""
        response = await self._llm.complete(prompt, max_tokens=1000)

        try:
            text = response.strip()
            if "```" in text:
                text = text.split("```json")[-1].split("```")[0].strip()

            data = json.loads(text)
            suggestions = []
            for idx, item in enumerate(data):
                suggestions.append(
                    TransformSuggestion(
                        column=column,
                        transform_type=item.get("transform_type", ""),
                        config=item.get("config", {}),
                        reason=item.get("reason", ""),
                        priority=idx + 1,
                    )
                )
            return suggestions
        except (json.JSONDecodeError, KeyError):
            return None

    @staticmethod
    def _detect_date_formats(values: list[str]) -> dict[str, int]:
        """Detect distinct date format patterns in values."""
        formats: dict[str, int] = {}
        date_patterns = {
            "YYYY-MM-DD": r"^\d{4}-\d{2}-\d{2}$",
            "DD/MM/YYYY": r"^\d{2}/\d{2}/\d{4}$",
            "MM/DD/YYYY": r"^\d{2}/\d{2}/\d{4}$",
            "DD-MM-YYYY": r"^\d{2}-\d{2}-\d{4}$",
            "YYYY/MM/DD": r"^\d{4}/\d{2}/\d{2}$",
        }
        for value in values:
            for fmt, pattern in date_patterns.items():
                if re.match(pattern, value.strip()):
                    formats[fmt] = formats.get(fmt, 0) + 1
                    break
        return formats

    @staticmethod
    def _looks_like_date(value: str) -> bool:
        """Quick check if value looks like a date."""
        return bool(re.match(r"^\d{1,4}[-/]\d{1,2}[-/]\d{1,4}$", value.strip()))
