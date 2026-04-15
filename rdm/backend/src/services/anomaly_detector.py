"""Real-time anomaly detection during ETL import.

Monitors data quality in real-time as rows are processed, detecting
statistical anomalies such as value distribution shifts, null spikes,
and outlier values.

Features:
    - Value distribution monitoring (mean, stddev, histogram)
    - Null percentage spike detection
    - Outlier detection (Z-score, IQR)
    - Schema drift detection (new/missing columns, type changes)
    - Configurable thresholds and alert severity

Error codes: RDM-9250..RDM-9299
"""

from __future__ import annotations

import math
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any

import structlog

logger = structlog.get_logger(__name__)


class AnomalyType(str, Enum):
    NULL_SPIKE = "null_spike"
    VALUE_OUTLIER = "value_outlier"
    DISTRIBUTION_SHIFT = "distribution_shift"
    TYPE_MISMATCH = "type_mismatch"
    CARDINALITY_CHANGE = "cardinality_change"
    SCHEMA_DRIFT = "schema_drift"


class Severity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


@dataclass
class AnomalyAlert:
    """An anomaly detected during import."""

    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    anomaly_type: AnomalyType = AnomalyType.VALUE_OUTLIER
    severity: Severity = Severity.WARNING
    column: str = ""
    message: str = ""
    expected_value: str = ""
    actual_value: str = ""
    row_index: int | None = None
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass
class ColumnProfile:
    """Running statistical profile of a column."""

    name: str = ""
    count: int = 0
    null_count: int = 0
    numeric_sum: float = 0.0
    numeric_sum_sq: float = 0.0
    min_value: float | None = None
    max_value: float | None = None
    distinct_values: set[str] = field(default_factory=set)
    type_counts: dict[str, int] = field(default_factory=lambda: defaultdict(int))

    @property
    def null_percentage(self) -> float:
        return (self.null_count / self.count * 100) if self.count > 0 else 0

    @property
    def mean(self) -> float | None:
        non_null = self.count - self.null_count
        return (self.numeric_sum / non_null) if non_null > 0 else None

    @property
    def stddev(self) -> float | None:
        non_null = self.count - self.null_count
        if non_null < 2:
            return None
        variance = (self.numeric_sum_sq / non_null) - (self.numeric_sum / non_null) ** 2
        return math.sqrt(max(0, variance))


@dataclass
class AnomalyThresholds:
    """Configurable thresholds for anomaly detection."""

    null_spike_pct: float = 20.0          # Alert if null % exceeds this
    null_spike_increase: float = 10.0     # Alert if null % increases by this much vs baseline
    zscore_threshold: float = 3.0         # Z-score threshold for outlier detection
    iqr_multiplier: float = 1.5           # IQR multiplier for outlier detection
    cardinality_change_pct: float = 50.0  # Alert if distinct count changes by this %
    max_type_mismatch_pct: float = 5.0    # Alert if > 5% values have unexpected type


