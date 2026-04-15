# ADR-001: FastAPI as Backend Framework

## Status
Accepted

## Date
2025-06-01

## Context

We need a Python web framework for the RDM backend that supports:
- Async I/O for concurrent database connections and WebSocket
- Automatic API documentation (OpenAPI/Swagger)
- Type safety with Pydantic validation
- High performance for ETL workloads
- WebSocket support for real-time features

### Options Considered

1. **FastAPI** — Modern async framework with Pydantic, OpenAPI auto-docs
2. **Flask** — Mature, simple, large ecosystem
3. **Django** — Full-featured with ORM, admin, but synchronous by default
4. **Falcon** — Minimal, fast, but less ecosystem

## Decision

**FastAPI** for the following reasons:

1. **Native async/await** — Essential for concurrent DB connections during ETL, WebSocket handling, and non-blocking I/O. Flask and Django require workarounds for async.

2. **Pydantic v2 integration** — Request/response validation with automatic type coercion, detailed error messages, and JSON schema generation. Reduces boilerplate significantly.

3. **Automatic OpenAPI docs** — Swagger UI and ReDoc generated from type annotations. Critical for API-first development and frontend integration.

4. **Performance** — Benchmarks show FastAPI with Uvicorn handles 2-3x more requests than Flask/Gunicorn for I/O-bound workloads.

5. **WebSocket first-class support** — Built-in WebSocket handling without additional libraries. Required for real-time job progress and collaborative editing.

6. **Dependency injection** — Clean DI pattern for services, DB sessions, and auth. Makes testing with mocks straightforward.

## Consequences

### Positive
- Auto-generated API documentation reduces frontend integration friction
- Async capabilities enable high-concurrency ETL operations
- Strong typing catches bugs at development time
- Active community and growing ecosystem

### Negative
- Smaller ecosystem than Flask/Django (fewer plugins)
- Team needs to understand async Python patterns
- No built-in admin panel (unlike Django)
- ORM choice is separate (we chose SQLAlchemy 2.0)

### Risks
- Async debugging can be harder than sync
- Mitigation: structlog for structured logging, OpenTelemetry for tracing
