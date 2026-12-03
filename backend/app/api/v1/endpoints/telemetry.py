import hmac
from datetime import datetime
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import Actor, get_actor, require_roles
from app.db.models import SimulationProfile, SimulationRun, Spacecraft, TelemetryReading
from app.db.session import get_db
from app.domain.enums import DataSourceType, RunStatus
from app.schemas.common import API_ERROR_RESPONSES, Page
from app.schemas.telemetry import (
    TelemetryBatchInput,
    TelemetryIngestResponse,
    TelemetryReadingRead,
)
from app.services.audit import record_audit
from app.services.pagination import page_query
from app.services.query_limits import validate_query_window

router = APIRouter(dependencies=[Depends(get_actor)], responses=API_ERROR_RESPONSES)


@router.get("/spacecraft/{spacecraft_id}/telemetry", response_model=Page[TelemetryReadingRead])
def list_telemetry(
    spacecraft_id: UUID,
    run_id: UUID | None = None,
    subsystem: str | None = Query(default=None, pattern="^(POWER|THERMAL|COMMUNICATION|PROPULSION)$"),
    metric_key: str | None = Query(default=None, min_length=1, max_length=100),
    from_time: datetime | None = Query(default=None, alias="from"),
    to_time: datetime | None = Query(default=None, alias="to"),
    cursor: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    validate_query_window(from_time, to_time)
    if db.get(Spacecraft, spacecraft_id) is None:
        raise HTTPException(status_code=404, detail="Spacecraft not found.")
    query = select(TelemetryReading).where(TelemetryReading.spacecraft_id == spacecraft_id)
    if run_id:
        query = query.where(TelemetryReading.run_id == run_id)
    if subsystem:
        query = query.where(TelemetryReading.subsystem == subsystem)
    if metric_key:
        query = query.where(TelemetryReading.metric_key == metric_key)
    if from_time:
        query = query.where(TelemetryReading.observed_at >= from_time)
    if to_time:
        query = query.where(TelemetryReading.observed_at <= to_time)
    return page_query(db, TelemetryReading, limit=limit, cursor=cursor, statement=query)


@router.post("/runs/{run_id}/telemetry:ingest", response_model=TelemetryIngestResponse, status_code=status.HTTP_202_ACCEPTED)
def ingest_telemetry(
    run_id: UUID,
    body: TelemetryBatchInput,
    simulator_token: str | None = Header(default=None, alias="X-Simulator-Token"),
    db: Session = Depends(get_db),
):
    expected_token = get_settings().simulator_api_key
    if not expected_token:
        raise HTTPException(status_code=503, detail="Simulator ingestion credential is not configured.")
    if simulator_token is None or not hmac.compare_digest(simulator_token, expected_token):
        raise HTTPException(status_code=403, detail="Simulator service credential is invalid.")

    run = db.get(SimulationRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Simulation run not found.")
    if run.status != RunStatus.RUNNING.value:
        raise HTTPException(status_code=409, detail="Telemetry can only be ingested for a running simulation.")
    profile = db.get(SimulationProfile, run.profile_revision_id)
    if profile is None:
        raise HTTPException(status_code=409, detail="Run profile is unavailable.")

    definitions = {
        (item["subsystem"], item["metric_key"]): item["unit"]
        for item in profile.metric_definitions
    }
    batch_id = uuid4()
    accepted = 0
    rejected = []
    for index, reading in enumerate(body.readings):
        if reading.source_type is not DataSourceType.SIMULATED:
            rejected.append({"index": index, "code": "SOURCE_NOT_ALLOWED", "message": "Run ingestion accepts SIMULATED readings only."})
            continue
        metric_unit = definitions.get((reading.subsystem.value, reading.metric_key))
        if metric_unit is None:
            rejected.append({"index": index, "code": "METRIC_NOT_CONFIGURED", "message": "Metric is not defined by the run profile."})
            continue
        if metric_unit != reading.unit:
            rejected.append({"index": index, "code": "UNIT_MISMATCH", "message": "Reading unit does not match the run profile."})
            continue
        if reading.profile_revision_id not in (None, run.profile_revision_id):
            rejected.append({"index": index, "code": "PROFILE_MISMATCH", "message": "Reading profile does not match the immutable run profile."})
            continue
        db.add(
            TelemetryReading(
                spacecraft_id=run.spacecraft_id,
                run_id=run.id,
                scenario_id=run.scenario_id,
                subsystem=reading.subsystem.value,
                metric_key=reading.metric_key,
                value=reading.value,
                unit=reading.unit,
                observed_at=reading.observed_at,
                quality=reading.quality.value,
                source_type=DataSourceType.SIMULATED.value,
                source_ref=reading.source_ref,
                profile_revision_id=run.profile_revision_id,
                generator_revision=reading.generator_revision,
                ingest_batch_id=batch_id,
            )
        )
        accepted += 1

    db.flush()
    record_audit(
        db,
        action="TELEMETRY_INGESTED",
        entity_type="simulation_run",
        entity_id=run.id,
        spacecraft_id=run.spacecraft_id,
        run_id=run.id,
        details={"accepted": accepted, "rejected": len(rejected), "ingest_batch_id": str(batch_id)},
    )
    db.commit()
    return TelemetryIngestResponse(accepted=accepted, rejected=rejected, request_id=uuid4())