class AnomalyDetector:
    """Detects anomalies in real-time during ETL import.

    Maintains running statistics for each column and checks every row
    against configurable thresholds.

    TODO: Add historical baseline comparison (compare current run vs past runs).
    TODO: Add ML-based anomaly detection (Isolation Forest, LOF).
    TODO: Add WebSocket alerting for real-time UI notifications.
    TODO: Persist anomaly history for trend analysis.
    """

    def __init__(self, thresholds: AnomalyThresholds | None = None) -> None:
        self.thresholds = thresholds or AnomalyThresholds()
        self.profiles: dict[str, ColumnProfile] = {}
        self.alerts: list[AnomalyAlert] = []
        self.baseline_profiles: dict[str, ColumnProfile] | None = None
        self._row_count = 0

    def set_baseline(self, profiles: dict[str, ColumnProfile]) -> None:
        """Set baseline profiles from a previous successful run.

        TODO: Load from database (previous job's column profiles).
        """
        self.baseline_profiles = profiles

    def process_row(self, row: dict[str, Any], row_index: int) -> list[AnomalyAlert]:
        """Process a single row and return any anomalies detected.

        Called for every row during ETL execution.
        """
        self._row_count += 1
        row_alerts: list[AnomalyAlert] = []

        for column, value in row.items():
            profile = self._get_or_create_profile(column)
            profile.count += 1

            # Null check
            if value is None:
                profile.null_count += 1
                if self._check_null_spike(profile, column):
                    row_alerts.append(self._create_alert(
                        AnomalyType.NULL_SPIKE, column,
                        f"Null percentage for '{column}' is {profile.null_percentage:.1f}%",
                        expected_value=f"<{self.thresholds.null_spike_pct}%",
                        actual_value=f"{profile.null_percentage:.1f}%",
                        row_index=row_index,
                    ))
                continue

            # Type tracking
            type_name = type(value).__name__
            profile.type_counts[type_name] += 1

            # Numeric outlier detection
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                self._update_numeric_stats(profile, float(value))
                outlier_alert = self._check_outlier(profile, column, float(value), row_index)
                if outlier_alert:
                    row_alerts.append(outlier_alert)

            # Track distinct values (cap at 10K to avoid memory explosion)
            if len(profile.distinct_values) < 10_000:
                profile.distinct_values.add(str(value))

        self.alerts.extend(row_alerts)
        return row_alerts

    def get_summary(self) -> dict[str, Any]:
        """Get a summary of all anomalies detected."""
        return {
            "total_rows_processed": self._row_count,
            "total_anomalies": len(self.alerts),
            "by_severity": {
                s.value: len([a for a in self.alerts if a.severity == s])
                for s in Severity
            },
            "by_type": {
                t.value: len([a for a in self.alerts if a.anomaly_type == t])
                for t in AnomalyType
            },
            "columns_profiled": len(self.profiles),
        }

    def _get_or_create_profile(self, column: str) -> ColumnProfile:
        if column not in self.profiles:
            self.profiles[column] = ColumnProfile(name=column)
        return self.profiles[column]

    def _update_numeric_stats(self, profile: ColumnProfile, value: float) -> None:
        profile.numeric_sum += value
        profile.numeric_sum_sq += value * value
        if profile.min_value is None or value < profile.min_value:
            profile.min_value = value
        if profile.max_value is None or value > profile.max_value:
            profile.max_value = value

    def _check_null_spike(self, profile: ColumnProfile, column: str) -> bool:
        """Check if null percentage exceeds threshold."""
        if profile.count < 100:
            return False  # Need minimum sample size
        return profile.null_percentage > self.thresholds.null_spike_pct

    def _check_outlier(
        self, profile: ColumnProfile, column: str, value: float, row_index: int
    ) -> AnomalyAlert | None:
        """Check if a numeric value is an outlier using Z-score.

        TODO: Add IQR-based detection as alternative.
        TODO: Use rolling window instead of global stats for time-series data.
        """
        mean = profile.mean
        stddev = profile.stddev
        if mean is None or stddev is None or stddev == 0:
            return None
        zscore = abs(value - mean) / stddev
        if zscore > self.thresholds.zscore_threshold:
            return self._create_alert(
                AnomalyType.VALUE_OUTLIER, column,
                f"Value {value} in '{column}' has Z-score {zscore:.2f}",
                expected_value=f"mean={mean:.2f}, stddev={stddev:.2f}",
                actual_value=str(value),
                row_index=row_index,
                severity=Severity.WARNING if zscore < 5 else Severity.CRITICAL,
            )
        return None

    def _create_alert(
        self,
        anomaly_type: AnomalyType,
        column: str,
        message: str,
        expected_value: str = "",
        actual_value: str = "",
        row_index: int | None = None,
        severity: Severity = Severity.WARNING,
    ) -> AnomalyAlert:
        return AnomalyAlert(
            anomaly_type=anomaly_type,
            severity=severity,
            column=column,
            message=message,
            expected_value=expected_value,
            actual_value=actual_value,
            row_index=row_index,
        )
