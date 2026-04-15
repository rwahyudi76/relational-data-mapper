# API Reference

Base URL: `http://localhost:8000/api`

All endpoints require authentication via Bearer token unless marked as public.

## Authentication

### POST /auth/register
Create a new user account.

**Request:**
```json
{
  "email": "user@example.com",
  "password": "SecureP@ss123!",
  "full_name": "John Doe"
}
```

**Response (201):**
```json
{
  "user": { "id": "uuid", "email": "user@example.com", "full_name": "John Doe" },
  "access_token": "eyJ...",
  "refresh_token": "eyJ..."
}
```

### POST /auth/login
Authenticate and receive tokens.

**Request:**
```json
{ "email": "user@example.com", "password": "SecureP@ss123!" }
```

### POST /auth/refresh
Refresh an expired access token.

**Request:**
```json
{ "refresh_token": "eyJ..." }
```

### POST /auth/2fa/enable
Enable TOTP two-factor authentication. **Requires auth.**

### POST /auth/2fa/verify
Verify TOTP code. **Requires auth.**

---

## Connections

### GET /connections
List all database connections for the current workspace.

**Query params:** `?search=name&db_type=postgresql`

### POST /connections
Register a new database connection.

**Request:**
```json
{
  "name": "Production PostgreSQL",
  "db_type": "postgresql",
  "host": "db.example.com",
  "port": 5432,
  "database": "myapp",
  "username": "readonly",
  "password": "secret",
  "ssl_enabled": true
}
```

### GET /connections/{id}
Get connection details.

### PUT /connections/{id}
Update connection details.

### DELETE /connections/{id}
Remove a connection.

### POST /connections/{id}/test
Test connectivity and return server info.

### GET /connections/{id}/schema
Introspect database schema (tables, columns, foreign keys).

**Response:**
```json
{
  "schemas": [
    {
      "name": "public",
      "tables": [
        {
          "name": "users",
          "columns": [
            { "name": "id", "type": "INTEGER", "nullable": false, "is_primary_key": true },
            { "name": "email", "type": "VARCHAR(255)", "nullable": false }
          ],
          "foreign_keys": [...],
          "row_count": 15000
        }
      ]
    }
  ]
}
```

---

## Mappings

### GET /mappings
List all mappings. **Query:** `?connection_id=uuid&search=name`

### POST /mappings
Create a new mapping.

**Request:**
```json
{
  "name": "Users to Customers",
  "source_connection_id": "uuid",
  "target_connection_id": "uuid",
  "source_table": "users",
  "target_table": "customers",
  "columns": [
    { "source": "id", "target": "customer_id", "transform": null },
    { "source": "full_name", "target": "name", "transform": "uppercase" }
  ],
  "dedup_strategy": "upsert",
  "dedup_key_columns": ["customer_id"],
  "batch_size": 500
}
```

### GET /mappings/{id}
Get mapping details including column mappings and transforms.

### PUT /mappings/{id}
Update a mapping configuration.

### DELETE /mappings/{id}
Delete a mapping.

### POST /mappings/{id}/auto-suggest
Get AI-suggested column mappings.

---

## Jobs

### POST /jobs
Execute a mapping as a new ETL job.

**Request:**
```json
{
  "mapping_id": "uuid",
  "mode": "full",
  "batch_size": 500,
  "dry_run": false,
  "error_threshold": 100
}
```

**Response (202):**
```json
{ "job_id": "uuid", "status": "pending" }
```

### GET /jobs
List recent jobs. **Query:** `?mapping_id=uuid&status=running&limit=20`

### GET /jobs/{id}
Get job status and progress.

**Response:**
```json
{
  "id": "uuid",
  "mapping_id": "uuid",
  "status": "running",
  "total_rows": 10000,
  "processed_rows": 7500,
  "error_count": 3,
  "skip_count": 12,
  "started_at": "2025-06-15T10:00:00Z",
  "duration_seconds": 45.2,
  "current_batch": 15,
  "total_batches": 20
}
```

### GET /jobs/{id}/errors
Get error details for a job.

### POST /jobs/{id}/cancel
Cancel a running job.

---

## Files

### POST /files/upload
Upload a CSV, JSON, or XML file.

**Request:** multipart/form-data with `file` field.

### GET /files/{id}/preview
Preview parsed file data (first 100 rows).

---

## AI

### POST /ai/suggest-mapping
Get AI-suggested column mappings for a source-target pair.

### POST /ai/chat
Send a message to the AI assistant.

---

## WebSocket

### WS /ws/jobs/{job_id}
Real-time job progress streaming.

**Events:**
- `progress` — Batch completed, includes rows_processed and error_count
- `error` — Row-level error details
- `completed` — Job finished
- `failed` — Job failed

### WS /ws/collab/{mapping_id}
Real-time collaborative editing.

**Events:**
- `operation` — Node/edge change
- `cursor_update` — Participant cursor position
- `participant_joined` / `participant_left`
