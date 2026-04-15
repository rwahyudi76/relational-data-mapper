"""AI Quality Reporter — analyzes source data quality with AI insights.

Detects anomalies, outliers, encoding issues, missing patterns, and
produces a prioritized issue list with recommended fixes.

Usage:
    reporter = QualityReporter(llm_client)
    report = await reporter.analyze(source_data)
"""

from __future__ import annotations

import json
import math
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
class QualityIssue:
    """A single data quality issue."""

    column: str
    issue_type: str  # "anomaly", "outlier", "encoding", "missing", "inconsistency"
    severity: str  # "critical", "high", "medium", "low"
    description: str
    affected_rows: int = 0
    affected_percentage: float = 0.0
    sample_values: list[Any] = field(default_factory=list)
    recommended_fix: str = ""
    auto_fixable: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "column": self.column,
            "issue_type": self.issue_type,
            "severity": self.severity,
            "description": self.description,
            "affected_rows": self.affected_rows,
            "affected_percentage": round(self.affected_percentage, 2),
            "sample_values": [str(v) for v in self.sample_values[:5]],
            "recommended_fix": self.recommended_fix,
            "auto_fixable": self.auto_fixable,
        }


@dataclass
class ColumnQualityScore:
    """Quality score for a single column."""

    column: str
    completeness: float = 100.0  # % non-null
    uniqueness: float = 0.0  # % unique values
    consistency: float = 100.0  # % same format
    validity: float = 100.0  # % valid values
    overall_score: float = 100.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "column": self.column,
            "completeness": round(self.completeness, 1),
            "uniqueness": round(self.uniqueness, 1),
            "consistency": round(self.consistency, 1),
            "validity": round(self.validity, 1),
            "overall_score": round(self.overall_score, 1),
        }


@dataclass
class QualityReport:
    """Complete data quality report."""

    overall_score: float = 0.0
    total_rows: int = 0
    total_columns: int = 0
    issues: list[QualityIssue] = field(default_factory=list)
    column_scores: list[ColumnQualityScore] = field(default_factory=list)
    critical_issues: int = 0
    high_issues: int = 0
    medium_issues: int = 0
    low_issues: int = 0
    ai_summary: str = ""
    processing_time_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "overall_score": round(self.overall_score, 1),
            "total_rows": self.total_rows,
            "total_columns": self.total_columns,
            "issues": [i.to_dict() for i in self.issues],
            "column_scores": [c.to_dict() for c in self.column_scores],
            "issue_summary": {
                "critical": self.critical_issues,
                "high": self.high_issues,
                "medium": self.medium_issues,
                "low": self.low_issues,
                "total": len(self.issues),
            },
            "ai_summary": self.ai_summary,
            "processing_time_ms": round(self.processing_time_ms, 2),
        }


# ── Quality Reporter ─────────────────────────────────────────────────────


