"""AI Anomaly Explainer — explains detected anomalies in natural language.

Provides human-readable explanations for detected data anomalies with
supporting evidence and sample data.

Usage:
    explainer = AnomalyExplainer(llm_client)
    explanations = await explainer.explain(anomalies, source_data)
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

import structlog

logger = structlog.get_logger(__name__)


class LLMClient(Protocol):
    async def complete(self, prompt: str, *, max_tokens: int = 2000) -> str: ...


# ── Data Classes ──────────────────────────────────────────────────────────


@dataclass
class AnomalyDetail:
    """Input anomaly to be explained."""

    anomaly_type: str  # "outlier", "missing_pattern", "format_inconsistency", etc.
    column: str
    severity: str
    description: str
    affected_rows: int = 0
    sample_values: list[Any] = field(default_factory=list)
    context: dict[str, Any] = field(default_factory=dict)


@dataclass
class AnomalyExplanation:
    """Natural language explanation of an anomaly."""

    anomaly_type: str
    column: str
    explanation: str  # Human-readable explanation
    likely_cause: str = ""
    evidence: list[str] = field(default_factory=list)
    impact: str = ""
    recommended_action: str = ""
    confidence: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "anomaly_type": self.anomaly_type,
            "column": self.column,
            "explanation": self.explanation,
            "likely_cause": self.likely_cause,
            "evidence": self.evidence,
            "impact": self.impact,
            "recommended_action": self.recommended_action,
            "confidence": round(self.confidence, 3),
        }


@dataclass
class AnomalyExplanationResult:
    """Aggregate result of anomaly explanations."""

    explanations: list[AnomalyExplanation] = field(default_factory=list)
    summary: str = ""
    processing_time_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "explanations": [e.to_dict() for e in self.explanations],
            "summary": self.summary,
            "processing_time_ms": round(self.processing_time_ms, 2),
        }


# ── Anomaly Explainer ────────────────────────────────────────────────────


class AnomalyExplainer:
    """Provides natural language explanations for data anomalies."""

    # Built-in explanation templates
    _TEMPLATES: dict[str, dict[str, str]] = {
        "outlier": {
            "cause": "Values significantly deviate from the statistical norm",
            "impact": "May cause data integrity issues or skew aggregations",
            "action": "Review outlier values — may be data entry errors or legitimate edge cases",
        },
        "missing_pattern": {
            "cause": "Data is missing in a non-random pattern, suggesting a systematic issue",
            "impact": "Could indicate upstream data collection problems",
            "action": "Investigate the source system for the missing data pattern",
        },
        "format_inconsistency": {
            "cause": "Values in the same column use different formats",
            "impact": "Will cause parsing errors or incorrect type casting",
            "action": "Add a format standardization transformation",
        },
        "duplicate": {
            "cause": "Multiple rows contain identical values in unique-expected columns",
            "impact": "May violate unique constraints or indicate data merge issues",
            "action": "Deduplicate before import or use UPSERT mode",
        },
        "encoding": {
            "cause": "Character encoding differs across values",
            "impact": "May cause display issues or data corruption",
            "action": "Normalize all text to UTF-8 before import",
        },
        "type_inconsistency": {
            "cause": "Column contains mixed data types (e.g., numbers and text)",
            "impact": "Type casting will fail for some rows",
            "action": "Add conditional type conversion or clean data first",
        },
    }

    def __init__(self, llm_client: LLMClient | None = None) -> None:
        self._llm = llm_client

    async def explain(
        self,
        anomalies: list[AnomalyDetail] | list[dict[str, Any]],
        source_data: list[dict[str, Any]] | None = None,
    ) -> AnomalyExplanationResult:
        """Generate natural language explanations for anomalies."""
        start = time.monotonic()
        result = AnomalyExplanationResult()

        # Normalize input
        normalized: list[AnomalyDetail] = []
        for a in anomalies:
            if isinstance(a, dict):
                normalized.append(
                    AnomalyDetail(
                        anomaly_type=a.get("anomaly_type", a.get("type", "unknown")),
                        column=a.get("column", ""),
                        severity=a.get("severity", "medium"),
                        description=a.get("description", ""),
                        affected_rows=a.get("affected_rows", 0),
                        sample_values=a.get("sample_values", []),
                        context=a.get("context", {}),
                    )
                )
            else:
                normalized.append(a)

        # Try LLM for explanations
        if self._llm and normalized:
            try:
                result = await self._explain_with_llm(normalized, source_data)
                result.processing_time_ms = (time.monotonic() - start) * 1000
                return result
            except Exception as exc:
                logger.debug("llm_anomaly_explain_failed", error=str(exc))

        # Fallback to template-based explanations
        for anomaly in normalized:
            explanation = self._explain_with_template(anomaly)
            result.explanations.append(explanation)

        # Generate summary
        if result.explanations:
            result.summary = self._generate_summary(result.explanations)

        result.processing_time_ms = (time.monotonic() - start) * 1000
        return result

    async def _explain_with_llm(
        self,
        anomalies: list[AnomalyDetail],
        source_data: list[dict[str, Any]] | None,
    ) -> AnomalyExplanationResult:
        """Use LLM to generate detailed explanations."""
        assert self._llm is not None

        anomaly_desc = json.dumps(
            [
                {
                    "type": a.anomaly_type,
                    "column": a.column,
                    "severity": a.severity,
                    "description": a.description,
                    "affected_rows": a.affected_rows,
                    "samples": [str(v) for v in a.sample_values[:5]],
                }
                for a in anomalies
            ],
            indent=2,
        )

        sample_str = ""
        if source_data:
            sample_str = f"\nSample data:\n{json.dumps(source_data[:3], indent=2, default=str)}"

        prompt = f"""Explain these data anomalies in plain, non-technical language.
