from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security import Actor, get_actor, require_roles
from app.db.models import Scenario, SimulationProfile, Spacecraft
from app.db.session import get_db
from app.domain.enums import ProfileStatus
from app.schemas.common import API_ERROR_RESPONSES, EmptyRequest, Page
from app.schemas.spacecraft import (
    ProfileCreate,
    ProfileUpdate,
    ScenarioCreate,
    ScenarioRead,
    SimulationProfileFields,
    SimulationProfileRead,
    SpacecraftCreate,
    SpacecraftRead,
    SpacecraftUpdate,
)
from app.simulator.service import METRIC_CATALOG
from app.services.audit import record_audit
from app.services.idempotency import execute_idempotent
from app.services.pagination import page_query

router = APIRouter(dependencies=[Depends(get_actor)], responses=API_ERROR_RESPONSES)


@router.get("/spacecraft", response_model=Page[SpacecraftRead])
def list_spacecraft(
    cursor: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    spacecraft_status: str | None = Query(default=None, alias="status", pattern="^(ACTIVE|ARCHIVED)$"),
    db: Session = Depends(get_db),
):
    query = select(Spacecraft)
    if spacecraft_status:
        query = query.where(Spacecraft.status == spacecraft_status)
    return page_query(db, Spacecraft, limit=limit, cursor=cursor, statement=query)


@router.post("/spacecraft", response_model=SpacecraftRead, status_code=status.HTTP_201_CREATED)
def create_spacecraft(
    body: SpacecraftCreate,
    actor: Actor = Depends(require_roles("RESEARCHER", "ADMIN")),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
):
    def operation() -> SpacecraftRead:
        spacecraft = Spacecraft(name=body.name.strip(), description=body.description)
        db.add(spacecraft)
        db.flush()
        record_audit(db, action="SPACECRAFT_CREATED", entity_type="spacecraft", entity_id=spacecraft.id, actor_id=actor.id, spacecraft_id=spacecraft.id)
        return SpacecraftRead.model_validate(spacecraft)

    return execute_idempotent(db, key=idempotency_key, actor_scope=str(actor.id), request_body=body, response_status=201, operation=operation)


@router.get("/spacecraft/{spacecraft_id}", response_model=SpacecraftRead)
def get_spacecraft(spacecraft_id: UUID, db: Session = Depends(get_db)):
    spacecraft = db.get(Spacecraft, spacecraft_id)
    if spacecraft is None:
        raise HTTPException(status_code=404, detail="Spacecraft not found.")
    return spacecraft


@router.patch("/spacecraft/{spacecraft_id}", response_model=SpacecraftRead)
def update_spacecraft(
    spacecraft_id: UUID,
    body: SpacecraftUpdate,
    actor: Actor = Depends(require_roles("RESEARCHER", "ADMIN")),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
):
    def operation() -> SpacecraftRead:
        spacecraft = db.get(Spacecraft, spacecraft_id)
        if spacecraft is None:
            raise HTTPException(status_code=404, detail="Spacecraft not found.")
        if spacecraft.status == "ARCHIVED":
            raise HTTPException(status_code=409, detail="Archived spacecraft cannot be updated.")
        for field, value in body.model_dump(exclude_unset=True).items():
            setattr(spacecraft, field, value.strip() if field == "name" and value else value)
        spacecraft.updated_at = datetime.now(timezone.utc)
        record_audit(db, action="SPACECRAFT_UPDATED", entity_type="spacecraft", entity_id=spacecraft.id, actor_id=actor.id, spacecraft_id=spacecraft.id)
        db.flush()
        return SpacecraftRead.model_validate(spacecraft)

    return execute_idempotent(db, key=idempotency_key, actor_scope=f"{actor.id}:spacecraft:{spacecraft_id}", request_body=body, response_status=200, operation=operation)


@router.post("/spacecraft/{spacecraft_id}/archive", response_model=SpacecraftRead)
def archive_spacecraft(
    spacecraft_id: UUID,
    body: EmptyRequest | None = None,
    actor: Actor = Depends(require_roles("ADMIN")),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
):
    request_body = body or EmptyRequest()

    def operation() -> SpacecraftRead:
        spacecraft = db.get(Spacecraft, spacecraft_id)
        if spacecraft is None:
            raise HTTPException(status_code=404, detail="Spacecraft not found.")
        if spacecraft.status != "ARCHIVED":
            spacecraft.status = "ARCHIVED"
            spacecraft.archived_at = datetime.now(timezone.utc)
            spacecraft.updated_at = spacecraft.archived_at
            record_audit(db, action="SPACECRAFT_ARCHIVED", entity_type="spacecraft", entity_id=spacecraft.id, actor_id=actor.id, spacecraft_id=spacecraft.id)
        db.flush()
        return SpacecraftRead.model_validate(spacecraft)

    return execute_idempotent(db, key=idempotency_key, actor_scope=f"{actor.id}:archive:{spacecraft_id}", request_body=request_body, response_status=200, operation=operation)


