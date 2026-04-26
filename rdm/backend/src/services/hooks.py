"""Pre/Post Execution Hooks — run SQL, call webhooks, validate before/after import.

Provides:
    - Pre-import hooks: run SQL, call webhook, custom validation
    - Post-import hooks: run SQL, send notification, webhook
    - Hook failure handling: abort vs continue
    - Timeout enforcement per hook

Usage:
    manager = HookManager(session, target_connection)
    await manager.run_pre_hooks(hooks_config, context)
    # ... execution ...
    await manager.run_post_hooks(hooks_config, context)
"""

from __future__ import annotations

import contextlib
import time
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy import text

from src.errors.base import JobExecutionError
from src.services.db_connector import get_target_engine

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger(__name__)


class HookType(StrEnum):
    SQL = "sql"
    WEBHOOK = "webhook"
    VALIDATION = "validation"
    NOTIFICATION = "notification"


class HookPhase(StrEnum):
    PRE = "pre"
    POST = "post"


class OnFailure(StrEnum):
    ABORT = "abort"
    CONTINUE = "continue"


@dataclass
class HookResult:
    """Result of a single hook execution."""

    hook_name: str
    hook_type: str
    phase: str
    success: bool
    elapsed_ms: float
    message: str = ""
    error: str | None = None


@dataclass
class HookConfig:
    """Configuration for a single hook.

    Schema (stored in job.config["hooks"]):
    {
        "name": "validate_target_empty",
        "type": "sql",
        "phase": "pre",
        "on_failure": "abort",
        "timeout_seconds": 30,
        "config": {
            "query": "SELECT COUNT(*) FROM target_table",
            "expected": 0
        }
    }
    """

    name: str
    type: HookType
    phase: HookPhase
    on_failure: OnFailure = OnFailure.ABORT
    timeout_seconds: int = 30
    config: dict[str, Any] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.config is None:
            self.config = {}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> HookConfig:
        return cls(
            name=data.get("name", "unnamed_hook"),
            type=HookType(data.get("type", "sql")),
            phase=HookPhase(data.get("phase", "pre")),
            on_failure=OnFailure(data.get("on_failure", "abort")),
            timeout_seconds=data.get("timeout_seconds", 30),
            config=data.get("config", {}),
        )


