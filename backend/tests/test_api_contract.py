import hashlib
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select

from app.core.config import get_settings
from app.core.security import Actor, get_actor
from app.db.models import (
    AnomalyEvent,
    AnomalyReading,
    FaultDiagnosis,
    RecoveryAction,
    RecoveryPlan,
    RunEvent,
    SimulationRun,
    TelemetryReading,
)
from app.simulator.service import advance_run


def create_configured_run(client, *, faults=None, max_steps=10, fdir_policy=None):
    spacecraft_response = client.post(
        "/api/v1/spacecraft",
        json={"name": "Virtual Test Vehicle", "description": "Test fixture"},
    )
    assert spacecraft_response.status_code == 201
    spacecraft = spacecraft_response.json()

    profile_response = client.post(
        f"/api/v1/spacecraft/{spacecraft['id']}/profiles",
        json={
            "source_policy": "SIMULATED_ONLY",
            "metric_definitions": [
                {
                    "subsystem": "POWER",
                    "metric_key": "bus_voltage",
                    "unit": "V",
                    "description": "Synthetic electrical signal",
                },
                {"subsystem": "THERMAL", "metric_key": "radiator_temp", "unit": "degC"},
                {"subsystem": "COMMUNICATION", "metric_key": "packet_delivery_ratio", "unit": "ratio"},
                {"subsystem": "PROPULSION", "metric_key": "thrust_estimate_n", "unit": "N"},
            ],
            "synthetic_limits": [],
            "detector_policy": {},
            "fdir_policy": fdir_policy or {
                "autonomous_simulation_enabled": False,
                "approval_required": True,
                "permitted_action_ids": [],
                "confidence_policy_ref": "test-policy",
                "rate_limit_policy_ref": "test-policy",
            },
        },
    )
    assert profile_response.status_code == 201
    profile = profile_response.json()
    assert profile["status"] == "DRAFT"

    activate_response = client.post(f"/api/v1/profiles/{profile['id']}/activate", json={})
    assert activate_response.status_code == 200
    assert activate_response.json()["status"] == "ACTIVE"

    scenario_response = client.post(
        f"/api/v1/spacecraft/{spacecraft['id']}/scenarios",
        json={
            "name": "Contract test scenario",
            "profile_revision_id": profile["id"],
            "seed": 17,
            "step_policy": {"mode": "STEP", "interval_seconds": 1, "max_steps": max_steps},
            "faults": faults or [],
        },
    )
    assert scenario_response.status_code == 201
    assert scenario_response.json()["seed"] == 17

    run_response = client.post(f"/api/v1/scenarios/{scenario_response.json()['id']}/runs", json={})
    assert run_response.status_code == 202
    run_id = run_response.json()["run_id"]
    start_response = client.post(f"/api/v1/runs/{run_id}/start", json={})
    assert start_response.status_code == 202
    return spacecraft, profile, scenario_response.json(), run_id


def create_recovery_evidence(client, run_id, *, subsystem="POWER", metric_key="bus_voltage",
                             fault_class="POWER_OUTPUT_DEVIATION", anomaly_severity="MEDIUM",
                             confidence=0.95):
    with client.app.state.test_session_factory() as db:
        for _ in range(5):
            advance_run(db, UUID(run_id))
        run = db.get(SimulationRun, UUID(run_id))
        reading = db.scalar(
            select(TelemetryReading)
            .where(
                TelemetryReading.run_id == run.id,
                TelemetryReading.subsystem == subsystem,
                TelemetryReading.metric_key == metric_key,
            )
            .order_by(TelemetryReading.observed_at.desc())
        )
        anomaly = AnomalyEvent(
            spacecraft_id=run.spacecraft_id,
            run_id=run.id,
            subsystem=subsystem,
            metric_key=metric_key,
            detected_at=reading.observed_at,
            detector_kind="RULE",
            detector_ref="synthetic-test-rule",
            severity=anomaly_severity,
            status="OPEN",
            evidence={"test_fixture": True},
            source_type="SIMULATED",
            profile_revision_id=run.profile_revision_id,
        )
        db.add(anomaly)
        db.flush()
        db.add(AnomalyReading(anomaly_id=anomaly.id, reading_id=reading.id))
        diagnosis = FaultDiagnosis(
            anomaly_id=anomaly.id,
            status="CANDIDATES",
            hypotheses=[
                {
                    "fault_class": fault_class,
                    "score": confidence,
                    "confidence": confidence,
                    "rationale": "Deterministic test fixture diagnosis.",
                }
            ],
            evidence={},
        )
        db.add(diagnosis)
        db.commit()
        return str(anomaly.id), str(diagnosis.id)


