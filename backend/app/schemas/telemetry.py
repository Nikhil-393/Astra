import math
from datetime import datetime
from uuid import UUID

from pydantic import Field, computed_field, field_validator, model_validator

from app.domain.enums import DataQuality, DataSourceType, Subsystem
from app.schemas.common import APIModel, json_datetime


class TelemetryInput(APIModel):
    subsystem: Subsystem
    metric_key: str = Field(min_length=1, max_length=100)
    value: float
    unit: str = Field(min_length=1, max_length=48)
    observed_at: datetime
    quality: DataQuality
    source_type: DataSourceType
    source_ref: str = Field(min_length=1, max_length=256)
    profile_revision_id: UUID | None = None
    generator_revision: str | None = Field(default=None, min_length=1, max_length=96)

    @field_validator("value")
    @classmethod
    def value_must_be_finite(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("Telemetry value must be finite.")
        return value

    @field_validator("observed_at")
    @classmethod
    def observed_at_must_be_timezone_aware(cls, value: datetime) -> datetime:
        return json_datetime(value)

    @model_validator(mode="after")
    def source_constraints(self) -> "TelemetryInput":
        if self.source_type is not DataSourceType.SIMULATED:
            raise ValueError("Run telemetry ingestion accepts SIMULATED readings only.")
        if not self.generator_revision:
            raise ValueError("generator_revision is required for simulated readings.")
        return self


class TelemetryBatchInput(APIModel):
    readings: list[TelemetryInput] = Field(min_length=1, max_length=1000)


class RejectedTelemetry(APIModel):
    index: int
    code: str
    message: str


class TelemetryIngestResponse(APIModel):
    accepted: int
    rejected: list[RejectedTelemetry]
    request_id: UUID


class TelemetryReadingRead(APIModel):
    id: UUID
    spacecraft_id: UUID
    run_id: UUID | None
    scenario_id: UUID | None
    subsystem: Subsystem
    metric_key: str
    value: float
    unit: str
    observed_at: datetime
    received_at: datetime
    quality: DataQuality
    source_type: DataSourceType
    source_ref: str
    profile_revision_id: UUID | None
    generator_revision: str | None

    @computed_field
    @property
    def sensor_validity(self) -> bool:
        return self.quality is DataQuality.VALID

    @computed_field
    @property
    def mission_id(self) -> UUID | None:
        return self.run_id


class AnomalyCreate(APIModel):
    run_id: UUID | None = None
    subsystem: Subsystem
    metric_key: str = Field(min_length=1, max_length=100)
    detected_at: datetime
    detector_kind: str
    detector_ref: str = Field(min_length=1, max_length=128)
    severity: str
    status: str = "OPEN"
    evidence: dict = Field(default_factory=dict)
    source_type: DataSourceType
    profile_revision_id: UUID | None = None
    reading_ids: list[UUID] = Field(default_factory=list)

    @field_validator("detected_at")
    @classmethod
    def detected_at_timezone(cls, value: datetime) -> datetime:
        return json_datetime(value)


class AnomalyRead(APIModel):
    id: UUID
    spacecraft_id: UUID
    run_id: UUID | None
    subsystem: Subsystem
    metric_key: str
    detected_at: datetime
    detector_kind: str
    detector_ref: str
    severity: str
    status: str
    evidence: dict
    reading_ids: list[UUID]


class FaultHypothesis(APIModel):
    fault_class: str
    score: float | None = None
    score_semantics: str | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)
    rationale: str | None = None


class DiagnosisCreate(APIModel):
    status: str
    hypotheses: list[FaultHypothesis] = Field(default_factory=list)
    evidence_reading_ids: list[UUID] = Field(default_factory=list)
    feature_pipeline_version: str | None = None
    model_version_id: UUID | None = None
    evidence: dict = Field(default_factory=dict)


class FaultDiagnosisRead(APIModel):
    id: UUID
    anomaly_id: UUID
    status: str
    hypotheses: list[FaultHypothesis]
    evidence_reading_ids: list[UUID]
    feature_pipeline_version: str | None
    model_version_id: UUID | None
    created_at: datetime


class PredictionCreate(APIModel):
    spacecraft_id: UUID
    run_id: UUID | None = None
    subsystem: Subsystem
    target: str = Field(min_length=1, max_length=128)
    horizon: dict
    value: float | None = None
    unit: str | None = None
    risk_score: float | None = Field(default=None, ge=0, le=1)
    score_semantics: str | None = None
    status: str
    input_window: dict
    feature_pipeline_version: str = Field(min_length=1, max_length=96)
    model_version_id: UUID

    @field_validator("value", "risk_score")
    @classmethod
    def prediction_values_finite(cls, value: float | None) -> float | None:
        if value is not None and not math.isfinite(value):
            raise ValueError("Prediction values must be finite.")
        return value


class PredictionRead(PredictionCreate):
    id: UUID
    created_at: datetime
