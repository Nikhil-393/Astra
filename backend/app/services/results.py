from datetime import datetime, timezone
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    AnomalyEvent,
    AnomalyReading,
    FaultDiagnosis,
    ModelVersion,
    Prediction,
    SimulationRun,
    TelemetryReading,
)
from app.domain.enums import (
    AnomalyStatus,
    DataSourceType,
    DiagnosisStatus,
    DetectorKind,
    ModelStatus,
    PredictionStatus,
    Severity,
    Subsystem,
)
from app.services.audit import record_audit


def create_anomaly(
    db: Session,
    *,
    spacecraft_id: UUID,
    run_id: UUID | None,
    subsystem: Subsystem,
    metric_key: str,
    detected_at: datetime,
    detector_kind: DetectorKind,
    detector_ref: str,
    severity: Severity,
    source_type: DataSourceType,
    reading_ids: list[UUID],
    profile_revision_id: UUID | None = None,
    evidence: dict | None = None,
) -> AnomalyEvent:
    if not metric_key.strip() or not detector_ref.strip():
        raise ValueError("Anomaly metric and detector reference are required.")
    if source_type is DataSourceType.SIMULATED:
        run = db.get(SimulationRun, run_id) if run_id else None
        if run is None or run.spacecraft_id != spacecraft_id or run.profile_revision_id != profile_revision_id:
            raise ValueError("Simulated anomaly must reference a matching run and profile.")
        if detector_kind is DetectorKind.MODEL:
            try:
                model_id = UUID(detector_ref)
            except ValueError as exc:
                raise ValueError("Model detector reference must be a model version UUID.") from exc
            model = db.get(ModelVersion, model_id)
            if model is None or model.status != ModelStatus.ACTIVE.value or model.task != "ANOMALY_DETECTION":
                raise ValueError("Anomaly detector model must be active and registered for anomaly detection.")
    if source_type is DataSourceType.IMPORTED_DATASET and run_id is not None:
        raise ValueError("Imported dataset anomaly cannot reference an actionable run.")
    if reading_ids:
        readings = list(
            db.scalars(select(TelemetryReading).where(TelemetryReading.id.in_(reading_ids))).all()
        )
        if len(readings) != len(set(reading_ids)):
            raise ValueError("Anomaly evidence references an unknown telemetry reading.")
        if any(
            reading.spacecraft_id != spacecraft_id
            or reading.subsystem != subsystem.value
            or reading.metric_key != metric_key
            or reading.run_id != run_id
            or reading.source_type != source_type.value
            for reading in readings
        ):
            raise ValueError("Anomaly evidence readings must match spacecraft, run, metric, and source.")
    anomaly = AnomalyEvent(
        spacecraft_id=spacecraft_id,
        run_id=run_id,
        subsystem=subsystem.value,
        metric_key=metric_key,
        detected_at=detected_at,
        detector_kind=detector_kind.value,
        detector_ref=detector_ref,
        severity=severity.value,
        status=AnomalyStatus.OPEN.value,
        evidence=evidence or {},
        source_type=source_type.value,
        profile_revision_id=profile_revision_id,
    )
    db.add(anomaly)
    db.flush()
    for reading_id in reading_ids:
        db.add(AnomalyReading(anomaly_id=anomaly.id, reading_id=reading_id))
    record_audit(db, action="ANOMALY_RECORDED", entity_type="anomaly_event", entity_id=anomaly.id, spacecraft_id=spacecraft_id, run_id=run_id, details={"source_type": source_type.value})
    return anomaly


def create_diagnosis(
    db: Session,
    *,
    anomaly_id: UUID,
    status: DiagnosisStatus,
    hypotheses: list[dict],
    evidence_reading_ids: list[UUID],
    feature_pipeline_version: str | None = None,
    model_version_id: UUID | None = None,
    created_by: UUID | None = None,
    evidence: dict | None = None,
) -> FaultDiagnosis:
    anomaly = db.get(AnomalyEvent, anomaly_id)
    if anomaly is None:
        raise ValueError("Diagnosis requires an existing anomaly.")
    if anomaly.source_type == DataSourceType.IMPORTED_DATASET.value and anomaly.run_id is not None:
        raise ValueError("Imported-data diagnosis cannot be attached to a simulation run.")
    if model_version_id is not None:
        model = db.get(ModelVersion, model_version_id)
        if model is None or model.status != ModelStatus.ACTIVE.value:
            raise ValueError("Diagnosis model must be registered and active.")
    if status is DiagnosisStatus.CANDIDATES and not hypotheses:
        raise ValueError("Candidate diagnosis requires at least one hypothesis.")
    if status is not DiagnosisStatus.CANDIDATES and hypotheses:
        raise ValueError("Unknown or insufficient-data diagnosis cannot include fault hypotheses.")
    if evidence_reading_ids:
        associated = set(
            db.scalars(
                select(AnomalyReading.reading_id).where(
                    AnomalyReading.anomaly_id == anomaly_id,
                    AnomalyReading.reading_id.in_(evidence_reading_ids),
                )
            ).all()
        )
        if associated != set(evidence_reading_ids):
            raise ValueError("Diagnosis evidence must be linked to the source anomaly.")
    diagnosis = FaultDiagnosis(
        anomaly_id=anomaly_id,
        status=status.value,
        hypotheses=hypotheses,
        feature_pipeline_version=feature_pipeline_version,
        model_version_id=model_version_id,
        evidence={**(evidence or {}), "evidence_reading_ids": [str(item) for item in evidence_reading_ids]},
        created_by=created_by,
    )
    db.add(diagnosis)
    db.flush()
    record_audit(db, action="DIAGNOSIS_RECORDED", entity_type="fault_diagnosis", entity_id=diagnosis.id, spacecraft_id=anomaly.spacecraft_id, run_id=anomaly.run_id)
    return diagnosis


def create_prediction(db: Session, *, payload: dict, created_by: UUID | None = None) -> Prediction:
    model = db.get(ModelVersion, payload["model_version_id"])
    if model is None or model.status != ModelStatus.ACTIVE.value:
        raise ValueError("Prediction requires a registered active model.")
    if model.task != "RISK_ESTIMATION":
        raise ValueError("Prediction model must be registered for risk estimation.")
    run_id = payload.get("run_id")
    run = db.get(SimulationRun, run_id) if run_id else None
    if run is None or run.spacecraft_id != payload["spacecraft_id"]:
        raise ValueError("Prediction must reference a matching synthetic simulation run.")
    status = PredictionStatus(payload["status"])
    if status is PredictionStatus.AVAILABLE and payload.get("value") is None and payload.get("risk_score") is None:
        raise ValueError("An available prediction must contain an output value or risk score.")
    prediction = Prediction(**payload)
    db.add(prediction)
    db.flush()
    record_audit(db, action="PREDICTION_RECORDED", entity_type="prediction", entity_id=prediction.id, spacecraft_id=prediction.spacecraft_id, run_id=prediction.run_id, actor_id=created_by)
    return prediction
