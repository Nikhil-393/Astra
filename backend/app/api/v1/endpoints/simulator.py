from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import Actor, get_actor, require_roles
from app.db.models import Scenario, SimulationProfile, SimulationRun, TelemetryGap
from app.db.session import get_db
from app.domain.enums import RunStatus
from app.schemas.common import API_ERROR_RESPONSES, Page
from app.schemas.simulator import FaultInjection, OperatingProfile, ScenarioPreset, SimulationControlRead, SimulationSpeedRequest, TelemetryGapRead
from app.schemas.spacecraft import RunCreateResponse
from app.services.audit import record_audit
from app.services.events import append_run_event
from app.services.idempotency import execute_idempotent
from app.services.pagination import page_query
from app.simulator.generator import DEFAULT_OPERATING_PROFILE

router = APIRouter(dependencies=[Depends(get_actor)], responses=API_ERROR_RESPONSES)


def _fault(
    fault_id: str,
    subsystem: str,
    metric_key: str,
    fault_type: str,
    parameters: dict,
    *,
    severity: str = "MEDIUM",
    injection_step: int = 5,
) -> FaultInjection:
    return FaultInjection.model_validate(
        {
            "fault_id": fault_id,
            "subsystem": subsystem,
            "metric_key": metric_key,
            "fault_type": fault_type,
            "severity": severity,
            "injection_step": injection_step,
            "parameters": parameters,
            "expected_detection": {
                "expected_detected": True,
                "detection_window_steps": 3,
                "expected_detector": "research-rule-or-model",
                "rationale": "Synthetic test label only; no detector is implied to be active.",
            },
            "ground_truth_labels": [fault_type.lower(), subsystem.lower()],
        }
    )


@router.get("/simulator/presets", response_model=list[ScenarioPreset], tags=["simulator"])
def list_presets():
    return [
        ScenarioPreset(
            preset_id="normal_baseline",
            name="Normal synthetic baseline",
            description="Four-module baseline with seeded controlled noise and no injected faults.",
            faults=[],
            operating_profile=OperatingProfile.model_validate(DEFAULT_OPERATING_PROFILE),
        ),
        ScenarioPreset(
            preset_id="power_gradual_degradation",
            name="Power gradual degradation",
            description="Gradual synthetic decline in battery charge after the configured injection step.",
            faults=[
                _fault(
                    "fault-power-degradation",
                    "POWER",
                    "battery_charge_pct",
                    "GRADUAL_DEGRADATION",
                    {"rate_per_step": 0.015},
                )
            ],
            operating_profile=OperatingProfile.model_validate(DEFAULT_OPERATING_PROFILE),
        ),
        ScenarioPreset(
            preset_id="thermal_sensor_drift",
            name="Thermal sensor drift",
            description="Synthetic additive sensor drift in electronics temperature.",
            faults=[
                _fault(
                    "fault-thermal-drift",
                    "THERMAL",
                    "electronics_temp",
                    "SENSOR_DRIFT",
                    {"drift_per_step": 0.2},
                )
            ],
            operating_profile=OperatingProfile.model_validate(DEFAULT_OPERATING_PROFILE),
        ),
        ScenarioPreset(
            preset_id="communication_packet_loss",
            name="Communication packet loss",
            description="Synthetic reduction in packet delivery ratio.",
            faults=[
                _fault(
                    "fault-communication-loss",
                    "COMMUNICATION",
                    "packet_delivery_ratio",
                    "COMMUNICATION_PACKET_LOSS",
                    {"loss_fraction": 0.25},
                )
            ],
            operating_profile=OperatingProfile.model_validate(DEFAULT_OPERATING_PROFILE),
        ),
        ScenarioPreset(
            preset_id="propulsion_sensor_spike",
            name="Propulsion sensor spike",
            description="One-step synthetic spike in thrust estimate.",
            faults=[
                _fault(
                    "fault-propulsion-spike",
                    "PROPULSION",
                    "thrust_estimate_n",
                    "SENSOR_SPIKE",
                    {"delta": 0.8},
                )
            ],
            operating_profile=OperatingProfile.model_validate(DEFAULT_OPERATING_PROFILE),
        ),
        ScenarioPreset(
            preset_id="power_sensor_stuck",
            name="Power sensor stuck",
            description="Synthetic stuck value in the electrical bus-voltage sensor.",
            faults=[
                _fault(
                    "fault-power-stuck",
                    "POWER",
                    "bus_voltage",
                    "STUCK_SENSOR",
                    {},
                )
            ],
            operating_profile=OperatingProfile.model_validate(DEFAULT_OPERATING_PROFILE),
        ),
        ScenarioPreset(
            preset_id="simultaneous_faults",
            name="Simultaneous subsystem faults",
            description="Two independent synthetic faults injected in different subsystems.",
            faults=[
                _fault(
                    "fault-power-step",
                    "POWER",
                    "bus_voltage",
                    "SUDDEN_VALUE_CHANGE",
                    {"delta": -2.0},
                    severity="HIGH",
                ),
                _fault(
                    "fault-communication-dropout",
                    "COMMUNICATION",
                    "packet_delivery_ratio",
                    "MISSING_TELEMETRY",
                    {},
                ),
            ],
            operating_profile=OperatingProfile.model_validate(DEFAULT_OPERATING_PROFILE),
        ),
    ]


