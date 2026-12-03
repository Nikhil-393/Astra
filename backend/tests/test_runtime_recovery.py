from datetime import datetime, timezone

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.db.models import (
    AuditEvent,
    RunEvent,
    Scenario,
    SimulationProfile,
    SimulationRun,
    Spacecraft,
)
from app.domain.enums import RunStatus
from app.simulator.runtime import INTERRUPTED_RUN_REASON, mark_interrupted_runs


def test_process_restart_marks_running_runs_failed_and_audits_them():
    test_engine = create_engine("sqlite://")
    Base.metadata.create_all(test_engine)
    session_factory = sessionmaker(bind=test_engine, expire_on_commit=False)
    now = datetime.now(timezone.utc)

    with session_factory() as db:
        spacecraft = Spacecraft(name="Restart Test")
        db.add(spacecraft)
        db.flush()
        profile = SimulationProfile(
            spacecraft_id=spacecraft.id,
            revision=1,
            source_policy="SIMULATED_ONLY",
            metric_definitions=[],
            synthetic_limits=[],
            detector_policy={},
            fdir_policy={},
        )
        db.add(profile)
        db.flush()
        scenario = Scenario(
            spacecraft_id=spacecraft.id,
            name="Restart Test Scenario",
            profile_revision_id=profile.id,
            seed=17,
            step_policy={"mode": "STEP", "interval_seconds": 1, "max_steps": 10},
            operating_profile={},
            faults=[],
        )
        db.add(scenario)
        db.flush()
        running = SimulationRun(
            scenario_id=scenario.id,
            spacecraft_id=spacecraft.id,
            profile_revision_id=profile.id,
            status=RunStatus.RUNNING.value,
            seed_snapshot=17,
            started_at=now,
            step_index=4,
        )
        paused = SimulationRun(
            scenario_id=scenario.id,
            spacecraft_id=spacecraft.id,
            profile_revision_id=profile.id,
            status=RunStatus.PAUSED.value,
            seed_snapshot=18,
            started_at=now,
            step_index=2,
        )
        db.add_all([running, paused])
        db.commit()
        running_id, paused_id = running.id, paused.id

    assert mark_interrupted_runs(session_factory) == [running_id]

    with session_factory() as db:
        interrupted = db.get(SimulationRun, running_id)
        unchanged = db.get(SimulationRun, paused_id)
        event = db.scalar(select(RunEvent).where(RunEvent.run_id == running_id))
        audit = db.scalar(select(AuditEvent).where(AuditEvent.run_id == running_id))

        assert interrupted is not None
        assert interrupted.status == RunStatus.FAILED.value
        assert interrupted.terminal_reason == INTERRUPTED_RUN_REASON
        assert interrupted.ended_at is not None
        assert unchanged is not None
        assert unchanged.status == RunStatus.PAUSED.value
        assert event is not None
        assert event.event_type == "simulation.status"
        assert event.payload == {
            "status": RunStatus.FAILED.value,
            "previous_status": RunStatus.RUNNING.value,
            "reason": INTERRUPTED_RUN_REASON,
            "simulated_at": None,
            "step_index": 4,
        }
        assert audit is not None
        assert audit.action == "SIMULATION_RUN_INTERRUPTED_ON_STARTUP"
        assert audit.reason == INTERRUPTED_RUN_REASON
        assert audit.details["step_index"] == 4

    test_engine.dispose()
