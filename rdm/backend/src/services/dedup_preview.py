"""Dedup Preview.

Before execution: analyze and preview deduplication decisions without
modifying any data. Shows duplicate counts per unique key and previews
what merge/skip/update decisions will be made.

Error codes: RDM-3320..RDM-3339
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import structlog

from src.services.dedup_engine import (
    DedupEngine,
    DedupStrategy,
    UniqueKeyDef,
    dedup_engine,
)
from src.services.composite_keys import CompositeKeyDef, composite_key_handler

logger = structlog.get_logger(__name__)


@dataclass
class DuplicateCluster:
    """A cluster of duplicate rows sharing the same key values."""

    key_columns: list[str]
    key_values: dict[str, Any]
    row_count: int
    row_indices: list[int]
    survivor_index: int | None = None
    action: str = ""
    sample_rows: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "key_columns": self.key_columns,
            "key_values": self.key_values,
            "row_count": self.row_count,
            "survivor_index": self.survivor_index,
            "action": self.action,
            "sample_rows": self.sample_rows[:5],
        }


@dataclass
class KeyAnalysis:
    """Analysis of a single unique key definition."""

    key_name: str
    columns: list[str]
    total_rows: int = 0
    unique_combinations: int = 0
    duplicate_clusters: int = 0
    total_duplicate_rows: int = 0
    max_cluster_size: int = 0
    top_duplicates: list[DuplicateCluster] = field(default_factory=list)

    @property
    def duplicate_percentage(self) -> float:
        if self.total_rows == 0:
            return 0.0
        return (self.total_duplicate_rows / self.total_rows) * 100

    def to_dict(self) -> dict[str, Any]:
        return {
            "key_name": self.key_name,
            "columns": self.columns,
            "total_rows": self.total_rows,
            "unique_combinations": self.unique_combinations,
            "duplicate_clusters": self.duplicate_clusters,
            "total_duplicate_rows": self.total_duplicate_rows,
            "duplicate_percentage": round(self.duplicate_percentage, 2),
            "max_cluster_size": self.max_cluster_size,
            "top_duplicates": [d.to_dict() for d in self.top_duplicates],
        }


@dataclass
class DedupPreviewResult:
    """Full dedup preview result."""

    table: str
    strategy: str
    generated_at: str = ""
    total_source_rows: int = 0
    rows_after_dedup: int = 0
    rows_to_insert: int = 0
    rows_to_update: int = 0
    rows_to_skip: int = 0
    key_analyses: list[KeyAnalysis] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "table": self.table,
            "strategy": self.strategy,
            "generated_at": self.generated_at,
            "summary": {
                "total_source_rows": self.total_source_rows,
                "rows_after_dedup": self.rows_after_dedup,
                "rows_to_insert": self.rows_to_insert,
                "rows_to_update": self.rows_to_update,
                "rows_to_skip": self.rows_to_skip,
            },
            "key_analyses": [ka.to_dict() for ka in self.key_analyses],
            "warnings": self.warnings,
        }


class DedupPreview:
    """Preview dedup analysis without modifying data."""

    def __init__(
        self,
        engine: DedupEngine | None = None,
    ) -> None:
        self._engine = engine or dedup_engine

    # ── Single Key Preview ────────────────────────────────────────────────

    def analyze_key(
        self,
        rows: list[dict[str, Any]],
        unique_key: UniqueKeyDef,
        strategy: DedupStrategy,
        *,
        timestamp_column: str | None = None,
        max_clusters: int = 10,
    ) -> KeyAnalysis:
        """Analyze duplicates for a single unique key.

        Args:
            rows: Source data.
            unique_key: Key definition.
            strategy: Dedup strategy to preview.
            timestamp_column: For KEEP_NEWEST/KEEP_OLDEST strategies.
            max_clusters: Max duplicate clusters to include in detail.
        """
        groups = self._engine.detect_duplicates(rows, unique_key)

        analysis = KeyAnalysis(
            key_name=unique_key.name or ",".join(unique_key.columns),
            columns=list(unique_key.columns),
            total_rows=len(rows),
            unique_combinations=len(groups),
        )

        # Find duplicate clusters
        dup_clusters: list[DuplicateCluster] = []

        for key_vals, group in groups.items():
            if not group.is_duplicate:
                continue

            analysis.duplicate_clusters += 1
            analysis.total_duplicate_rows += group.count - 1
            analysis.max_cluster_size = max(
                analysis.max_cluster_size, group.count
            )

            # Determine survivor and action
            survivor_idx: int | None = None
            action = ""

            if strategy == DedupStrategy.INSERT_SKIP:
                survivor_idx = group.row_indices[0]
                action = f"keep first (index {survivor_idx}), skip {group.count - 1}"

            elif strategy == DedupStrategy.KEEP_NEWEST:
                if timestamp_column:
                    ts_values = [
                        (i, r.get(timestamp_column, ""))
                        for i, r in zip(group.row_indices, group.rows)
                    ]
                    survivor_idx = max(ts_values, key=lambda x: x[1])[0]
                    action = f"keep newest (index {survivor_idx})"
                else:
                    survivor_idx = group.row_indices[-1]
                    action = "keep last (no timestamp column)"

            elif strategy == DedupStrategy.KEEP_OLDEST:
                if timestamp_column:
                    ts_values = [
                        (i, r.get(timestamp_column, ""))
                        for i, r in zip(group.row_indices, group.rows)
                    ]
                    survivor_idx = min(ts_values, key=lambda x: x[1])[0]
                    action = f"keep oldest (index {survivor_idx})"
                else:
                    survivor_idx = group.row_indices[0]
                    action = "keep first (no timestamp column)"

            elif strategy in (
                DedupStrategy.INSERT_UPDATE,
                DedupStrategy.UPSERT,
            ):
                survivor_idx = group.row_indices[-1]
                action = f"upsert with latest (index {survivor_idx})"

            cluster = DuplicateCluster(
                key_columns=list(unique_key.columns),
                key_values={
                    col: val
                    for col, val in zip(unique_key.columns, key_vals)
                },
                row_count=group.count,
                row_indices=group.row_indices,
                survivor_index=survivor_idx,
                action=action,
                sample_rows=group.rows[:5],
            )
            dup_clusters.append(cluster)

        # Sort by cluster size descending, take top N
        dup_clusters.sort(key=lambda c: c.row_count, reverse=True)
        analysis.top_duplicates = dup_clusters[:max_clusters]

        return analysis

    # ── Full Preview ──────────────────────────────────────────────────────

    def preview(
        self,
        table: str,
        rows: list[dict[str, Any]],
        unique_keys: list[UniqueKeyDef],
        strategy: DedupStrategy,
        *,
        timestamp_column: str | None = None,
        max_clusters_per_key: int = 10,
    ) -> DedupPreviewResult:
        """Generate a complete dedup preview for all unique keys.

        Args:
            table: Target table name.
            rows: Source data rows.
            unique_keys: All unique keys to check.
            strategy: Dedup strategy.
            timestamp_column: For KEEP_NEWEST/KEEP_OLDEST.
            max_clusters_per_key: Max clusters per key in output.
        """
        result = DedupPreviewResult(
            table=table,
            strategy=strategy.value,
            generated_at=datetime.now(timezone.utc).isoformat(),
            total_source_rows=len(rows),
        )

        for uk in unique_keys:
            analysis = self.analyze_key(
                rows, uk, strategy,
                timestamp_column=timestamp_column,
                max_clusters=max_clusters_per_key,
            )
            result.key_analyses.append(analysis)

        # Calculate overall dedup impact (use the first key as primary)
        if result.key_analyses:
            primary = result.key_analyses[0]
            deduped = self._engine.deduplicate_rows(
                rows, unique_keys[0], strategy,
                timestamp_column=timestamp_column,
            )
            result.rows_after_dedup = len(deduped)

            if strategy == DedupStrategy.INSERT_SKIP:
                result.rows_to_insert = result.rows_after_dedup
                result.rows_to_skip = len(rows) - result.rows_after_dedup

            elif strategy in (
                DedupStrategy.INSERT_UPDATE,
                DedupStrategy.UPSERT,
            ):
                result.rows_to_insert = (
                    primary.unique_combinations - primary.duplicate_clusters
                )
                result.rows_to_update = primary.duplicate_clusters
                result.rows_to_skip = primary.total_duplicate_rows

            elif strategy in (
                DedupStrategy.KEEP_NEWEST,
                DedupStrategy.KEEP_OLDEST,
            ):
                result.rows_to_insert = result.rows_after_dedup
                result.rows_to_skip = len(rows) - result.rows_after_dedup

        # Warnings
        for analysis in result.key_analyses:
            if analysis.duplicate_percentage > 50:
                result.warnings.append(
                    f"Key '{analysis.key_name}' has >50% duplicate rows "
                    f"({analysis.duplicate_percentage:.1f}%)"
                )
            if analysis.max_cluster_size > 100:
                result.warnings.append(
                    f"Key '{analysis.key_name}' has a cluster of "
                    f"{analysis.max_cluster_size} duplicate rows"
                )

        logger.info(
            "dedup_preview_generated",
            table=table,
            strategy=strategy.value,
            total_rows=len(rows),
            after_dedup=result.rows_after_dedup,
            keys_analyzed=len(result.key_analyses),
        )

        return result

    # ── Composite Key Preview ─────────────────────────────────────────────

    def preview_composite(
        self,
        table: str,
        rows: list[dict[str, Any]],
        composite_key: CompositeKeyDef,
        strategy: DedupStrategy,
        *,
        max_clusters: int = 10,
    ) -> KeyAnalysis:
        """Preview dedup for a composite key.

        Wraps composite key into UniqueKeyDef format for analysis.
        """
        unique_key = UniqueKeyDef(
            table=table,
            columns=composite_key.columns,
            name=composite_key.name,
        )
        return self.analyze_key(
            rows, unique_key, strategy, max_clusters=max_clusters
        )


# Module-level singleton
dedup_preview = DedupPreview()
