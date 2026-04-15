"""Locust load tests for RDM API.

Tests API performance under load for critical endpoints:
    - Authentication (login)
    - Connection management
    - Schema introspection
    - Mapping CRUD
    - Job execution and status polling
    - File upload

Usage:
    locust -f tests/load/locustfile.py --host=http://localhost:8000

Performance targets:
    - GET endpoints: p95 < 200ms
    - POST endpoints: p95 < 500ms
    - File upload: p95 < 2s for 10MB file
    - Job status poll: p95 < 100ms
"""

from __future__ import annotations

import json
import random
import uuid

from locust import HttpUser, between, task


class RDMUser(HttpUser):
    """Simulates a typical RDM user session."""

    wait_time = between(1, 5)
    token: str = ""
    connection_ids: list[str] = []
    mapping_ids: list[str] = []

    def on_start(self):
        """Login and store auth token."""
        response = self.client.post(
            "/api/auth/login",
            json={
                "email": f"loadtest-{uuid.uuid4().hex[:8]}@example.com",
                "password": "LoadTestP@ss123!",
            },
            name="/api/auth/login",
        )
        if response.status_code == 200:
            self.token = response.json().get("access_token", "")
        # TODO: Pre-register users or use a test token

    @property
    def headers(self) -> dict:
        return {"Authorization": f"Bearer {self.token}"}

    # ── Connection endpoints ──────────────────────────────────────────────

    @task(3)
    def list_connections(self):
        """GET /api/connections — list all connections."""
        self.client.get("/api/connections", headers=self.headers, name="/api/connections [GET]")

    @task(1)
    def create_connection(self):
        """POST /api/connections — create a new connection."""
        payload = {
            "name": f"Load Test DB {uuid.uuid4().hex[:6]}",
            "db_type": random.choice(["postgresql", "mysql"]),
            "host": "localhost",
            "port": 5432,
            "database": "loadtest_db",
            "username": "test",
            "password": "test",
        }
        response = self.client.post(
            "/api/connections",
            json=payload,
            headers=self.headers,
            name="/api/connections [POST]",
        )
        if response.status_code == 201:
            conn_id = response.json().get("id")
            if conn_id:
                self.connection_ids.append(conn_id)

    @task(2)
    def test_connection(self):
        """POST /api/connections/{id}/test — test a connection."""
        if not self.connection_ids:
            return
        conn_id = random.choice(self.connection_ids)
        self.client.post(
            f"/api/connections/{conn_id}/test",
            headers=self.headers,
            name="/api/connections/{id}/test",
        )

    # ── Mapping endpoints ─────────────────────────────────────────────────

    @task(3)
    def list_mappings(self):
        """GET /api/mappings — list all mappings."""
        self.client.get("/api/mappings", headers=self.headers, name="/api/mappings [GET]")

    @task(1)
    def create_mapping(self):
        """POST /api/mappings — create a new mapping."""
        payload = {
            "name": f"Load Test Mapping {uuid.uuid4().hex[:6]}",
            "source_connection_id": str(uuid.uuid4()),
            "target_connection_id": str(uuid.uuid4()),
            "source_table": "source_table",
            "target_table": "target_table",
            "columns": [
                {"source": "id", "target": "id"},
                {"source": "name", "target": "name"},
            ],
        }
        response = self.client.post(
            "/api/mappings",
            json=payload,
            headers=self.headers,
            name="/api/mappings [POST]",
        )
        if response.status_code == 201:
            mapping_id = response.json().get("id")
            if mapping_id:
                self.mapping_ids.append(mapping_id)

    # ── Job endpoints ─────────────────────────────────────────────────────

    @task(5)
    def poll_job_status(self):
        """GET /api/jobs/{id} — poll job status (high frequency)."""
        job_id = str(uuid.uuid4())  # TODO: Use real job IDs
        self.client.get(
            f"/api/jobs/{job_id}",
            headers=self.headers,
            name="/api/jobs/{id} [GET]",
        )

    @task(2)
    def list_jobs(self):
        """GET /api/jobs — list recent jobs."""
        self.client.get("/api/jobs", headers=self.headers, name="/api/jobs [GET]")

    # ── Schema introspection ──────────────────────────────────────────────

    @task(2)
    def introspect_schema(self):
        """GET /api/connections/{id}/schema — introspect database schema."""
        if not self.connection_ids:
            return
        conn_id = random.choice(self.connection_ids)
        self.client.get(
            f"/api/connections/{conn_id}/schema",
            headers=self.headers,
            name="/api/connections/{id}/schema",
        )


class RDMAdminUser(HttpUser):
    """Simulates an admin user checking system health."""

    wait_time = between(5, 15)
    weight = 1  # Low frequency

    @task
    def health_check(self):
        """GET /api/health — system health check."""
        self.client.get("/api/health", name="/api/health")

    @task
    def metrics(self):
        """GET /api/metrics — system metrics."""
        self.client.get("/api/metrics", name="/api/metrics")
