import time
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import create_engine, select
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.db.models import (
    Scenario,
    SimulationProfile,
    SimulationRun,
    Spacecraft,
    TelemetryReading,
)
from app.domain.enums import RunStatus
from app.simulator.generator import (
    DEFAULT_OPERATING_PROFILE,
    METRIC_CATALOG,
    generate_step,
)
from app.simulator.runtime import SimulationManager
from app.schemas.simulator import FaultInjection


def _fault(
    fault_id: str,
    subsystem: str,
    metric_key: str,
    fault_type: str,
    parameters: dict,
) -> dict:
    return FaultInjection.model_validate(
        {
            "fault_id": fault_id,
            "subsystem": subsystem,
            "metric_key": metric_key,
            "fault_type": fault_type,
            "severity": "MEDIUM",
            "injection_step": 1,
            "parameters": parameters,
            "expected_detection": {
                "expected_detected": True,
                "detection_window_steps": 2,
            },
            "ground_truth_labels": [fault_type.lower()],
        }
    ).model_dump(mode="json")


def _generate(step_index: int, faults: list[dict] | None = None):
    return generate_step(
        mission_id=uuid4(),
        seed=2026,
        step_index=step_index,
        interval_seconds=2.0,
        observed_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        metric_definitions=[
            {"subsystem": subsystem, "metric_key": metric, "unit": unit}
            for (subsystem, metric), unit in METRIC_CATALOG.items()
        ],
        operating_profile=DEFAULT_OPERATING_PROFILE,
        faults=faults or [],
    )


def _reading(readings, subsystem: str, metric_key: str):
    return next(
        item for item in readings
        if item.subsystem == subsystem and item.metric_key == metric_key
    )


def test_normal_signals_are_seeded_timestamped_and_cover_all_four_subsystems():
    first = _generate(3)
    repeat = _generate(3)

    assert {item.subsystem for item in first} == {
        "POWER",
        "THERMAL",
        "COMMUNICATION",
        "PROPULSION",
    }
    assert [(item.metric_key, item.value) for item in first] == [
        (item.metric_key, item.value) for item in repeat
    ]
    assert all(item.quality == "VALID" and item.sensor_validity for item in first)
    assert all(item.observed_at.tzinfo is not None for item in first)
    assert all(item.value is not None for item in first)


def test_all_fault_modes_and_simultaneous_injection_are_applied():
    baseline = _generate(1)
    faults = [
        _fault("degrade", "POWER", "battery_charge_pct", "GRADUAL_DEGRADATION", {"rate_per_step": 0.1}),
        _fault("step", "POWER", "bus_voltage", "SUDDEN_VALUE_CHANGE", {"delta": -2.0}),
        _fault("drift", "THERMAL", "electronics_temp", "SENSOR_DRIFT", {"drift_per_step": 1.0}),
        _fault("spike", "THERMAL", "radiator_temp", "SENSOR_SPIKE", {"delta": 5.0}),
        _fault("stuck", "COMMUNICATION", "signal_strength_dbm", "STUCK_SENSOR", {}),
        _fault("missing", "COMMUNICATION", "latency_ms", "MISSING_TELEMETRY", {}),
        _fault("packet-loss", "COMMUNICATION", "packet_delivery_ratio", "COMMUNICATION_PACKET_LOSS", {"loss_fraction": 0.5}),
    ]
    injected = _generate(1, faults)
    by_id = {fault["fault_id"]: fault for fault in faults}

    assert _reading(injected, "POWER", "battery_charge_pct").value < _reading(baseline, "POWER", "battery_charge_pct").value
    assert abs(_reading(injected, "POWER", "bus_voltage").value - _reading(baseline, "POWER", "bus_voltage").value + 2.0) < 1e-8
    assert _reading(injected, "THERMAL", "electronics_temp").value > _reading(baseline, "THERMAL", "electronics_temp").value
    assert abs(_reading(injected, "THERMAL", "radiator_temp").value - _reading(baseline, "THERMAL", "radiator_temp").value - 5.0) < 1e-8
    assert _reading(injected, "COMMUNICATION", "signal_strength_dbm").quality == "SUSPECT"
    assert _reading(injected, "COMMUNICATION", "latency_ms").value is None
    assert _reading(injected, "COMMUNICATION", "latency_ms").quality == "MISSING"
    assert _reading(injected, "COMMUNICATION", "packet_delivery_ratio").value < _reading(baseline, "COMMUNICATION", "packet_delivery_ratio").value
    assert not _reading(injected, "THERMAL", "electronics_temp").sensor_validity
    assert not _reading(injected, "THERMAL", "radiator_temp").sensor_validity
    assert not _reading(injected, "COMMUNICATION", "signal_strength_dbm").sensor_validity
    assert not _reading(injected, "COMMUNICATION", "latency_ms").sensor_validity
    assert _reading(injected, "POWER", "battery_charge_pct").sensor_validity
    assert _reading(injected, "POWER", "bus_voltage").sensor_validity
    assert _reading(injected, "COMMUNICATION", "packet_delivery_ratio").sensor_validity
    assert len(by_id) == 7


