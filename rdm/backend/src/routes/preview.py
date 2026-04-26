"""Preview & Dry Run routes — Phase 7.

Endpoints:
    POST /api/v1/mappings/{id}/preview-sql       — generate SQL from mapping
    POST /api/v1/mappings/{id}/preview-data       — transform data preview
    POST /api/v1/mappings/{id}/dry-run            — full pipeline with ROLLBACK
    POST /api/v1/mappings/{id}/detect-conflicts   — conflict detection
    POST /api/v1/mappings/{id}/rollback-plan      — generate rollback script
    POST /api/v1/mappings/{id}/impact-analysis    — impact analysis
    POST /api/v1/mappings/{id}/debug-row          — debug a single row
    POST /api/v1/mappings/{id}/sample             — sample source data
    POST /api/v1/mappings/{id}/validate-schema    — schema validation preview
    POST /api/v1/mappings/{id}/estimate-time      — time estimation
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import structlog
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from src.db.session import get_session
from src.models.mapping import Mapping
from src.models.transformation import TransformationRule
from src.services.conflict_detector import ConflictDetector
from src.services.dry_run import DryRunEngine
from src.services.impact_analyzer import ImpactAnalyzer
from src.services.preview_engine import PreviewEngine
from src.services.rollback_generator import RollbackPlanGenerator
from src.services.row_debugger import RowDebugger
from src.services.sampler import DataSampler, SamplingMode
from src.services.schema_validator import SchemaValidator
from src.services.sql_generator import SQLDialect, SQLPreviewGenerator, StatementType
from src.services.time_estimator import TimeEstimator

if TYPE_CHECKING:
    import uuid

    from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/mappings", tags=["preview"])


# ── Request / Response Schemas ────────────────────────────────────────────


class PreviewSQLRequest(BaseModel):
    source_data: list[dict[str, Any]] = Field(..., min_length=1)
    limit: int = Field(default=20, ge=1, le=200)
    dialect: str = Field(default="postgresql")
    statement_type: str = Field(default="INSERT")
    unique_keys: list[str] = Field(default_factory=list)


class PreviewDataRequest(BaseModel):
    source_data: list[dict[str, Any]] = Field(..., min_length=1)
    rows: int = Field(default=20, ge=1, le=200)


class DryRunRequest(BaseModel):
    source_data: list[dict[str, Any]] = Field(..., min_length=1)
    config: dict[str, Any] | None = None


class ConflictDetectRequest(BaseModel):
    source_data: list[dict[str, Any]] = Field(..., min_length=1)
    target_schema: dict[str, Any] | None = None


class RollbackPlanRequest(BaseModel):
    source_data: list[dict[str, Any]] = Field(..., min_length=1)
    dialect: str = Field(default="postgresql")
    primary_key_column: str = Field(default="id")
    imported_ids: list[Any] | None = None


class ImpactAnalysisRequest(BaseModel):
    source_data: list[dict[str, Any]] = Field(..., min_length=1)


class DebugRowRequest(BaseModel):
    row_data: dict[str, Any] = Field(...)
    row_number: int = Field(default=0, ge=0)
    fk_lookup: dict[str, dict[str, Any]] | None = None
    target_schema: dict[str, Any] | None = None
    dialect: str = Field(default="postgresql")


class SampleRequest(BaseModel):
    source_data: list[dict[str, Any]] = Field(..., min_length=1)
    mode: str = Field(default="first_n")
    size: int = Field(default=20, ge=1, le=1000)
    stratify_column: str | None = None
    filter_expression: str | None = None
    seed: int | None = None
    error_row_indices: list[int] | None = None


class SchemaValidationRequest(BaseModel):
    source_data: list[dict[str, Any]] = Field(..., min_length=1)
    target_schema: dict[str, Any] = Field(...)


class TimeEstimateRequest(BaseModel):
    row_count: int = Field(..., ge=1)
    num_transformations: int = Field(default=0, ge=0)
    num_fk_columns: int = Field(default=0, ge=0)
    is_upsert: bool = False
    num_columns: int = Field(default=0, ge=0)
    has_large_text: bool = False


# ── Helper ────────────────────────────────────────────────────────────────


async def _get_mapping(
    mapping_id: uuid.UUID, session: AsyncSession
) -> Mapping:
    """Fetch mapping by ID or raise 404."""
    stmt = select(Mapping).where(Mapping.id == mapping_id)
    result = await session.execute(stmt)
    mapping = result.scalar_one_or_none()
    if not mapping:
        raise HTTPException(status_code=404, detail=f"Mapping {mapping_id} not found")
    return mapping


async def _get_transformation_rules(
    mapping_id: uuid.UUID, session: AsyncSession
) -> list[TransformationRule]:
    """Fetch transformation rules for a mapping."""
    stmt = (
        select(TransformationRule)
        .where(TransformationRule.mapping_id == mapping_id)
        .order_by(TransformationRule.order)
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


# ── Endpoints ─────────────────────────────────────────────────────────────


@router.post("/{mapping_id}/preview-sql")
async def preview_sql(
    mapping_id: uuid.UUID,
    body: PreviewSQLRequest,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Generate SQL statements from mapping config for sample rows."""
    mapping = await _get_mapping(mapping_id, session)

    try:
        dialect = SQLDialect(body.dialect)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=f"Invalid dialect: {body.dialect}") from err

    try:
        stmt_type = StatementType(body.statement_type.upper())
    except ValueError as err:
        raise HTTPException(
            status_code=400, detail=f"Invalid statement_type: {body.statement_type}"
        ) from err

    generator = SQLPreviewGenerator(
        mapping,
        body.source_data,
        dialect=dialect,
        statement_type=stmt_type,
        unique_keys=body.unique_keys,
    )
    result = await generator.generate(limit=body.limit)
    return result.to_dict()