For each, provide: explanation, likely cause, impact, and recommended action.
{sample_str}

Anomalies:
{anomaly_desc}

Respond with JSON:
{{
  "explanations": [{{
    "anomaly_type": "...",
    "column": "...",
    "explanation": "...",
    "likely_cause": "...",
    "evidence": ["..."],
    "impact": "...",
    "recommended_action": "...",
    "confidence": 0.0-1.0
  }}],
  "summary": "Brief overall summary"
}}
"""
        response = await self._llm.complete(prompt, max_tokens=2000)

        text = response.strip()
        if "```json" in text:
            text = text.split("```json")[1].split("```")[0].strip()
        elif "```" in text:
            text = text.split("```")[1].split("```")[0].strip()

        data = json.loads(text)
        result = AnomalyExplanationResult(
            summary=data.get("summary", ""),
        )

        for item in data.get("explanations", []):
            result.explanations.append(
                AnomalyExplanation(
                    anomaly_type=item.get("anomaly_type", ""),
                    column=item.get("column", ""),
                    explanation=item.get("explanation", ""),
                    likely_cause=item.get("likely_cause", ""),
                    evidence=item.get("evidence", []),
                    impact=item.get("impact", ""),
                    recommended_action=item.get("recommended_action", ""),
                    confidence=float(item.get("confidence", 0.7)),
                )
            )

        return result

    def _explain_with_template(self, anomaly: AnomalyDetail) -> AnomalyExplanation:
        """Generate explanation using built-in templates."""
        template = self._TEMPLATES.get(anomaly.anomaly_type, {})

        # Build evidence from sample values
        evidence: list[str] = []
        if anomaly.sample_values:
            evidence.append(
                f"Sample values: {', '.join(str(v) for v in anomaly.sample_values[:5])}"
            )
        if anomaly.affected_rows:
            evidence.append(f"Affects {anomaly.affected_rows} rows")

        explanation_text = anomaly.description
        if not explanation_text:
            explanation_text = (
                f"Detected {anomaly.anomaly_type} anomaly in column '{anomaly.column}'"
            )

        return AnomalyExplanation(
            anomaly_type=anomaly.anomaly_type,
            column=anomaly.column,
            explanation=explanation_text,
            likely_cause=template.get(
                "cause",
                f"Anomaly of type '{anomaly.anomaly_type}' detected",
            ),
            evidence=evidence,
            impact=template.get(
                "impact",
                "May affect data import accuracy",
            ),
            recommended_action=template.get(
                "action",
                "Review the affected data and apply appropriate cleaning",
            ),
            confidence=0.6 if template else 0.3,
        )

    @staticmethod
    def _generate_summary(explanations: list[AnomalyExplanation]) -> str:
        """Generate a summary of all explanations."""
        type_counts: dict[str, int] = {}
        for e in explanations:
            type_counts[e.anomaly_type] = type_counts.get(e.anomaly_type, 0) + 1

        parts: list[str] = []
        for atype, count in sorted(type_counts.items(), key=lambda x: -x[1]):
            parts.append(f"{count} {atype} issue(s)")

        return f"Found {len(explanations)} anomalies: {', '.join(parts)}."