def test_sensor_spike_is_transient_and_stuck_sensor_is_repeatable():
    spike = _fault("spike", "PROPULSION", "thrust_estimate_n", "SENSOR_SPIKE", {"delta": 1.0})
    stuck = _fault("stuck", "POWER", "bus_voltage", "STUCK_SENSOR", {})

    step_zero = _generate(0, [spike, stuck])
    step_one = _generate(1, [spike, stuck])
    step_two = _generate(2, [spike, stuck])
    baseline_one = _generate(1)

    assert _reading(step_one, "PROPULSION", "thrust_estimate_n").value == _reading(baseline_one, "PROPULSION", "thrust_estimate_n").value + 1.0
    assert _reading(step_two, "PROPULSION", "thrust_estimate_n").quality == "VALID"
    assert _reading(step_one, "POWER", "bus_voltage").value == _reading(step_two, "POWER", "bus_voltage").value
    assert _reading(step_one, "POWER", "bus_voltage").value == _reading(step_zero, "POWER", "bus_voltage").value


def test_background_runtime_persists_batches_and_completes_run(tmp_path):
    engine = create_engine(
        URL.create("sqlite", database=str(tmp_path / "simulator.db")),
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    spacecraft_id, profile_id, scenario_id, run_id = (uuid4() for _ in range(4))
    metric_definitions = [
        {"subsystem": subsystem, "metric_key": metric, "unit": unit}
        for (subsystem, metric), unit in METRIC_CATALOG.items()
    ]
    with session_factory() as db:
        db.add(Spacecraft(id=spacecraft_id, name="Synthetic test craft", status="ACTIVE"))
        db.add(
            SimulationProfile(
                id=profile_id,
                spacecraft_id=spacecraft_id,
                revision=1,
                status="ACTIVE",
                source_policy="SIMULATED_ONLY",
                metric_definitions=metric_definitions,
                synthetic_limits=[],
                detector_policy={},
                fdir_policy={},
            )
        )
        db.add(
            Scenario(
                id=scenario_id,
                spacecraft_id=spacecraft_id,
                name="Runtime integration",
                profile_revision_id=profile_id,
                seed=2026,
                step_policy={"mode": "STEP", "interval_seconds": 0.02, "max_steps": 2},
                operating_profile=DEFAULT_OPERATING_PROFILE,
                faults=[],
                status="ACTIVE",
            )
        )
        db.add(
            SimulationRun(
                id=run_id,
                scenario_id=scenario_id,
                spacecraft_id=spacecraft_id,
                profile_revision_id=profile_id,
                status=RunStatus.RUNNING.value,
                seed_snapshot=2026,
                started_at=datetime.now(timezone.utc),
            )
        )
        db.commit()

    manager = SimulationManager(session_factory)
    try:
        with manager.serialized(run_id):
            manager.start(run_id)
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            with session_factory() as db:
                run = db.get(SimulationRun, run_id)
                if run.status == RunStatus.COMPLETED.value:
                    break
            time.sleep(0.02)
        with session_factory() as db:
            run = db.get(SimulationRun, run_id)
            telemetry_count = len(db.scalars(select(TelemetryReading).where(TelemetryReading.run_id == run_id)).all())
        assert run.status == RunStatus.COMPLETED.value
        assert run.step_index == 2
        assert telemetry_count == len(METRIC_CATALOG) * 2
    finally:
        manager.close()
        Base.metadata.drop_all(engine)
        engine.dispose()
