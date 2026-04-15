"""Job Dependency DAG — define and execute jobs in dependency order.

Provides:
    - Define job execution order as a directed acyclic graph
    - Auto-trigger dependent jobs on completion
    - Failure propagation: skip dependents when a parent fails
    - Cycle detection

Usage:
    dag = JobDAG()
    dag.add_job("load_users", job_config={...})
    dag.add_job("load_orders", depends_on=["load_users"], job_config={...})
    plan = dag.get_execution_plan()
    await dag.execute(session)
"""

from __future__ import annotations

import uuid
from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from src.errors.base import ValidationError
from src.models.job import Job, JobStatus, JobType

logger = structlog.get_logger(__name__)


@dataclass
class DAGNode:
    """A node in the job dependency graph."""

    name: str
    job_config: dict[str, Any] = field(default_factory=dict)
    depends_on: list[str] = field(default_factory=list)
    job_id: uuid.UUID | None = None
    status: str = "pending"  # pending, running, completed, failed, skipped


@dataclass
class DAGExecutionPlan:
    """Execution plan derived from the DAG."""

    levels: list[list[str]]  # Parallel groups in execution order
    total_jobs: int
    has_cycles: bool
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "levels": self.levels,
            "total_jobs": self.total_jobs,
            "has_cycles": self.has_cycles,
            "warnings": self.warnings,
        }


