import csv
import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID, uuid4

import numpy as np
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db.base import Base
from app.db.models import (
    AnomalyEvent,
    ModelEvaluationRecord,
    ModelVersion,
    RunEvent,
    Scenario,
    SimulationProfile,
    SimulationRun,
    Spacecraft,
    TelemetryReading,
)
from app.intelligence.data import load_run_windows
from app.intelligence.evaluation import chronological_group_split
from app.intelligence.inference import (
    infer_anomaly,
    infer_diagnosis,
    infer_failure_risk,
    load_trusted_artifact,
)
from app.intelligence.training import train_experiments
from app.core.config import get_settings
from app.domain.enums import DataSourceType, DetectorKind, Severity, Subsystem
from app.services.results import create_anomaly
from app.simulator.generator import (
    DEFAULT_OPERATING_PROFILE,
    GENERATOR_REVISION,
    METRIC_CATALOG,
    generate_step,
)
from ml.astra_ml.evaluation import evaluate_nasa_benchmark
from ml.astra_ml.loaders.nasa_smap_msl import load_nasa_smap_msl
from ml.astra_ml.loaders.synthetic import load_synthetic_jsonl


@pytest.fixture
def ml_db(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'ml.sqlite'}")
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as session:
        yield session
    Base.metadata.drop_all(engine)
    engine.dispose()


def _seed_complete_runs(db: Session, count: int = 6) -> list[SimulationRun]:
    spacecraft = Spacecraft(name="Synthetic ML test vehicle")
    db.add(spacecraft)
    db.flush()
    metric_definitions = [
        {"subsystem": subsystem, "metric_key": metric, "unit": unit}
        for (subsystem, metric), unit in METRIC_CATALOG.items()
    ]
    profile = SimulationProfile(
        spacecraft_id=spacecraft.id,
        revision=1,
        status="ACTIVE",
        source_policy="SIMULATED_ONLY",
        metric_definitions=metric_definitions,
        synthetic_limits=[],
        detector_policy={},
        fdir_policy={},
    )
    db.add(profile)
    db.flush()
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    runs = []
    for run_number in range(count):
        seed = 420 + run_number
        fault = {
            "fault_id": "power-step",
            "subsystem": "POWER",
            "metric_key": "bus_voltage",
            "fault_type": "SUDDEN_VALUE_CHANGE",
            "severity": "MEDIUM",
            "injection_step": 12,
            "parameters": {"delta": -4.0},
            "expected_detection": {"expected_detected": True, "detection_window_steps": 2},
            "ground_truth_labels": ["POWER_OUTPUT_DEVIATION"],
        }
        scenario = Scenario(
            spacecraft_id=spacecraft.id,
            name=f"Seeded scenario {run_number}",
            profile_revision_id=profile.id,
            seed=seed,
            step_policy={"mode": "STEP", "interval_seconds": 2.0, "max_steps": 20},
            operating_profile=DEFAULT_OPERATING_PROFILE,
            faults=[fault],
        )
        db.add(scenario)
        db.flush()
        run_start = start + timedelta(days=run_number)
        run = SimulationRun(
            scenario_id=scenario.id,
            spacecraft_id=spacecraft.id,
            profile_revision_id=profile.id,
            status="COMPLETED",
            seed_snapshot=seed,
            started_at=run_start,
            ended_at=run_start + timedelta(seconds=38),
            step_index=20,
        )
        db.add(run)
        db.flush()
        runs.append(run)
        for step in range(20):
            observed_at = run_start + timedelta(seconds=2 * step)
            generated = generate_step(
                mission_id=run.id,
                seed=seed,
                step_index=step,
                interval_seconds=2.0,
                observed_at=observed_at,
                metric_definitions=metric_definitions,
                operating_profile=DEFAULT_OPERATING_PROFILE,
                faults=[fault],
            )
            for value in generated:
                if value.value is None:
                    continue
                db.add(
                    TelemetryReading(
                        id=value.id,
                        spacecraft_id=spacecraft.id,
                        run_id=run.id,
                        scenario_id=scenario.id,
                        subsystem=value.subsystem,
                        metric_key=value.metric_key,
                        value=value.value,
                        unit=value.unit,
                        observed_at=value.observed_at,
                        quality=value.quality,
                        source_type="SIMULATED",
                        source_ref=f"run:{run.id}",
                        profile_revision_id=profile.id,
                        generator_revision=GENERATOR_REVISION,
                    )
                )
    db.commit()
    return runs