@router.post("/{mapping_id}/preview-data")
async def preview_data(
    mapping_id: uuid.UUID,
    body: PreviewDataRequest,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Transform source data using mapping config — no DB writes."""
    mapping = await _get_mapping(mapping_id, session)
    rules = await _get_transformation_rules(mapping_id, session)

    engine = PreviewEngine(mapping, transformation_rules=rules)
    result = await engine.preview(body.source_data, limit=body.rows)
    return result.to_dict()


@router.post("/{mapping_id}/dry-run")
async def dry_run(
    mapping_id: uuid.UUID,
    body: DryRunRequest,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Full execution within BEGIN...ROLLBACK transaction."""
    mapping = await _get_mapping(mapping_id, session)
    rules = await _get_transformation_rules(mapping_id, session)

    engine = DryRunEngine(
        session,
        mapping,
        body.source_data,
        target_connection=None,
        transformation_rules=rules,
    )
    result = await engine.execute()
    return result.to_dict()


@router.post("/{mapping_id}/detect-conflicts")
async def detect_conflicts(
    mapping_id: uuid.UUID,
    body: ConflictDetectRequest,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Analyze source data vs target DB for conflicts."""
    mapping = await _get_mapping(mapping_id, session)

    detector = ConflictDetector(
        session,
        mapping,
        body.source_data,
        target_schema=body.target_schema,
    )
    report = await detector.detect()
    return report.to_dict()


@router.post("/{mapping_id}/rollback-plan")
async def rollback_plan(
    mapping_id: uuid.UUID,
    body: RollbackPlanRequest,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Generate a rollback plan with DELETE statements."""
    mapping = await _get_mapping(mapping_id, session)

    try:
        dialect = SQLDialect(body.dialect)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=f"Invalid dialect: {body.dialect}") from err

    generator = RollbackPlanGenerator(
        mapping,
        body.source_data,
        dialect=dialect,
        primary_key_column=body.primary_key_column,
        imported_ids=body.imported_ids,
    )
    plan = await generator.generate(job_id=str(mapping_id))
    return plan.to_dict()


@router.post("/{mapping_id}/impact-analysis")
async def impact_analysis(
    mapping_id: uuid.UUID,
    body: ImpactAnalysisRequest,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Analyze impact: rows affected, size increase, estimated duration."""
    mapping = await _get_mapping(mapping_id, session)

    analyzer = ImpactAnalyzer(session, mapping, body.source_data)
    report = await analyzer.analyze()
    return report.to_dict()


@router.post("/{mapping_id}/debug-row")
async def debug_row(
    mapping_id: uuid.UUID,
    body: DebugRowRequest,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Trace a single row through the full pipeline step-by-step."""
    mapping = await _get_mapping(mapping_id, session)
    rules = await _get_transformation_rules(mapping_id, session)

    try:
        dialect = SQLDialect(body.dialect)
    except ValueError:
        dialect = SQLDialect.POSTGRESQL

    debugger = RowDebugger(
        mapping,
        transformation_rules=rules,
        fk_lookup=body.fk_lookup,
        target_schema=body.target_schema,
        dialect=dialect,
    )
    trace = await debugger.debug_row(body.row_data, row_number=body.row_number)
    return trace.to_dict()


@router.post("/{mapping_id}/sample")
async def sample_data(
    mapping_id: uuid.UUID,
    body: SampleRequest,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Sample source data using various strategies."""
    # Validate mapping exists
    await _get_mapping(mapping_id, session)

    try:
        mode = SamplingMode(body.mode)
    except ValueError as err:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid sampling mode: {body.mode}. "
            f"Allowed: {[m.value for m in SamplingMode]}",
        ) from err

    sampler = DataSampler(
        body.source_data,
        error_row_indices=body.error_row_indices,
    )
    result = await sampler.sample(
        mode=mode,
        size=body.size,
        stratify_column=body.stratify_column,
        filter_expression=body.filter_expression,
        seed=body.seed,
    )
    return result.to_dict()


@router.post("/{mapping_id}/validate-schema")
async def validate_schema(
    mapping_id: uuid.UUID,
    body: SchemaValidationRequest,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Validate source data against target schema constraints."""
    mapping = await _get_mapping(mapping_id, session)

    validator = SchemaValidator(body.target_schema)
    report = await validator.validate(
        body.source_data, mapping.column_mappings or {}
    )
    return report.to_dict()


@router.post("/{mapping_id}/estimate-time")
async def estimate_time(
    mapping_id: uuid.UUID,
    body: TimeEstimateRequest,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Estimate execution duration based on row count and complexity."""
    # Validate mapping exists
    await _get_mapping(mapping_id, session)

    estimator = TimeEstimator(session)
    estimate = await estimator.estimate(
        mapping_id,
        body.row_count,
        num_transformations=body.num_transformations,
        num_fk_columns=body.num_fk_columns,
        is_upsert=body.is_upsert,
        num_columns=body.num_columns,
        has_large_text=body.has_large_text,
    )
    return estimate.to_dict()