@router.get("/spacecraft/{spacecraft_id}/profiles", response_model=Page[SimulationProfileRead])
def list_profiles(
    spacecraft_id: UUID,
    cursor: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
):
    if db.get(Spacecraft, spacecraft_id) is None:
        raise HTTPException(status_code=404, detail="Spacecraft not found.")
    return page_query(db, SimulationProfile, limit=limit, cursor=cursor, statement=select(SimulationProfile).where(SimulationProfile.spacecraft_id == spacecraft_id))


@router.post("/spacecraft/{spacecraft_id}/profiles", response_model=SimulationProfileRead, status_code=201)
def create_profile(
    spacecraft_id: UUID,
    body: ProfileCreate,
    actor: Actor = Depends(require_roles("RESEARCHER", "ADMIN")),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
):
    def operation() -> SimulationProfileRead:
        spacecraft = db.get(Spacecraft, spacecraft_id)
        if spacecraft is None or spacecraft.status != "ACTIVE":
            raise HTTPException(status_code=404, detail="Active spacecraft not found.")
        revision = (db.scalar(select(func.max(SimulationProfile.revision)).where(SimulationProfile.spacecraft_id == spacecraft_id)) or 0) + 1
        fields = body.model_dump(mode="json")
        profile = SimulationProfile(
            spacecraft_id=spacecraft_id,
            revision=revision,
            status=ProfileStatus.DRAFT.value,
            created_by=actor.id,
            **fields,
        )
        db.add(profile)
        db.flush()
        record_audit(db, action="PROFILE_CREATED", entity_type="simulation_profile", entity_id=profile.id, actor_id=actor.id, spacecraft_id=spacecraft_id)
        return SimulationProfileRead.model_validate(profile)

    return execute_idempotent(db, key=idempotency_key, actor_scope=f"{actor.id}:profiles:{spacecraft_id}", request_body=body, response_status=201, operation=operation)