def test_spacecraft_profile_scenario_and_run_lifecycle(client):
    spacecraft, profile, scenario, run_id = create_configured_run(client)

    assert spacecraft["status"] == "ACTIVE"
    assert profile["revision"] == 1
    assert scenario["spacecraft_id"] == spacecraft["id"]

    run_response = client.get(f"/api/v1/runs/{run_id}")
    assert run_response.status_code == 200
    assert run_response.json()["status"] == "RUNNING"
    assert run_response.json()["profile_revision_id"] == profile["id"]

    pause = client.post(f"/api/v1/runs/{run_id}/pause", json={})
    assert pause.status_code == 200
    assert pause.json()["status"] == "PAUSED"

    invalid_pause = client.post(f"/api/v1/runs/{run_id}/pause", json={})
    assert invalid_pause.status_code == 409
    assert invalid_pause.json()["error"]["code"] == "STATE_CONFLICT"


def test_idempotency_replays_and_conflicts_on_body_change(client):
    first = client.post(
        "/api/v1/spacecraft",
        headers={"Idempotency-Key": "spacecraft-create-1"},
        json={"name": "Idempotent Vehicle"},
    )
    replay = client.post(
        "/api/v1/spacecraft",
        headers={"Idempotency-Key": "spacecraft-create-1"},
        json={"name": "Idempotent Vehicle"},
    )
    conflict = client.post(
        "/api/v1/spacecraft",
        headers={"Idempotency-Key": "spacecraft-create-1"},
        json={"name": "Different Vehicle"},
    )

    assert first.status_code == 201
    assert replay.status_code == 201
    assert replay.json()["id"] == first.json()["id"]
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "STATE_CONFLICT"


def test_telemetry_ingestion_checks_profile_provenance_and_units(client, monkeypatch):
    spacecraft, profile, _, run_id = create_configured_run(client)
    monkeypatch.setattr(get_settings(), "simulator_api_key", "test-simulator-token")
    payload = {
        "readings": [
            {
                "subsystem": "POWER",
                "metric_key": "bus_voltage",
                "value": 4.25,
                "unit": "V",
                "observed_at": datetime.now(timezone.utc).isoformat(),
                "quality": "VALID",
                "source_type": "SIMULATED",
                "source_ref": "test-generator",
                "profile_revision_id": profile["id"],
                "generator_revision": "test-generator-v1",
            },
            {
                "subsystem": "POWER",
                "metric_key": "bus_voltage",
                "value": 4.5,
                "unit": "wrong-unit",
                "observed_at": datetime.now(timezone.utc).isoformat(),
                "quality": "VALID",
                "source_type": "SIMULATED",
                "source_ref": "test-generator",
                "profile_revision_id": profile["id"],
                "generator_revision": "test-generator-v1",
            },
        ]
    }

    ingested = client.post(
        f"/api/v1/runs/{run_id}/telemetry:ingest",
        headers={"X-Simulator-Token": "test-simulator-token"},
        json=payload,
    )
    assert ingested.status_code == 202
    assert ingested.json()["accepted"] == 1
    assert ingested.json()["rejected"] == [
        {"index": 1, "code": "UNIT_MISMATCH", "message": "Reading unit does not match the run profile."}
    ]

    history = client.get(f"/api/v1/spacecraft/{spacecraft['id']}/telemetry")
    assert history.status_code == 200
    assert len(history.json()["items"]) == 1
    reading = history.json()["items"][0]
    assert reading["source_type"] == "SIMULATED"
    assert reading["generator_revision"] == "test-generator-v1"
    assert reading["run_id"] == run_id


