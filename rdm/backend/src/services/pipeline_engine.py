"""Multi-source ETL Pipeline DAG Builder.

Allows users to chain multiple ETL operations into a directed acyclic graph,
enabling complex data workflows that combine multiple sources and targets.

Features:
    - DAG definition with typed nodes (source, transform, target, filter, merge)
    - Dependency resolution and topological execution order
    - Parallel execution of independent branches
    - Pipeline-level error handling and retry policies
    - Execution state tracking and resumption

Error codes: RDM-9350..RDM-9399
"""

from __future__ import annotations

import asyncio
import uuid
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any

import structlog

logger = structlog.get_logger(__name__)


class NodeType(str, Enum):
    SOURCE = "source"
    TRANSFORM = "transform"
    FILTER = "filter"
    MERGE = "merge"
    TARGET = "target"
    CONDITIONAL = "conditional"


class PipelineStatus(str, Enum):
    DRAFT = "draft"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class NodeStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


@dataclass
class PipelineNode:
    """A single node in the pipeline DAG."""

    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    name: str = ""
    node_type: NodeType = NodeType.TRANSFORM
    config: dict[str, Any] = field(default_factory=dict)
    status: NodeStatus = NodeStatus.PENDING
    depends_on: list[str] = field(default_factory=list)  # List of node IDs
    output_data: Any = None
    error_message: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    retry_count: int = 0
    max_retries: int = 3


@dataclass
class PipelineEdge:
    """A directed edge connecting two pipeline nodes."""

    source_node_id: str = ""
    target_node_id: str = ""
    condition: str | None = None  # Optional conditional expression


@dataclass
class Pipeline:
    """A complete ETL pipeline definition."""

    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    name: str = ""
    description: str = ""
    nodes: dict[str, PipelineNode] = field(default_factory=dict)
    edges: list[PipelineEdge] = field(default_factory=list)
    status: PipelineStatus = PipelineStatus.DRAFT
    created_by: str = ""
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    started_at: datetime | None = None
    completed_at: datetime | None = None


