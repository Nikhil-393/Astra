from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import get_actor
from app.db.models import (
    AnomalyEvent,
    AnomalyReading,
    FaultDiagnosis,
    Prediction,
    Spacecraft,
)
from app.db.session import get_db
from app.schemas.common import API_ERROR_RESPONSES, Page
from app.schemas.telemetry import AnomalyRead, FaultDiagnosisRead, PredictionRead
from app.services.pagination import decode_cursor, encode_cursor
from app.services.query_limits import validate_query_window

router = APIRouter(dependencies=[Depends(get_actor)], responses=API_ERROR_RESPONSES)


def anomaly_read(db: Session, anomaly: AnomalyEvent) -> AnomalyRead:
    reading_ids = list(
        db.scalars(
            select(AnomalyReading.reading_id)
            .where(AnomalyReading.anomaly_id == anomaly.id)
            .order_by(AnomalyReading.reading_id)
        ).all()
    )
    return AnomalyRead(
        id=anomaly.id,
        spacecraft_id=anomaly.spacecraft_id,
        run_id=anomaly.run_id,
        subsystem=anomaly.subsystem,
        metric_key=anomaly.metric_key,
        detected_at=anomaly.detected_at,
        detector_kind=anomaly.detector_kind,
        detector_ref=anomaly.detector_ref,
        severity=anomaly.severity,
        status=anomaly.status,
        evidence=anomaly.evidence,
        reading_ids=reading_ids,
    )


@router.get("/spacecraft/{spacecraft_id}/anomalies", response_model=Page[AnomalyRead])
def list_anomalies(
    spacecraft_id: UUID,
    run_id: UUID | None = None,
    anomaly_status: str | None = Query(default=None, alias="status", pattern="^(OPEN|ACKNOWLEDGED|RESOLVED|FALSE_POSITIVE)$"),
    from_time: datetime | None = Query(default=None, alias="from"),
    to_time: datetime | None = Query(default=None, alias="to"),
    cursor: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
):
    validate_query_window(from_time, to_time)
    if db.get(Spacecraft, spacecraft_id) is None:
        raise HTTPException(status_code=404, detail="Spacecraft not found.")
    query = select(AnomalyEvent).where(AnomalyEvent.spacecraft_id == spacecraft_id)
    if run_id:
        query = query.where(AnomalyEvent.run_id == run_id)
    if anomaly_status:
        query = query.where(AnomalyEvent.status == anomaly_status)
    if from_time:
        query = query.where(AnomalyEvent.detected_at >= from_time)
    if to_time:
        query = query.where(AnomalyEvent.detected_at <= to_time)
    after_id = decode_cursor(cursor)
    if after_id:
        query = query.where(AnomalyEvent.id > after_id)
    rows = list(db.scalars(query.order_by(AnomalyEvent.id).limit(limit + 1)).all())
    has_more = len(rows) > limit
    rows = rows[:limit]
    return Page(
        items=[anomaly_read(db, item) for item in rows],
        next_cursor=encode_cursor(rows[-1].id) if has_more and rows else None,
        limit=limit,
    )


@router.get("/anomalies/{anomaly_id}", response_model=AnomalyRead)
def get_anomaly(anomaly_id: UUID, db: Session = Depends(get_db)):
    anomaly = db.get(AnomalyEvent, anomaly_id)
    if anomaly is None:
        raise HTTPException(status_code=404, detail="Anomaly event not found.")
    return anomaly_read(db, anomaly)


@router.get("/anomalies/{anomaly_id}/diagnosis", response_model=FaultDiagnosisRead)
def get_anomaly_diagnosis(anomaly_id: UUID, db: Session = Depends(get_db)):
    if db.get(AnomalyEvent, anomaly_id) is None:
        raise HTTPException(status_code=404, detail="Anomaly event not found.")
    diagnosis = db.scalar(
        select(FaultDiagnosis)
        .where(FaultDiagnosis.anomaly_id == anomaly_id)
        .order_by(FaultDiagnosis.created_at.desc(), FaultDiagnosis.id.desc())
    )
    if diagnosis is None:
        raise HTTPException(status_code=404, detail="Diagnosis is not available.")
    reading_ids = diagnosis.evidence.get("evidence_reading_ids", [])
    return FaultDiagnosisRead(
        id=diagnosis.id,
        anomaly_id=diagnosis.anomaly_id,
        status=diagnosis.status,
        hypotheses=diagnosis.hypotheses,
        evidence_reading_ids=reading_ids,
        feature_pipeline_version=diagnosis.feature_pipeline_version,
        model_version_id=diagnosis.model_version_id,
        created_at=diagnosis.created_at,
    )


@router.get("/spacecraft/{spacecraft_id}/predictions", response_model=Page[PredictionRead])
def list_predictions(
    spacecraft_id: UUID,
    run_id: UUID | None = None,
    subsystem: str | None = Query(default=None, pattern="^(POWER|THERMAL|COMMUNICATION|PROPULSION)$"),
    from_time: datetime | None = Query(default=None, alias="from"),
    to_time: datetime | None = Query(default=None, alias="to"),
    cursor: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
):
    validate_query_window(from_time, to_time)
    if db.get(Spacecraft, spacecraft_id) is None:
        raise HTTPException(status_code=404, detail="Spacecraft not found.")
    query = select(Prediction).where(Prediction.spacecraft_id == spacecraft_id)
    if run_id:
        query = query.where(Prediction.run_id == run_id)
    if subsystem:
        query = query.where(Prediction.subsystem == subsystem)
    if from_time:
        query = query.where(Prediction.created_at >= from_time)
    if to_time:
        query = query.where(Prediction.created_at <= to_time)
    after_id = decode_cursor(cursor)
    if after_id:
        query = query.where(Prediction.id > after_id)
    rows = list(db.scalars(query.order_by(Prediction.id).limit(limit + 1)).all())
    has_more = len(rows) > limit
    rows = rows[:limit]
    return Page(items=rows, next_cursor=encode_cursor(rows[-1].id) if has_more and rows else None, limit=limit)