@router.get("/profiles/{profile_revision_id}", response_model=SimulationProfileRead)
def get_profile(profile_revision_id: UUID, db: Session = Depends(get_db)):
    profile = db.get(SimulationProfile, profile_revision_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Simulation profile not found.")
    return profile


@router.patch("/profiles/{profile_revision_id}", response_model=SimulationProfileRead)
def update_profile(
    profile_revision_id: UUID,
    body: ProfileUpdate,
    actor: Actor = Depends(require_roles("RESEARCHER", "ADMIN")),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
):
    def operation() -> SimulationProfileRead:
        profile = db.get(SimulationProfile, profile_revision_id)
        if profile is None:
            raise HTTPException(status_code=404, detail="Simulation profile not found.")
        if profile.status != ProfileStatus.DRAFT.value:
            raise HTTPException(status_code=409, detail="Only draft profiles may be updated.")
        merged = {
            "source_policy": profile.source_policy,
            "metric_definitions": profile.metric_definitions,
            "synthetic_limits": profile.synthetic_limits,
            "detector_policy": profile.detector_policy,
            "fdir_policy": profile.fdir_policy,
        }
        merged.update(body.model_dump(mode="json", exclude_unset=True))
        validated = SimulationProfileFields.model_validate(merged)
        for field, value in validated.model_dump(mode="json").items():
            setattr(profile, field, value)
        record_audit(db, action="PROFILE_UPDATED", entity_type="simulation_profile", entity_id=profile.id, actor_id=actor.id, spacecraft_id=profile.spacecraft_id)
        db.flush()
        return SimulationProfileRead.model_validate(profile)

    return execute_idempotent(db, key=idempotency_key, actor_scope=f"{actor.id}:profile:{profile_revision_id}", request_body=body, response_status=200, operation=operation)


@router.post("/profiles/{profile_revision_id}/activate", response_model=SimulationProfileRead)
def activate_profile(
    profile_revision_id: UUID,
    body: EmptyRequest | None = None,
    actor: Actor = Depends(require_roles("RESEARCHER", "ADMIN")),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
):
    request_body = body or EmptyRequest()

    def operation() -> SimulationProfileRead:
        profile = db.get(SimulationProfile, profile_revision_id)
        if profile is None:
            raise HTTPException(status_code=404, detail="Simulation profile not found.")
        if profile.status != ProfileStatus.DRAFT.value:
            raise HTTPException(status_code=409, detail="Only draft profiles may be activated.")
        SimulationProfileFields.model_validate(
            {
                "source_policy": profile.source_policy,
                "metric_definitions": profile.metric_definitions,
                "synthetic_limits": profile.synthetic_limits,
                "detector_policy": profile.detector_policy,
                "fdir_policy": profile.fdir_policy,
            }
        )
        profile.status = ProfileStatus.ACTIVE.value
        profile.activated_at = datetime.now(timezone.utc)
        record_audit(db, action="PROFILE_ACTIVATED", entity_type="simulation_profile", entity_id=profile.id, actor_id=actor.id, spacecraft_id=profile.spacecraft_id)
        db.flush()
        return SimulationProfileRead.model_validate(profile)

    return execute_idempotent(db, key=idempotency_key, actor_scope=f"{actor.id}:activate-profile:{profile_revision_id}", request_body=request_body, response_status=200, operation=operation)


@router.get("/spacecraft/{spacecraft_id}/scenarios", response_model=Page[ScenarioRead])
def list_scenarios(
    spacecraft_id: UUID,
    cursor: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
):
    if db.get(Spacecraft, spacecraft_id) is None:
        raise HTTPException(status_code=404, detail="Spacecraft not found.")
    return page_query(db, Scenario, limit=limit, cursor=cursor, statement=select(Scenario).where(Scenario.spacecraft_id == spacecraft_id))


@router.post("/spacecraft/{spacecraft_id}/scenarios", response_model=ScenarioRead, status_code=201)
def create_scenario(
    spacecraft_id: UUID,
    body: ScenarioCreate,
    actor: Actor = Depends(require_roles("RESEARCHER", "ADMIN")),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
):
    def operation() -> ScenarioRead:
        spacecraft = db.get(Spacecraft, spacecraft_id)
        if spacecraft is None or spacecraft.status != "ACTIVE":
            raise HTTPException(status_code=404, detail="Active spacecraft not found.")
        profile = db.get(SimulationProfile, body.profile_revision_id)
        if profile is None or profile.spacecraft_id != spacecraft_id:
            raise HTTPException(status_code=404, detail="Simulation profile not found.")
        if profile.status != ProfileStatus.ACTIVE.value:
            raise HTTPException(status_code=422, detail="Scenario requires an active profile revision.")
        fault_ids = [fault.fault_id for fault in body.faults]
        if len(set(fault_ids)) != len(fault_ids):
            raise HTTPException(status_code=422, detail="Fault identifiers must be unique within a scenario.")
        metric_units = {
            (item["subsystem"], item["metric_key"]): item["unit"]
            for item in profile.metric_definitions
        }
        for fault in body.faults:
            metric_key = (fault.subsystem.value, fault.metric_key)
            if metric_key not in metric_units:
                raise HTTPException(
                    status_code=422,
                    detail=f"Fault {fault.fault_id} targets a metric not configured in the selected profile.",
                )
            if metric_key not in METRIC_CATALOG:
                raise HTTPException(status_code=422, detail=f"Fault targets an unsupported synthetic metric: {metric_key[0]}.{metric_key[1]}.")
            if metric_units[metric_key] != METRIC_CATALOG[metric_key]:
                raise HTTPException(status_code=422, detail=f"Fault target has an incompatible unit: {metric_key[0]}.{metric_key[1]}.")
            if fault.injection_step >= body.step_policy.max_steps:
                raise HTTPException(status_code=422, detail=f"Fault {fault.fault_id} injection_step must be less than max_steps.")
            if fault.fault_type.value == "COMMUNICATION_PACKET_LOSS" and fault.metric_key != "packet_delivery_ratio":
                raise HTTPException(status_code=422, detail="Packet loss must target packet_delivery_ratio.")
        scenario = Scenario(
            spacecraft_id=spacecraft_id,
            name=body.name.strip(),
            description=body.description,
            profile_revision_id=profile.id,
            seed=body.seed,
            step_policy=body.step_policy.model_dump(mode="json"),
            operating_profile=body.operating_profile.model_dump(mode="json"),
            faults=[fault.model_dump(mode="json") for fault in body.faults],
            created_by=actor.id,
        )
        db.add(scenario)
        db.flush()
        record_audit(db, action="SCENARIO_CREATED", entity_type="scenario", entity_id=scenario.id, actor_id=actor.id, spacecraft_id=spacecraft_id)
        return ScenarioRead.model_validate(scenario)

    return execute_idempotent(db, key=idempotency_key, actor_scope=f"{actor.id}:scenarios:{spacecraft_id}", request_body=body, response_status=201, operation=operation)


@router.get("/scenarios/{scenario_id}", response_model=ScenarioRead)
def get_scenario(scenario_id: UUID, db: Session = Depends(get_db)):
    scenario = db.get(Scenario, scenario_id)
    if scenario is None:
        raise HTTPException(status_code=404, detail="Scenario not found.")
    return ScenarioRead.model_validate(scenario)
