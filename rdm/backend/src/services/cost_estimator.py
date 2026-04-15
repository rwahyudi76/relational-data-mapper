"""Pre-execution cost estimation service.

Estimates compute time, database write cost, and AI token cost before
a migration job is executed. Helps users make informed decisions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import structlog

logger = structlog.get_logger(__name__)


# ── Cost factors (configurable per deployment) ───────────────────────────────

# These represent approximate cost multipliers. Override via settings or env.
DEFAULT_COST_FACTORS = {
    "compute_per_hour_usd": 0.10,  # Cost per compute hour
    "db_write_per_1k_rows_usd": 0.005,  # Cost per 1000 DB writes
    "ai_token_input_per_1k_usd": 0.003,  # AI input tokens per 1K
    "ai_token_output_per_1k_usd": 0.015,  # AI output tokens per 1K
    "storage_per_gb_month_usd": 0.023,  # S3/storage per GB/month
    "redis_per_hour_usd": 0.02,  # Redis cache cost
}


@dataclass
class CostEstimate:
    """Breakdown of estimated costs for a migration job."""

    total_rows: int = 0
    estimated_duration_seconds: float = 0.0
    compute_cost_usd: float = 0.0
    db_write_cost_usd: float = 0.0
    ai_token_cost_usd: float = 0.0
    storage_cost_usd: float = 0.0
    total_cost_usd: float = 0.0
    breakdown: dict[str, Any] = field(default_factory=dict)
    confidence: str = "medium"  # low, medium, high

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_rows": self.total_rows,
            "estimated_duration_seconds": round(self.estimated_duration_seconds, 2),
            "compute_cost_usd": round(self.compute_cost_usd, 6),
            "db_write_cost_usd": round(self.db_write_cost_usd, 6),
            "ai_token_cost_usd": round(self.ai_token_cost_usd, 6),
            "storage_cost_usd": round(self.storage_cost_usd, 6),
            "total_cost_usd": round(self.total_cost_usd, 6),
            "breakdown": self.breakdown,
            "confidence": self.confidence,
        }


def estimate_job_cost(
    *,
    total_rows: int,
    columns_per_row: int = 10,
    has_ai_transforms: bool = False,
    ai_tokens_per_row: int = 200,
    target_tables: int = 1,
    avg_row_size_bytes: int = 500,
    batch_size: int = 1000,
    cost_factors: dict[str, float] | None = None,
) -> CostEstimate:
    """Estimate the cost of running a migration job before execution.

    Args:
        total_rows: Number of source rows to process.
        columns_per_row: Average columns per row (affects transform time).
        has_ai_transforms: Whether AI-powered transformations are used.
        ai_tokens_per_row: Estimated AI tokens per row if AI is used.
        target_tables: Number of target tables (affects write overhead).
        avg_row_size_bytes: Average row size in bytes.
        batch_size: Batch size for processing.
        cost_factors: Override default cost factors.
    """
    factors = {**DEFAULT_COST_FACTORS, **(cost_factors or {})}
    estimate = CostEstimate(total_rows=total_rows)

    # ── Duration estimation ──────────────────────────────────────────────
    # Base: ~500 rows/sec for simple transforms, ~100 rows/sec with AI
    base_rate = 100.0 if has_ai_transforms else 500.0
    complexity_factor = 1.0 + (columns_per_row / 50)  # More columns = slower
    table_factor = 1.0 + (target_tables - 1) * 0.2  # Multiple targets add overhead
    effective_rate = base_rate / (complexity_factor * table_factor)

    estimate.estimated_duration_seconds = total_rows / max(effective_rate, 1.0)

    # ── Compute cost ─────────────────────────────────────────────────────
    compute_hours = estimate.estimated_duration_seconds / 3600
    estimate.compute_cost_usd = compute_hours * factors["compute_per_hour_usd"]

    # ── DB write cost ────────────────────────────────────────────────────
    total_writes = total_rows * target_tables
    estimate.db_write_cost_usd = (total_writes / 1000) * factors["db_write_per_1k_rows_usd"]

    # ── AI token cost ────────────────────────────────────────────────────
    if has_ai_transforms:
        input_tokens = total_rows * ai_tokens_per_row
        output_tokens = total_rows * (ai_tokens_per_row // 2)
        estimate.ai_token_cost_usd = (
            (input_tokens / 1000) * factors["ai_token_input_per_1k_usd"]
            + (output_tokens / 1000) * factors["ai_token_output_per_1k_usd"]
        )

    # ── Storage cost (monthly estimate for data produced) ────────────────
    total_bytes = total_rows * avg_row_size_bytes * target_tables
    total_gb = total_bytes / (1024**3)
    estimate.storage_cost_usd = total_gb * factors["storage_per_gb_month_usd"]

    # ── Total ────────────────────────────────────────────────────────────
    estimate.total_cost_usd = (
        estimate.compute_cost_usd
        + estimate.db_write_cost_usd
        + estimate.ai_token_cost_usd
        + estimate.storage_cost_usd
    )

    # ── Confidence level ─────────────────────────────────────────────────
    if total_rows < 100:
        estimate.confidence = "high"
    elif total_rows < 100_000:
        estimate.confidence = "medium"
    else:
        estimate.confidence = "low"

    # ── Breakdown ────────────────────────────────────────────────────────
    estimate.breakdown = {
        "effective_rows_per_second": round(effective_rate, 2),
        "batch_count": (total_rows + batch_size - 1) // batch_size,
        "total_writes": total_writes,
        "data_size_mb": round(total_bytes / (1024**2), 2),
        "ai_tokens_estimated": (total_rows * ai_tokens_per_row) if has_ai_transforms else 0,
    }

    logger.info(
        "cost_estimated",
        total_rows=total_rows,
        total_cost_usd=round(estimate.total_cost_usd, 6),
        duration_s=round(estimate.estimated_duration_seconds, 2),
        confidence=estimate.confidence,
    )

    return estimate
