from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Scenario, SimulationProfile, SimulationRun, TelemetryGap, TelemetryReading
from app.domain.enums import DataQuality, DataSourceType, RunStatus
from app.services.audit import record_audit
from app.services.events import append_run_event
from app.simulator.generator import (
    DEFAULT_OPERATING_PROFILE,
    GENERATOR_REVISION,
    METRIC_CATALOG,
    generate_step,
)
from app.simulator.recovery import (
    begin_pending_recoveries,
    finalize_recoveries_at_run_end,
    verify_running_recoveries,
)


def validate_profile_metrics(metric_definitions: list[dict]) -> None:
    covered_subsystems = set()
    for definition in metric_definitions:
        key = (definition["subsystem"], definition["metric_key"])
        expected_unit = METRIC_CATALOG.get(key)
        if expected_unit is None:
            raise HTTPException(
                status_code=422,
                detail=f"Unsupported simulator metric: {key[0]}.{key[1]}.",
            )
        if definition["unit"] != expected_unit:
            raise HTTPException(
                status_code=422,
                detail=f"Simulator metric {key[0]}.{key[1]} requires unit {expected_unit}.",
            )
        covered_subsystems.add(key[0])
    missing = {"POWER", "THERMAL", "COMMUNICATION", "PROPULSION"} - covered_subsystems
    if missing:
        raise HTTPException(
            status_code=422,
            detail=f"Simulator profile must configure all four subsystems; missing: {', '.join(sorted(missing))}.",
        )


def advance_run(db: Session, run_id: UUID) -> str | None:
    run = db.scalar(select(SimulationRun).where(SimulationRun.id == run_id).with_for_update())
    if run is None:
        raise LookupError(f"Simulation run {run_id} no longer exists.")
    if run.status != RunStatus.RUNNING.value:
        return run.status
    scenario = db.get(Scenario, run.scenario_id)
    profile = db.get(SimulationProfile, run.profile_revision_id)
    if scenario is None or profile is None:
        raise RuntimeError("Run scenario or profile is unavailable.")

    validate_profile_metrics(profile.metric_definitions)
    step_policy = scenario.step_policy
    interval_seconds = float(step_policy["interval_seconds"])
    step_index = run.step_index
    observed_at = (
        run.started_at or datetime.now(timezone.utc)
    ) + timedelta(seconds=step_index * interval_seconds)
    operating_profile = {**DEFAULT_OPERATING_PROFILE, **(scenario.operating_profile or {})}
    operating_profile = begin_pending_recoveries(
        db,
        run=run,
        scenario=scenario,
    )
    generated = generate_step(
        mission_id=run.id,
        seed=run.seed_snapshot,
        step_index=step_index,
        interval_seconds=interval_seconds,
        observed_at=observed_at,
        metric_definitions=profile.metric_definitions,
        operating_profile=operating_profile,
        faults=scenario.faults or [],
    )

    event_readings = []
    for reading in generated:
        event_readings.append(
            {
                "id": str(reading.id),
                "mission_id": str(reading.mission_id),
                "subsystem": reading.subsystem,
                "metric_key": reading.metric_key,
                "value": reading.value,
                "unit": reading.unit,
                "observed_at": reading.observed_at.isoformat(),
                "quality": reading.quality,
                "sensor_validity": reading.sensor_validity,
            }
        )
        if reading.quality == DataQuality.MISSING.value:
            db.add(
                TelemetryGap(
                    id=reading.id,
                    spacecraft_id=run.spacecraft_id,
                    run_id=run.id,
                    scenario_id=run.scenario_id,
                    subsystem=reading.subsystem,
                    metric_key=reading.metric_key,
                    unit=reading.unit,
                    observed_at=reading.observed_at,
                    profile_revision_id=run.profile_revision_id,
                    generator_revision=GENERATOR_REVISION,
                )
            )
            continue
        if reading.value is None:
            raise RuntimeError("Generated telemetry without a value must use MISSING quality.")
        db.add(
            TelemetryReading(
                id=reading.id,
                spacecraft_id=run.spacecraft_id,
                run_id=run.id,
                scenario_id=run.scenario_id,
                subsystem=reading.subsystem,
                metric_key=reading.metric_key,
                value=reading.value,
                unit=reading.unit,
                observed_at=reading.observed_at,
                quality=reading.quality,
                source_type=DataSourceType.SIMULATED.value,
                source_ref=f"simulator:{scenario.id}",
                profile_revision_id=run.profile_revision_id,
                generator_revision=GENERATOR_REVISION,
            )
        )

    verify_running_recoveries(db, run=run, generated=generated)
    run.step_index += 1
    run.simulated_at = observed_at
    run.updated_at = datetime.now(timezone.utc)
    append_run_event(
        db,
        run,
        "telemetry.batch",
        {
            "source_type": DataSourceType.SIMULATED.value,
            "profile_revision_id": str(run.profile_revision_id),
            "generator_revision": GENERATOR_REVISION,
            "readings": event_readings,
        },
    )
    if run.step_index >= int(step_policy["max_steps"]):
        finalize_recoveries_at_run_end(db, run=run)
        previous = run.status
        run.status = RunStatus.COMPLETED.value
        run.ended_at = datetime.now(timezone.utc)
        record_audit(
            db,
            action="RUN_COMPLETED",
            entity_type="simulation_run",
            entity_id=run.id,
            spacecraft_id=run.spacecraft_id,
            run_id=run.id,
            reason="Configured maximum simulation steps reached.",
        )
        append_run_event(
            db,
            run,
            "simulation.status",
            {
                "status": run.status,
                "previous_status": previous,
                "reason": "Configured maximum simulation steps reached.",
                "simulated_at": observed_at.isoformat(),
                "step_index": run.step_index,
            },
        )
    db.commit()
    return run.status


def mark_run_failed(db: Session, run_id: UUID, reason: str) -> None:
    run = db.scalar(select(SimulationRun).where(SimulationRun.id == run_id).with_for_update())
    if run is None or run.status in {
        RunStatus.COMPLETED.value,
        RunStatus.STOPPED.value,
        RunStatus.FAILED.value,
    }:
        return
    previous = run.status
    run.status = RunStatus.FAILED.value
    run.ended_at = datetime.now(timezone.utc)
    run.terminal_reason = reason
    append_run_event(
        db,
        run,
        "simulation.status",
        {"status": run.status, "previous_status": previous, "reason": reason, "step_index": run.step_index},
    )
    record_audit(
        db,
        action="RUN_FAILED",
        entity_type="simulation_run",
        entity_id=run.id,
        spacecraft_id=run.spacecraft_id,
        run_id=run.id,
        reason=reason,
    )
    db.commit()