def test_group_split_keeps_complete_runs_separate_and_features_exclude_labels(ml_db):
    runs = _seed_complete_runs(ml_db)
    samples = load_run_windows(ml_db, runs[0])

    assert samples
    assert all("injection_step" not in name and "fault_type" not in name for name in samples[0].feature_names)
    assert samples[0].fault_injections[0]["fault_id"] == "power-step"
    split = chronological_group_split(samples := [sample for run in runs for sample in load_run_windows(ml_db, run)])

    train, validation, test = map(
        set,
        (split.train_run_ids, split.validation_run_ids, split.test_run_ids),
    )
    assert train.isdisjoint(validation)
    assert train.isdisjoint(test)
    assert validation.isdisjoint(test)
    assert any(sample.future_fault_label is None for sample in samples)


def test_training_saves_models_manifests_and_grouped_metrics(ml_db, tmp_path, monkeypatch):
    _seed_complete_runs(ml_db)
    result = train_experiments(
        ml_db,
        artifact_dir=tmp_path / "models",
        results_dir=tmp_path / "processed",
        future_horizon_steps=5,
        random_state=7,
    )

    assert result["status"] == "TRAINED"
    assert result["models"]
    assert result["dataset_sha256"] == hashlib.sha256(
        (tmp_path / "processed" / Path(result["dataset_ref"]).name).read_bytes()
    ).hexdigest()
    manifest = json.loads(Path(result["dataset_manifest_ref"]).read_text(encoding="utf-8"))
    assert manifest["source_type"] == "SIMULATED"
    assert manifest["future_horizon_steps"] == 5
    assert manifest["label_counts"]["future_fault"]["CENSORED"] > 0
    records = load_synthetic_jsonl(result["dataset_ref"])
    assert records
    power_records = [record for record in records if record["subsystem"] == "POWER"]
    assert power_records
    assert all(record["injection"][0]["fault_id"] == "power-step" for record in power_records)

    model_versions = list(ml_db.scalars(select(ModelVersion)).all())
    evaluations = list(ml_db.scalars(select(ModelEvaluationRecord)).all())
    assert len(model_versions) == len(result["models"])
    assert len(evaluations) == len(model_versions)
    for model in model_versions:
        model_path = tmp_path / "models" / model.artifact_ref
        assert hashlib.sha256(model_path.read_bytes()).hexdigest() == model.checksum
        split = model.metadata_json["split_manifest"]
        assert model.metadata_json["dataset_manifest_ref"] == result["dataset_manifest_ref"]
        assert set(split["train_run_ids"]).isdisjoint(split["validation_run_ids"])
        assert set(split["train_run_ids"]).isdisjoint(split["test_run_ids"])
    risk_models = [model for model in model_versions if model.task == "RISK_ESTIMATION"]
    assert risk_models
    assert all(model.metrics["target"] == "subsystem_fault_within_next_5_steps" for model in risk_models)

    active_models = {}
    for model in model_versions:
        if model.metadata_json["subsystem"] != "POWER":
            continue
        if model.task == "ANOMALY_DETECTION" and model.metadata_json["algorithm"] == "STATISTICAL_THRESHOLD":
            active_models[model.task] = model
        elif model.task in {"FAULT_CLASSIFICATION", "RISK_ESTIMATION"}:
            active_models[model.task] = model
    assert set(active_models) == {"ANOMALY_DETECTION", "FAULT_CLASSIFICATION", "RISK_ESTIMATION"}
    for model in active_models.values():
        model.status = "ACTIVE"
    ml_db.commit()
    monkeypatch.setattr(get_settings(), "model_artifact_dir", tmp_path / "models")
    test_run = ml_db.get(SimulationRun, UUID(result["split"]["test_run_ids"][0]))
    risk_model = active_models["RISK_ESTIMATION"]
    expected_checksum = risk_model.checksum
    risk_model.checksum = "0" * 64
    with pytest.raises(HTTPException) as error:
        load_trusted_artifact(risk_model)
    assert error.value.status_code == 503
    risk_model.checksum = expected_checksum

    latest_reading = ml_db.scalar(
        select(TelemetryReading).where(
            TelemetryReading.run_id == test_run.id,
            TelemetryReading.subsystem == "POWER",
            TelemetryReading.metric_key == "bus_voltage",
        ).order_by(TelemetryReading.observed_at.desc())
    )
    latest_reading.value = 999.0
    ml_db.commit()
    anomaly_result = infer_anomaly(
        ml_db,
        run=test_run,
        subsystem="POWER",
        model_version_id=active_models["ANOMALY_DETECTION"].id,
    )
    risk_result = infer_failure_risk(
        ml_db,
        run=test_run,
        subsystem="POWER",
        horizon_steps=5,
        model_version_id=active_models["RISK_ESTIMATION"].id,
    )
    assert anomaly_result["status"] == "AVAILABLE"
    assert "anomaly" in anomaly_result["outputs"]
    assert anomaly_result["outputs"]["anomaly_event_id"] is not None
    assert risk_result["status"] == "AVAILABLE"
    assert 0.0 <= risk_result["outputs"]["risk_score"] <= 1.0

    power_samples = [
        sample for sample in load_run_windows(ml_db, test_run) if sample.subsystem == "POWER"
    ]
    latest = power_samples[-1]
    reading_id = ml_db.scalar(
        select(TelemetryReading.id).where(
            TelemetryReading.run_id == test_run.id,
            TelemetryReading.subsystem == "POWER",
            TelemetryReading.metric_key == "bus_voltage",
            TelemetryReading.observed_at == latest.timestamp,
        )
    )
    anomaly = create_anomaly(
        ml_db,
        spacecraft_id=test_run.spacecraft_id,
        run_id=test_run.id,
        subsystem=Subsystem.POWER,
        metric_key="bus_voltage",
        detected_at=latest.timestamp,
        detector_kind=DetectorKind.MODEL,
        detector_ref=str(active_models["ANOMALY_DETECTION"].id),
        severity=Severity.MEDIUM,
        source_type=DataSourceType.SIMULATED,
        reading_ids=[reading_id],
        profile_revision_id=test_run.profile_revision_id,
    )
    ml_db.commit()
    ml_db.refresh(anomaly)
    persisted_anomaly = ml_db.get(AnomalyEvent, anomaly.id)
    assert persisted_anomaly is not None
    diagnosis_result = infer_diagnosis(
        ml_db,
        anomaly=persisted_anomaly,
        model_version_id=active_models["FAULT_CLASSIFICATION"].id,
    )
    assert diagnosis_result["status"] == "AVAILABLE"
    assert diagnosis_result["outputs"]["hypotheses"]
    events = list(
        ml_db.scalars(select(RunEvent).where(RunEvent.run_id == test_run.id)).all()
    )
    assert {event.event_type for event in events} >= {
        "anomaly.detected",
        "prediction.generated",
        "diagnosis.completed",
    }


