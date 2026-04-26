"""Cross-Source Join (Source Merger).

Joins data from multiple sources using configurable join types and keys.
Produces a merged virtual source that can be fed into the mapping pipeline.

Error codes: RDM-3220..RDM-3239
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

import structlog

logger = structlog.get_logger(__name__)


class JoinType(StrEnum):
    """Supported join types."""

    INNER = "inner"
    LEFT = "left"
    RIGHT = "right"
    FULL = "full"


@dataclass(frozen=True)
class JoinKey:
    """Specifies which columns to join on."""

    left_column: str
    right_column: str


@dataclass
class JoinConfig:
    """Configuration for a single join operation."""

    left_source: str
    right_source: str
    join_type: JoinType
    keys: list[JoinKey]
    result_alias: str | None = None

    @property
    def effective_alias(self) -> str:
        return self.result_alias or f"{self.left_source}__{self.right_source}"


@dataclass
class MergeResult:
    """Result of a cross-source merge operation."""

    alias: str
    rows: list[dict[str, Any]] = field(default_factory=list)
    left_source: str = ""
    right_source: str = ""
    join_type: str = ""
    left_row_count: int = 0
    right_row_count: int = 0
    matched_count: int = 0
    left_only_count: int = 0
    right_only_count: int = 0

    @property
    def total_rows(self) -> int:
        return len(self.rows)

    def to_dict(self) -> dict[str, Any]:
        return {
            "alias": self.alias,
            "total_rows": self.total_rows,
            "left_source": self.left_source,
            "right_source": self.right_source,
            "join_type": self.join_type,
            "left_row_count": self.left_row_count,
            "right_row_count": self.right_row_count,
            "matched_count": self.matched_count,
            "left_only_count": self.left_only_count,
            "right_only_count": self.right_only_count,
        }


class SourceMerger:
    """Merge data from multiple sources using SQL-like join semantics."""

    def __init__(self) -> None:
        self._sources: dict[str, list[dict[str, Any]]] = {}

    # ── Source Registration ───────────────────────────────────────────────

    def register_source(
        self,
        name: str,
        rows: list[dict[str, Any]],
    ) -> None:
        """Register a named data source for joining."""
        self._sources[name] = rows
        logger.info("source_registered", name=name, row_count=len(rows))

    def get_source(self, name: str) -> list[dict[str, Any]]:
        """Get a registered source by name."""
        if name not in self._sources:
            raise KeyError(f"Source '{name}' not registered")
        return self._sources[name]

    def clear_sources(self) -> None:
        """Clear all registered sources."""
        self._sources.clear()

    # ── Join Execution ────────────────────────────────────────────────────

    def execute_join(
        self,
        config: JoinConfig,
        *,
        left_data: list[dict[str, Any]] | None = None,
        right_data: list[dict[str, Any]] | None = None,
        prefix_columns: bool = True,
    ) -> MergeResult:
        """Execute a join between two data sources.

        Args:
            config: Join configuration.
            left_data: Override for left source data (else uses registered).
            right_data: Override for right source data.
            prefix_columns: If True, prefix columns with source name on
                collision.

        Returns:
            MergeResult with joined rows.
        """
        left = left_data or self._sources.get(config.left_source, [])
        right = right_data or self._sources.get(config.right_source, [])

        if not left and not right:
            return MergeResult(alias=config.effective_alias)

        result = MergeResult(
            alias=config.effective_alias,
            left_source=config.left_source,
            right_source=config.right_source,
            join_type=config.join_type.value,
            left_row_count=len(left),
            right_row_count=len(right),
        )

        # Build right-side index on join keys
        right_index = self._build_join_index(right, config.keys, side="right")

        # Track which right rows were matched (for RIGHT/FULL joins)
        matched_right_keys: set[tuple[Any, ...]] = set()

        # Process left rows
        for left_row in left:
            key_vals = self._extract_join_key(left_row, config.keys, side="left")

            matching_right_rows = right_index.get(key_vals, [])

            if matching_right_rows:
                # Matched rows
                for right_row in matching_right_rows:
                    merged = self._merge_rows(
                        left_row, right_row,
                        config.left_source, config.right_source,
                        prefix_columns=prefix_columns,
                    )
                    result.rows.append(merged)
                    result.matched_count += 1
                matched_right_keys.add(key_vals)

            elif config.join_type in (JoinType.LEFT, JoinType.FULL):
                # Left row with no match
                merged = self._merge_rows(
                    left_row, None,
                    config.left_source, config.right_source,
                    prefix_columns=prefix_columns,
                    right_columns=self._get_columns(right),
                )
                result.rows.append(merged)
                result.left_only_count += 1

        # For RIGHT/FULL joins: add unmatched right rows
        if config.join_type in (JoinType.RIGHT, JoinType.FULL):
            for right_row in right:
                key_vals = self._extract_join_key(
                    right_row, config.keys, side="right"
                )
                if key_vals not in matched_right_keys:
                    merged = self._merge_rows(
                        None, right_row,
                        config.left_source, config.right_source,
                        prefix_columns=prefix_columns,
                        left_columns=self._get_columns(left),
                    )
                    result.rows.append(merged)
                    result.right_only_count += 1

        # Store result as a virtual source
        self._sources[config.effective_alias] = result.rows

        logger.info(
            "join_executed",
            alias=config.effective_alias,
            join_type=config.join_type.value,
            left_rows=result.left_row_count,
            right_rows=result.right_row_count,
            result_rows=result.total_rows,
            matched=result.matched_count,
        )

        return result

    # ── Multi-Source Chain Join ────────────────────────────────────────────

    def execute_join_chain(
        self,
        configs: list[JoinConfig],
        *,
        prefix_columns: bool = True,
    ) -> MergeResult:
        """Execute a chain of joins, feeding each result into the next.

        Each join's result becomes a registered source for subsequent joins.
        """
        result: MergeResult | None = None

        for config in configs:
            result = self.execute_join(
                config, prefix_columns=prefix_columns
            )

        if result is None:
            raise ValueError("No join configs provided")

        return result

    # ── Internal Helpers ──────────────────────────────────────────────────

    @staticmethod
    def _build_join_index(
        rows: list[dict[str, Any]],
        keys: list[JoinKey],
        *,
        side: str,
    ) -> dict[tuple[Any, ...], list[dict[str, Any]]]:
        """Build a hash index on join key columns."""
        index: dict[tuple[Any, ...], list[dict[str, Any]]] = defaultdict(list)

        for row in rows:
            key_vals = tuple(
                row.get(k.right_column if side == "right" else k.left_column)
                for k in keys
            )
            index[key_vals].append(row)

        return dict(index)

    @staticmethod
    def _extract_join_key(
        row: dict[str, Any],
        keys: list[JoinKey],
        *,
        side: str,
    ) -> tuple[Any, ...]:
        """Extract join key values from a row."""
        return tuple(
            row.get(k.left_column if side == "left" else k.right_column)
            for k in keys
        )

    @staticmethod
    def _merge_rows(
        left_row: dict[str, Any] | None,
        right_row: dict[str, Any] | None,
        left_source: str,
        right_source: str,
        *,
        prefix_columns: bool = True,
        left_columns: set[str] | None = None,
        right_columns: set[str] | None = None,
    ) -> dict[str, Any]:
        """Merge two rows, handling column name collisions."""
        merged: dict[str, Any] = {}

        l_cols = set(left_row.keys()) if left_row else (left_columns or set())
        r_cols = set(right_row.keys()) if right_row else (right_columns or set())
        collisions = l_cols & r_cols

        # Left columns
        for col in l_cols:
            value = left_row.get(col) if left_row else None
            if prefix_columns and col in collisions:
                merged[f"{left_source}__{col}"] = value
            else:
                merged[col] = value

        # Right columns
        for col in r_cols:
            value = right_row.get(col) if right_row else None
            if prefix_columns and col in collisions:
                merged[f"{right_source}__{col}"] = value
            else:
                merged[col] = value

        return merged

    @staticmethod
    def _get_columns(rows: list[dict[str, Any]]) -> set[str]:
        """Get all column names from a list of rows."""
        columns: set[str] = set()
        for row in rows:
            columns.update(row.keys())
        return columns


# Module-level singleton
source_merger = SourceMerger()
