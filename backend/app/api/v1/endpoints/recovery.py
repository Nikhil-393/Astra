from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import Actor, get_actor, require_roles
from app.db.models import (
    AnomalyEvent,
    AuditEvent,
    FaultDiagnosis,
    RecoveryAction,
    RecoveryPlan,
    SimulationProfile,
    SimulationRun,
)
from app.db.session import get_db
from app.domain.enums import ActionStatus, DataSourceType, PlanStatus
from app.intelligence.inference import infer_diagnosis
from app.schemas.common import API_ERROR_RESPONSES, EmptyRequest, Page
from app.schemas.recovery import (
    AuditEventRead,
    RecoveryActionRead,
    RecoveryPlanCancellation,
    RecoveryPlanCreate,
    RecoveryPlanDecision,
    RecoveryPlanRead,
    RecoveryPlanRejection,
)
from app.services.audit import record_audit
from app.services.events import append_run_event
from app.services.fdir import assess_recovery
from app.services.idempotency import execute_idempotent
from app.services.pagination import page_query
from app.services.recovery_policy import CATALOG_REVISION, RECOVERY_ACTIONS, catalog_read

router = APIRouter(dependencies=[Depends(get_actor)], responses=API_ERROR_RESPONSES)
TERMINAL_PLANS = {
    PlanStatus.VERIFIED.value,
    PlanStatus.FAILED.value,
    PlanStatus.ABORTED.value,
    PlanStatus.REJECTED.value,
    PlanStatus.CANCELLED.value,
    PlanStatus.INCOMPLETE.value,
}


def plan_read(plan: RecoveryPlan, db: Session) -> RecoveryPlanRead:
    evidence_ids = plan.evidence.get("reading_ids", [])
    actions = list(
        db.scalars(
            select(RecoveryAction)
            .where(RecoveryAction.plan_id == plan.id)
            .order_by(RecoveryAction.ordinal)
        ).all()
    )
    assessment = plan.evidence.get("fault_assessment", {})
    return RecoveryPlanRead(
        id=plan.id,
        spacecraft_id=plan.spacecraft_id,
        run_id=plan.run_id,
        anomaly_id=plan.anomaly_id,
        diagnosis_id=plan.diagnosis_id,
        status=plan.status,
        action_catalog_revision=plan.action_catalog_revision,
        rationale=plan.rationale,
        evidence_reading_ids=[UUID(value) for value in evidence_ids],
        safety_checks=plan.safety_checks,
        proposed_at=plan.proposed_at,
        expires_at=plan.expires_at,
        created_by=plan.created_by,
        approved_by=plan.approved_by,
        approval_at=plan.approval_at,
        rejection_reason=plan.rejection_reason,
        fault_assessment=assessment,
        recommendations=plan.evidence.get("recommendations", []),
        operating_mode=plan.evidence.get("operating_mode", "MONITOR_ONLY"),
        actions=[RecoveryActionRead.model_validate(action) for action in actions],
    )


def add_plan_event(db: Session, plan: RecoveryPlan, action: str, actor: Actor, *, reason: str | None = None, details: dict | None = None) -> None:
    record_audit(
        db,
        action=action,
        entity_type="recovery_plan",
        entity_id=plan.id,
        actor_id=actor.id,
        spacecraft_id=plan.spacecraft_id,
        run_id=plan.run_id,
        outcome="DENIED" if plan.status == PlanStatus.BLOCKED.value else "SUCCESS",
        reason=reason,
        details=details,
    )


def _record_safety_outcome(db: Session, run: SimulationRun, plan: RecoveryPlan, reason: str) -> None:
    record_audit(
        db,
        action="RECOVERY_SAFETY_GATE",
        entity_type="recovery_plan",
        entity_id=plan.id,
        spacecraft_id=plan.spacecraft_id,
        run_id=run.id,
        outcome="DENIED" if plan.status == PlanStatus.BLOCKED.value else "SUCCESS",
        reason=reason,
        details={
            "operating_mode": plan.evidence.get("operating_mode"),
            "fault_assessment": plan.evidence.get("fault_assessment"),
            "safety_checks": plan.safety_checks,
            "recommendations": plan.evidence.get("recommendations", []),
        },
    )


