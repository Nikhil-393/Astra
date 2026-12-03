from datetime import datetime
from uuid import UUID

from pydantic import Field

from app.domain.enums import ModelStatus, ModelTask
from app.schemas.common import APIModel


class ModelVersionCreate(APIModel):
    name: str = Field(min_length=1, max_length=160)
    task: ModelTask
    artifact_ref: str = Field(min_length=1, max_length=1024)
    checksum: str = Field(pattern=r"^[a-fA-F0-9]{64}$")
    feature_pipeline_version: str = Field(min_length=1, max_length=96)
    training_dataset_ref: str = Field(min_length=1, max_length=1024)
    metrics: dict


class ModelVersionRead(APIModel):
    id: UUID
    name: str
    task: ModelTask
    framework: str | None
    artifact_ref: str
    checksum: str
    feature_pipeline_version: str
    training_dataset_ref: str
    training_data_source_type: str | None
    metrics: dict
    status: ModelStatus
    created_by: UUID | None
    created_at: datetime
    validated_at: datetime | None
    metadata: dict = Field(validation_alias="metadata_json")


class ModelEvaluationRecordRead(APIModel):
    id: UUID
    model_version_id: UUID
    dataset_ref: str
    split_manifest_ref: str | None
    metrics: dict
    created_at: datetime