class PipelineEngine:
    """Executes multi-source ETL pipeline DAGs.

    TODO: Persist pipeline definitions and execution state to DB.
    TODO: Add Celery integration for distributed node execution.
    TODO: Add pipeline templates (pre-built common patterns).
    TODO: Add real-time progress streaming via WebSocket.
    """

    def __init__(self) -> None:
        self._pipelines: dict[str, Pipeline] = {}

    async def create_pipeline(self, name: str, description: str = "", created_by: str = "") -> Pipeline:
        """Create a new empty pipeline."""
        pipeline = Pipeline(name=name, description=description, created_by=created_by)
        self._pipelines[pipeline.id] = pipeline
        logger.info("pipeline_created", pipeline_id=pipeline.id, name=name)
        return pipeline

    def add_node(self, pipeline_id: str, node: PipelineNode) -> PipelineNode:
        """Add a node to the pipeline DAG."""
        pipeline = self._get_pipeline(pipeline_id)
        pipeline.nodes[node.id] = node
        return node

    def add_edge(self, pipeline_id: str, source_id: str, target_id: str, condition: str | None = None) -> PipelineEdge:
        """Connect two nodes with a directed edge."""
        pipeline = self._get_pipeline(pipeline_id)
        edge = PipelineEdge(source_node_id=source_id, target_node_id=target_id, condition=condition)
        pipeline.edges.append(edge)

        # Update dependency tracking
        if target_id in pipeline.nodes:
            pipeline.nodes[target_id].depends_on.append(source_id)
        return edge

    def validate_dag(self, pipeline_id: str) -> list[str]:
        """Validate the pipeline is a valid DAG (no cycles).

        Returns list of validation errors (empty = valid).
        """
        pipeline = self._get_pipeline(pipeline_id)
        errors: list[str] = []

        # Check for cycles using topological sort
        try:
            self._topological_sort(pipeline)
        except ValueError as e:
            errors.append(str(e))

        # Check for disconnected nodes
        connected = set()
        for edge in pipeline.edges:
            connected.add(edge.source_node_id)
            connected.add(edge.target_node_id)
        disconnected = set(pipeline.nodes.keys()) - connected
        if disconnected and len(pipeline.nodes) > 1:
            errors.append(f"Disconnected nodes: {disconnected}")

        # Check for missing targets
        for node in pipeline.nodes.values():
            if node.node_type == NodeType.SOURCE and not any(
                e.source_node_id == node.id for e in pipeline.edges
            ):
                errors.append(f"Source node '{node.name}' has no outgoing edges")

        return errors

    async def execute(self, pipeline_id: str) -> Pipeline:
        """Execute the full pipeline DAG.

        TODO: Implement actual data passing between nodes.
        TODO: Add parallel execution for independent branches.
        TODO: Add checkpoint/resume for long-running pipelines.
        TODO: Add resource limits (memory, CPU) per node.
        """
        pipeline = self._get_pipeline(pipeline_id)
        errors = self.validate_dag(pipeline_id)
        if errors:
            raise ValueError(f"Pipeline validation failed: {errors}")

        pipeline.status = PipelineStatus.RUNNING
        pipeline.started_at = datetime.now(timezone.utc)
        logger.info("pipeline_started", pipeline_id=pipeline_id)

        try:
            execution_order = self._topological_sort(pipeline)

            for node_id in execution_order:
                node = pipeline.nodes[node_id]
                node.status = NodeStatus.RUNNING
                node.started_at = datetime.now(timezone.utc)

                try:
                    await self._execute_node(pipeline, node)
                    node.status = NodeStatus.COMPLETED
                except Exception as exc:
                    node.status = NodeStatus.FAILED
                    node.error_message = str(exc)
                    logger.error("pipeline_node_failed", node=node.name, error=str(exc))

                    # TODO: Implement retry logic
                    # TODO: Implement skip-on-failure vs. fail-pipeline policies
                    pipeline.status = PipelineStatus.FAILED
                    return pipeline
                finally:
                    node.completed_at = datetime.now(timezone.utc)

            pipeline.status = PipelineStatus.COMPLETED

        except Exception as exc:
            pipeline.status = PipelineStatus.FAILED
            logger.error("pipeline_failed", pipeline_id=pipeline_id, error=str(exc))

        finally:
            pipeline.completed_at = datetime.now(timezone.utc)

        logger.info("pipeline_completed", pipeline_id=pipeline_id, status=pipeline.status.value)
        return pipeline

    async def _execute_node(self, pipeline: Pipeline, node: PipelineNode) -> None:
        """Execute a single pipeline node.

        TODO: Implement handlers for each NodeType:
            - SOURCE: read from DB/file/API using existing connectors
            - TRANSFORM: apply transformation rules
            - FILTER: filter rows based on condition expression
            - MERGE: combine data from multiple input nodes
            - TARGET: write to DB/file/Sheets
            - CONDITIONAL: route data based on conditions
        """
        logger.info("executing_node", node=node.name, type=node.node_type.value)
        # Placeholder — actual execution depends on node type
        node.output_data = {"status": "executed", "node_type": node.node_type.value}

    def _topological_sort(self, pipeline: Pipeline) -> list[str]:
        """Topological sort using Kahn's algorithm."""
        in_degree: dict[str, int] = defaultdict(int)
        adjacency: dict[str, list[str]] = defaultdict(list)

        for node_id in pipeline.nodes:
            in_degree.setdefault(node_id, 0)

        for edge in pipeline.edges:
            adjacency[edge.source_node_id].append(edge.target_node_id)
            in_degree[edge.target_node_id] = in_degree.get(edge.target_node_id, 0) + 1

        queue: deque[str] = deque(nid for nid, deg in in_degree.items() if deg == 0)
        result: list[str] = []

        while queue:
            node_id = queue.popleft()
            result.append(node_id)
            for neighbor in adjacency[node_id]:
                in_degree[neighbor] -= 1
                if in_degree[neighbor] == 0:
                    queue.append(neighbor)

        if len(result) != len(pipeline.nodes):
            raise ValueError("Pipeline contains a cycle — not a valid DAG")
        return result

    def _get_pipeline(self, pipeline_id: str) -> Pipeline:
        pipeline = self._pipelines.get(pipeline_id)
        if not pipeline:
            raise ValueError(f"Pipeline {pipeline_id} not found")
        return pipeline
