from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.domain.enums import (
    ActionStatus,
    AnomalyStatus,
    DataQuality,
    DataSourceType,
    DiagnosisStatus,
    DetectorKind,
    ModelStatus,
    ModelTask,
    PlanStatus,
    PredictionStatus,
    ProfileStatus,
    RunStatus,
    Severity,
    SourcePolicy,
    Subsystem,
)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(160), nullable=False)
    role: Mapped[str] = mapped_column(String(24), nullable=False, default="RESEARCHER")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class Spacecraft(Base):
    __tablename__ = "spacecraft"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="ACTIVE", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SimulationProfile(Base):
    __tablename__ = "simulation_profiles"
    __table_args__ = (
        UniqueConstraint("spacecraft_id", "revision", name="uq_profile_spacecraft_revision"),
        Index("ix_profile_spacecraft_status", "spacecraft_id", "status"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    spacecraft_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("spacecraft.id"), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=ProfileStatus.DRAFT.value)
    source_policy: Mapped[str] = mapped_column(String(48), nullable=False)
    metric_definitions: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    synthetic_limits: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    detector_policy: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    fdir_policy: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Scenario(Base):
    __tablename__ = "scenarios"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    spacecraft_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("spacecraft.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    profile_revision_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("simulation_profiles.id"), nullable=False)
    seed: Mapped[int | str] = mapped_column(JSON, nullable=False)
    step_policy: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    operating_profile: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    faults: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="ACTIVE")
    created_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class SimulationRun(Base):
    __tablename__ = "simulation_runs"
    __table_args__ = (
        Index("ix_run_spacecraft_created", "spacecraft_id", "created_at"),
        Index("ix_run_scenario_created", "scenario_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    scenario_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("scenarios.id"), nullable=False)
    spacecraft_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("spacecraft.id"), nullable=False)
    profile_revision_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("simulation_profiles.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=RunStatus.QUEUED.value, index=True)
    seed_snapshot: Mapped[int | str] = mapped_column(JSON, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    simulated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    step_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    terminal_reason: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class SimulationRecoveryState(Base):
    __tablename__ = "simulation_recovery_states"

    run_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("simulation_runs.id", ondelete="CASCADE"),
        primary_key=True,
    )
    operating_profile_overlay: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    action_counts: Mapped[dict[str, int]] = mapped_column(JSON, nullable=False, default=dict)
    disposition: Mapped[str] = mapped_column(String(32), nullable=False, default="MONITORING")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class ImportedDataset(Base):
    __tablename__ = "imported_datasets"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    source_description: Mapped[str] = mapped_column(Text, nullable=False)
    source_uri_or_citation: Mapped[str | None] = mapped_column(Text)
    license: Mapped[str | None] = mapped_column(String(160))
    checksum: Mapped[str | None] = mapped_column(String(128))
    schema_version: Mapped[str] = mapped_column(String(32), nullable=False)
    imported_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"))
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="IMPORTED")


class TelemetryReading(Base):
    __tablename__ = "telemetry_readings"
    __table_args__ = (
        CheckConstraint("value = value", name="ck_telemetry_value_not_nan"),
        Index("ix_telemetry_spacecraft_observed", "spacecraft_id", "observed_at"),
        Index("ix_telemetry_run_observed", "run_id", "observed_at"),
        Index("ix_telemetry_run_metric_observed", "run_id", "subsystem", "metric_key", "observed_at"),
        Index("ix_telemetry_source_dataset", "source_type", "imported_dataset_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    spacecraft_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("spacecraft.id"), nullable=False)
    run_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("simulation_runs.id"))
    scenario_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("scenarios.id"))
    subsystem: Mapped[str] = mapped_column(String(24), nullable=False)
    metric_key: Mapped[str] = mapped_column(String(100), nullable=False)
    value: Mapped[float] = mapped_column(Numeric(24, 10), nullable=False)
    unit: Mapped[str] = mapped_column(String(48), nullable=False)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    quality: Mapped[str] = mapped_column(String(16), nullable=False)
    source_type: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    source_ref: Mapped[str] = mapped_column(String(256), nullable=False)
    profile_revision_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("simulation_profiles.id"))
    generator_revision: Mapped[str | None] = mapped_column(String(96))
    imported_dataset_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("imported_datasets.id"))
    ingest_batch_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))


class TelemetryGap(Base):
    __tablename__ = "telemetry_gaps"
    __table_args__ = (
        Index("ix_telemetry_gap_run_observed", "run_id", "observed_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    spacecraft_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("spacecraft.id"), nullable=False)
    run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("simulation_runs.id"), nullable=False)
    scenario_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("scenarios.id"), nullable=False)
    subsystem: Mapped[str] = mapped_column(String(24), nullable=False)
    metric_key: Mapped[str] = mapped_column(String(100), nullable=False)
    unit: Mapped[str] = mapped_column(String(48), nullable=False)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    profile_revision_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("simulation_profiles.id"), nullable=False)
    generator_revision: Mapped[str] = mapped_column(String(96), nullable=False)

    @property
    def mission_id(self) -> UUID:
        return self.run_id


