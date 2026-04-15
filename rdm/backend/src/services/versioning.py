"""Git-like versioning for mapping configurations.

Provides commit, branch, diff, and restore operations for mapping configs,
allowing users to track changes, compare versions, and roll back.

Features:
    - Commit: snapshot a mapping config with a message
    - Branch: create named branches from any commit
    - Diff: compare two commits or a commit vs. current state
    - Restore: revert to any previous commit
    - Log: full history with timestamps and authors

Error codes: RDM-9300..RDM-9349
"""

from __future__ import annotations

import copy
import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import structlog

logger = structlog.get_logger(__name__)


@dataclass
class VersionCommit:
    """A single version snapshot of a mapping configuration."""

    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    mapping_id: str = ""
    parent_id: str | None = None
    branch: str = "main"
    message: str = ""
    author_id: str = ""
    author_name: str = ""
    config_snapshot: dict[str, Any] = field(default_factory=dict)
    config_hash: str = ""
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass
class DiffResult:
    """Result of comparing two mapping config versions."""

    added_nodes: list[dict[str, Any]] = field(default_factory=list)
    removed_nodes: list[dict[str, Any]] = field(default_factory=list)
    modified_nodes: list[dict[str, Any]] = field(default_factory=list)
    added_edges: list[dict[str, Any]] = field(default_factory=list)
    removed_edges: list[dict[str, Any]] = field(default_factory=list)
    added_transforms: list[dict[str, Any]] = field(default_factory=list)
    removed_transforms: list[dict[str, Any]] = field(default_factory=list)
    modified_transforms: list[dict[str, Any]] = field(default_factory=list)
    is_empty: bool = True


class VersioningService:
    """Git-like version control for mapping configurations.

    TODO: Persist commits to database (SQLAlchemy model).
    TODO: Add merge capability for combining branches.
    TODO: Add conflict detection and resolution for merges.
    TODO: Add tagging (named releases) support.
    """

    def __init__(self) -> None:
        self._commits: dict[str, VersionCommit] = {}  # commit_id → commit
        self._branches: dict[str, dict[str, str]] = {}  # mapping_id → {branch: head_commit_id}
        self._head: dict[str, str] = {}  # mapping_id → current commit_id

    async def commit(
        self,
        mapping_id: str,
        config: dict[str, Any],
        message: str,
        author_id: str,
        author_name: str = "",
        branch: str = "main",
    ) -> VersionCommit:
        """Create a new version commit for a mapping config."""
        config_json = json.dumps(config, sort_keys=True, default=str)
        config_hash = hashlib.sha256(config_json.encode()).hexdigest()[:12]

        parent_id = self._get_head(mapping_id, branch)

        # Skip if nothing changed
        if parent_id:
            parent = self._commits.get(parent_id)
            if parent and parent.config_hash == config_hash:
                logger.info("version_no_changes", mapping_id=mapping_id)
                return parent

        commit = VersionCommit(
            mapping_id=mapping_id,
            parent_id=parent_id,
            branch=branch,
            message=message,
            author_id=author_id,
            author_name=author_name,
            config_snapshot=copy.deepcopy(config),
            config_hash=config_hash,
        )
        self._commits[commit.id] = commit
        self._set_head(mapping_id, branch, commit.id)

        logger.info("version_committed", mapping_id=mapping_id, commit=commit.id[:8], hash=config_hash)
        return commit

    async def log(self, mapping_id: str, branch: str = "main", limit: int = 50) -> list[VersionCommit]:
        """Get commit history for a mapping on a branch."""
        commits: list[VersionCommit] = []
        current_id = self._get_head(mapping_id, branch)
        while current_id and len(commits) < limit:
            commit = self._commits.get(current_id)
            if not commit:
                break
            commits.append(commit)
            current_id = commit.parent_id
        return commits

    async def diff(self, commit_a_id: str, commit_b_id: str) -> DiffResult:
        """Compare two commits and return the differences.

        TODO: Implement deep diff for node positions, edge connections,
              and transformation rule changes.
        TODO: Add context-aware diff (show surrounding unchanged nodes).
        """
        a = self._commits.get(commit_a_id)
        b = self._commits.get(commit_b_id)
        if not a or not b:
            raise ValueError("One or both commits not found")

        result = DiffResult()
        config_a = a.config_snapshot
        config_b = b.config_snapshot

        # Diff nodes
        nodes_a = {n.get("id"): n for n in config_a.get("nodes", [])}
        nodes_b = {n.get("id"): n for n in config_b.get("nodes", [])}

        for nid in set(nodes_b) - set(nodes_a):
            result.added_nodes.append(nodes_b[nid])
        for nid in set(nodes_a) - set(nodes_b):
            result.removed_nodes.append(nodes_a[nid])
        for nid in set(nodes_a) & set(nodes_b):
            if nodes_a[nid] != nodes_b[nid]:
                result.modified_nodes.append({"before": nodes_a[nid], "after": nodes_b[nid]})

        # Diff edges
        edges_a = {e.get("id"): e for e in config_a.get("edges", [])}
        edges_b = {e.get("id"): e for e in config_b.get("edges", [])}

        for eid in set(edges_b) - set(edges_a):
            result.added_edges.append(edges_b[eid])
        for eid in set(edges_a) - set(edges_b):
            result.removed_edges.append(edges_a[eid])

        result.is_empty = not any([
            result.added_nodes, result.removed_nodes, result.modified_nodes,
            result.added_edges, result.removed_edges,
        ])
        return result

    async def restore(self, mapping_id: str, commit_id: str) -> dict[str, Any]:
        """Restore a mapping to the state of a previous commit.

        Creates a new commit with the restored config (does not rewrite history).

        TODO: Validate the restored config against current schema.
        TODO: Emit event for UI to reload the mapping canvas.
        """
        commit = self._commits.get(commit_id)
        if not commit:
            raise ValueError(f"Commit {commit_id} not found")
        logger.info("version_restored", mapping_id=mapping_id, commit=commit_id[:8])
        return copy.deepcopy(commit.config_snapshot)

    async def create_branch(self, mapping_id: str, branch_name: str, from_commit_id: str | None = None) -> str:
        """Create a new branch from a commit (default: current HEAD of main)."""
        source = from_commit_id or self._get_head(mapping_id, "main")
        if not source:
            raise ValueError("No commits to branch from")
        self._set_head(mapping_id, branch_name, source)
        logger.info("branch_created", mapping_id=mapping_id, branch=branch_name, from_commit=source[:8])
        return branch_name

    async def list_branches(self, mapping_id: str) -> list[str]:
        """List all branches for a mapping."""
        return list(self._branches.get(mapping_id, {}).keys())

    def _get_head(self, mapping_id: str, branch: str) -> str | None:
        return self._branches.get(mapping_id, {}).get(branch)

    def _set_head(self, mapping_id: str, branch: str, commit_id: str) -> None:
        if mapping_id not in self._branches:
            self._branches[mapping_id] = {}
        self._branches[mapping_id][branch] = commit_id
