from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import Actor, get_actor, require_roles
from app.db.models import Scenario, SimulationProfile, SimulationRun
from app.db.session import get_db
from app.domain.enums import RunStatus
from app.schemas.common import API_ERROR_RESPONSES, EmptyRequest
from app.schemas.spacecraft import RunCreateResponse, RunRead, StopRunRequest
from app.services.audit import record_audit
from app.services.events import append_run_event
from app.services.idempotency import execute_idempotent
from app.simulator.service import validate_profile_metrics
from app.simulator.recovery import abort_active_recoveries

router = APIRouter(dependencies=[Depends(get_actor)], responses=API_ERROR_RESPONSES)
TERMINAL_STATUSES = {RunStatus.COMPLETED.value, RunStatus.STOPPED.value, RunStatus.FAILED.value}


@router.post("/scenarios/{scenario_id}/runs", response_model=RunCreateResponse, status_code=status.HTTP_202_ACCEPTED)
def create_run(
    scenario_id: UUID,
    body: EmptyRequest | None = None,
    actor: Actor = Depends(require_roles("RESEARCHER", "ADMIN")),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
):
    request_body = body or EmptyRequest()
    request_id = uuid4()

    def operation() -> RunCreateResponse:
        scenario = db.get(Scenario, scenario_id)
        if scenario is None or scenario.status != "ACTIVE":
            raise HTTPException(status_code=404, detail="Active scenario not found.")
        profile = db.get(SimulationProfile, scenario.profile_revision_id)
        if profile is None:
            raise HTTPException(status_code=409, detail="Scenario profile is unavailable.")
        validate_profile_metrics(profile.metric_definitions)
        run = SimulationRun(
            scenario_id=scenario.id,
            spacecraft_id=scenario.spacecraft_id,
            profile_revision_id=scenario.profile_revision_id,
            status=RunStatus.QUEUED.value,
            seed_snapshot=scenario.seed,
            created_by=actor.id,
        )
        db.add(run)
        db.flush()
        append_run_event(db, run, "simulation.status", {"status": run.status})
        record_audit(db, action="RUN_CREATED", entity_type="simulation_run", entity_id=run.id, actor_id=actor.id, spacecraft_id=run.spacecraft_id, run_id=run.id, request_id=request_id)
        return RunCreateResponse(run_id=run.id, status=run.status, request_id=request_id)

    return execute_idempotent(db, key=idempotency_key, actor_scope=str(actor.id), request_body=request_body, response_status=202, operation=operation)


@router.get("/runs/{run_id}", response_model=RunRead)
def get_run(run_id: UUID, db: Session = Depends(get_db)):
    run = db.get(SimulationRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Simulation run not found.")
    return run


def transition_run(
    run_id: UUID,
    *,
    expected: str,
    target: str,
    actor: Actor,
    db: Session,
    reason: str | None = None,
) -> RunRead:
    run = db.scalar(select(SimulationRun).where(SimulationRun.id == run_id).with_for_update())
    if run is None:
        raise HTTPException(status_code=404, detail="Simulation run not found.")
    if run.status != expected:
        raise HTTPException(
            status_code=409,
            detail=f"The run cannot transition to {target} from its current state.",
            headers={"X-State-Expected": expected},
        )
    previous = run.status
    now = datetime.now(timezone.utc)
    run.status = target
    run.updated_at = now
    if target == RunStatus.RUNNING.value and run.started_at is None:
        run.started_at = now
    if target in TERMINAL_STATUSES:
        run.ended_at = now
        run.terminal_reason = reason
        abort_active_recoveries(
            db,
            run=run,
            reason=reason or f"Simulation run transitioned to {target}.",
        )
    append_run_event(
        db,
        run,
        "simulation.status",
        {"status": target, "previous_status": previous, "reason": reason, "step_index": run.step_index},
    )
    record_audit(
        db,
        action=f"RUN_{target}",
        entity_type="simulation_run",
        entity_id=run.id,
        actor_id=actor.id,
        spacecraft_id=run.spacecraft_id,
        run_id=run.id,
        reason=reason,
    )
    db.flush()
    return RunRead.model_validate(run)


def mutate_run(
    run_id: UUID,
    body: EmptyRequest | StopRunRequest,
    *,
    expected: str,
    target: str,
    actor: Actor,
    idempotency_key: str | None,
    db: Session,
    reason: str | None = None,
) -> RunRead:
    return execute_idempotent(
        db,
        key=idempotency_key,
        actor_scope=f"{actor.id}:run:{run_id}",
        request_body=body,
        response_status=200,
        operation=lambda: transition_run(run_id, expected=expected, target=target, actor=actor, db=db, reason=reason),
    )


@router.post("/runs/{run_id}/start", response_model=RunRead, status_code=status.HTTP_202_ACCEPTED)
def start_run(
    run_id: UUID,
    request: Request,
    body: EmptyRequest | None = None,
    actor: Actor = Depends(require_roles("RESEARCHER", "ADMIN")),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
):
    if db.get(SimulationRun, run_id) is None:
        raise HTTPException(status_code=404, detail="Simulation run not found.")
    manager = request.app.state.simulator
    with manager.serialized(run_id):
        result = mutate_run(run_id, body or EmptyRequest(), expected="QUEUED", target="RUNNING", actor=actor, idempotency_key=idempotency_key, db=db)
        manager.start(run_id)
        return result


@router.post("/runs/{run_id}/pause", response_model=RunRead)
def pause_run(
    run_id: UUID,
    request: Request,
    body: EmptyRequest | None = None,
    actor: Actor = Depends(require_roles("RESEARCHER", "ADMIN")),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
):
    if db.get(SimulationRun, run_id) is None:
        raise HTTPException(status_code=404, detail="Simulation run not found.")
    manager = request.app.state.simulator
    with manager.serialized(run_id):
        result = mutate_run(run_id, body or EmptyRequest(), expected="RUNNING", target="PAUSED", actor=actor, idempotency_key=idempotency_key, db=db)
        manager.pause(run_id)
        return result


@router.post("/runs/{run_id}/resume", response_model=RunRead, status_code=status.HTTP_202_ACCEPTED)
def resume_run(
    run_id: UUID,
    request: Request,
    body: EmptyRequest | None = None,
    actor: Actor = Depends(require_roles("RESEARCHER", "ADMIN")),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
):
    if db.get(SimulationRun, run_id) is None:
        raise HTTPException(status_code=404, detail="Simulation run not found.")
    manager = request.app.state.simulator
    with manager.serialized(run_id):
        result = mutate_run(run_id, body or EmptyRequest(), expected="PAUSED", target="RUNNING", actor=actor, idempotency_key=idempotency_key, db=db)
        manager.start(run_id)
        return result


@router.post("/runs/{run_id}/stop", response_model=RunRead)
def stop_run(
    run_id: UUID,
    request: Request,
    body: StopRunRequest | None = None,
    actor: Actor = Depends(require_roles("RESEARCHER", "ADMIN")),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
):
    request_body = body or StopRunRequest()
    run = db.get(SimulationRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Simulation run not found.")
    if run.status not in {RunStatus.QUEUED.value, RunStatus.RUNNING.value, RunStatus.PAUSED.value}:
        raise HTTPException(status_code=409, detail="The run cannot be stopped from its current state.")
    expected_status = run.status
    manager = request.app.state.simulator
    with manager.serialized(run_id):
        result = mutate_run(
            run_id,
            request_body,
            expected=expected_status,
            target=RunStatus.STOPPED.value,
            actor=actor,
            idempotency_key=idempotency_key,
            db=db,
            reason=request_body.reason,
        )
        manager.stop(run_id)
        return result