class AnomalyEvent(Base):
    __tablename__ = "anomaly_events"
    __table_args__ = (
        Index("ix_anomaly_run_detected", "run_id", "detected_at"),
        Index("ix_anomaly_spacecraft_status_detected", "spacecraft_id", "status", "detected_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    spacecraft_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("spacecraft.id"), nullable=False)
    run_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("simulation_runs.id"))
    subsystem: Mapped[str] = mapped_column(String(24), nullable=False)
    metric_key: Mapped[str] = mapped_column(String(100), nullable=False)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    detector_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    detector_ref: Mapped[str] = mapped_column(String(128), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default=AnomalyStatus.OPEN.value)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    source_type: Mapped[str] = mapped_column(String(24), nullable=False)
    profile_revision_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("simulation_profiles.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class AnomalyReading(Base):
    __tablename__ = "anomaly_readings"

    anomaly_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("anomaly_events.id", ondelete="CASCADE"), primary_key=True)
    reading_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("telemetry_readings.id", ondelete="RESTRICT"), primary_key=True)


class ModelVersion(Base):
    __tablename__ = "model_versions"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    task: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    framework: Mapped[str | None] = mapped_column(String(64))
    artifact_ref: Mapped[str] = mapped_column(Text, nullable=False)
    checksum: Mapped[str] = mapped_column(String(128), nullable=False)
    feature_pipeline_version: Mapped[str] = mapped_column(String(96), nullable=False)
    training_dataset_ref: Mapped[str] = mapped_column(Text, nullable=False)
    training_data_source_type: Mapped[str | None] = mapped_column(String(24))
    metrics: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default=ModelStatus.REGISTERED.value, index=True)
    created_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    validated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    metadata_json: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, nullable=False, default=dict)


class ModelEvaluationRecord(Base):
    __tablename__ = "model_evaluation_records"
    __table_args__ = (Index("ix_model_eval_version_created", "model_version_id", "created_at"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    model_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("model_versions.id"), nullable=False)
    dataset_ref: Mapped[str] = mapped_column(Text, nullable=False)
    split_manifest_ref: Mapped[str | None] = mapped_column(Text)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class FaultDiagnosis(Base):
    __tablename__ = "fault_diagnoses"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    anomaly_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("anomaly_events.id"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    hypotheses: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    feature_pipeline_version: Mapped[str | None] = mapped_column(String(96))
    model_version_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("model_versions.id"))
    evidence: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    created_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"))


class Prediction(Base):
    __tablename__ = "predictions"
    __table_args__ = (Index("ix_prediction_run_subsystem_created", "run_id", "subsystem", "created_at"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    spacecraft_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("spacecraft.id"), nullable=False)
    run_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("simulation_runs.id"))
    subsystem: Mapped[str] = mapped_column(String(24), nullable=False)
    target: Mapped[str] = mapped_column(String(128), nullable=False)
    horizon: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    value: Mapped[float | None] = mapped_column(Numeric(24, 10))
    unit: Mapped[str | None] = mapped_column(String(48))
    risk_score: Mapped[float | None] = mapped_column(Numeric(12, 8))
    score_semantics: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    input_window: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    feature_pipeline_version: Mapped[str] = mapped_column(String(96), nullable=False)
    model_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("model_versions.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class RecoveryPlan(Base):
    __tablename__ = "recovery_plans"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    spacecraft_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("spacecraft.id"), nullable=False)
    run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("simulation_runs.id"), nullable=False, index=True)
    anomaly_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("anomaly_events.id"))
    diagnosis_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("fault_diagnoses.id"))
    status: Mapped[str] = mapped_column(String(24), nullable=False, default=PlanStatus.PROPOSED.value, index=True)
    action_catalog_revision: Mapped[str] = mapped_column(String(96), nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    safety_checks: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    proposed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"))
    approved_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"))
    approval_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class RecoveryAction(Base):
    __tablename__ = "recovery_actions"
    __table_args__ = (UniqueConstraint("plan_id", "ordinal", name="uq_recovery_action_ordinal"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    plan_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("recovery_plans.id"), nullable=False, index=True)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    action_id: Mapped[str] = mapped_column(String(128), nullable=False)
    target_subsystem: Mapped[str] = mapped_column(String(24), nullable=False)
    parameters: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default=ActionStatus.PENDING.value)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    simulated_effect: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    verification_result: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    error_code: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        Index("ix_audit_run_occurred", "run_id", "occurred_at"),
        Index("ix_audit_entity_occurred", "entity_type", "entity_id", "occurred_at"),
        Index("ix_audit_actor_occurred", "actor_user_id", "occurred_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    actor_type: Mapped[str] = mapped_column(String(16), nullable=False)
    actor_user_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(96), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    spacecraft_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("spacecraft.id"))
    run_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("simulation_runs.id"))
    correlation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    request_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class RunEvent(Base):
    __tablename__ = "run_events"
    __table_args__ = (
        UniqueConstraint("run_id", "sequence", name="uq_run_event_sequence"),
        Index("ix_run_event_replay", "run_id", "sequence"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("simulation_runs.id"), nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(16), nullable=False, default="1.0")
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    correlation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)


class IdempotencyRecord(Base):
    __tablename__ = "idempotency_records"
    __table_args__ = (UniqueConstraint("actor_scope", "key", name="uq_idempotency_scope_key"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    key: Mapped[str] = mapped_column(String(128), nullable=False)
    actor_scope: Mapped[str] = mapped_column(String(160), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    response_status: Mapped[int] = mapped_column(Integer, nullable=False)
    response_body: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
