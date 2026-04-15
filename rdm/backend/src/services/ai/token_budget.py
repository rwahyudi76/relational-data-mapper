"""Token Budget Manager — tracks LLM token usage and enforces limits.

Monitors per-user and per-workspace token consumption, enforces daily
and monthly budgets, provides cost breakdowns, and degrades gracefully
to non-AI operations when budget is exceeded.

Usage:
    budget = TokenBudget()
    can_use = await budget.can_consume(workspace_id, estimated_tokens=500)
    await budget.record_usage(workspace_id, user_id, tokens=450, action="suggest_mapping")
"""

from __future__ import annotations

import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from typing import Any

import structlog

logger = structlog.get_logger(__name__)


# ── Data Classes ──────────────────────────────────────────────────────────


@dataclass
class TokenUsageEntry:
    """A single token usage record."""

    entry_id: str = ""
    workspace_id: str = ""
    user_id: str = ""
    action: str = ""
    tokens_used: int = 0
    estimated_cost_usd: float = 0.0
    timestamp: str = ""


@dataclass
class BudgetConfig:
    """Budget configuration per workspace."""

    daily_token_limit: int = 100_000
    monthly_token_limit: int = 2_000_000
    cost_per_1k_input_tokens: float = 0.003  # Default based on GPT-4o pricing
    cost_per_1k_output_tokens: float = 0.015
    degradation_threshold: float = 0.9  # Start warning at 90%
    hard_limit: bool = True  # Block AI when exceeded

    def to_dict(self) -> dict[str, Any]:
        return {
            "daily_token_limit": self.daily_token_limit,
            "monthly_token_limit": self.monthly_token_limit,
            "cost_per_1k_input_tokens": self.cost_per_1k_input_tokens,
            "cost_per_1k_output_tokens": self.cost_per_1k_output_tokens,
            "degradation_threshold": self.degradation_threshold,
            "hard_limit": self.hard_limit,
        }


@dataclass
class UsageSummary:
    """Token usage summary for a workspace."""

    workspace_id: str
    daily_tokens_used: int = 0
    daily_tokens_remaining: int = 0
    daily_limit: int = 0
    daily_usage_percentage: float = 0.0
    monthly_tokens_used: int = 0
    monthly_tokens_remaining: int = 0
    monthly_limit: int = 0
    monthly_usage_percentage: float = 0.0
    estimated_daily_cost_usd: float = 0.0
    estimated_monthly_cost_usd: float = 0.0
    budget_status: str = "ok"  # "ok", "warning", "exceeded"
    by_action: dict[str, int] = field(default_factory=dict)
    by_user: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "workspace_id": self.workspace_id,
            "daily": {
                "tokens_used": self.daily_tokens_used,
                "tokens_remaining": self.daily_tokens_remaining,
                "limit": self.daily_limit,
                "usage_percentage": round(self.daily_usage_percentage, 2),
                "estimated_cost_usd": round(self.estimated_daily_cost_usd, 4),
            },
            "monthly": {
                "tokens_used": self.monthly_tokens_used,
                "tokens_remaining": self.monthly_tokens_remaining,
                "limit": self.monthly_limit,
                "usage_percentage": round(self.monthly_usage_percentage, 2),
                "estimated_cost_usd": round(self.estimated_monthly_cost_usd, 4),
            },
            "budget_status": self.budget_status,
            "by_action": self.by_action,
            "by_user": self.by_user,
        }


@dataclass
class CostBreakdown:
    """Detailed cost breakdown per AI action type."""

    action: str
    total_tokens: int = 0
    call_count: int = 0
    estimated_cost_usd: float = 0.0
    avg_tokens_per_call: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "action": self.action,
            "total_tokens": self.total_tokens,
            "call_count": self.call_count,
            "estimated_cost_usd": round(self.estimated_cost_usd, 4),
            "avg_tokens_per_call": round(self.avg_tokens_per_call, 1),
        }