def test_inference_without_active_model_is_explicitly_unavailable(ml_db):
    run = _seed_complete_runs(ml_db, count=3)[0]
    result = infer_failure_risk(
        ml_db,
        run=run,
        subsystem="POWER",
        horizon_steps=5,
    )

    assert result["status"] == "UNAVAILABLE"
    assert result["outputs"] == {}
    assert result["model_version_id"] is None


def test_nasa_loader_preserves_dataset_identity_without_subsystem_mapping(tmp_path):
    root = tmp_path / "nasa"
    rows = []
    for dataset_name, channel in (("SMAP", "channel-a"), ("MSL", "channel-b")):
        dataset_root = root / dataset_name
        for folder in ("train", "test", "test_label"):
            (dataset_root / folder).mkdir(parents=True, exist_ok=True)
        np.save(dataset_root / "train" / f"{channel}.npy", np.asarray([[1.0], [1.1], [1.2]]))
        np.save(dataset_root / "test" / f"{channel}.npy", np.asarray([[1.0], [2.0], [1.2]]))
        np.save(dataset_root / "test_label" / f"{channel}.npy", np.asarray([0, 1, 0]))
        rows.append(
            {
                "chan_id": channel,
                "spacecraft": dataset_name,
                "anomaly_sequences": "[[1, 1]]",
            }
        )
    root.mkdir(exist_ok=True)
    with (root / "labeled_anomalies.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=["chan_id", "spacecraft", "anomaly_sequences"])
        writer.writeheader()
        writer.writerows(rows)

    channels = load_nasa_smap_msl(root)

    assert {(channel.dataset, channel.channel_id) for channel in channels} == {
        ("SMAP", "channel-a"),
        ("MSL", "channel-b"),
    }
    assert all(channel.subsystem is None for channel in channels)
    assert all(channel.test_labels.tolist() == [0, 1, 0] for channel in channels)
    evaluation = evaluate_nasa_benchmark(channels, random_state=9)
    assert evaluation["status"] == "EVALUATED"
    assert evaluation["channel_count"] == 2
    assert evaluation["subsystem_mapping"] is None
    assert set(evaluation["macro_metrics"]) == {"precision", "recall", "f1"}


def test_nasa_flat_layout_uses_metadata_instead_of_duplicating_channels(tmp_path):
    root = tmp_path / "flat"
    for folder in ("train", "test"):
        (root / folder).mkdir(parents=True)
    np.save(root / "train" / "one.npy", np.asarray([1.0, 1.2]))
    np.save(root / "test" / "one.npy", np.asarray([1.0, 2.0]))
    with (root / "labeled_anomalies.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=["chan_id", "spacecraft", "anomaly_sequences"])
        writer.writeheader()
        writer.writerow({"chan_id": "one", "spacecraft": "MSL", "anomaly_sequences": "[[1, 1]]"})

    channels = load_nasa_smap_msl(root)

    assert len(channels) == 1
    assert channels[0].dataset == "MSL"
    assert channels[0].test_labels.tolist() == [0, 1]
