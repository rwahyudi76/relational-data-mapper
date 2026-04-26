"""Parallel Batch Executor — execute independent table inserts concurrently.

Provides:
    - Dependency-aware parallel execution
    - Worker pool with configurable concurrency
    - Parallel where no FK dependency exists between tables
    - Sequential for tables with FK dependencies

Usage:
    executor = ParallelExecutor(session, job, table_batches, target_conn)
    result = await executor.execute(max_workers=4)
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy import text

from src.services.db_connector import get_target_engine

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from src.models.job import Job

logger = structlog.get_logger(__name__)


@dataclass
class TableBatch:
    """A batch of rows destined for a specific table."""

    table_name: str
    rows: list[dict[str, Any]]
    depends_on: list[str] = field(default_factory=list)  # table names this depends on


@dataclass
class ParallelResult:
    """Result of parallel execution across multiple tables."""

    total_tables: int = 0
    completed_tables: int = 0
    total_rows: int = 0
    inserted_rows: int = 0
    failed_tables: list[str] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)
    elapsed_seconds: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_tables": self.total_tables,
            "completed_tables": self.completed_tables,
            "total_rows": self.total_rows,
            "inserted_rows": self.inserted_rows,
            "failed_tables": self.failed_tables,
            "error_count": len(self.errors),
            "elapsed_seconds": round(self.elapsed_seconds, 3),
        }


class ParallelExecutor:
    """Execute independent table inserts in parallel with dependency awareness."""

    def __init__(
        self,
        session: AsyncSession,
        job: Job,
        table_batches: list[TableBatch],
        target_connection: Any,
        *,
        max_workers: int = 4,
    ) -> None:
        self._session = session
        self._job = job
        self._batches = table_batches
        self._target_conn = target_connection
        self._max_workers = max(1, min(max_workers, 16))
        self._result = ParallelResult()
        self._completed_tables: set[str] = set()
        self._semaphore = asyncio.Semaphore(self._max_workers)

    async def execute(self) -> ParallelResult:
        """Run parallel execution respecting dependencies.

        Tables with no dependencies execute concurrently.
        Tables with dependencies wait for their prerequisite tables.
        """
        start = time.monotonic()
        self._result.total_tables = len(self._batches)
        self._result.total_rows = sum(len(b.rows) for b in self._batches)

        # Build dependency graph
        dep_graph = self._build_dependency_graph()

        # Execute in topological order with parallelism
        levels = self._topological_levels(dep_graph)

        for level in levels:
            # All tables in the same level can run in parallel
            tasks = [
                self._execute_table(batch)
                for batch in self._batches
                if batch.table_name in level
            ]
            results = await asyncio.gather(*tasks, return_exceptions=True)

            for table_name, result in zip(level, results, strict=False):
                if isinstance(result, Exception):
                    self._result.failed_tables.append(table_name)
                    self._result.errors.append({
                        "table": table_name,
                        "error": str(result),
                    })
                    logger.error(
                        "table_insert_failed",
                        table=table_name,
                        error=str(result),
                    )
                else:
                    self._completed_tables.add(table_name)
                    self._result.completed_tables += 1

        self._result.elapsed_seconds = time.monotonic() - start
        logger.info(
            "parallel_execution_complete",
            job_id=str(self._job.id),
            tables=self._result.completed_tables,
            rows=self._result.inserted_rows,
            elapsed=round(self._result.elapsed_seconds, 2),
        )
        return self._result

    async def _execute_table(self, batch: TableBatch) -> int:
        """Execute insert for a single table. Returns rows inserted."""
        async with self._semaphore:
            if not batch.rows:
                return 0

            target_engine = await get_target_engine(self._target_conn)
            columns = list(batch.rows[0].keys())
            col_names = ", ".join(columns)
            placeholders = ", ".join(f":{col}" for col in columns)
            stmt = text(
                f"INSERT INTO {batch.table_name} ({col_names}) "
                f"VALUES ({placeholders})"
            )

            inserted = 0
            # Process in sub-batches of 500
            sub_batch_size = 500
            for i in range(0, len(batch.rows), sub_batch_size):
                chunk = batch.rows[i : i + sub_batch_size]
                async with target_engine.begin() as conn:
                    await conn.execute(stmt, chunk)
                    inserted += len(chunk)

            self._result.inserted_rows += inserted
            logger.info(
                "table_insert_complete",
                table=batch.table_name,
                rows=inserted,
            )
            return inserted

    def _build_dependency_graph(self) -> dict[str, set[str]]:
        """Build adjacency list of table dependencies."""
        graph: dict[str, set[str]] = {}
        for batch in self._batches:
            graph.setdefault(batch.table_name, set())
            for dep in batch.depends_on:
                graph[batch.table_name].add(dep)
                graph.setdefault(dep, set())
        return graph

    @staticmethod
    def _topological_levels(graph: dict[str, set[str]]) -> list[set[str]]:
        """Compute topological levels (Kahn's algorithm).

        Returns a list of sets, where each set contains tables that can
        execute in parallel at that level.
        """
        in_degree: dict[str, int] = dict.fromkeys(graph, 0)
        for node, deps in graph.items():
            for _dep in deps:
                in_degree[node] = in_degree.get(node, 0) + 1

        # Start with nodes that have no dependencies
        levels: list[set[str]] = []
        current_level = {node for node, degree in in_degree.items() if degree == 0}

        while current_level:
            levels.append(current_level)
            next_level: set[str] = set()
            for node in graph:
                if node in current_level:
                    continue
                # Check if all dependencies are satisfied
                all_deps_met = all(
                    dep in current_level or any(dep in prev for prev in levels[:-1])
                    for dep in graph[node]
                )
                if all_deps_met and node not in {n for lvl in levels for n in lvl}:
                    next_level.add(node)
            current_level = next_level

        return levels