class QualityReporter:
    """AI-powered data quality analysis engine."""

    def __init__(self, llm_client: LLMClient | None = None) -> None:
        self._llm = llm_client

    async def analyze(
        self,
        source_data: list[dict[str, Any]],
    ) -> QualityReport:
        """Run comprehensive quality analysis on source data."""
        start = time.monotonic()
        report = QualityReport(
            total_rows=len(source_data),
        )

        if not source_data:
            return report

        columns = list(source_data[0].keys())
        report.total_columns = len(columns)

        # Analyze each column
        for col in columns:
            values = [row.get(col) for row in source_data]
            issues, score = self._analyze_column(col, values)
            report.issues.extend(issues)
            report.column_scores.append(score)

        # Count by severity
        for issue in report.issues:
            if issue.severity == "critical":
                report.critical_issues += 1
            elif issue.severity == "high":
                report.high_issues += 1
            elif issue.severity == "medium":
                report.medium_issues += 1
            elif issue.severity == "low":
                report.low_issues += 1

        # Overall score
        if report.column_scores:
            report.overall_score = sum(
                s.overall_score for s in report.column_scores
            ) / len(report.column_scores)

        # Sort issues by severity
        severity_order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
        report.issues.sort(key=lambda i: severity_order.get(i.severity, 4))

        # AI summary
        if self._llm and report.issues:
            try:
                report.ai_summary = await self._generate_ai_summary(report)
            except Exception as exc:
                logger.debug("ai_summary_failed", error=str(exc))

        report.processing_time_ms = (time.monotonic() - start) * 1000
        return report

    def _analyze_column(
        self, column: str, values: list[Any]
    ) -> tuple[list[QualityIssue], ColumnQualityScore]:
        """Analyze a single column for quality issues."""
        issues: list[QualityIssue] = []
        total = len(values)
        score = ColumnQualityScore(column=column)

        if total == 0:
            return issues, score

        # Completeness
        null_count = sum(1 for v in values if v is None)
        non_null = [v for v in values if v is not None]
        score.completeness = ((total - null_count) / total) * 100

        if null_count > 0:
            pct = (null_count / total) * 100
            severity = "critical" if pct > 50 else "high" if pct > 20 else "medium"
            issues.append(
                QualityIssue(
                    column=column,
                    issue_type="missing",
                    severity=severity,
                    description=f"{null_count} NULL values ({pct:.1f}%)",
                    affected_rows=null_count,
                    affected_percentage=pct,
                    recommended_fix="Add a default value or investigate missing data source",
                    auto_fixable=True,
                )
            )

        if not non_null:
            return issues, score

        # Uniqueness
        str_vals = [str(v) for v in non_null]
        distinct = len(set(str_vals))
        score.uniqueness = (distinct / len(non_null)) * 100

        # Low uniqueness warning (possible data quality issue for ID-like columns)
        if column.endswith("_id") or column == "id":
            if score.uniqueness < 90:
                issues.append(
                    QualityIssue(
                        column=column,
                        issue_type="inconsistency",
                        severity="high",
                        description=f"ID column has only {score.uniqueness:.1f}% unique values",
                        affected_rows=len(non_null) - distinct,
                        affected_percentage=100 - score.uniqueness,
                        recommended_fix="Investigate duplicate IDs — may indicate data merge issues",
                    )
                )

        # Encoding issues
        encoding_bad = [
            v for v in str_vals
            if any(ord(c) > 127 and not c.isalpha() for c in str(v))
        ]
        if encoding_bad:
            pct = (len(encoding_bad) / len(non_null)) * 100
            issues.append(
                QualityIssue(
                    column=column,
                    issue_type="encoding",
                    severity="medium",
                    description=f"{len(encoding_bad)} values with potential encoding issues",
                    affected_rows=len(encoding_bad),
                    affected_percentage=pct,
                    sample_values=encoding_bad[:5],
                    recommended_fix="Apply UTF-8 normalization",
                    auto_fixable=True,
                )
            )

        # Whitespace issues
        whitespace_vals = [v for v in str_vals if v != v.strip()]
        if whitespace_vals:
            pct = (len(whitespace_vals) / len(non_null)) * 100
            issues.append(
                QualityIssue(
                    column=column,
                    issue_type="inconsistency",
                    severity="low",
                    description=f"{len(whitespace_vals)} values with leading/trailing whitespace",
                    affected_rows=len(whitespace_vals),
                    affected_percentage=pct,
                    sample_values=[repr(v) for v in whitespace_vals[:5]],
                    recommended_fix="Apply trim transformation",
                    auto_fixable=True,
                )
            )

        # Outlier detection for numeric columns
        numeric_vals = self._extract_numeric(non_null)
        if numeric_vals and len(numeric_vals) > 10:
            outliers = self._detect_outliers(numeric_vals)
            if outliers:
                issues.append(
                    QualityIssue(
                        column=column,
                        issue_type="outlier",
                        severity="medium",
                        description=f"{len(outliers)} statistical outliers detected (IQR method)",
                        affected_rows=len(outliers),
                        affected_percentage=(len(outliers) / len(non_null)) * 100,
                        sample_values=outliers[:5],
                        recommended_fix="Review outliers — may be data entry errors",
                    )
                )

        # Consistency score (combining encoding + whitespace + casing issues)
        inconsistency_count = len(encoding_bad) + len(whitespace_vals)
        score.consistency = max(
            0, ((len(non_null) - inconsistency_count) / len(non_null)) * 100
        )

        # Overall column score
        score.overall_score = (
            score.completeness * 0.35
            + score.uniqueness * 0.15
            + score.consistency * 0.30
            + score.validity * 0.20
        )

        return issues, score

    async def _generate_ai_summary(self, report: QualityReport) -> str:
        """Generate AI-powered summary of quality findings."""
        assert self._llm is not None

        issues_summary = json.dumps(
            [
                {
                    "column": i.column,
                    "type": i.issue_type,
                    "severity": i.severity,
                    "description": i.description,
                }
                for i in report.issues[:20]
            ],
            indent=2,
        )

        prompt = f"""Summarize this data quality report in 3-4 sentences.
Focus on the most critical issues and recommended actions.

Total rows: {report.total_rows}
Overall score: {report.overall_score:.1f}/100
Critical issues: {report.critical_issues}
High issues: {report.high_issues}

Top issues:
{issues_summary}
"""
        return await self._llm.complete(prompt, max_tokens=300)

    @staticmethod
    def _extract_numeric(values: list[Any]) -> list[float]:
        """Extract numeric values from a list."""
        nums: list[float] = []
        for v in values:
            try:
                nums.append(float(v))
            except (ValueError, TypeError):
                continue
        return nums

    @staticmethod
    def _detect_outliers(values: list[float]) -> list[float]:
        """Detect outliers using the IQR method."""
        sorted_vals = sorted(values)
        n = len(sorted_vals)
        q1 = sorted_vals[n // 4]
        q3 = sorted_vals[3 * n // 4]
        iqr = q3 - q1
        lower = q1 - 1.5 * iqr
        upper = q3 + 1.5 * iqr
        return [v for v in values if v < lower or v > upper]