@router.patch(
    "/runs/{run_id}/simulation-speed",
    response_model=SimulationControlRead,
    tags=["simulator"],
)
def set_simulation_speed(
    run_id: UUID,
    body: SimulationSpeedRequest,
    request: Request,
    actor: Actor = Depends(require_roles("RESEARCHER", "ADMIN")),
    db: Session = Depends(get_db),
):
    if db.get(SimulationRun, run_id) is None:
        raise HTTPException(status_code=404, detail="Simulation run not found.")
    manager = request.app.state.simulator
    with manager.serialized(run_id):
        run = db.get(SimulationRun, run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="Simulation run not found.")
        if run.status not in {RunStatus.RUNNING.value, RunStatus.PAUSED.value}:
            raise HTTPException(status_code=409, detail="Simulation speed can only be changed on a running or paused run.")
        manager.set_speed(run_id, body.speed_multiplier)
        if run.status == RunStatus.PAUSED.value:
            manager.pause(run_id)
        record_audit(
            db,
            action="SIMULATION_SPEED_CHANGED",
            entity_type="simulation_run",
            entity_id=run.id,
            actor_id=actor.id,
            spacecraft_id=run.spacecraft_id,
            run_id=run.id,
            details={"speed_multiplier": body.speed_multiplier},
        )
        db.commit()
        return SimulationControlRead(
            run_id=run.id,
            status=run.status,
            speed_multiplier=manager.speed(run_id),
            step_index=run.step_index,
        )


@router.post(
    "/runs/{run_id}/reset",
    response_model=RunCreateResponse,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["simulator"],
)
def reset_run(
    run_id: UUID,
    actor: Actor = Depends(require_roles("RESEARCHER", "ADMIN")),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
):
    prior = db.get(SimulationRun, run_id)
    if prior is None:
        raise HTTPException(status_code=404, detail="Simulation run not found.")
    if prior.status not in {RunStatus.COMPLETED.value, RunStatus.STOPPED.value, RunStatus.FAILED.value}:
        raise HTTPException(status_code=409, detail="Reset requires a terminal run; it creates a fresh run and preserves prior data.")
    scenario = db.get(Scenario, prior.scenario_id)
    profile = db.get(SimulationProfile, prior.profile_revision_id)
    if scenario is None or profile is None:
        raise HTTPException(status_code=409, detail="The original run configuration is unavailable.")
    request_id = uuid4()

    def operation() -> RunCreateResponse:
        replay = db.get(SimulationRun, run_id)
        if replay is None or replay.status not in {RunStatus.COMPLETED.value, RunStatus.STOPPED.value, RunStatus.FAILED.value}:
            raise HTTPException(status_code=409, detail="Reset requires a terminal run.")
        new_run = SimulationRun(
            scenario_id=scenario.id,
            spacecraft_id=scenario.spacecraft_id,
            profile_revision_id=profile.id,
            status=RunStatus.QUEUED.value,
            seed_snapshot=replay.seed_snapshot,
            created_by=actor.id,
        )
        db.add(new_run)
        db.flush()
        append_run_event(db, new_run, "simulation.status", {"status": new_run.status, "reason": "Reproducible reset run."})
        record_audit(
            db,
            action="RUN_RESET",
            entity_type="simulation_run",
            entity_id=new_run.id,
            actor_id=actor.id,
            spacecraft_id=new_run.spacecraft_id,
            run_id=new_run.id,
            reason=f"Created from terminal run {run_id} using the same immutable scenario and seed.",
        )
        return RunCreateResponse(run_id=new_run.id, status=new_run.status, request_id=request_id)

    return execute_idempotent(
        db,
        key=idempotency_key,
        actor_scope=f"{actor.id}:reset:{run_id}",
        request_body={"run_id": str(run_id)},
        response_status=202,
        operation=operation,
    )


@router.get(
    "/runs/{run_id}/telemetry-gaps",
    response_model=Page[TelemetryGapRead],
    tags=["simulator"],
)
def list_telemetry_gaps(
    run_id: UUID,
    cursor: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    if db.get(SimulationRun, run_id) is None:
        raise HTTPException(status_code=404, detail="Simulation run not found.")
    return page_query(
        db,
        TelemetryGap,
        limit=limit,
        cursor=cursor,
        statement=select(TelemetryGap).where(TelemetryGap.run_id == run_id),
    )