def test_recovery_plan_fails_closed_without_fault_evidence(client):
    _, _, _, run_id = create_configured_run(client)

    response = client.post(f"/api/v1/runs/{run_id}/recovery-plans", json={})

    assert response.status_code == 201
    plan = response.json()
    assert plan["status"] == "BLOCKED"
    assert plan["action_catalog_revision"] == "astra-x-simulation-recovery-v1"
    assert any(
        check["check_id"] == "diagnosis_available" and check["result"] == "BLOCK"
        for check in plan["safety_checks"]
    )
    assert client.get(f"/api/v1/recovery-plans/{plan['id']}").json()["status"] == "BLOCKED"
    history = client.get(f"/api/v1/runs/{run_id}/recovery-plans")
    assert history.status_code == 200
    assert history.json()["items"][0]["id"] == plan["id"]
    assert client.get("/api/v1/recovery-history", params={"run_id": run_id}).json()["items"][0]["id"] == plan["id"]
    catalog = client.get("/api/v1/recovery-policies")
    assert catalog.status_code == 200
    assert catalog.json()["execution_scope"] == "VIRTUAL_SIMULATOR_ONLY"
    assert {item["action_id"] for item in catalog.json()["actions"]} >= {
        "POWER_SAVE_MODE",
        "THERMAL_BACKUP_COOLING",
        "COMM_REDUNDANT_LINK_SWITCH",
        "PROPULSION_SIMULATED_ISOLATION",
    }


def test_fdir_blocks_false_positive_wrong_diagnosis_and_unpermitted_action(client):
    profile_policy = {
        "autonomous_simulation_enabled": False,
        "approval_required": True,
        "permitted_action_ids": [],
        "confidence_policy_ref": "test-confidence",
        "rate_limit_policy_ref": "test-cooldown",
    }
    _, _, _, run_id = create_configured_run(client, fdir_policy=profile_policy)
    anomaly_id, diagnosis_id = create_recovery_evidence(client, run_id)
    plan = client.post(
        f"/api/v1/runs/{run_id}/recovery-plans",
        json={"anomaly_id": anomaly_id, "diagnosis_id": diagnosis_id},
    ).json()
    assert plan["status"] == "BLOCKED"
    assert plan["fault_assessment"]["fault_class"] == "POWER_OUTPUT_DEVIATION"
    assert any(
        check["check_id"] == "action_allowlisted" and check["result"] == "BLOCK"
        for check in plan["safety_checks"]
    )

    _, _, _, false_positive_run = create_configured_run(client, fdir_policy=profile_policy)
    false_anomaly, false_diagnosis = create_recovery_evidence(
        client,
        false_positive_run,
        fault_class="NOMINAL",
    )
    false_plan = client.post(
        f"/api/v1/runs/{false_positive_run}/recovery-plans",
        json={"anomaly_id": false_anomaly, "diagnosis_id": false_diagnosis},
    ).json()
    assert false_plan["status"] == "BLOCKED"
    assert any(
        check["check_id"] == "diagnosis_supported" and check["result"] == "BLOCK"
        for check in false_plan["safety_checks"]
    )

    _, _, _, wrong_diagnosis_run = create_configured_run(
        client,
        fdir_policy={**profile_policy, "permitted_action_ids": ["POWER_SAVE_MODE"]},
    )
    wrong_anomaly, wrong_diagnosis = create_recovery_evidence(
        client,
        wrong_diagnosis_run,
        fault_class="THERMAL_RESPONSE_DEVIATION",
    )
    wrong_plan = client.post(
        f"/api/v1/runs/{wrong_diagnosis_run}/recovery-plans",
        json={"anomaly_id": wrong_anomaly, "diagnosis_id": wrong_diagnosis},
    ).json()
    assert wrong_plan["status"] == "BLOCKED"
    assert any(
        check["check_id"] == "diagnosis_supported" and check["result"] == "BLOCK"
        for check in wrong_plan["safety_checks"]
    )


