"""Execution Plan Optimizer — analyze mappings and generate optimized execution plans.

Provides:
    - Batch size recommendation based on data size and column count
    - Parallel execution graph based on FK dependencies
    - Estimated time and memory requirements
    - Execution order optimization

Usage:
    optimizer = PlanOptimizer(mapping, source_row_count, source_columns)
    plan = optimizer.generate_plan()
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import structlog

logger = structlog.get_logger(__name__)


# ── Constants ────────────────────────────────────────────────────────────

# Average bytes per cell for memory estimation
AVG_BYTES_PER_CELL = 64
# Overhead per row (dict, references, etc.)
ROW_OVERHEAD_BYTES = 256
# Max memory budget for a single batch (128 MB)
MAX_BATCH_MEMORY_BYTES = 128 * 1024 * 1024
# Baseline rows/sec for estimation
BASELINE_ROWS_PER_SEC = 1000
# Transform overhead per rule (ms per row)
TRANSFORM_OVERHEAD_MS = 0.05
# FK lookup overhead (ms per unique lookup)
FK_LOOKUP_OVERHEAD_MS = 2.0


@dataclass
class TableNode:
    """A node in the execution dependency graph."""

    table_name: str
    row_count: int = 0
    column_count: int = 0
    depends_on: list[str] = field(default_factory=list)
    estimated_time_sec: float = 0.0
    batch_size: int = 500
    parallel_group: int = 0  # Tables in the same group can run in parallel


@dataclass
class ExecutionPlan:
    """Optimized execution plan for a job."""

    tables: list[TableNode]
    execution_order: list[list[str]]  # Parallel groups
    recommended_batch_size: int
    estimated_total_time_sec: float
    estimated_memory_mb: float
    parallel_workers: int
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "tables": [
                {
                    "table_name": t.table_name,
                    "row_count": t.row_count,
                    "column_count": t.column_count,
                    "depends_on": t.depends_on,
                    "estimated_time_sec": round(t.estimated_time_sec, 2),
                    "batch_size": t.batch_size,
                    "parallel_group": t.parallel_group,
                }
                for t in self.tables
            ],
            "execution_order": self.execution_order,
            "recommended_batch_size": self.recommended_batch_size,
            "estimated_total_time_sec": round(self.estimated_total_time_sec, 2),
            "estimated_memory_mb": round(self.estimated_memory_mb, 2),
            "parallel_workers": self.parallel_workers,
            "warnings": self.warnings,
        }


class PlanOptimizer:
    """Generates an optimized execution plan based on mapping analysis."""

    def __init__(
        self,
        tables: list[dict[str, Any]],
        *,
        transform_rule_count: int = 0,
        fk_lookup_count: int = 0,
        available_memory_mb: int = 512,
        max_parallel_workers: int = 4,
    ) -> None:
        """Initialize the optimizer.

        Args:
            tables: List of dicts with keys: table_name, row_count, column_count, depends_on.
            transform_rule_count: Number of transformation rules to apply.
            fk_lookup_count: Number of FK lookups required.
            available_memory_mb: Available memory budget in MB.
            max_parallel_workers: Maximum number of parallel workers.
        """
        self._tables = tables
        self._transform_count = transform_rule_count
        self._fk_count = fk_lookup_count
        self._memory_budget = available_memory_mb
        self._max_workers = max_parallel_workers
        self._warnings: list[str] = []

    def generate_plan(self) -> ExecutionPlan:
        """Analyze mappings and generate an optimized execution plan."""
        table_nodes = self._build_table_nodes()
        execution_order = self._compute_execution_order(table_nodes)
        recommended_batch = self._recommend_batch_size(table_nodes)
        total_time = self._estimate_total_time(table_nodes, execution_order)
        memory_estimate = self._estimate_memory(table_nodes, recommended_batch)
        workers = self._recommend_workers(execution_order)

        # Apply batch sizes
        for node in table_nodes:
            node.batch_size = self._table_batch_size(node, recommended_batch)

        # Memory warnings
        if memory_estimate > self._memory_budget:
            self._warnings.append(
                f"Estimated memory ({memory_estimate:.0f} MB) exceeds budget "
                f"({self._memory_budget} MB). Consider reducing batch size."
            )

        # Large table warnings
        for node in table_nodes:
            if node.row_count > 1_000_000:
                self._warnings.append(
                    f"Table '{node.table_name}' has {node.row_count:,} rows. "
                    f"Consider using incremental import."
                )

        plan = ExecutionPlan(
            tables=table_nodes,
            execution_order=execution_order,
            recommended_batch_size=recommended_batch,
            estimated_total_time_sec=total_time,
            estimated_memory_mb=memory_estimate,
            parallel_workers=workers,
            warnings=self._warnings,
        )

        logger.info(
            "execution_plan_generated",
            tables=len(table_nodes),
            batch_size=recommended_batch,
            estimated_time=round(total_time, 1),
            memory_mb=round(memory_estimate, 1),
            workers=workers,
        )
        return plan

    def _build_table_nodes(self) -> list[TableNode]:
        """Create TableNode objects from input tables."""
        nodes = []
        for t in self._tables:
            nodes.append(
                TableNode(
                    table_name=t["table_name"],
                    row_count=t.get("row_count", 0),
                    column_count=t.get("column_count", 0),
                    depends_on=t.get("depends_on", []),
                )
            )
        return nodes

    def _compute_execution_order(
        self, nodes: list[TableNode]
    ) -> list[list[str]]:
        """Compute execution order as parallel groups (topological levels)."""
        # Build adjacency
        graph: dict[str, set[str]] = {}
        in_degree: dict[str, int] = {}
        for node in nodes:
            graph.setdefault(node.table_name, set())
            in_degree.setdefault(node.table_name, 0)
            for dep in node.depends_on:
                graph.setdefault(dep, set())
                in_degree.setdefault(dep, 0)
                in_degree[node.table_name] += 1

        # Kahn's algorithm for levels
        levels: list[list[str]] = []
        available = [n for n, d in in_degree.items() if d == 0]

        group_idx = 0
        while available:
            levels.append(sorted(available))
            # Assign parallel group
            for node in nodes:
                if node.table_name in available:
                    node.parallel_group = group_idx
            group_idx += 1

            next_available = []
            for name in available:
                for node in nodes:
                    if name in node.depends_on:
                        in_degree[node.table_name] -= 1
                        if in_degree[node.table_name] == 0:
                            next_available.append(node.table_name)
            available = next_available

        return levels

    def _recommend_batch_size(self, nodes: list[TableNode]) -> int:
        """Recommend optimal batch size based on data characteristics."""
        if not nodes:
            return 500

        max_cols = max(n.column_count for n in nodes) if nodes else 10
        total_rows = sum(n.row_count for n in nodes)

        # Memory-based calculation
        bytes_per_row = max_cols * AVG_BYTES_PER_CELL + ROW_OVERHEAD_BYTES
        max_batch_by_memory = int(MAX_BATCH_MEMORY_BYTES / bytes_per_row)

        # Scale batch size with total data volume
        if total_rows < 1000:
            ideal = 100
        elif total_rows < 10_000:
            ideal = 250
        elif total_rows < 100_000:
            ideal = 500
        elif total_rows < 1_000_000:
            ideal = 1000
        else:
            ideal = 2000

        # Reduce for wide tables (many columns)
        if max_cols > 50:
            ideal = min(ideal, 250)
        elif max_cols > 100:
            ideal = min(ideal, 100)

        # Cap by memory
        result = min(ideal, max_batch_by_memory)
        return max(100, min(result, 5000))

    def _estimate_total_time(
        self,
        nodes: list[TableNode],
        execution_order: list[list[str]],
    ) -> float:
        """Estimate total execution time in seconds."""
        node_map = {n.table_name: n for n in nodes}
        total = 0.0

        for level in execution_order:
            # In a parallel level, time = max of individual times
            level_times = []
            for name in level:
                node = node_map.get(name)
                if not node:
                    continue
                # Base time: rows / throughput
                base_time = node.row_count / BASELINE_ROWS_PER_SEC
                # Transform overhead
                transform_time = (
                    node.row_count * self._transform_count * TRANSFORM_OVERHEAD_MS / 1000
                )
                # FK lookup overhead (estimated unique lookups)
                fk_time = self._fk_count * FK_LOOKUP_OVERHEAD_MS / 1000
                node_time = base_time + transform_time + fk_time
                node.estimated_time_sec = node_time
                level_times.append(node_time)

            if level_times:
                total += max(level_times)  # Parallel = slowest in group

        return total

    def _estimate_memory(
        self, nodes: list[TableNode], batch_size: int
    ) -> float:
        """Estimate peak memory usage in MB."""
        if not nodes:
            return 0.0

        max_cols = max(n.column_count for n in nodes)
        bytes_per_row = max_cols * AVG_BYTES_PER_CELL + ROW_OVERHEAD_BYTES

        # Memory for one batch + FK cache + overhead
        batch_memory = batch_size * bytes_per_row
        fk_cache_memory = self._fk_count * 1024  # ~1KB per cached FK
        overhead = 50 * 1024 * 1024  # 50 MB baseline

        total_bytes = batch_memory + fk_cache_memory + overhead
        return total_bytes / (1024 * 1024)

    def _recommend_workers(self, execution_order: list[list[str]]) -> int:
        """Recommend number of parallel workers."""
        if not execution_order:
            return 1
        max_parallel = max(len(level) for level in execution_order)
        return min(max_parallel, self._max_workers)

    @staticmethod
    def _table_batch_size(node: TableNode, default: int) -> int:
        """Compute per-table batch size (may differ from global recommendation)."""
        if node.row_count < 100:
            return node.row_count or default
        if node.column_count > 80:
            return min(default, 200)
        return default
