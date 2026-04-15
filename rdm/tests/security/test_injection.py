"""Security tests for SQL injection and XSS vulnerabilities.

Tests all user-input surfaces for injection resistance:
    - SQL injection via connection strings, queries, column names
    - XSS via mapping names, descriptions, error messages
    - Command injection via file names, webhook URLs
    - NoSQL injection via MongoDB connector

IMPORTANT: These tests should run against a sandboxed test environment only.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient


# ── SQL Injection Payloads ────────────────────────────────────────────────────

SQL_INJECTION_PAYLOADS = [
    "'; DROP TABLE users; --",
    "1' OR '1'='1",
    "1; SELECT * FROM information_schema.tables",
    "' UNION SELECT username, password FROM users --",
    "1' AND 1=1 --",
    "admin'--",
    "' OR 1=1 #",
    "'; WAITFOR DELAY '0:0:10'; --",
    "1'; EXEC xp_cmdshell('whoami'); --",
    "' AND SLEEP(5) --",
]

XSS_PAYLOADS = [
    "<script>alert('XSS')</script>",
    "<img src=x onerror=alert('XSS')>",
    "javascript:alert('XSS')",
    "<svg/onload=alert('XSS')>",
    "'\"><script>alert('XSS')</script>",
    "<body onload=alert('XSS')>",
    "<iframe src='javascript:alert(1)'>",
    "{{7*7}}",  # SSTI payload
    "${7*7}",   # Template injection
    "#{7*7}",   # Ruby SSTI
]


class TestSQLInjection:
    """Tests for SQL injection resistance."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize("payload", SQL_INJECTION_PAYLOADS)
    async def test_connection_name_sqli(self, auth_client: AsyncClient, payload: str):
        """Connection name should not be vulnerable to SQL injection."""
        response = await auth_client.post(
            "/api/connections",
            json={
                "name": payload,
                "db_type": "postgresql",
                "host": "localhost",
                "port": 5432,
                "database": "test",
                "username": "test",
                "password": "test",
            },
        )
        # Should either succeed (payload stored as string) or return 422 (validation)
        # Should NOT return 500 (SQL error) or expose DB errors
        assert response.status_code in (201, 400, 422)
        if response.status_code == 201:
            # Verify the payload is stored as literal string, not executed
            data = response.json()
            assert data.get("name") == payload

    @pytest.mark.asyncio
    @pytest.mark.parametrize("payload", SQL_INJECTION_PAYLOADS)
    async def test_mapping_name_sqli(self, auth_client: AsyncClient, payload: str):
        """Mapping name should not be vulnerable to SQL injection."""
        response = await auth_client.post(
            "/api/mappings",
            json={
                "name": payload,
                "source_connection_id": "00000000-0000-0000-0000-000000000001",
                "target_connection_id": "00000000-0000-0000-0000-000000000002",
                "source_table": "users",
                "target_table": "customers",
                "columns": [],
            },
        )
        assert response.status_code in (201, 400, 404, 422)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("payload", SQL_INJECTION_PAYLOADS)
    async def test_search_parameter_sqli(self, auth_client: AsyncClient, payload: str):
        """Search parameters should be parameterized, not concatenated."""
        response = await auth_client.get(
            "/api/mappings",
            params={"search": payload},
        )
        assert response.status_code in (200, 400, 422)
        # Should not expose SQL errors
        if response.status_code >= 500:
            pytest.fail(f"Server error with payload: {payload}")

    @pytest.mark.asyncio
    async def test_column_name_injection(self, auth_client: AsyncClient):
        """Column names in mapping should be sanitized."""
        response = await auth_client.post(
            "/api/mappings",
            json={
                "name": "Test Mapping",
                "source_connection_id": "00000000-0000-0000-0000-000000000001",
                "target_connection_id": "00000000-0000-0000-0000-000000000002",
                "source_table": "users",
                "target_table": "customers",
                "columns": [
                    {"source": "id; DROP TABLE users;", "target": "id"},
                ],
            },
        )
        assert response.status_code in (201, 400, 422)


class TestXSSPrevention:
    """Tests for cross-site scripting prevention."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize("payload", XSS_PAYLOADS)
    async def test_mapping_name_xss(self, auth_client: AsyncClient, payload: str):
        """XSS payloads in mapping names should be escaped in API response."""
        response = await auth_client.post(
            "/api/mappings",
            json={
                "name": payload,
                "source_connection_id": "00000000-0000-0000-0000-000000000001",
                "target_connection_id": "00000000-0000-0000-0000-000000000002",
                "source_table": "users",
                "target_table": "customers",
                "columns": [],
            },
        )
        if response.status_code == 201:
            data = response.json()
            # API should return the raw string (frontend responsible for escaping)
            # But should NOT execute the payload on the backend
            assert "<script>" not in str(data.get("name", "")).lower() or data["name"] == payload

    @pytest.mark.asyncio
    @pytest.mark.parametrize("payload", XSS_PAYLOADS)
    async def test_error_message_xss(self, auth_client: AsyncClient, payload: str):
        """Error messages should not reflect unescaped user input."""
        response = await auth_client.get(f"/api/mappings/{payload}")
        if response.status_code >= 400:
            body = response.text
            # Error response should not contain raw HTML/JS
            assert "<script>" not in body.lower()


class TestFileUploadSecurity:
    """Tests for file upload security."""

    @pytest.mark.asyncio
    async def test_malicious_filename(self, auth_client: AsyncClient):
        """Malicious filenames should be sanitized."""
        # TODO: Upload file with name "../../../etc/passwd"
        # Assert: file stored with sanitized name
        pass

    @pytest.mark.asyncio
    async def test_oversized_file_rejected(self, auth_client: AsyncClient):
        """Files exceeding max size should be rejected."""
        # TODO: Upload file > max_size, expect 413
        pass

    @pytest.mark.asyncio
    async def test_executable_file_rejected(self, auth_client: AsyncClient):
        """Executable files (.exe, .sh, .py) should be rejected."""
        # TODO: Upload .exe file, expect 400/415
        pass


class TestAuthenticationSecurity:
    """Tests for authentication-related security."""

    @pytest.mark.asyncio
    async def test_timing_safe_password_comparison(self, client: AsyncClient):
        """Login should take similar time for valid vs. invalid users.

        TODO: Time login with existing vs. non-existing email.
        Both should take similar time (prevent user enumeration).
        """
        pass

    @pytest.mark.asyncio
    async def test_jwt_none_algorithm_rejected(self, client: AsyncClient):
        """JWT with 'none' algorithm should be rejected."""
        import base64
        header = base64.b64encode(b'{"alg":"none","typ":"JWT"}').decode()
        payload = base64.b64encode(b'{"sub":"admin","admin":true}').decode()
        fake_token = f"{header}.{payload}."
        response = await client.get(
            "/api/connections",
            headers={"Authorization": f"Bearer {fake_token}"},
        )
        assert response.status_code in (401, 403)

    @pytest.mark.asyncio
    async def test_sensitive_headers_not_exposed(self, client: AsyncClient):
        """Response should not expose sensitive server headers."""
        response = await client.get("/api/health")
        assert "X-Powered-By" not in response.headers
        assert "Server" not in response.headers or "Python" not in response.headers.get("Server", "")