def test_fdir_monitor_only_and_autonomous_modes(client):
    monitor_policy = {
        "autonomous_simulation_enabled": False,
        "approval_required": False,
        "permitted_action_ids": ["POWER_SAVE_MODE"],
        "confidence_policy_ref": "test-confidence",
        "rate_limit_policy_ref": "test-cooldown",
    }
    _, _, _, monitor_run = create_configured_run(client, fdir_policy=monitor_policy)
    monitor_anomaly, monitor_diagnosis = create_recovery_evidence(client, monitor_run)
    monitor_plan = client.post(
        f"/api/v1/runs/{monitor_run}/recovery-plans",
        json={"anomaly_id": monitor_anomaly, "diagnosis_id": monitor_diagnosis},
    ).json()
    assert monitor_plan["operating_mode"] == "MONITOR_ONLY"
    assert monitor_plan["status"] == "BLOCKED"
    assert any(
        check["check_id"] == "operating_mode" and check["result"] == "BLOCK"
        for check in monitor_plan["safety_checks"]
    )

    autonomous_policy = {
        **monitor_policy,
        "autonomous_simulation_enabled": True,
        "permitted_action_ids": ["POWER_SAVE_MODE"],
    }
    _, _, _, autonomous_run = create_configured_run(client, fdir_policy=autonomous_policy)
    anomaly_id, diagnosis_id = create_recovery_evidence(client, autonomous_run)
    autonomous_plan = client.post(
        f"/api/v1/runs/{autonomous_run}/recovery-plans",
        json={"anomaly_id": anomaly_id, "diagnosis_id": diagnosis_id},
    ).json()
    assert autonomous_plan["operating_mode"] == "AUTONOMOUS_SIMULATED"
    assert autonomous_plan["status"] == "APPROVED"
    assert autonomous_plan["actions"][0]["status"] == "PENDING"

    duplicate = client.post(
        f"/api/v1/runs/{autonomous_run}/recovery-plans",
        json={"anomaly_id": anomaly_id, "diagnosis_id": diagnosis_id},
    ).json()
    assert duplicate["status"] == "BLOCKED"
    assert any(
        check["check_id"] == "no_duplicate_trigger" and check["result"] == "BLOCK"
        for check in duplicate["safety_checks"]
    )


