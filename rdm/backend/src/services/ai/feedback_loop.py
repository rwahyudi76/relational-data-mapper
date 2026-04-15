"""AI Feedback Loop — tracks accepted/rejected suggestions for learning.

Stores user feedback on AI suggestions, calculates accuracy scores
per workspace, and uses feedback to improve future suggestions.

Usage:
    loop = FeedbackLoop(session)
    await loop.record_feedback(workspace_id, suggestion_id, accepted=True)
    accuracy = await loop.get_accuracy(workspace_id)
"""

from __future__ import annotations

import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import structlog

logger = structlog.get_logger(__name__)


# ── Data Classes ──────────────────────────────────────────────────────────


@dataclass
class FeedbackEntry:
    """A single feedback entry for an AI suggestion."""

    feedback_id: str = ""
    workspace_id: str = ""
    suggestion_type: str = ""  # "mapping", "transformation", "schema", "cleaning"
    suggestion_id: str = ""
    accepted: bool = False
    user_correction: dict[str, Any] | None = None
    created_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "feedback_id": self.feedback_id,
            "workspace_id": self.workspace_id,
            "suggestion_type": self.suggestion_type,
            "suggestion_id": self.suggestion_id,
            "accepted": self.accepted,
            "user_correction": self.user_correction,
            "created_at": self.created_at,
        }


@dataclass
class AccuracyScore:
    """Accuracy metrics for AI suggestions."""

    workspace_id: str
    total_suggestions: int = 0
    accepted: int = 0
    rejected: int = 0
    accuracy_rate: float = 0.0
    by_type: dict[str, dict[str, int]] = field(default_factory=dict)
    trend: str = "stable"  # "improving", "declining", "stable"

    def to_dict(self) -> dict[str, Any]:
        return {
            "workspace_id": self.workspace_id,
            "total_suggestions": self.total_suggestions,
            "accepted": self.accepted,
            "rejected": self.rejected,
            "accuracy_rate": round(self.accuracy_rate, 3),
            "by_type": self.by_type,
            "trend": self.trend,
        }


@dataclass
class LearningInsight:
    """Insight derived from feedback data."""

    insight_type: str  # "common_rejection", "improvement_opportunity", "pattern"
    description: str
    confidence: float = 0.0
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "insight_type": self.insight_type,
            "description": self.description,
            "confidence": round(self.confidence, 3),
            "data": self.data,
        }


# ── Feedback Loop ─────────────────────────────────────────────────────────


class FeedbackLoop:
    """Tracks AI suggestion feedback for per-workspace learning."""

    # In-memory store (production would use DB)
    _store: dict[str, list[FeedbackEntry]] = defaultdict(list)

    def __init__(self) -> None:
        pass

    async def record_feedback(
        self,
        workspace_id: str,
        suggestion_type: str,
        suggestion_id: str,
        accepted: bool,
        *,
        user_correction: dict[str, Any] | None = None,
    ) -> FeedbackEntry:
        """Record user feedback on an AI suggestion."""
        entry = FeedbackEntry(
            feedback_id=str(uuid.uuid4()),
            workspace_id=workspace_id,
            suggestion_type=suggestion_type,
            suggestion_id=suggestion_id,
            accepted=accepted,
            user_correction=user_correction,
            created_at=datetime.now(timezone.utc).isoformat(),
        )

        self._store[workspace_id].append(entry)

        logger.info(
            "feedback_recorded",
            workspace_id=workspace_id,
            suggestion_type=suggestion_type,
            accepted=accepted,
        )

        return entry

    async def get_accuracy(self, workspace_id: str) -> AccuracyScore:
        """Calculate accuracy score for a workspace."""
        entries = self._store.get(workspace_id, [])
        score = AccuracyScore(workspace_id=workspace_id)

        if not entries:
            return score

        score.total_suggestions = len(entries)
        score.accepted = sum(1 for e in entries if e.accepted)
        score.rejected = score.total_suggestions - score.accepted

        if score.total_suggestions > 0:
            score.accuracy_rate = score.accepted / score.total_suggestions

        # Breakdown by type
        type_counts: dict[str, dict[str, int]] = {}
        for entry in entries:
            tc = type_counts.setdefault(
                entry.suggestion_type,
                {"total": 0, "accepted": 0, "rejected": 0},
            )
            tc["total"] += 1
            if entry.accepted:
                tc["accepted"] += 1
            else:
                tc["rejected"] += 1
        score.by_type = type_counts

        # Trend analysis (compare last 50 vs previous 50)
        if len(entries) >= 20:
            mid = len(entries) // 2
            first_half_rate = (
                sum(1 for e in entries[:mid] if e.accepted) / mid
            )
            second_half_rate = (
                sum(1 for e in entries[mid:] if e.accepted) / (len(entries) - mid)
            )
            if second_half_rate > first_half_rate + 0.05:
                score.trend = "improving"
            elif second_half_rate < first_half_rate - 0.05:
                score.trend = "declining"

        return score

    async def get_insights(self, workspace_id: str) -> list[LearningInsight]:
        """Derive learning insights from feedback data."""
        entries = self._store.get(workspace_id, [])
        insights: list[LearningInsight] = []

        if len(entries) < 5:
            return insights

        # Find commonly rejected suggestion types
        type_rejection_rates: dict[str, float] = {}
        type_counts: dict[str, int] = {}
        for entry in entries:
            tc = type_counts.setdefault(entry.suggestion_type, 0)
            type_counts[entry.suggestion_type] = tc + 1

        for stype, count in type_counts.items():
            rejected = sum(
                1 for e in entries
                if e.suggestion_type == stype and not e.accepted
            )
            rate = rejected / count if count > 0 else 0
            type_rejection_rates[stype] = rate

            if rate > 0.5 and count >= 5:
                insights.append(
                    LearningInsight(
                        insight_type="common_rejection",
                        description=(
                            f"'{stype}' suggestions are rejected {rate:.0%} of the time "
                            f"({rejected}/{count}). Consider improving this model."
                        ),
                        confidence=min(count / 20, 1.0),
                        data={
                            "suggestion_type": stype,
                            "rejection_rate": rate,
                            "sample_size": count,
                        },
                    )
                )

        # Check for user corrections that follow a pattern
        corrections = [
            e for e in entries
            if not e.accepted and e.user_correction
        ]
        if corrections:
            insights.append(
                LearningInsight(
                    insight_type="improvement_opportunity",
                    description=(
                        f"{len(corrections)} rejected suggestions have user corrections. "
                        f"These can be used to fine-tune the AI model."
                    ),
                    confidence=0.8,
                    data={"correction_count": len(corrections)},
                )
            )

        return insights

    async def get_feedback_for_type(
        self,
        workspace_id: str,
        suggestion_type: str,
        *,
        limit: int = 50,
    ) -> list[FeedbackEntry]:
        """Get recent feedback entries for a specific suggestion type."""
        entries = self._store.get(workspace_id, [])
        filtered = [e for e in entries if e.suggestion_type == suggestion_type]
        return filtered[-limit:]

    async def clear_workspace(self, workspace_id: str) -> int:
        """Clear all feedback for a workspace. Returns count removed."""
        entries = self._store.pop(workspace_id, [])
        return len(entries)
