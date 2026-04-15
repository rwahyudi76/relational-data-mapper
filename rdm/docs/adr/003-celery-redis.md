# ADR-003: Celery + Redis for Async Task Processing

## Status
Accepted

## Date
2025-06-01

## Context

ETL jobs can process millions of rows and take minutes to hours. We need:
- Background task execution (don't block API requests)
- Job queue with priority support
- Retry logic with exponential backoff
- Task result tracking
- Scheduled/cron-based execution
- Scalable worker pool

### Options Considered

1. **Celery + Redis** — Mature Python task queue with Redis as broker
2. **Celery + RabbitMQ** — Celery with AMQP broker
3. **Dramatiq + Redis** — Newer, simpler task queue
4. **Huey** — Lightweight task queue
5. **asyncio background tasks** — FastAPI background tasks
6. **AWS SQS + Lambda** — Cloud-native serverless

## Decision

**Celery + Redis** for the following reasons:

1. **Maturity** — Celery is the most battle-tested Python task queue (15+ years, used by Instagram, Mozilla, etc.). Extensive documentation and community knowledge.

2. **Redis as dual-purpose** — We already use Redis for caching and WebSocket pub/sub. Using it as Celery's broker avoids adding another infrastructure component.

3. **Feature completeness** — Retry with backoff, task chaining, group/chord patterns, priority queues, rate limiting, task revocation — all built-in.

4. **Celery Beat** — Built-in scheduler for cron-based recurring tasks. Integrates with our SchedulerService without a separate cron daemon.

5. **Monitoring** — Flower dashboard for real-time task monitoring. Prometheus metrics exporter available.

6. **Worker scaling** — Horizontal scaling by adding workers. Autoscaling based on queue depth.

## Consequences

### Positive
- Reliable background execution for long-running ETL jobs
- Built-in retry, timeout, and error handling
- Celery Beat for scheduled imports without external cron
- Easy horizontal scaling of workers
- Redis reuse reduces infrastructure complexity

### Negative
- Celery configuration can be complex (many settings)
- Redis message persistence is limited (vs. RabbitMQ)
- Worker memory can grow with large task payloads
- Debugging distributed tasks is harder than synchronous code

### Mitigations
- Use `task_always_eager=True` in tests for synchronous execution
- Limit task payload size (pass IDs, not data)
- Set `worker_max_memory_per_child` to recycle workers
- structlog + OpenTelemetry for task tracing
- Redis AOF persistence for durability

### Future Considerations
- If message durability becomes critical, consider migrating broker to RabbitMQ (Celery supports both)
- If workload exceeds Redis capacity, consider Redis Cluster or Amazon ElastiCache