def test_fdir_human_approval_execution_verification_and_history(client, monkeypatch):
    policy = {
        "autonomous_simulation_enabled": False,
        "approval_required": True,
        "permitted_action_ids": ["POWER_SAVE_MODE"],
        "confidence_policy_ref": "test-confidence",
        "rate_limit_policy_ref": "test-cooldown",
        "verification_window_steps": 3,
    }
    spacecraft, _, _, run_id = create_configured_run(client, fdir_policy=policy)
    anomaly_id, diagnosis_id = create_recovery_evidence(client, run_id)
    response = client.post(
        f"/api/v1/runs/{run_id}/recovery-plans",
        json={"anomaly_id": anomaly_id, "diagnosis_id": diagnosis_id},
    )
    assert response.status_code == 201
    plan = response.json()
    assert plan["status"] == "PENDING_APPROVAL"
    assert plan["actions"][0]["action_id"] == "POWER_SAVE_MODE"

    monkeypatch.setattr(get_settings(), "approver_api_token", "test-approver-recovery-token")
    monkeypatch.setattr(get_settings(), "researcher_api_token", "test-approver-recovery-token")
    client.app.dependency_overrides[get_actor] = lambda: Actor(
        id=UUID("00000000-0000-0000-0000-000000000001"),
        role="APPROVER",
    )
    approved = client.post(
        f"/api/v1/recovery-plans/{plan['id']}/approve",
        headers={"Authorization": "Bearer test-approver-recovery-token"},
        json={"comment": "Reviewed synthetic recovery plan."},
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "APPROVED", [
        (check["check_id"], check["result"], check["reason"])
        for check in approved.json()["safety_checks"]
        if check["result"] == "BLOCK"
    ]
    assert approved.json()["approved_by"] is not None
    monkeypatch.setattr(get_settings(), "approver_api_token", None)
    client.app.dependency_overrides[get_actor] = lambda: Actor(
        id=UUID("00000000-0000-0000-0000-000000000002"),
        role="RESEARCHER",
    )

    executed = client.post(
        f"/api/v1/recovery-plans/{plan['id']}/execute",
        headers={"Authorization": "******"},
        json={},
    )
    assert executed.status_code == 202
    assert executed.json()["status"] == "EXECUTING"
    for _ in range(3):
        with client.app.state.test_session_factory() as db:
            advance_run(db, UUID(run_id))

    history = client.get(
        "/api/v1/recovery-history",
        params={"spacecraft_id": spacecraft["id"], "run_id": run_id},
    )
    assert history.status_code == 200
    recovered = history.json()["items"][0]
    action = recovered["actions"][0]
    assert recovered["status"] in {"VERIFIED", "FAILED", "INCOMPLETE"}
    assert action["status"] in {"SUCCEEDED", "FAILED", "INCOMPLETE"}
    assert action["simulated_effect"]["executor"] == "IN_PROCESS_VIRTUAL_SIMULATOR"
    assert action["verification_result"]["stabilized"] in {True, False, None}
    with client.app.state.test_session_factory() as db:
        audit = list(
            db.scalars(
                select(RunEvent).where(RunEvent.run_id == UUID(run_id))
            ).all()
        )
        assert {item.event_type for item in audit} >= {
            "recovery.plan.updated",
            "recovery.action.updated",
        }
        assert db.scalar(
            select(RecoveryAction).where(RecoveryAction.plan_id == UUID(plan["id"]))
        ).verification_result is not None
        assert db.get(RecoveryPlan, UUID(plan["id"])) is not None


def test_model_registration_verifies_artifact_and_stores_evaluation_metrics(client, monkeypatch, tmp_path):
    artifact = tmp_path / "model.bin"
    artifact.write_bytes(b"registered test artifact")
    checksum = hashlib.sha256(artifact.read_bytes()).hexdigest()
    monkeypatch.setattr(get_settings(), "model_artifact_dir", str(tmp_path))

    response = client.post(
        "/api/v1/models",
        json={
            "name": "Test-only registered artifact",
            "task": "ANOMALY_DETECTION",
            "artifact_ref": "model.bin",
            "checksum": checksum,
            "feature_pipeline_version": "feature-pipeline-test",
            "training_dataset_ref": "dataset-manifest-test",
            "metrics": {"macro_f1": 0.75, "split_manifest_ref": "split-manifest-test"},
        },
    )

    assert response.status_code == 201
    registered = response.json()
    assert registered["status"] == "REGISTERED"
    assert registered["artifact_ref"] == "model.bin"
    assert registered["metrics"]["macro_f1"] == 0.75
    assert client.get("/api/v1/models").json()["items"][0]["id"] == registered["id"]
    monkeypatch.setattr(get_settings(), "admin_api_token", "test-admin-activation-token")
    activation = client.post(
        f"/api/v1/models/{registered['id']}/activate",
        headers={"Authorization": "Bearer test-admin-activation-token"},
    )
    assert activation.status_code == 422
    assert "chronological" in activation.json()["error"]["message"]


def test_validation_and_not_found_errors_use_contract_envelope(client):
    invalid = client.post("/api/v1/spacecraft", json={"name": ""})
    missing = client.get("/api/v1/spacecraft/00000000-0000-0000-0000-000000000001")

    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "VALIDATION_ERROR"
    assert invalid.json()["error"]["details"]
    assert invalid.headers.get("x-request-id")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "NOT_FOUND"


def test_request_body_limit_uses_contract_error_envelope(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "max_request_body_bytes", 16)

    response = client.post(
        "/api/v1/spacecraft",
        content='{"name":"request larger than limit"}',
        headers={"content-type": "application/json"},
    )

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"
    assert response.headers.get("x-request-id")


def test_query_window_uses_configured_limit(client, monkeypatch):
    spacecraft, _, _, _ = create_configured_run(client)
    monkeypatch.setattr(get_settings(), "max_query_range_days", 1)

    response = client.get(
        f"/api/v1/spacecraft/{spacecraft['id']}/telemetry",
        params={"from": "2025-01-01T00:00:00Z", "to": "2025-01-03T00:00:00Z"},
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_websocket_replays_run_events_in_sequence(client):
    _, _, _, run_id = create_configured_run(client)

    with client.websocket_connect(f"/api/v1/ws?run_id={run_id}&after_sequence=0") as websocket:
        first = websocket.receive_json()
        second = websocket.receive_json()

    assert first["event_type"] == "simulation.status"
    assert first["sequence"] == 1
    assert second["sequence"] == 2
    assert second["payload"]["status"] == "RUNNING"
    assert first["schema_version"] == "1.0"


def test_openapi_exposes_contract_routes_and_error_schema(client):
    schema = client.get("/openapi.json").json()
    paths = schema["paths"]

    assert "/api/v1/spacecraft" in paths
    assert "/api/v1/spacecraft/{spacecraft_id}/telemetry" in paths
    assert "/api/v1/runs/{run_id}/recovery-plans" in paths
    assert "/api/v1/models" in paths
    assert "/api/v1/intelligence/status" in paths
    assert "/api/v1/intelligence/runs/{run_id}/anomaly-detection" in paths
    assert "ApiErrorEnvelope" in schema["components"]["schemas"]
    assert "HTTPBearer" in schema["components"]["securitySchemes"]


def test_intelligence_api_reports_unavailable_without_an_active_model(client):
    _, _, _, run_id = create_configured_run(client, max_steps=2)

    status_response = client.get("/api/v1/intelligence/status")
    anomaly_response = client.post(
        f"/api/v1/intelligence/runs/{run_id}/anomaly-detection",
        json={"subsystem": "POWER"},
    )
    risk_response = client.post(
        f"/api/v1/intelligence/runs/{run_id}/failure-prediction",
        json={"subsystem": "POWER", "horizon_steps": 5},
    )

    assert status_response.status_code == 200
    assert status_response.json()["pipeline_status"] == "NO_ACTIVE_MODEL"
    for response, task in (
        (anomaly_response, "ANOMALY_DETECTION"),
        (risk_response, "RISK_ESTIMATION"),
    ):
        assert response.status_code == 200
        assert response.json()["status"] == "UNAVAILABLE"
        assert response.json()["task"] == task
        assert response.json()["outputs"] == {}


def test_simulator_persists_telemetry_gaps_and_publishes_websocket_batch(client):
    fault = {
        "fault_id": "missing-packet-metric",
        "subsystem": "COMMUNICATION",
        "metric_key": "packet_delivery_ratio",
        "fault_type": "MISSING_TELEMETRY",
        "severity": "MEDIUM",
        "injection_step": 0,
        "parameters": {},
        "expected_detection": {
            "expected_detected": True,
            "detection_window_steps": 1,
            "expected_detector": "synthetic-quality-check",
            "rationale": "Test-only expected detection metadata.",
        },
        "ground_truth_labels": ["missing_telemetry", "communication"],
    }
    spacecraft, _, scenario, run_id = create_configured_run(client, faults=[fault], max_steps=2)

    from app.simulator.service import advance_run

    with client.app.state.test_session_factory() as db:
        assert advance_run(db, UUID(run_id)) == "RUNNING"

    history = client.get(
        f"/api/v1/spacecraft/{spacecraft['id']}/telemetry",
        params={"run_id": run_id},
    ).json()["items"]
    assert len(history) == 3
    assert {reading["subsystem"] for reading in history} == {"POWER", "THERMAL", "PROPULSION"}
    assert all(reading["mission_id"] == run_id for reading in history)

    gaps_response = client.get(f"/api/v1/runs/{run_id}/telemetry-gaps")
    assert gaps_response.status_code == 200
    gap = gaps_response.json()["items"][0]
    assert gap["mission_id"] == run_id
    assert gap["metric_key"] == "packet_delivery_ratio"
    assert gap["quality"] == "MISSING"
    assert gap["sensor_validity"] is False
    assert scenario["faults"][0]["ground_truth_labels"] == ["missing_telemetry", "communication"]

    with client.websocket_connect(f"/api/v1/ws?run_id={run_id}&after_sequence=2") as websocket:
        batch = websocket.receive_json()
    reading = next(item for item in batch["payload"]["readings"] if item["metric_key"] == "packet_delivery_ratio")
    assert batch["event_type"] == "telemetry.batch"
    assert reading["value"] is None
    assert reading["sensor_validity"] is False


def test_simulator_controls_presets_and_reproducible_reset(client):
    _, _, _, run_id = create_configured_run(client)
    presets = client.get("/api/v1/simulator/presets")
    assert presets.status_code == 200
    assert {preset["preset_id"] for preset in presets.json()} >= {
        "normal_baseline",
        "power_gradual_degradation",
        "simultaneous_faults",
    }

    speed = client.patch(
        f"/api/v1/runs/{run_id}/simulation-speed",
        json={"speed_multiplier": 2.5},
    )
    assert speed.status_code == 200
    assert speed.json()["speed_multiplier"] == 2.5

    stopped = client.post(f"/api/v1/runs/{run_id}/stop", json={"reason": "test reset"})
    assert stopped.status_code == 200
    reset = client.post(f"/api/v1/runs/{run_id}/reset", json={})
    assert reset.status_code == 202
    new_run = client.get(f"/api/v1/runs/{reset.json()['run_id']}")
    assert new_run.status_code == 200
    assert new_run.json()["status"] == "QUEUED"
    assert new_run.json()["seed"] == client.get(f"/api/v1/runs/{run_id}").json()["seed"]
