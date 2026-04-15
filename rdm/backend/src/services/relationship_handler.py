"""FK Relationship Mapper.

Detects foreign key relationships from schema introspection, performs topological
sorting for insert order, resolves FK values, and handles circular references.

Error codes: RDM-3100..RDM-3119
"""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

import structlog

logger = structlog.get_logger(__name__)


class CircularRefStrategy(str, Enum):
    """How to handle circular FK references."""

    DEFERRED_CONSTRAINTS = "deferred_constraints"
    TWO_PASS_INSERT = "two_pass_insert"
    SET_NULL_THEN_UPDATE = "set_null_then_update"


@dataclass(frozen=True)
class ForeignKeyRelation:
    """A detected FK relationship between two tables."""

    source_table: str
    source_column: str
    target_table: str
    target_column: str
    constraint_name: str | None = None
    is_nullable: bool = False

    @property
    def is_self_referential(self) -> bool:
        return self.source_table == self.target_table


@dataclass
class RelationshipGraph:
    """Directed graph of table FK dependencies."""

    tables: set[str] = field(default_factory=set)
    edges: list[ForeignKeyRelation] = field(default_factory=list)
    adjacency: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    in_degree: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    circular_refs: list[tuple[str, ...]] = field(default_factory=list)


class RelationshipHandler:
    """Detect FK relationships, sort tables for insertion, resolve FK values."""

    def __init__(self) -> None:
        self._fk_cache: dict[str, dict[str, Any]] = {}

    # ── Schema Introspection ──────────────────────────────────────────────

    def detect_relationships(
        self,
        schema: dict[str, Any],
    ) -> list[ForeignKeyRelation]:
        """Extract FK relationships from a schema introspection result.

        Expected schema format:
            {
                "tables": {
                    "orders": {
                        "columns": { ... },
                        "foreign_keys": [
                            {
                                "column": "customer_id",
                                "references_table": "customers",
                                "references_column": "id",
                                "constraint_name": "fk_orders_customer",
                                "nullable": false
                            }
                        ]
                    }
                }
            }
        """
        relations: list[ForeignKeyRelation] = []
        tables = schema.get("tables", {})

        for table_name, table_def in tables.items():
            for fk in table_def.get("foreign_keys", []):
                rel = ForeignKeyRelation(
                    source_table=table_name,
                    source_column=fk["column"],
                    target_table=fk["references_table"],
                    target_column=fk["references_column"],
                    constraint_name=fk.get("constraint_name"),
                    is_nullable=fk.get("nullable", False),
                )
                relations.append(rel)

        logger.info(
            "fk_relationships_detected",
            count=len(relations),
            tables=len(tables),
        )
        return relations

    # ── Dependency Graph ──────────────────────────────────────────────────

    def build_dependency_graph(
        self,
        relations: list[ForeignKeyRelation],
        tables: set[str] | None = None,
    ) -> RelationshipGraph:
        """Build a directed dependency graph from FK relationships.

        An edge from A -> B means A depends on B (A has an FK pointing to B),
        so B must be inserted before A.
        """
        graph = RelationshipGraph()

        if tables:
            graph.tables = set(tables)

        for rel in relations:
            graph.tables.add(rel.source_table)
            graph.tables.add(rel.target_table)
            graph.edges.append(rel)

            if not rel.is_self_referential:
                # source depends on target: target must come first
                graph.adjacency[rel.target_table].add(rel.source_table)
                graph.in_degree[rel.source_table] = (
                    graph.in_degree.get(rel.source_table, 0) + 1
                )

        # Ensure all tables have an in_degree entry
        for table in graph.tables:
            graph.in_degree.setdefault(table, 0)

        # Detect circular references
        graph.circular_refs = self._detect_cycles(graph)

        return graph

    # ── Topological Sort (Kahn's Algorithm) ───────────────────────────────

    def topological_sort(
        self,
        graph: RelationshipGraph,
    ) -> list[str]:
        """Return tables in insertion order using Kahn's algorithm.

        Tables with no dependencies come first. If circular references exist,
        they are appended at the end with a warning.

        Returns:
            Ordered list of table names for safe insertion.

        Raises:
            ValueError: If the graph cannot be resolved (unbreakable cycle).
        """
        in_degree = dict(graph.in_degree)
        adj = defaultdict(set)
        for target, dependents in graph.adjacency.items():
            for dep in dependents:
                adj[target].add(dep)

        queue: deque[str] = deque()
        for table in graph.tables:
            if in_degree.get(table, 0) == 0:
                queue.append(table)

        sorted_order: list[str] = []

        while queue:
            table = queue.popleft()
            sorted_order.append(table)

            for dependent in adj.get(table, set()):
                in_degree[dependent] -= 1
                if in_degree[dependent] == 0:
                    queue.append(dependent)

        # Handle remaining (cycle members)
        remaining = graph.tables - set(sorted_order)
        if remaining:
            logger.warning(
                "circular_dependency_detected",
                tables=sorted(remaining),
                hint="These tables have circular FK references; "
                "deferred constraints or multi-pass inserts required.",
            )
            # Append cycle members in alphabetical order for determinism
            sorted_order.extend(sorted(remaining))

        return sorted_order

    # ── Insert If Not Exists (Lookup Tables) ──────────────────────────────

    def build_insert_if_not_exists_sql(
        self,
        table: str,
        columns: list[str],
        unique_columns: list[str],
        *,
        dialect: str = "postgresql",
    ) -> str:
        """Generate INSERT ... ON CONFLICT DO NOTHING or equivalent.

        Args:
            table: Target table name.
            columns: All columns to insert.
            unique_columns: Columns forming the unique constraint.
            dialect: 'postgresql' or 'mysql'.
        """
        col_list = ", ".join(columns)
        placeholders = ", ".join(f":{c}" for c in columns)

        if dialect == "postgresql":
            conflict_cols = ", ".join(unique_columns)
            return (
                f"INSERT INTO {table} ({col_list}) "
                f"VALUES ({placeholders}) "
                f"ON CONFLICT ({conflict_cols}) DO NOTHING"
            )
        elif dialect == "mysql":
            return (
                f"INSERT IGNORE INTO {table} ({col_list}) "
                f"VALUES ({placeholders})"
            )
        else:
            raise ValueError(f"Unsupported dialect: {dialect}")

    # ── FK Value Resolution ───────────────────────────────────────────────

    def resolve_fk_value(
        self,
        source_value: Any,
        lookup_map: dict[Any, Any],
        *,
        relation: ForeignKeyRelation,
        strict: bool = True,
    ) -> Any | None:
        """Map a source value to its FK ID using a lookup map.

        Args:
            source_value: The value from the source data.
            lookup_map: Dict mapping source values to target PKs.
            relation: The FK relationship context.
            strict: If True, raise on missing mapping.

        Returns:
            Resolved FK ID or None if nullable and not found.
        """
        if source_value is None:
            return None

        resolved = lookup_map.get(source_value)

        if resolved is None:
            if strict and not relation.is_nullable:
                raise ValueError(
                    f"FK resolution failed: {relation.source_table}."
                    f"{relation.source_column} value '{source_value}' "
                    f"not found in {relation.target_table}."
                    f"{relation.target_column}"
                )
            logger.debug(
                "fk_value_not_resolved",
                source_value=source_value,
                relation=f"{relation.source_table}.{relation.source_column}",
            )
            return None

        return resolved

    def batch_resolve_fk_values(
        self,
        rows: list[dict[str, Any]],
        column: str,
        lookup_map: dict[Any, Any],
        *,
        relation: ForeignKeyRelation,
        strict: bool = True,
    ) -> list[dict[str, Any]]:
        """Resolve FK values for an entire batch of rows.

        Mutates rows in place and returns them.
        """
        resolved_count = 0
        missing_count = 0

        for row in rows:
            source_val = row.get(column)
            resolved = self.resolve_fk_value(
                source_val,
                lookup_map,
                relation=relation,
                strict=strict,
            )
            if resolved is not None:
                row[column] = resolved
                resolved_count += 1
            elif source_val is not None:
                missing_count += 1

        logger.info(
            "batch_fk_resolution_complete",
            column=column,
            total=len(rows),
            resolved=resolved_count,
            missing=missing_count,
        )
        return rows

    # ── Circular Reference Handling ───────────────────────────────────────

    def build_deferred_constraint_sql(
        self,
        relations: list[ForeignKeyRelation],
        *,
        dialect: str = "postgresql",
    ) -> list[str]:
        """Generate SQL statements for deferred FK constraints.

        Only PostgreSQL supports SET CONSTRAINTS ... DEFERRED natively.
        For MySQL, returns ALTER TABLE statements to drop/re-add constraints.
        """
        statements: list[str] = []

        if dialect == "postgresql":
            for rel in relations:
                if rel.constraint_name:
                    statements.append(
                        f"SET CONSTRAINTS {rel.constraint_name} DEFERRED"
                    )
        elif dialect == "mysql":
            statements.append("SET FOREIGN_KEY_CHECKS = 0")
            # Re-enable after inserts
            # Caller is responsible for appending: SET FOREIGN_KEY_CHECKS = 1
        else:
            raise ValueError(f"Unsupported dialect: {dialect}")

        return statements

    def plan_two_pass_insert(
        self,
        relation: ForeignKeyRelation,
    ) -> dict[str, str]:
        """Plan a two-pass insert strategy for circular refs.

        Pass 1: Insert rows with the FK column set to NULL.
        Pass 2: UPDATE the FK column after all rows are inserted.
        """
        return {
            "pass_1": (
                f"INSERT with {relation.source_column} = NULL "
                f"(must be nullable or temporarily allow NULL)"
            ),
            "pass_2": (
                f"UPDATE {relation.source_table} "
                f"SET {relation.source_column} = <resolved_id> "
                f"WHERE <match_condition>"
            ),
            "strategy": CircularRefStrategy.TWO_PASS_INSERT.value,
        }

    # ── FK Cache ──────────────────────────────────────────────────────────

    def cache_lookup(
        self,
        table: str,
        column: str,
        lookup_map: dict[Any, Any],
    ) -> None:
        """Cache a FK lookup map for reuse across batches."""
        cache_key = f"{table}.{column}"
        self._fk_cache[cache_key] = lookup_map
        logger.debug("fk_lookup_cached", key=cache_key, size=len(lookup_map))

    def get_cached_lookup(
        self,
        table: str,
        column: str,
    ) -> dict[Any, Any] | None:
        """Retrieve a cached FK lookup map."""
        cache_key = f"{table}.{column}"
        return self._fk_cache.get(cache_key)

    def clear_cache(self) -> None:
        """Clear all cached FK lookups."""
        self._fk_cache.clear()

    # ── Internal helpers ──────────────────────────────────────────────────

    def _detect_cycles(self, graph: RelationshipGraph) -> list[tuple[str, ...]]:
        """Detect cycles in the dependency graph using DFS."""
        WHITE, GRAY, BLACK = 0, 1, 2
        color: dict[str, int] = {t: WHITE for t in graph.tables}
        parent: dict[str, str | None] = {t: None for t in graph.tables}
        cycles: list[tuple[str, ...]] = []

        def dfs(u: str) -> None:
            color[u] = GRAY
            for v in graph.adjacency.get(u, set()):
                if color[v] == GRAY:
                    # Back edge → cycle
                    cycle = [v, u]
                    node = u
                    while parent.get(node) and parent[node] != v:
                        node = parent[node]  # type: ignore[assignment]
                        cycle.append(node)
                    cycles.append(tuple(reversed(cycle)))
                elif color[v] == WHITE:
                    parent[v] = u
                    dfs(v)
            color[u] = BLACK

        for table in graph.tables:
            if color[table] == WHITE:
                dfs(table)

        return cycles


# Module-level singleton
relationship_handler = RelationshipHandler()
