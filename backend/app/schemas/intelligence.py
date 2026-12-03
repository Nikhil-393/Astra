from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import Field

from app.domain.enums import Subsystem
from app.schemas.common import APIModel


class AnomalyInferenceRequest(APIModel):
    subsystem: Subsystem
    model_version_id: UUID | None = None


class FailurePredictionRequest(APIModel):
    subsystem: Subsystem
    horizon_steps: int = Field(ge=1, le=10000)
    model_version_id: UUID | None = None


class DiagnosisInferenceRequest(APIModel):
    model_version_id: UUID | None = None


class IntelligenceInferenceResult(APIModel):
    status: Literal["AVAILABLE", "INSUFFICIENT_DATA", "UNAVAILABLE", "FAILED"]
    task: Literal["ANOMALY_DETECTION", "FAULT_CLASSIFICATION", "RISK_ESTIMATION"]
    model_status: str
    model_version_id: UUID | None
    feature_pipeline_version: str
    input_window: dict[str, Any] | None
    outputs: dict[str, Any]
    score_semantics: str | None
    generated_at: datetime
    warnings: list[str]


class IntelligenceModelStatus(APIModel):
    pipeline_status: Literal["READY", "NO_ACTIVE_MODEL"]
    feature_pipeline_version: str
    models: list[dict[str, Any]]
