# Troubleshooting — Common Issues

## Connection Issues

### 1. "Connection refused" when testing a database connection
**Cause:** Database server is not running or not accessible from RDM.
**Fix:**
- Verify the database server is running: `pg_isready -h host -p port`
- Check firewall rules allow connections from RDM's IP
- For Docker: use `host.docker.internal` instead of `localhost`

### 2. "SSL required" error
**Cause:** Database requires SSL but connection is not configured for it.
**Fix:** Enable SSL in connection settings. For cloud databases, download the CA certificate and configure it.

### 3. "Authentication failed" for database connection
**Cause:** Wrong username/password or user lacks connection privileges.
**Fix:** Verify credentials. For PostgreSQL, check `pg_hba.conf` allows the connection method.

### 4. "Too many connections" error
**Cause:** Connection pool exhausted.
**Fix:** Reduce `pool_size` in connection settings, or increase `max_connections` on the database server.

### 5. Connection timeout during introspection
**Cause:** Large schema with many tables/columns takes too long.
**Fix:** Increase timeout in connection settings. Consider filtering by schema name.

## Import & Execution Issues

### 6. "File too large" error on CSV upload
**Cause:** File exceeds the 100MB upload limit.
**Fix:** Split the CSV into smaller files, or use a database connection instead of file upload.

### 7. CSV parsing fails with encoding errors
**Cause:** File is not UTF-8 encoded.
**Fix:** Convert file to UTF-8 before uploading. RDM auto-detects common encodings (Latin-1, CP1252) but may fail on rare encodings.

### 8. "Column not found" during execution
**Cause:** Source column in mapping no longer exists in the source.
**Fix:** Re-introspect the source schema and update the mapping.

### 9. Job stuck in "Running" status
**Cause:** Celery worker crashed or lost connection.
**Fix:**
- Check worker logs: `docker-compose logs worker`
- Restart workers: `docker-compose restart worker`
- If job is unrecoverable, cancel it from the UI or API

### 10. Slow execution performance (< 100 rows/sec)
**Cause:** Various — usually network latency or unindexed target table.
**Fix:**
- Check network latency between RDM and target DB
- Add indexes on target table columns used in dedup keys
- Increase batch size (default 500, try 1000-5000)
- Disable transforms temporarily to isolate the bottleneck

### 11. "Foreign key constraint failed" errors
**Cause:** Target table has FK constraints and referenced rows don't exist.
**Fix:**
- Import parent tables before child tables
- Use Pipeline DAG builder to define correct execution order
- Or disable FK checks temporarily (not recommended for production)

### 12. Duplicate key errors despite dedup configuration
**Cause:** Dedup key columns don't match the actual unique constraint.
**Fix:** Verify dedup key columns match the target table's unique index exactly.

### 13. Date parsing failures
**Cause:** Source date format doesn't match configured format string.
**Fix:** Check sample values and update the `parse_date` transform format parameter. Common formats: `%Y-%m-%d`, `%m/%d/%Y`, `%d/%m/%Y %H:%M:%S`.

### 14. Memory error during large imports
**Cause:** Batch size too large or transforms creating large intermediate objects.
**Fix:** Reduce batch size to 100-250. Check for transforms that expand data (e.g., lookup joins).

### 15. Null values appearing where data should exist
**Cause:** Column name mismatch (case-sensitive) between source and mapping config.
**Fix:** Verify exact column names. PostgreSQL lowercases unquoted identifiers; MySQL is case-insensitive by default.

## Authentication Issues

### 16. "Token expired" errors
**Cause:** Access token has expired (15-minute lifetime).
**Fix:** Frontend should auto-refresh. If manual, call `POST /api/auth/refresh`.

### 17. "Invalid token" after server restart
**Cause:** SECRET_KEY changed or tokens were signed with a different key.
**Fix:** Users need to login again. Ensure SECRET_KEY is stable across restarts (use environment variable, not random generation).

### 18. 2FA code not working
**Cause:** Clock skew between server and authenticator app.
**Fix:** Sync device time. TOTP allows +/- 30 second window. If persistent, re-enroll 2FA.

### 19. Account locked out
**Cause:** 5+ failed login attempts.
**Fix:** Wait 15 minutes for automatic unlock, or contact admin to manually unlock.

## UI Issues

### 20. Canvas not rendering (blank white area)
**Cause:** React Flow initialization failed.
**Fix:** Hard refresh (Ctrl+Shift+R). Check browser console for JavaScript errors.

### 21. Edges disappearing after save
**Cause:** Edge source/target handles changed after schema refresh.
**Fix:** Delete orphaned edges and recreate mappings.

### 22. Slow canvas with many tables
**Cause:** Rendering 50+ nodes impacts performance.
**Fix:** Use Pipeline DAG builder for complex multi-table mappings. Collapse table columns you're not mapping.

### 23. WebSocket disconnects frequently
**Cause:** Proxy/load balancer timeout.
**Fix:** Configure proxy WebSocket timeout to 300+ seconds. For Nginx: `proxy_read_timeout 300s`.

## Infrastructure Issues

### 24. Redis connection refused
**Fix:** `docker-compose up -d redis` or check Redis port (default 6379).

### 25. PostgreSQL disk full
**Fix:** Check job_rows and lineage_records tables — they grow quickly. Run retention policy: `DELETE FROM job_rows WHERE created_at < NOW() - INTERVAL '30 days'`.

### 26. Celery workers not picking up tasks
**Fix:** Check Redis connectivity. Restart workers. Check for task serialization errors in worker logs.

### 27. Database migration failed
**Fix:** Check `alembic history` for the current state. Run `alembic downgrade -1` then `alembic upgrade head`. If corrupted, check the `alembic_version` table.

### 28. Docker build fails
**Fix:** Clear Docker cache: `docker-compose build --no-cache`. Check for network issues during pip/npm install.

### 29. High CPU usage on backend
**Cause:** Usually a transformation with regex on every row, or unoptimized query.
**Fix:** Profile with `py-spy` or check structlog for slow operations.

### 30. SSL certificate errors in production
**Fix:** Verify cert-manager is running and certificates are issued. Check `kubectl describe certificate rdm-tls`. Renew if expired.