def _mark_plan_blocked(
    db: Session,
    *,
    run: SimulationRun,
    plan: RecoveryPlan,
    action: RecoveryAction | None,
    actor: Actor | None,
    assessment: dict,
    reason: str,
) -> None:
    plan.status = PlanStatus.BLOCKED.value
    plan.safety_checks = assessment["checks"]
    plan.evidence = {
        **plan.evidence,
        "fault_assessment": assessment["fault_assessment"],
        "recommendations": assessment["recommendations"],
        "operating_mode": assessment["operating_mode"],
        "reading_ids": assessment["evidence_reading_ids"],
    }
    if action is not None and action.status == ActionStatus.PENDING.value:
        action.status = ActionStatus.ABORTED.value
        action.completed_at = datetime.now(timezone.utc)
        action.error_code = "SAFETY_GATE_BLOCKED"
        action.verification_result = {"status": "BLOCKED", "reason": reason}
    if actor is not None:
        add_plan_event(db, plan, "RECOVERY_PLAN_BLOCKED", actor, reason=reason)
    _record_safety_outcome(db, run, plan, reason)
    append_run_event(
        db,
        run,
        "recovery.plan.updated",
        {"plan_id": str(plan.id), "status": plan.status, "safety_checks": plan.safety_checks, "reason": reason},
    )


@router.post("/runs/{run_id}/recovery-plans", response_model=RecoveryPlanRead, status_code=status.HTTP_201_CREATED)
def create_recovery_plan(
    run_id: UUID,
    body: RecoveryPlanCreate,
    request: Request,
    actor: Actor = Depends(require_roles("RESEARCHER", "ADMIN")),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
):
    def operation() -> RecoveryPlanRead:
        run = db.scalar(
            select(SimulationRun)
            .where(SimulationRun.id == run_id)
            .with_for_update()
        )
        if run is None:
            raise HTTPException(status_code=404, detail="Simulation run not found.")
        profile = db.get(SimulationProfile, run.profile_revision_id)
        anomaly = None
        diagnosis = None
        if body.anomaly_id:
            anomaly = db.get(AnomalyEvent, body.anomaly_id)
            if anomaly is None or anomaly.run_id != run_id or anomaly.spacecraft_id != run.spacecraft_id:
                raise HTTPException(status_code=422, detail="Anomaly must belong to the requested run.")
            if anomaly.source_type != DataSourceType.SIMULATED.value:
                raise HTTPException(status_code=422, detail="Imported dataset evidence cannot create a recovery plan.")
        if body.diagnosis_id:
            diagnosis = db.get(FaultDiagnosis, body.diagnosis_id)
            if diagnosis is None or anomaly is None or diagnosis.anomaly_id != anomaly.id:
                raise HTTPException(status_code=422, detail="Diagnosis must belong to the selected anomaly.")
        if anomaly is not None and diagnosis is None and anomaly.source_type == DataSourceType.SIMULATED.value:
            diagnosis = db.scalar(
                select(FaultDiagnosis)
                .where(FaultDiagnosis.anomaly_id == anomaly.id)
                .order_by(FaultDiagnosis.created_at.desc())
            )
            if diagnosis is None:
                inference = infer_diagnosis(db, anomaly=anomaly)
                diagnosis_id = inference["outputs"].get("diagnosis_id")
                if diagnosis_id:
                    diagnosis = db.get(FaultDiagnosis, UUID(diagnosis_id))

        assessment = assess_recovery(
            db,
            run=run,
            profile=profile,
            anomaly=anomaly,
            diagnosis=diagnosis,
        )
        selected_action = assessment["selected_action"]
        action_record = None
        plan = RecoveryPlan(
            spacecraft_id=run.spacecraft_id,
            run_id=run.id,
            anomaly_id=anomaly.id if anomaly else None,
            diagnosis_id=diagnosis.id if diagnosis else None,
            status=PlanStatus.BLOCKED.value,
            action_catalog_revision=CATALOG_REVISION,
            rationale=(
                selected_action["description"]
                if selected_action is not None
                else "No recovery action was selected because diagnosis evidence is missing or unsupported."
            ),
            evidence={
                "reading_ids": assessment["evidence_reading_ids"],
                "source_type": anomaly.source_type if anomaly is not None else "UNKNOWN",
                "operating_mode": assessment["operating_mode"],
                "fault_assessment": assessment["fault_assessment"],
                "recommendations": assessment["recommendations"],
                "selected_action_id": assessment["selected_action_id"],
                "profile_revision_id": str(run.profile_revision_id),
            },
            safety_checks=assessment["checks"],
            created_by=actor.id,
        )
        db.add(plan)
        db.flush()
        if selected_action is not None:
            action_record = RecoveryAction(
                plan_id=plan.id,
                ordinal=1,
                action_id=assessment["selected_action_id"],
                target_subsystem=selected_action["subsystem"],
                parameters={},
                status=ActionStatus.PENDING.value if not assessment["blocked"] else ActionStatus.ABORTED.value,
                completed_at=datetime.now(timezone.utc) if assessment["blocked"] else None,
                error_code="SAFETY_GATE_BLOCKED" if assessment["blocked"] else None,
            )
            db.add(action_record)
            db.flush()
        if assessment["blocked"]:
            reason = next(
                (item["reason"] for item in assessment["checks"] if item["result"] == "BLOCK"),
                "One or more deterministic safety checks blocked this plan.",
            )
            _mark_plan_blocked(
                db,
                run=run,
                plan=plan,
                action=action_record,
                actor=actor,
                assessment=assessment,
                reason=reason,
            )
        elif assessment["requires_human_approval"]:
            plan.status = PlanStatus.PENDING_APPROVAL.value
            plan.expires_at = datetime.now(timezone.utc) + timedelta(
                seconds=int(profile.fdir_policy.get("approval_timeout_seconds", 300))
            )
            add_plan_event(
                db,
                plan,
                "RECOVERY_PLAN_PROPOSED",
                actor,
                details={"action_id": assessment["selected_action_id"], "requires_approval": True},
            )
            _record_safety_outcome(db, run, plan, "Safety gates passed; awaiting an independent human approver.")
        else:
            plan.status = PlanStatus.APPROVED.value
            add_plan_event(
                db,
                plan,
                "RECOVERY_PLAN_AUTONOMOUS_APPROVED",
                actor,
                details={"action_id": assessment["selected_action_id"], "operating_mode": assessment["operating_mode"]},
            )
            _record_safety_outcome(db, run, plan, "Eligible low-risk action approved by explicit simulated-autonomy policy.")
        append_run_event(
            db,
            run,
            "recovery.plan.updated",
            {"plan_id": str(plan.id), "status": plan.status, "safety_checks": plan.safety_checks},
        )
        db.flush()
        return plan_read(plan, db)

    manager = request.app.state.simulator
    with manager.serialized(run_id):
        return execute_idempotent(
            db,
            key=idempotency_key,
            actor_scope=f"{actor.id}:recovery-plans:{run_id}",
            request_body=body,
            response_status=201,
            operation=operation,
        )