# ── Token Budget Manager ─────────────────────────────────────────────────


class TokenBudget:
    """Manages LLM token budgets per workspace."""

    # In-memory storage (production would use Redis or DB)
    _usage: dict[str, list[TokenUsageEntry]] = defaultdict(list)
    _configs: dict[str, BudgetConfig] = {}

    def __init__(self, default_config: BudgetConfig | None = None) -> None:
        self._default_config = default_config or BudgetConfig()

    def get_config(self, workspace_id: str) -> BudgetConfig:
        """Get budget config for a workspace."""
        return self._configs.get(workspace_id, self._default_config)

    def set_config(self, workspace_id: str, config: BudgetConfig) -> None:
        """Set budget config for a workspace."""
        self._configs[workspace_id] = config

    async def can_consume(
        self,
        workspace_id: str,
        estimated_tokens: int,
    ) -> tuple[bool, str]:
        """Check if a workspace can consume tokens.

        Returns (allowed, reason).
        """
        config = self.get_config(workspace_id)
        entries = self._usage.get(workspace_id, [])

        now = datetime.now(timezone.utc)
        today = now.date()
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

        # Daily usage
        daily_used = sum(
            e.tokens_used for e in entries
            if e.timestamp and datetime.fromisoformat(e.timestamp).date() == today
        )

        # Monthly usage
        monthly_used = sum(
            e.tokens_used for e in entries
            if e.timestamp and datetime.fromisoformat(e.timestamp) >= month_start
        )

        # Check daily limit
        if config.hard_limit and (daily_used + estimated_tokens) > config.daily_token_limit:
            return False, (
                f"Daily token limit exceeded: {daily_used}/{config.daily_token_limit} used. "
                f"Requested: {estimated_tokens}. Resets at midnight UTC."
            )

        # Check monthly limit
        if config.hard_limit and (monthly_used + estimated_tokens) > config.monthly_token_limit:
            return False, (
                f"Monthly token limit exceeded: {monthly_used}/{config.monthly_token_limit} used. "
                f"Requested: {estimated_tokens}."
            )

        # Warning threshold
        daily_pct = (daily_used + estimated_tokens) / config.daily_token_limit
        if daily_pct >= config.degradation_threshold:
            return True, (
                f"Warning: approaching daily limit ({daily_pct:.0%} used). "
                f"Consider using non-AI alternatives."
            )

        return True, "ok"

    async def record_usage(
        self,
        workspace_id: str,
        user_id: str,
        tokens: int,
        action: str,
        *,
        input_tokens: int = 0,
        output_tokens: int = 0,
    ) -> TokenUsageEntry:
        """Record token usage for a workspace."""
        config = self.get_config(workspace_id)

        # Calculate cost
        if input_tokens and output_tokens:
            cost = (
                (input_tokens / 1000) * config.cost_per_1k_input_tokens
                + (output_tokens / 1000) * config.cost_per_1k_output_tokens
            )
        else:
            # Approximate: assume 60% input, 40% output
            cost = (
                (tokens * 0.6 / 1000) * config.cost_per_1k_input_tokens
                + (tokens * 0.4 / 1000) * config.cost_per_1k_output_tokens
            )

        entry = TokenUsageEntry(
            entry_id=str(uuid.uuid4()),
            workspace_id=workspace_id,
            user_id=user_id,
            action=action,
            tokens_used=tokens,
            estimated_cost_usd=cost,
            timestamp=datetime.now(timezone.utc).isoformat(),
        )

        self._usage[workspace_id].append(entry)

        logger.info(
            "token_usage_recorded",
            workspace_id=workspace_id,
            user_id=user_id,
            action=action,
            tokens=tokens,
            cost_usd=round(cost, 4),
        )

        return entry

    async def get_usage_summary(self, workspace_id: str) -> UsageSummary:
        """Get comprehensive usage summary for a workspace."""
        config = self.get_config(workspace_id)
        entries = self._usage.get(workspace_id, [])

        now = datetime.now(timezone.utc)
        today = now.date()
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

        summary = UsageSummary(
            workspace_id=workspace_id,
            daily_limit=config.daily_token_limit,
            monthly_limit=config.monthly_token_limit,
        )

        by_action: dict[str, int] = {}
        by_user: dict[str, int] = {}

        for entry in entries:
            if not entry.timestamp:
                continue

            ts = datetime.fromisoformat(entry.timestamp)

            if ts.date() == today:
                summary.daily_tokens_used += entry.tokens_used
                summary.estimated_daily_cost_usd += entry.estimated_cost_usd

            if ts >= month_start:
                summary.monthly_tokens_used += entry.tokens_used
                summary.estimated_monthly_cost_usd += entry.estimated_cost_usd
                by_action[entry.action] = (
                    by_action.get(entry.action, 0) + entry.tokens_used
                )
                by_user[entry.user_id] = (
                    by_user.get(entry.user_id, 0) + entry.tokens_used
                )

        summary.daily_tokens_remaining = max(
            0, config.daily_token_limit - summary.daily_tokens_used
        )
        summary.monthly_tokens_remaining = max(
            0, config.monthly_token_limit - summary.monthly_tokens_used
        )

        if config.daily_token_limit > 0:
            summary.daily_usage_percentage = (
                summary.daily_tokens_used / config.daily_token_limit * 100
            )
        if config.monthly_token_limit > 0:
            summary.monthly_usage_percentage = (
                summary.monthly_tokens_used / config.monthly_token_limit * 100
            )

        summary.by_action = by_action
        summary.by_user = by_user

        # Budget status
        if (
            summary.daily_usage_percentage >= 100
            or summary.monthly_usage_percentage >= 100
        ):
            summary.budget_status = "exceeded"
        elif (
            summary.daily_usage_percentage >= config.degradation_threshold * 100
            or summary.monthly_usage_percentage >= config.degradation_threshold * 100
        ):
            summary.budget_status = "warning"

        return summary

    async def get_cost_breakdown(
        self, workspace_id: str
    ) -> list[CostBreakdown]:
        """Get cost breakdown by action type for current month."""
        entries = self._usage.get(workspace_id, [])
        now = datetime.now(timezone.utc)
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

        action_data: dict[str, dict[str, Any]] = {}

        for entry in entries:
            if not entry.timestamp:
                continue
            ts = datetime.fromisoformat(entry.timestamp)
            if ts < month_start:
                continue

            ad = action_data.setdefault(
                entry.action,
                {"total_tokens": 0, "call_count": 0, "total_cost": 0.0},
            )
            ad["total_tokens"] += entry.tokens_used
            ad["call_count"] += 1
            ad["total_cost"] += entry.estimated_cost_usd

        result: list[CostBreakdown] = []
        for action, data in sorted(
            action_data.items(), key=lambda x: -x[1]["total_tokens"]
        ):
            result.append(
                CostBreakdown(
                    action=action,
                    total_tokens=data["total_tokens"],
                    call_count=data["call_count"],
                    estimated_cost_usd=data["total_cost"],
                    avg_tokens_per_call=(
                        data["total_tokens"] / data["call_count"]
                        if data["call_count"] > 0
                        else 0
                    ),
                )
            )

        return result

    async def should_degrade(self, workspace_id: str) -> tuple[bool, str]:
        """Check if AI should degrade to non-AI mode.

        Returns (should_degrade, reason).
        """
        summary = await self.get_usage_summary(workspace_id)

        if summary.budget_status == "exceeded":
            return True, (
                f"Token budget exceeded. "
                f"Daily: {summary.daily_usage_percentage:.0f}%, "
                f"Monthly: {summary.monthly_usage_percentage:.0f}%. "
                f"Falling back to non-AI operations."
            )

        return False, "Budget available"
