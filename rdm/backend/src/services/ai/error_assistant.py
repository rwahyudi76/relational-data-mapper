"""AI Error Resolution Assistant — analyzes import errors and suggests fixes.

Examines error patterns from failed import jobs, groups them by type,
and suggests targeted fixes per error category.

Usage:
    assistant = ErrorAssistant(llm_client)
    suggestions = await assistant.analyze_errors(errors)
"""

from __future__ import annotations

import json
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
class ErrorPattern:
    """A grouped error pattern from import results."""

    error_type: str
    count: int = 0
    percentage: float = 0.0
    sample_messages: list[str] = field(default_factory=list)
    affected_columns: list[str] = field(default_factory=list)
    sample_row_numbers: list[int] = field(default_factory=list)


@dataclass
class ErrorFix:
    """A suggested fix for an error pattern."""

    error_type: str
    fix_type: str  # "transformation", "mapping_change", "data_cleanup", "schema_change"
    description: str
    steps: list[str] = field(default_factory=list)
    auto_fixable: bool = False
    transformation_config: dict[str, Any] | None = None
    estimated_fix_count: int = 0
    confidence: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "error_type": self.error_type,
            "fix_type": self.fix_type,
            "description": self.description,
            "steps": self.steps,
            "auto_fixable": self.auto_fixable,
            "transformation_config": self.transformation_config,
            "estimated_fix_count": self.estimated_fix_count,
            "confidence": round(self.confidence, 3),
        }


@dataclass
class ErrorAnalysisResult:
    """Complete error analysis with fixes."""

    total_errors: int = 0
    patterns: list[ErrorPattern] = field(default_factory=list)
    fixes: list[ErrorFix] = field(default_factory=list)
    auto_fixable_count: int = 0
    manual_fix_count: int = 0
    ai_explanation: str = ""
    processing_time_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_errors": self.total_errors,
            "patterns": [
                {
                    "error_type": p.error_type,
                    "count": p.count,
                    "percentage": round(p.percentage, 2),
                    "sample_messages": p.sample_messages[:3],
                    "affected_columns": p.affected_columns,
                    "sample_row_numbers": p.sample_row_numbers[:10],
                }
                for p in self.patterns
            ],
            "fixes": [f.to_dict() for f in self.fixes],
            "auto_fixable_count": self.auto_fixable_count,
            "manual_fix_count": self.manual_fix_count,
            "ai_explanation": self.ai_explanation,
            "processing_time_ms": round(self.processing_time_ms, 2),
        }


# ── Error Assistant ───────────────────────────────────────────────────────


