# Monitoring & Observability

## Stack

| Layer | Tool | Purpose |
|---|---|---|
| Metrics | Prometheus + Grafana | System and application metrics |
| Logging | structlog + ELK | Structured JSON logs |
| Tracing | OpenTelemetry + Jaeger | Distributed tracing |
| Alerting | Grafana Alerts / PagerDuty | Incident notification |
| Uptime | UptimeRobot / Pingdom | External health monitoring |

## Application Metrics

RDM exposes Prometheus metrics at `GET /api/metrics`:

| Metric | Type | Description |
|---|---|---|
| `rdm_http_requests_total` | Counter | Total HTTP requests by method, path, status |
| `rdm_http_request_duration_seconds` | Histogram | Request latency |
| `rdm_jobs_total` | Counter | Total ETL jobs by status |
| `rdm_job_duration_seconds` | Histogram | Job execution time |
| `rdm_rows_processed_total` | Counter | Total rows processed |
| `rdm_rows_errors_total` | Counter | Total row-level errors |
| `rdm_active_connections` | Gauge | Current active DB connections |
| `rdm_websocket_connections` | Gauge | Current WebSocket connections |
| `rdm_celery_queue_depth` | Gauge | Celery task queue depth |

## Structured Logging

All logs use structlog with JSON output:

```json
{
  "timestamp": "2025-06-15T10:00:00Z",
  "level": "info",
  "event": "job_completed",
  "job_id": "abc-123",
  "mapping_id": "def-456",
  "rows_processed": 10000,
  "errors": 3,
  "duration_seconds": 45.2,
  "logger": "src.services.execution_engine"
}
```

### Log Levels

| Level | When to use |
|---|---|
| `debug` | Detailed diagnostic info (not in production) |
| `info` | Normal operations (job started, completed, user actions) |
| `warning` | Recoverable issues (high error rate, slow query) |
| `error` | Failures requiring attention (job failed, DB connection lost) |
| `critical` | System-level failures (service unavailable) |

## Dashboards

### Grafana Dashboards

1. **RDM Overview** — Request rate, error rate, p95 latency, active jobs
2. **ETL Performance** — Job throughput, rows/sec, batch duration
3. **Database Connections** — Connection pool usage, query latency
4. **Infrastructure** — CPU, memory, disk, network per service

## Alerting Rules

| Alert | Condition | Severity | Action |
|---|---|---|---|
| High Error Rate | HTTP 5xx > 5% for 5 min | Critical | Page on-call |
| High Latency | p95 > 2s for 5 min | Warning | Slack notification |
| Job Failure Spike | > 10 failed jobs in 1 hour | Warning | Slack notification |
| Queue Backup | Celery queue > 500 tasks | Warning | Scale workers |
| DB Connection Pool | > 90% utilization | Warning | Investigate queries |
| Disk Space | > 85% usage | Warning | Expand volume |
| Service Down | Health check fails 3x | Critical | Page on-call |

## Health Check Endpoints

```bash
# Liveness (is the process running?)
curl http://localhost:8000/api/health
# {"status": "ok"}

# Readiness (can it serve requests?)
curl http://localhost:8000/api/health/ready
# {"status": "ok", "database": "ok", "redis": "ok", "celery": "ok"}
```

## Tracing

OpenTelemetry traces capture the full request lifecycle:

```
HTTP Request -> Middleware -> Route Handler -> Service -> DB Query -> Response
     |            |             |              |           |
     trace_id     span          span           span        span
```

View traces in Jaeger UI at `http://localhost:16686`.