class JobDAG:
    """Directed acyclic graph for job execution ordering."""

    def __init__(self) -> None:
        self._nodes: dict[str, DAGNode] = {}
        self._adjacency: dict[str, set[str]] = defaultdict(set)  # parent -> children

    def add_job(
        self,
        name: str,
        *,
        depends_on: list[str] | None = None,
        job_config: dict[str, Any] | None = None,
    ) -> None:
        """Add a job to the DAG.

        Args:
            name: Unique name for this job node.
            depends_on: List of job names this job depends on.
            job_config: Configuration dict for the job.
        """
        if name in self._nodes:
            raise ValidationError(
                f"Job '{name}' already exists in DAG",
                code="RDM-4030",
            )

        node = DAGNode(
            name=name,
            job_config=job_config or {},
            depends_on=depends_on or [],
        )
        self._nodes[name] = node

        # Build reverse adjacency (parent -> children)
        for dep in node.depends_on:
            self._adjacency[dep].add(name)

    def remove_job(self, name: str) -> None:
        """Remove a job from the DAG."""
        if name not in self._nodes:
            return
        node = self._nodes.pop(name)
        # Remove from adjacency
        for dep in node.depends_on:
            self._adjacency[dep].discard(name)
        self._adjacency.pop(name, None)
        # Remove as dependency from others
        for other_name, other_node in self._nodes.items():
            if name in other_node.depends_on:
                other_node.depends_on.remove(name)

    def has_cycle(self) -> bool:
        """Detect if the DAG contains a cycle."""
        visited: set[str] = set()
        rec_stack: set[str] = set()

        def _dfs(node_name: str) -> bool:
            visited.add(node_name)
            rec_stack.add(node_name)
            for child in self._adjacency.get(node_name, set()):
                if child not in visited:
                    if _dfs(child):
                        return True
                elif child in rec_stack:
                    return True
            rec_stack.discard(node_name)
            return False

        for name in self._nodes:
            if name not in visited:
                if _dfs(name):
                    return True
        return False

    def get_execution_plan(self) -> DAGExecutionPlan:
        """Compute the execution plan (topological levels).

        Returns parallel groups: jobs in the same group can execute concurrently.
        """
        if self.has_cycle():
            return DAGExecutionPlan(
                levels=[],
                total_jobs=len(self._nodes),
                has_cycles=True,
                warnings=["DAG contains a cycle. Cannot generate execution plan."],
            )

        # Kahn's algorithm
        in_degree: dict[str, int] = {name: 0 for name in self._nodes}
        for name, node in self._nodes.items():
            for dep in node.depends_on:
                if dep in in_degree:
                    in_degree[name] += 1

        levels: list[list[str]] = []
        queue: deque[str] = deque(
            name for name, degree in in_degree.items() if degree == 0
        )

        processed: set[str] = set()

        while queue:
            level: list[str] = []
            next_queue: deque[str] = deque()

            while queue:
                name = queue.popleft()
                level.append(name)
                processed.add(name)

                for child in self._adjacency.get(name, set()):
                    in_degree[child] -= 1
                    if in_degree[child] == 0:
                        next_queue.append(child)

            if level:
                levels.append(sorted(level))
            queue = next_queue

        # Check for unprocessed nodes (should not happen if no cycles)
        warnings = []
        unprocessed = set(self._nodes.keys()) - processed
        if unprocessed:
            warnings.append(
                f"Unprocessed nodes (missing dependencies?): {sorted(unprocessed)}"
            )

        return DAGExecutionPlan(
            levels=levels,
            total_jobs=len(self._nodes),
            has_cycles=False,
            warnings=warnings,
        )

    async def execute(
        self,
        session: AsyncSession,
        *,
        project_id: uuid.UUID,
        initiated_by: uuid.UUID,
        propagate_failure: bool = True,
    ) -> dict[str, Any]:
        """Execute all jobs in the DAG in dependency order.

        Args:
            session: Database session.
            project_id: Project to create jobs under.
            initiated_by: User who initiated the DAG execution.
            propagate_failure: If True, skip dependents when a parent fails.

        Returns:
            Summary dict with status of each node.
        """
        plan = self.get_execution_plan()
        if plan.has_cycles:
            raise ValidationError(
                "Cannot execute DAG with cycles",
                code="RDM-4031",
            )

        results: dict[str, dict[str, Any]] = {}
        failed_nodes: set[str] = set()

        for level in plan.levels:
            for name in level:
                node = self._nodes[name]

                # Check if any parent failed
                if propagate_failure:
                    parent_failed = any(
                        dep in failed_nodes for dep in node.depends_on
                    )
                    if parent_failed:
                        node.status = "skipped"
                        results[name] = {
                            "status": "skipped",
                            "reason": "parent_failed",
                        }
                        logger.info("dag_job_skipped", name=name, reason="parent_failed")
                        continue

                # Create and enqueue job
                try:
                    job = Job(
                        project_id=project_id,
                        mapping_id=uuid.UUID(node.job_config["mapping_id"])
                        if "mapping_id" in node.job_config else None,
                        initiated_by=initiated_by,
                        job_type=JobType(
                            node.job_config.get("job_type", "full_migration")
                        ),
                        status=JobStatus.PENDING,
                        config={
                            **node.job_config,
                            "dag_node": name,
                            "dag_level": plan.levels.index(level),
                        },
                    )
                    session.add(job)
                    await session.flush()
                    node.job_id = job.id

                    # Enqueue
                    from src.tasks.etl_task import run_etl_job
                    task = run_etl_job.delay(str(job.id))
                    job.celery_task_id = task.id
                    job.status = JobStatus.QUEUED
                    await session.flush()

                    node.status = "queued"
                    results[name] = {
                        "status": "queued",
                        "job_id": str(job.id),
                        "celery_task_id": task.id,
                    }
                    logger.info(
                        "dag_job_queued",
                        name=name,
                        job_id=str(job.id),
                    )

                except Exception as exc:
                    node.status = "failed"
                    failed_nodes.add(name)
                    results[name] = {
                        "status": "failed",
                        "error": str(exc),
                    }
                    logger.error(
                        "dag_job_creation_failed",
                        name=name,
                        error=str(exc),
                    )

        return {
            "total_jobs": len(self._nodes),
            "levels": plan.levels,
            "results": results,
            "failed_count": len(failed_nodes),
        }

    def to_dict(self) -> dict[str, Any]:
        """Serialize the DAG structure."""
        return {
            "nodes": {
                name: {
                    "depends_on": node.depends_on,
                    "status": node.status,
                    "job_id": str(node.job_id) if node.job_id else None,
                }
                for name, node in self._nodes.items()
            },
            "plan": self.get_execution_plan().to_dict(),
        }

    @classmethod
    def from_config(cls, config: list[dict[str, Any]]) -> JobDAG:
        """Build a DAG from a list of job configs.

        Each config dict: {"name": "...", "depends_on": [...], "job_config": {...}}
        """
        dag = cls()
        for item in config:
            dag.add_job(
                name=item["name"],
                depends_on=item.get("depends_on"),
                job_config=item.get("job_config", {}),
            )
        return dag
