"""
reqtrace — Per-request tracing + N+1 detection for FastAPI + SQLAlchemy.

Middleware that counts DB queries per HTTP request, detects N+1 patterns
(same SQL pattern executed 3+ times), and appends traces to .logs/traces.jsonl.

Wire:  from src.reqtrace import ReqTraceMiddleware, install_sa_listener
       app.add_middleware(ReqTraceMiddleware)
       install_sa_listener(async_engine)  # if auto-install didn't work
Remove: delete the add_middleware line.
"""

from __future__ import annotations

import json
import re
import time
import uuid
from collections import Counter
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import event
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

# ── Context for the current request ──────────────────────────────────────────

_trace_ctx: ContextVar[dict[str, Any] | None] = ContextVar("reqtrace_ctx", default=None)

N1_THRESHOLD = 3
LOG_DIR = Path(__file__).resolve().parent.parent.parent / ".logs"
LOG_FILE = LOG_DIR / "traces.jsonl"

# ── SQL normaliser ───────────────────────────────────────────────────────────

_LITERAL_RE = re.compile(
    r"""
    '(?:[^'\\]|\\.)*'
    | "(?:[^"\\]|\\.)*"
    | \b\d+(?:\.\d+)?\b
    """,
    re.VERBOSE,
)


def _normalise_sql(sql: str) -> str:
    return _LITERAL_RE.sub("?", sql).strip()


# ── SQLAlchemy event listener ────────────────────────────────────────────────

def _on_before_cursor_execute(
    conn: Any, cursor: Any, statement: str, parameters: Any,
    context: Any, executemany: bool,
) -> None:
    ctx = _trace_ctx.get()
    if ctx is None:
        return
    pattern = _normalise_sql(statement)
    ctx["queries"].append(pattern)
    ctx["query_count"] += 1


def install_sa_listener(engine: Any) -> None:
    """Attach the trace listener to a SQLAlchemy engine (sync or async core)."""
    target = getattr(engine, "sync_engine", engine)
    event.listen(target, "before_cursor_execute", _on_before_cursor_execute)


# ── Auto-install on import ───────────────────────────────────────────────────

try:
    from src.db.session import async_engine as _project_engine
    install_sa_listener(_project_engine)
except Exception:
    pass


# ── Middleware ────────────────────────────────────────────────────────────────

class ReqTraceMiddleware(BaseHTTPMiddleware):
    """Starlette middleware that traces each request."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        path = request.url.path
        if path in ("/health", "/ready", "/version", "/docs", "/redoc", "/openapi.json"):
            return await call_next(request)

        trace_id = uuid.uuid4().hex[:12]
        ctx: dict[str, Any] = {
            "trace_id": trace_id,
            "queries": [],
            "query_count": 0,
        }
        token = _trace_ctx.set(ctx)

        start = time.perf_counter()
        try:
            response = await call_next(request)
        finally:
            elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
            _trace_ctx.reset(token)

            counter = Counter(ctx["queries"])
            n1_patterns = {pat: cnt for pat, cnt in counter.items() if cnt >= N1_THRESHOLD}

            record = {
                "ts": datetime.now(timezone.utc).isoformat(),
                "trace_id": trace_id,
                "method": request.method,
                "path": path,
                "status": getattr(response, "status_code", 0),
                "duration_ms": elapsed_ms,
                "db_queries": ctx["query_count"],
                "n1_detected": bool(n1_patterns),
                "n1_patterns": [
                    {"pattern": p, "count": c} for p, c in n1_patterns.items()
                ] if n1_patterns else [],
            }

            _write_trace(record)

        return response


def _write_trace(record: dict[str, Any]) -> None:
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, default=str) + "\n")
    except OSError:
        pass
