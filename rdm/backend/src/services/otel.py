"""OpenTelemetry integration — distributed tracing and span management.

Provides request tracing middleware, span creation helpers for key
operations, and exporter configuration.
"""

from __future__ import annotations

import functools
from collections.abc import Callable
from contextvars import ContextVar
from typing import Any, TypeVar

import structlog

logger = structlog.get_logger(__name__)

# ── Lightweight span context (works without full OTel SDK installed) ─────────

_current_trace_id: ContextVar[str] = ContextVar("otel_trace_id", default="")
_current_span_id: ContextVar[str] = ContextVar("otel_span_id", default="")

# Flag: set to True once opentelemetry SDK is available
_otel_available = False
_tracer = None

try:
    from opentelemetry import trace
    from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    from opentelemetry.instrumentation.redis import RedisInstrumentor
    from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    _otel_available = True
except ImportError:
    logger.info("opentelemetry_not_installed", msg="OTel SDK not found; tracing disabled")


def init_otel(
    *,
    service_name: str = "rdm-backend",
    otlp_endpoint: str = "http://localhost:4317",
    environment: str = "development",
) -> None:
    """Initialize OpenTelemetry tracing with OTLP exporter."""
    global _tracer

    if not _otel_available:
        logger.warning("otel_init_skipped", reason="opentelemetry SDK not installed")
        return

    resource = Resource.create({
        "service.name": service_name,
        "service.version": "0.1.0",
        "deployment.environment": environment,
    })

    provider = TracerProvider(resource=resource)
    exporter = OTLPSpanExporter(endpoint=otlp_endpoint, insecure=True)
    provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    _tracer = trace.get_tracer(service_name)

    logger.info(
        "otel_initialized",
        service_name=service_name,
        endpoint=otlp_endpoint,
        environment=environment,
    )


def instrument_app(app: Any) -> None:
    """Instrument FastAPI app and common libraries with OTel."""
    if not _otel_available:
        return

    try:
        FastAPIInstrumentor.instrument_app(app)
        logger.info("otel_fastapi_instrumented")
    except Exception as exc:
        logger.warning("otel_fastapi_instrument_failed", error=str(exc))

    try:
        from src.db.session import async_engine
        SQLAlchemyInstrumentor().instrument(engine=async_engine.sync_engine)
        logger.info("otel_sqlalchemy_instrumented")
    except Exception as exc:
        logger.warning("otel_sqlalchemy_instrument_failed", error=str(exc))

    try:
        RedisInstrumentor().instrument()
        logger.info("otel_redis_instrumented")
    except Exception as exc:
        logger.warning("otel_redis_instrument_failed", error=str(exc))


def get_tracer() -> Any:
    """Return the configured tracer, or a no-op wrapper."""
    if _tracer:
        return _tracer
    return _NoOpTracer()


# ── Span decorator ───────────────────────────────────────────────────────────

F = TypeVar("F", bound=Callable[..., Any])


def traced(
    span_name: str | None = None,
    attributes: dict[str, str] | None = None,
) -> Callable[[F], F]:
    """Decorator to wrap a function in an OTel span.

    Usage:
        @traced("db.query")
        async def fetch_users(): ...
    """

    def decorator(func: F) -> F:
        name = span_name or f"{func.__module__}.{func.__qualname__}"

        @functools.wraps(func)
        async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
            tracer = get_tracer()
            with tracer.start_as_current_span(name) as span:
                if attributes:
                    for k, v in attributes.items():
                        span.set_attribute(k, v)
                try:
                    return await func(*args, **kwargs)
                except Exception as exc:
                    span.set_attribute("error", True)
                    span.set_attribute("error.message", str(exc))
                    raise

        @functools.wraps(func)
        def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
            tracer = get_tracer()
            with tracer.start_as_current_span(name) as span:
                if attributes:
                    for k, v in attributes.items():
                        span.set_attribute(k, v)
                try:
                    return func(*args, **kwargs)
                except Exception as exc:
                    span.set_attribute("error", True)
                    span.set_attribute("error.message", str(exc))
                    raise

        import asyncio
        if asyncio.iscoroutinefunction(func):
            return async_wrapper  # type: ignore[return-value]
        return sync_wrapper  # type: ignore[return-value]

    return decorator


# ── No-op tracer for when OTel is not installed ──────────────────────────────


class _NoOpSpan:
    """Span that does nothing — used when OTel SDK is not available."""

    def set_attribute(self, key: str, value: Any) -> None:
        pass

    def add_event(self, name: str, attributes: dict[str, Any] | None = None) -> None:
        pass

    def __enter__(self) -> _NoOpSpan:
        return self

    def __exit__(self, *args: Any) -> None:
        pass


class _NoOpTracer:
    """Tracer that returns no-op spans."""

    def start_as_current_span(self, name: str, **kwargs: Any) -> _NoOpSpan:
        return _NoOpSpan()

    def start_span(self, name: str, **kwargs: Any) -> _NoOpSpan:
        return _NoOpSpan()