@router.get("/recovery-plans/{plan_id}", response_model=RecoveryPlanRead)
def get_recovery_plan(plan_id: UUID, db: Session = Depends(get_db)):
    plan = db.get(RecoveryPlan, plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail="Recovery plan not found.")
    return plan_read(plan, db)


@router.get("/recovery-policies")
def get_recovery_policies():
    return {
        "catalog_revision": CATALOG_REVISION,
        "execution_scope": "VIRTUAL_SIMULATOR_ONLY",
        "operating_modes": ["MONITOR_ONLY", "HUMAN_APPROVED", "AUTONOMOUS_SIMULATED"],
        "actions": catalog_read(),
    }


def _refresh_plan_assessment(db: Session, plan: RecoveryPlan) -> tuple[SimulationRun, dict, RecoveryAction | None]:
    run = db.get(SimulationRun, plan.run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Simulation run not found.")
    profile = db.get(SimulationProfile, run.profile_revision_id)
    anomaly = db.get(AnomalyEvent, plan.anomaly_id) if plan.anomaly_id else None
    diagnosis = db.get(FaultDiagnosis, plan.diagnosis_id) if plan.diagnosis_id else None
    assessment = assess_recovery(
        db,
        run=run,
        profile=profile,
        anomaly=anomaly,
        diagnosis=diagnosis,
        exclude_plan_id=plan.id,
    )
    action_record = db.scalar(
        select(RecoveryAction).where(RecoveryAction.plan_id == plan.id).order_by(RecoveryAction.ordinal)
    )
    return run, assessment, action_record


def _store_refreshed_assessment(plan: RecoveryPlan, assessment: dict) -> None:
    plan.safety_checks = assessment["checks"]
    plan.evidence = {
        **plan.evidence,
        "fault_assessment": assessment["fault_assessment"],
        "recommendations": assessment["recommendations"],
        "operating_mode": assessment["operating_mode"],
        "selected_action_id": assessment["selected_action_id"],
        "reading_ids": assessment["evidence_reading_ids"],
    }


def _approval_binding_valid(plan: RecoveryPlan, assessment: dict, action: RecoveryAction | None) -> bool:
    return (
        action is not None
        and action.action_id == plan.evidence.get("selected_action_id")
        and action.action_id == assessment.get("selected_action_id")
        and list(plan.evidence.get("reading_ids", [])) == assessment.get("evidence_reading_ids", [])
        and plan.action_catalog_revision == CATALOG_REVISION
    )


@router.post("/recovery-plans/{plan_id}/approve", response_model=RecoveryPlanRead)
def approve_recovery_plan(
    plan_id: UUID,
    body: RecoveryPlanDecision,
    actor: Actor = Depends(require_roles("APPROVER", "ADMIN")),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
):
    def operation() -> RecoveryPlanRead:
        plan = db.scalar(select(RecoveryPlan).where(RecoveryPlan.id == plan_id).with_for_update())
        if plan is None:
            raise HTTPException(status_code=404, detail="Recovery plan not found.")
        if plan.status == PlanStatus.BLOCKED.value:
            raise HTTPException(status_code=422, detail="Recovery plan is blocked by safety checks and cannot be approved.")
        if plan.status != PlanStatus.PENDING_APPROVAL.value:
            raise HTTPException(status_code=409, detail="Recovery plan is not awaiting approval.")
        if plan.expires_at and _aware(plan.expires_at) <= datetime.now(timezone.utc):
            raise HTTPException(status_code=409, detail="Recovery plan has expired.")
        if plan.created_by == actor.id:
            raise HTTPException(status_code=403, detail="Plan creator cannot approve their own plan.")
        run, assessment, action_record = _refresh_plan_assessment(db, plan)
        if assessment["blocked"] or not _approval_binding_valid(plan, assessment, action_record):
            _store_refreshed_assessment(plan, assessment)
            _mark_plan_blocked(
                db,
                run=run,
                plan=plan,
                action=action_record,
                actor=actor,
                assessment=assessment,
                reason="Safety revalidation or approval binding failed.",
            )
            return plan_read(plan, db)
        if action_record is None or not assessment["requires_human_approval"]:
            raise HTTPException(status_code=409, detail="This plan is not awaiting human approval.")
        _store_refreshed_assessment(plan, assessment)
        plan.status = PlanStatus.APPROVED.value
        plan.approved_by = actor.id
        plan.approval_at = datetime.now(timezone.utc)
        add_plan_event(db, plan, "RECOVERY_PLAN_APPROVED", actor, details={"comment": body.comment})
        db.flush()
        _record_safety_outcome(db, run, plan, "Independent human approval recorded after current safety checks passed.")
        append_run_event(
            db,
            run,
            "recovery.plan.updated",
            {"plan_id": str(plan.id), "status": plan.status, "safety_checks": plan.safety_checks},
        )
        return plan_read(plan, db)

    return execute_idempotent(db, key=idempotency_key, actor_scope=f"{actor.id}:approve-plan:{plan_id}", request_body=body, response_status=200, operation=operation)


@router.post("/recovery-plans/{plan_id}/reject", response_model=RecoveryPlanRead)
def reject_recovery_plan(
    plan_id: UUID,
    body: RecoveryPlanRejection,
    actor: Actor = Depends(require_roles("APPROVER", "ADMIN")),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
):
    def operation() -> RecoveryPlanRead:
        plan = db.get(RecoveryPlan, plan_id)
        if plan is None:
            raise HTTPException(status_code=404, detail="Recovery plan not found.")
        if plan.status in TERMINAL_PLANS or plan.status in {PlanStatus.EXECUTING.value, PlanStatus.VERIFIED.value}:
            raise HTTPException(status_code=409, detail="Recovery plan cannot be rejected in its current state.")
        plan.status = PlanStatus.REJECTED.value
        plan.rejection_reason = body.reason
        add_plan_event(db, plan, "RECOVERY_PLAN_REJECTED", actor, reason=body.reason)
        record_audit(
            db,
            action="RECOVERY_PLAN_REJECTED",
            entity_type="recovery_plan",
            entity_id=plan.id,
            actor_id=actor.id,
            spacecraft_id=plan.spacecraft_id,
            run_id=plan.run_id,
            outcome="REJECTED",
            reason=body.reason,
        )
        db.flush()
        return plan_read(plan, db)

    return execute_idempotent(db, key=idempotency_key, actor_scope=f"{actor.id}:reject-plan:{plan_id}", request_body=body, response_status=200, operation=operation)


@router.post("/recovery-plans/{plan_id}/execute", response_model=RecoveryPlanRead, status_code=status.HTTP_202_ACCEPTED)
def execute_recovery_plan(
    plan_id: UUID,
    request: Request,
    body: EmptyRequest | None = None,
    actor: Actor = Depends(require_roles("RESEARCHER", "ADMIN")),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
):
    def operation() -> RecoveryPlanRead:
        plan = db.scalar(select(RecoveryPlan).where(RecoveryPlan.id == plan_id).with_for_update())
        if plan is None:
            raise HTTPException(status_code=404, detail="Recovery plan not found.")
        if plan.status != PlanStatus.APPROVED.value:
            raise HTTPException(status_code=422, detail="Recovery plan has not passed safety checks and approval.")
        if plan.expires_at and _aware(plan.expires_at) <= datetime.now(timezone.utc):
            raise HTTPException(status_code=409, detail="Recovery plan approval has expired.")
        run, assessment, action_record = _refresh_plan_assessment(db, plan)
        approval_is_valid = not assessment["requires_human_approval"] or (
            plan.approved_by is not None and plan.approval_at is not None
        )
        binding_is_valid = _approval_binding_valid(plan, assessment, action_record)
        if assessment["blocked"] or not approval_is_valid or not binding_is_valid:
            _store_refreshed_assessment(plan, assessment)
            _mark_plan_blocked(
                db,
                run=run,
                plan=plan,
                action=action_record,
                actor=actor,
                assessment=assessment,
                reason="Execution-time safety revalidation or approval binding failed.",
            )
            return plan_read(plan, db)
        if action_record is None or action_record.status != ActionStatus.PENDING.value:
            raise HTTPException(status_code=409, detail="Recovery action is not in a queueable state.")
        _store_refreshed_assessment(plan, assessment)
        plan.status = PlanStatus.EXECUTING.value
        add_plan_event(
            db,
            plan,
            "RECOVERY_EXECUTION_QUEUED",
            actor,
            details={"action_record_id": str(action_record.id), "action_id": action_record.action_id},
        )
        _record_safety_outcome(db, run, plan, "Execution-time deterministic safety checks passed.")
        append_run_event(
            db,
            run,
            "recovery.plan.updated",
            {"plan_id": str(plan.id), "status": plan.status, "safety_checks": plan.safety_checks},
        )
        db.flush()
        return plan_read(plan, db)

    run_id = db.scalar(select(RecoveryPlan.run_id).where(RecoveryPlan.id == plan_id))
    if run_id is None:
        raise HTTPException(status_code=404, detail="Recovery plan not found.")
    manager = request.app.state.simulator
    with manager.serialized(run_id):
        result = execute_idempotent(
            db,
            key=idempotency_key,
            actor_scope=f"{actor.id}:execute-plan:{plan_id}",
            request_body=body or EmptyRequest(),
            response_status=202,
            operation=operation,
        )
        if result.status == PlanStatus.EXECUTING.value:
            manager.start(run_id)
        return result


@router.post("/recovery-plans/{plan_id}/cancel", response_model=RecoveryPlanRead)
def cancel_recovery_plan(
    plan_id: UUID,
    body: RecoveryPlanCancellation,
    actor: Actor = Depends(require_roles("RESEARCHER", "APPROVER", "ADMIN")),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
):
    def operation() -> RecoveryPlanRead:
        plan = db.get(RecoveryPlan, plan_id)
        if plan is None:
            raise HTTPException(status_code=404, detail="Recovery plan not found.")
        if plan.status in TERMINAL_PLANS or plan.status == PlanStatus.EXECUTING.value:
            raise HTTPException(status_code=409, detail="Recovery plan cannot be cancelled in its current state.")
        plan.status = PlanStatus.CANCELLED.value
        add_plan_event(db, plan, "RECOVERY_PLAN_CANCELLED", actor, reason=body.reason)
        run = db.get(SimulationRun, plan.run_id)
        if run is not None:
            append_run_event(
                db,
                run,
                "recovery.plan.updated",
                {"plan_id": str(plan.id), "status": plan.status, "safety_checks": plan.safety_checks, "reason": body.reason},
            )
        db.flush()
        return plan_read(plan, db)

    return execute_idempotent(db, key=idempotency_key, actor_scope=f"{actor.id}:cancel-plan:{plan_id}", request_body=body, response_status=200, operation=operation)


@router.get("/recovery-plans/{plan_id}/actions", response_model=Page[RecoveryActionRead])
def list_recovery_actions(
    plan_id: UUID,
    cursor: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
):
    if db.get(RecoveryPlan, plan_id) is None:
        raise HTTPException(status_code=404, detail="Recovery plan not found.")
    return page_query(db, RecoveryAction, limit=limit, cursor=cursor, statement=select(RecoveryAction).where(RecoveryAction.plan_id == plan_id))


@router.get("/runs/{run_id}/recovery-plans", response_model=Page[RecoveryPlanRead])
def list_run_recovery_plans(
    run_id: UUID,
    cursor: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
):
    if db.get(SimulationRun, run_id) is None:
        raise HTTPException(status_code=404, detail="Simulation run not found.")
    page = page_query(
        db,
        RecoveryPlan,
        limit=limit,
        cursor=cursor,
        statement=select(RecoveryPlan).where(RecoveryPlan.run_id == run_id),
    )
    return Page[RecoveryPlanRead](
        items=[plan_read(plan, db) for plan in page.items],
        next_cursor=page.next_cursor,
        limit=page.limit,
    )


@router.get("/recovery-history", response_model=Page[RecoveryPlanRead])
def list_recovery_history(
    spacecraft_id: UUID | None = None,
    run_id: UUID | None = None,
    subsystem: str | None = Query(default=None, pattern="^(POWER|THERMAL|COMMUNICATION|PROPULSION)$"),
    recovery_status: str | None = Query(
        default=None,
        alias="status",
        pattern="^(PROPOSED|BLOCKED|PENDING_APPROVAL|APPROVED|REJECTED|EXECUTING|VERIFIED|FAILED|ABORTED|CANCELLED|INCOMPLETE)$",
    ),
    cursor: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
):
    query = select(RecoveryPlan)
    if spacecraft_id is not None:
        query = query.where(RecoveryPlan.spacecraft_id == spacecraft_id)
    if run_id is not None:
        query = query.where(RecoveryPlan.run_id == run_id)
    if subsystem is not None:
        query = query.join(AnomalyEvent, RecoveryPlan.anomaly_id == AnomalyEvent.id).where(
            AnomalyEvent.subsystem == subsystem
        )
    if recovery_status is not None:
        query = query.where(RecoveryPlan.status == recovery_status)
    page = page_query(db, RecoveryPlan, limit=limit, cursor=cursor, statement=query)
    return Page[RecoveryPlanRead](
        items=[plan_read(plan, db) for plan in page.items],
        next_cursor=page.next_cursor,
        limit=page.limit,
    )


@router.get("/audit-events", response_model=Page[AuditEventRead])
def list_audit_events(
    run_id: UUID | None = None,
    entity_type: str | None = Query(default=None, max_length=64),
    entity_id: UUID | None = None,
    from_time: datetime | None = Query(default=None, alias="from"),
    to_time: datetime | None = Query(default=None, alias="to"),
    cursor: str | None = None,
    limit: int = Query(default=100, ge=1, le=200),
    db: Session = Depends(get_db),
):
    for value, name in ((from_time, "from"), (to_time, "to")):
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise HTTPException(status_code=422, detail=f"{name} must include a timezone.")
    if from_time and to_time and from_time >= to_time:
        raise HTTPException(status_code=422, detail="from must be earlier than to.")
    query = select(AuditEvent)
    if run_id:
        query = query.where(AuditEvent.run_id == run_id)
    if entity_type:
        query = query.where(AuditEvent.entity_type == entity_type)
    if entity_id:
        query = query.where(AuditEvent.entity_id == entity_id)
    if from_time:
        query = query.where(AuditEvent.occurred_at >= from_time)
    if to_time:
        query = query.where(AuditEvent.occurred_at <= to_time)
    return page_query(db, AuditEvent, limit=limit, cursor=cursor, statement=query)


def _aware(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