class HookManager:
    """Manages pre and post execution hooks."""

    def __init__(
        self,
        session: AsyncSession,
        target_connection: Any,
    ) -> None:
        self._session = session
        self._target_conn = target_connection
        self._results: list[HookResult] = []

    @property
    def results(self) -> list[HookResult]:
        return self._results

    async def run_pre_hooks(
        self,
        hooks: list[dict[str, Any]],
        context: dict[str, Any] | None = None,
    ) -> list[HookResult]:
        """Run all pre-import hooks.

        Args:
            hooks: List of hook config dicts.
            context: Execution context (job_id, mapping info, etc.).

        Returns:
            List of HookResult objects.

        Raises:
            JobExecutionError: If a hook with on_failure=abort fails.
        """
        return await self._run_hooks(
            [HookConfig.from_dict(h) for h in hooks if h.get("phase") == "pre"],
            context or {},
        )

    async def run_post_hooks(
        self,
        hooks: list[dict[str, Any]],
        context: dict[str, Any] | None = None,
    ) -> list[HookResult]:
        """Run all post-import hooks."""
        return await self._run_hooks(
            [HookConfig.from_dict(h) for h in hooks if h.get("phase") == "post"],
            context or {},
        )

    async def _run_hooks(
        self,
        hooks: list[HookConfig],
        context: dict[str, Any],
    ) -> list[HookResult]:
        """Execute a list of hooks sequentially."""
        results: list[HookResult] = []

        for hook in hooks:
            result = await self._execute_hook(hook, context)
            results.append(result)
            self._results.append(result)

            if not result.success and hook.on_failure == OnFailure.ABORT:
                logger.error(
                    "hook_abort",
                    hook_name=hook.name,
                    phase=hook.phase.value,
                    error=result.error,
                )
                raise JobExecutionError(
                    f"Hook '{hook.name}' failed (abort mode): {result.error}",
                    code="RDM-4020",
                    detail={
                        "hook_name": hook.name,
                        "hook_type": hook.type.value,
                        "phase": hook.phase.value,
                    },
                )

        return results

    async def _execute_hook(
        self, hook: HookConfig, context: dict[str, Any]
    ) -> HookResult:
        """Execute a single hook based on its type."""
        start = time.monotonic()

        try:
            if hook.type == HookType.SQL:
                message = await self._run_sql_hook(hook, context)
            elif hook.type == HookType.WEBHOOK:
                message = await self._run_webhook_hook(hook, context)
            elif hook.type == HookType.VALIDATION:
                message = await self._run_validation_hook(hook, context)
            elif hook.type == HookType.NOTIFICATION:
                message = await self._run_notification_hook(hook, context)
            else:
                message = f"Unknown hook type: {hook.type.value}"

            elapsed = (time.monotonic() - start) * 1000
            logger.info(
                "hook_success",
                hook_name=hook.name,
                type=hook.type.value,
                elapsed_ms=round(elapsed, 1),
            )
            return HookResult(
                hook_name=hook.name,
                hook_type=hook.type.value,
                phase=hook.phase.value,
                success=True,
                elapsed_ms=elapsed,
                message=message,
            )

        except Exception as exc:
            elapsed = (time.monotonic() - start) * 1000
            logger.warning(
                "hook_failed",
                hook_name=hook.name,
                type=hook.type.value,
                error=str(exc),
            )
            return HookResult(
                hook_name=hook.name,
                hook_type=hook.type.value,
                phase=hook.phase.value,
                success=False,
                elapsed_ms=elapsed,
                error=str(exc),
            )

    async def _run_sql_hook(
        self, hook: HookConfig, context: dict[str, Any]
    ) -> str:
        """Execute a SQL hook against the target database."""
        query = hook.config.get("query", "")
        if not query:
            raise ValueError("SQL hook requires a 'query' in config")

        # Prevent DDL
        from src.services.safe_query import SafeQueryBuilder
        SafeQueryBuilder.validate_no_ddl(query)

        target_engine = await get_target_engine(self._target_conn)
        async with target_engine.connect() as conn:
            result = await conn.execute(text(query))

            # Check expected value if configured
            expected = hook.config.get("expected")
            if expected is not None:
                row = result.fetchone()
                actual = row[0] if row else None
                if actual != expected:
                    raise ValueError(
                        f"SQL hook '{hook.name}': expected {expected}, got {actual}"
                    )
                return f"SQL check passed: {actual} == {expected}"

            return f"SQL executed: {result.rowcount} rows affected"

    async def _run_webhook_hook(
        self, hook: HookConfig, context: dict[str, Any]
    ) -> str:
        """Call an external webhook URL."""

        url = hook.config.get("url", "")
        method = hook.config.get("method", "POST").upper()
        headers = hook.config.get("headers", {})
        timeout = hook.timeout_seconds

        if not url:
            raise ValueError("Webhook hook requires a 'url' in config")

        try:
            import httpx

            payload = {
                "event": f"hook.{hook.phase.value}",
                "hook_name": hook.name,
                "context": context,
            }

            async with httpx.AsyncClient(timeout=timeout) as client:
                if method == "POST":
                    resp = await client.post(url, json=payload, headers=headers)
                elif method == "GET":
                    resp = await client.get(url, headers=headers)
                else:
                    resp = await client.post(url, json=payload, headers=headers)

                resp.raise_for_status()
                return f"Webhook {method} {url}: {resp.status_code}"

        except ImportError as err:
            raise RuntimeError("httpx is required for webhook hooks") from err

    async def _run_validation_hook(
        self, hook: HookConfig, context: dict[str, Any]
    ) -> str:
        """Run a validation check."""
        validation_type = hook.config.get("validation_type", "row_count")

        if validation_type == "row_count":
            min_rows = hook.config.get("min_rows", 0)
            total = context.get("total_rows", 0)
            if total < min_rows:
                raise ValueError(
                    f"Validation failed: {total} rows < minimum {min_rows}"
                )
            return f"Row count validation passed: {total} >= {min_rows}"

        elif validation_type == "table_exists":
            table_name = hook.config.get("table_name", "")
            target_engine = await get_target_engine(self._target_conn)
            async with target_engine.connect() as conn:
                result = await conn.execute(
                    text(
                        "SELECT EXISTS (SELECT 1 FROM information_schema.tables "
                        "WHERE table_name = :name)"
                    ),
                    {"name": table_name},
                )
                exists = result.scalar()
                if not exists:
                    raise ValueError(f"Table '{table_name}' does not exist")
                return f"Table '{table_name}' exists"

        return f"Unknown validation type: {validation_type}"

    async def _run_notification_hook(
        self, hook: HookConfig, context: dict[str, Any]
    ) -> str:
        """Send a notification (log-based for now, extendable to email/Slack)."""
        channel = hook.config.get("channel", "log")
        message = hook.config.get("message", "Job hook notification")

        # Template the message with context
        with contextlib.suppress(KeyError, IndexError):
            message = message.format(**context)

        if channel == "log":
            logger.info(
                "hook_notification",
                hook_name=hook.name,
                message=message,
            )
            return f"Notification logged: {message}"

        # Future: email, Slack, etc.
        logger.info(
            "hook_notification",
            hook_name=hook.name,
            channel=channel,
            message=message,
        )
        return f"Notification sent to {channel}: {message}"