class ErrorAssistant:
    """Analyzes import error patterns and suggests fixes."""

    # Known error patterns and their fixes
    _KNOWN_FIXES: dict[str, dict[str, Any]] = {
        "not_null": {
            "fix_type": "transformation",
            "description": "Add default value or NOT NULL handling transformation",
            "auto_fixable": True,
            "steps": [
                "Add a 'default' transformation for the affected column",
                "Or update the mapping to provide a default_value",
            ],
        },
        "type_mismatch": {
            "fix_type": "transformation",
            "description": "Add type conversion transformation",
            "auto_fixable": True,
            "steps": [
                "Add a type cast transformation (cast_int, cast_float, etc.)",
                "Or fix source data before import",
            ],
        },
        "duplicate_key": {
            "fix_type": "data_cleanup",
            "description": "Deduplicate source data or use UPSERT mode",
            "auto_fixable": True,
            "steps": [
                "Switch to UPSERT mode instead of INSERT",
                "Or deduplicate source data using the dedup engine",
            ],
        },
        "fk_violation": {
            "fix_type": "mapping_change",
            "description": "Import referenced data first or configure FK resolution",
            "auto_fixable": False,
            "steps": [
                "Import data into the referenced table first",
                "Or configure a FK lookup mapping",
                "Or disable FK checks during import (not recommended)",
            ],
        },
        "length_overflow": {
            "fix_type": "transformation",
            "description": "Add truncation transformation",
            "auto_fixable": True,
            "steps": [
                "Add a 'truncate' transformation with the target column's max_length",
            ],
        },
        "encoding_error": {
            "fix_type": "transformation",
            "description": "Fix character encoding",
            "auto_fixable": True,
            "steps": [
                "Add encoding normalization transformation (fix_encoding)",
                "Source file may need to be re-exported with UTF-8 encoding",
            ],
        },
    }

    def __init__(self, llm_client: LLMClient | None = None) -> None:
        self._llm = llm_client

    async def analyze_errors(
        self,
        errors: list[dict[str, Any]],
    ) -> ErrorAnalysisResult:
        """Analyze error list and suggest fixes."""
        start = time.monotonic()
        result = ErrorAnalysisResult(total_errors=len(errors))

        if not errors:
            return result

        # Group errors by type
        result.patterns = self._group_errors(errors)

        # Generate fixes for each pattern
        for pattern in result.patterns:
            fix = self._suggest_fix(pattern)
            if fix:
                result.fixes.append(fix)
                if fix.auto_fixable:
                    result.auto_fixable_count += fix.estimated_fix_count
                else:
                    result.manual_fix_count += fix.estimated_fix_count

        # AI explanation
        if self._llm and result.patterns:
            try:
                result.ai_explanation = await self._generate_explanation(result)
            except Exception as exc:
                logger.debug("ai_error_explanation_failed", error=str(exc))

        result.processing_time_ms = (time.monotonic() - start) * 1000
        return result

    def _group_errors(self, errors: list[dict[str, Any]]) -> list[ErrorPattern]:
        """Group errors by type and extract patterns."""
        type_groups: dict[str, list[dict[str, Any]]] = {}

        for error in errors:
            error_type = error.get("error_type", error.get("type", "unknown"))
            type_groups.setdefault(error_type, []).append(error)

        patterns: list[ErrorPattern] = []
        total = len(errors)

        for error_type, group_errors in type_groups.items():
            messages = list({e.get("message", "") for e in group_errors})
            columns = list({
                e.get("column_name", e.get("column", ""))
                for e in group_errors
                if e.get("column_name") or e.get("column")
            })
            row_numbers = [
                e.get("row_number", -1)
                for e in group_errors
                if e.get("row_number") is not None
            ]

            patterns.append(
                ErrorPattern(
                    error_type=error_type,
                    count=len(group_errors),
                    percentage=(len(group_errors) / total) * 100,
                    sample_messages=messages[:5],
                    affected_columns=columns,
                    sample_row_numbers=row_numbers[:20],
                )
            )

        # Sort by count descending
        patterns.sort(key=lambda p: p.count, reverse=True)
        return patterns

    def _suggest_fix(self, pattern: ErrorPattern) -> ErrorFix | None:
        """Suggest a fix for a given error pattern."""
        error_type = pattern.error_type.lower()

        # Match against known fixes
        for key, fix_template in self._KNOWN_FIXES.items():
            if key in error_type:
                return ErrorFix(
                    error_type=pattern.error_type,
                    fix_type=fix_template["fix_type"],
                    description=fix_template["description"],
                    steps=fix_template["steps"],
                    auto_fixable=fix_template["auto_fixable"],
                    estimated_fix_count=pattern.count,
                    confidence=0.8,
                    transformation_config=self._build_fix_config(
                        key, pattern
                    ),
                )

        # Generic fix
        return ErrorFix(
            error_type=pattern.error_type,
            fix_type="manual",
            description=f"Review {pattern.count} errors of type '{pattern.error_type}'",
            steps=[
                "Review sample error messages for root cause",
                "Apply appropriate transformation or mapping change",
            ],
            auto_fixable=False,
            estimated_fix_count=pattern.count,
            confidence=0.3,
        )

    def _build_fix_config(
        self, fix_key: str, pattern: ErrorPattern
    ) -> dict[str, Any] | None:
        """Build transformation config for auto-fixable errors."""
        if fix_key == "not_null":
            return {
                "type": "default",
                "columns": pattern.affected_columns,
                "config": {"value": ""},
            }
        elif fix_key == "type_mismatch":
            return {
                "type": "cast",
                "columns": pattern.affected_columns,
            }
        elif fix_key == "length_overflow":
            return {
                "type": "truncate",
                "columns": pattern.affected_columns,
            }
        elif fix_key == "duplicate_key":
            return {
                "type": "upsert_mode",
                "strategy": "update_on_conflict",
            }
        return None

    async def _generate_explanation(self, result: ErrorAnalysisResult) -> str:
        """Generate AI explanation of errors and fixes."""
        assert self._llm is not None

        summary = json.dumps(
            [
                {
                    "type": p.error_type,
                    "count": p.count,
                    "sample": p.sample_messages[:2],
                }
                for p in result.patterns[:10]
            ],
            indent=2,
        )

        prompt = f"""Explain these import errors in plain language and suggest a priority order for fixing them.

Total errors: {result.total_errors}
Error patterns:
{summary}

Provide a concise 3-4 sentence explanation.
"""
        return await self._llm.complete(prompt, max_tokens=300)
