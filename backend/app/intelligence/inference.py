from __future__ import annotations

import hashlib
import math
import pickle
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import UUID

import joblib
import numpy as np
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import AnomalyEvent, AnomalyReading, ModelVersion, SimulationRun, TelemetryReading
from app.domain.enums import (
    AnomalyStatus,
    DataSourceType,
    DetectorKind,
    DiagnosisStatus,
    ModelStatus,
    PredictionStatus,
    Severity,
    Subsystem,
)
from app.intelligence import FEATURE_PIPELINE_VERSION
from app.intelligence.data import WindowSample, load_run_windows
from app.schemas.telemetry import AnomalyRead, FaultDiagnosisRead, PredictionRead
from app.services.events import append_run_event
from app.services.results import create_anomaly, create_diagnosis, create_prediction


def intelligence_status(db: Session) -> dict[str, Any]:
    models = list(
        db.scalars(
            select(ModelVersion).order_by(ModelVersion.created_at.desc(), ModelVersion.id.desc())
        ).all()
    )
    root = Path(get_settings().model_artifact_dir).resolve()
    pytorch_available = _pytorch_available()
    items = []
    for model in models:
        artifact = (root / model.artifact_ref).resolve()
        exists = root in artifact.parents and artifact.is_file()
        items.append(
            {
                "model_version_id": str(model.id),
                "name": model.name,
                "task": model.task,
                "subsystem": model.metadata_json.get("subsystem"),
                "algorithm": model.metadata_json.get("algorithm"),
                "framework": model.framework,
                "status": model.status,
                "artifact_available": exists,
                "runtime_available": model.framework != "pytorch" or pytorch_available,
                "feature_pipeline_version": model.feature_pipeline_version,
                "created_at": model.created_at.isoformat(),
            }
        )
    return {
        "pipeline_status": "READY"
        if any(
            item["status"] == "ACTIVE"
            and item["artifact_available"]
            and item["runtime_available"]
            for item in items
        )
        else "NO_ACTIVE_MODEL",
        "feature_pipeline_version": FEATURE_PIPELINE_VERSION,
        "models": items,
    }


def select_active_model(
    db: Session,
    *,
    task: str,
    subsystem: str,
    model_version_id: UUID | None = None,
) -> ModelVersion | None:
    if model_version_id is not None:
        model = db.get(ModelVersion, model_version_id)
        if model is None:
            raise HTTPException(status_code=404, detail="Model version not found.")
        if model.task != task or model.metadata_json.get("subsystem") != subsystem:
            raise HTTPException(status_code=422, detail="Model task or subsystem does not match the inference request.")
        return model
    candidates = list(
        db.scalars(
            select(ModelVersion)
            .where(
                ModelVersion.task == task,
                ModelVersion.status == ModelStatus.ACTIVE.value,
            )
            .order_by(ModelVersion.created_at.desc(), ModelVersion.id.desc())
        ).all()
    )
    return next(
        (model for model in candidates if model.metadata_json.get("subsystem") == subsystem),
        None,
    )


def load_trusted_artifact(model: ModelVersion) -> dict[str, Any]:
    root = Path(get_settings().model_artifact_dir).resolve()
    relative = Path(model.artifact_ref)
    if relative.is_absolute() or any(part in {"..", ""} for part in relative.parts):
        raise HTTPException(status_code=503, detail="Registered model artifact reference is invalid.")
    artifact = (root / relative).resolve()
    if root not in artifact.parents or not artifact.is_file():
        raise HTTPException(status_code=503, detail="Registered model artifact is unavailable.")
    digest = hashlib.sha256(artifact.read_bytes()).hexdigest()
    if digest.lower() != model.checksum.lower():
        raise HTTPException(status_code=503, detail="Registered model artifact checksum verification failed.")
    try:
        payload = joblib.load(artifact)
    except (OSError, ValueError, EOFError, ImportError, pickle.UnpicklingError, AttributeError, TypeError, KeyError) as exc:
        raise HTTPException(status_code=503, detail="Registered model artifact could not be loaded.") from exc
    expected_kinds = {
        "ANOMALY_DETECTION": {"statistical_threshold", "isolation_forest", "lstm_autoencoder"},
        "FAULT_CLASSIFICATION": {"random_forest_classifier"},
        "RISK_ESTIMATION": {"random_forest_risk", "lstm_risk_classifier"},
    }
    kind = payload.get("kind") if isinstance(payload, dict) else None
    expected_framework = "pytorch" if isinstance(kind, str) and kind.startswith("lstm_") else "scikit-learn"
    if (
        not isinstance(payload, dict)
        or payload.get("subsystem") != model.metadata_json.get("subsystem")
        or not isinstance(kind, str)
        or kind not in expected_kinds.get(model.task, set())
        or model.framework != expected_framework
        or not isinstance(payload.get("feature_names"), (list, tuple))
        or not payload["feature_names"]
        or not all(isinstance(name, str) for name in payload["feature_names"])
    ):
        raise HTTPException(status_code=503, detail="Registered model artifact has an incompatible format.")
    if model.feature_pipeline_version != FEATURE_PIPELINE_VERSION:
        raise HTTPException(status_code=503, detail="Registered model uses an incompatible feature pipeline version.")
    return payload


def infer_anomaly(
    db: Session,
    *,
    run: SimulationRun,
    subsystem: str,
    model_version_id: UUID | None = None,
) -> dict[str, Any]:
    model = select_active_model(
        db,
        task="ANOMALY_DETECTION",
        subsystem=subsystem,
        model_version_id=model_version_id,
    )
    if model is None:
        return _unavailable("ANOMALY_DETECTION", model_version_id, "No active compatible anomaly model is available.")
    if model.status != ModelStatus.ACTIVE.value:
        return _unavailable("ANOMALY_DETECTION", model.id, f"Model is {model.status}; only ACTIVE models can infer.", model.status)
    payload = load_trusted_artifact(model)
    if payload.get("kind") == "lstm_autoencoder" and not _pytorch_available():
        return _unavailable("ANOMALY_DETECTION", model.id, "The active model requires the optional PyTorch runtime.", model.status)
    samples = _run_samples(db, run, subsystem)
    if not samples:
        return _insufficient("ANOMALY_DETECTION", model, "No telemetry windows are available for this subsystem.")
    vector, sample = _feature_vector(samples[-1], payload)
    if payload["kind"] == "lstm_autoencoder" and not _has_contiguous_history(samples, payload["window_size"]):
        return _insufficient("ANOMALY_DETECTION", model, "Insufficient contiguous telemetry history for the LSTM window.")
    score, predicted, semantics, factors = _anomaly_score(payload, vector, samples)
    output = {
        "subsystem": subsystem,
        "score": score,
        "is_anomaly": predicted,
        "score_semantics": semantics,
        "explanations": factors,
    }
    anomaly = None
    if predicted:
        metric_key = _dominant_metric(factors, payload["feature_names"])
        reading_ids = list(
            db.scalars(
                select(TelemetryReading.id).where(
                    TelemetryReading.run_id == run.id,
                    TelemetryReading.subsystem == subsystem,
                    TelemetryReading.metric_key == metric_key,
                    TelemetryReading.observed_at == sample.timestamp,
                )
            ).all()
        ) if metric_key else []
        if metric_key and reading_ids:
            anomaly = create_anomaly(
                db,
                spacecraft_id=run.spacecraft_id,
                run_id=run.id,
                subsystem=Subsystem(subsystem),
                metric_key=metric_key,
                detected_at=sample.timestamp,
                detector_kind=DetectorKind.MODEL,
                detector_ref=str(model.id),
                severity=Severity.MEDIUM,
                source_type=DataSourceType.SIMULATED,
                reading_ids=reading_ids,
                profile_revision_id=run.profile_revision_id,
                evidence={
                    "model_version_id": str(model.id),
                    "score": score,
                    "score_semantics": semantics,
                    "feature_pipeline_version": model.feature_pipeline_version,
                },
            )
            reading_ids = list(
                db.scalars(
                    select(AnomalyReading.reading_id).where(AnomalyReading.anomaly_id == anomaly.id)
                ).all()
            )
            append_run_event(
                db,
                run,
                "anomaly.detected",
                {
                    "anomaly": AnomalyRead.model_validate(
                        {
                            "id": anomaly.id,
                            "spacecraft_id": anomaly.spacecraft_id,
                            "run_id": anomaly.run_id,
                            "subsystem": anomaly.subsystem,
                            "metric_key": anomaly.metric_key,
                            "detected_at": anomaly.detected_at,
                            "detector_kind": anomaly.detector_kind,
                            "detector_ref": anomaly.detector_ref,
                            "severity": anomaly.severity,
                            "status": anomaly.status,
                            "evidence": anomaly.evidence,
                            "reading_ids": reading_ids,
                        }
                    ).model_dump(mode="json")
                },
            )
            db.commit()
    return _result(
        "ANOMALY_DETECTION",
        model,
        run,
        sample,
        {"anomaly": output, "anomaly_event_id": str(anomaly.id) if anomaly else None},
        semantics,
    )


def infer_failure_risk(
    db: Session,
    *,
    run: SimulationRun,
    subsystem: str,
    horizon_steps: int,
    model_version_id: UUID | None = None,
) -> dict[str, Any]:
    model = select_active_model(
        db,
        task="RISK_ESTIMATION",
        subsystem=subsystem,
        model_version_id=model_version_id,
    )
    if model is None:
        return _unavailable("RISK_ESTIMATION", model_version_id, "No active compatible failure-prediction model is available.")
    if model.status != ModelStatus.ACTIVE.value:
        return _unavailable("RISK_ESTIMATION", model.id, f"Model is {model.status}; only ACTIVE models can infer.", model.status)
    payload = load_trusted_artifact(model)
    if payload.get("horizon_steps") != horizon_steps:
        return _unavailable(
            "RISK_ESTIMATION",
            model.id,
            f"The active model was trained for {payload.get('horizon_steps')} steps, not the requested horizon.",
        )
    samples = _run_samples(db, run, subsystem)
    if not samples:
        return _insufficient("RISK_ESTIMATION", model, "No telemetry windows are available for this subsystem.")
    vector, sample = _feature_vector(samples[-1], payload)
    if payload["kind"] == "lstm_risk_classifier":
        if not _pytorch_available():
            return _unavailable("RISK_ESTIMATION", model.id, "The active model requires the optional PyTorch runtime.", model.status)
        if not _has_contiguous_history(samples, payload["window_size"]):
            return _insufficient("RISK_ESTIMATION", model, "Insufficient contiguous telemetry history for the LSTM window.")
        from app.intelligence.torch_models import load_lstm_model, sequence_for_inference

        model_object = load_lstm_model(payload, task="RISK_ESTIMATION")
        sequence = sequence_for_inference(samples, feature_names=payload["feature_names"], payload=payload)
        import torch

        with torch.no_grad():
            score = float(torch.sigmoid(model_object(torch.tensor(sequence, dtype=torch.float32))).item())
    else:
        score = _class_probability(payload, vector, 1)
    if not math.isfinite(score):
        raise HTTPException(status_code=503, detail="Prediction model returned a non-finite score.")
    explanations = _explain(payload, vector)
    record = create_prediction(
        db,
        payload={
            "spacecraft_id": run.spacecraft_id,
            "run_id": run.id,
            "subsystem": subsystem,
            "target": "SUBSYSTEM_FAULT",
            "horizon": {"steps": horizon_steps},
            "risk_score": score,
            "score_semantics": (
                f"Uncalibrated model-reported score for fault within next {horizon_steps} simulation steps."
            ),
            "status": PredictionStatus.AVAILABLE.value,
            "input_window": _input_window(sample),
            "feature_pipeline_version": model.feature_pipeline_version,
            "model_version_id": model.id,
        },
    )
    append_run_event(
        db,
        run,
        "prediction.generated",
        {"prediction": PredictionRead.model_validate(record).model_dump(mode="json")},
    )
    db.commit()
    return _result(
        "RISK_ESTIMATION",
        model,
        run,
        sample,
        {
            "prediction_id": str(record.id),
            "subsystem": subsystem,
            "target": "SUBSYSTEM_FAULT",
            "horizon": {"steps": horizon_steps},
            "risk_score": score,
            "explanations": explanations,
        },
        f"Uncalibrated score from {payload['kind']} for fault within the model's trained "
        f"{horizon_steps}-step horizon; not a guarantee.",
    )


def infer_diagnosis(
    db: Session,
    *,
    anomaly: AnomalyEvent,
    model_version_id: UUID | None = None,
) -> dict[str, Any]:
    model = select_active_model(
        db,
        task="FAULT_CLASSIFICATION",
        subsystem=anomaly.subsystem,
        model_version_id=model_version_id,
    )
    if model is None:
        return _unavailable("FAULT_CLASSIFICATION", model_version_id, "No active compatible diagnosis model is available.")
    if model.status != ModelStatus.ACTIVE.value:
        return _unavailable("FAULT_CLASSIFICATION", model.id, f"Model is {model.status}; only ACTIVE models can infer.", model.status)
    payload = load_trusted_artifact(model)
    if anomaly.run_id is None:
        return _insufficient("FAULT_CLASSIFICATION", model, "Diagnosis requires a simulation-run telemetry window.")
    run = db.get(SimulationRun, anomaly.run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Simulation run not found.")
    samples = _run_samples(db, run, anomaly.subsystem)
    if not samples:
        return _insufficient("FAULT_CLASSIFICATION", model, "No telemetry windows are available for the anomaly subsystem.")
    detected_at = anomaly.detected_at
    detected_at = (
        detected_at.replace(tzinfo=timezone.utc)
        if detected_at.tzinfo is None
        else detected_at.astimezone(timezone.utc)
    )
    sample = min(samples, key=lambda item: abs((item.timestamp - detected_at).total_seconds()))
    vector, sample = _feature_vector(sample, payload)
    probabilities = _class_probabilities(payload, vector)
    classes = payload.get("classes", [])
    hypotheses = sorted(
        [
            {
                "fault_class": str(label),
                "score": float(probability),
                "score_semantics": "Random Forest class probability; synthetic taxonomy only.",
                "confidence": float(probability),
                "rationale": f"Classifier evidence is weighted by features including: {', '.join(item['feature'] for item in _explain(payload, vector)[:3]) or 'no ranked feature factors'}.",
            }
            for label, probability in zip(classes, probabilities, strict=True)
        ],
        key=lambda item: (-item["score"], item["fault_class"]),
    )
    hypotheses = hypotheses[:3]
    diagnosis_status = DiagnosisStatus.CANDIDATES if hypotheses else DiagnosisStatus.UNKNOWN
    evidence_reading_ids = list(
        db.scalars(
            select(AnomalyReading.reading_id).where(AnomalyReading.anomaly_id == anomaly.id)
        ).all()
    )
    diagnosis = create_diagnosis(
        db,
        anomaly_id=anomaly.id,
        status=diagnosis_status,
        hypotheses=hypotheses,
        evidence_reading_ids=evidence_reading_ids,
        feature_pipeline_version=model.feature_pipeline_version,
        model_version_id=model.id,
        evidence={
            "input_window": _input_window(sample),
            "score_semantics": "Random Forest class probabilities over synthetic fault labels.",
        },
    )
    append_run_event(
        db,
        run,
        "diagnosis.completed",
        {
            "diagnosis": FaultDiagnosisRead.model_validate(
                {
                    "id": diagnosis.id,
                    "anomaly_id": diagnosis.anomaly_id,
                    "status": diagnosis.status,
                    "hypotheses": diagnosis.hypotheses,
                    "evidence_reading_ids": evidence_reading_ids,
                    "feature_pipeline_version": diagnosis.feature_pipeline_version,
                    "model_version_id": diagnosis.model_version_id,
                    "created_at": diagnosis.created_at,
                }
            ).model_dump(mode="json")
        },
    )
    db.commit()
    return _result(
        "FAULT_CLASSIFICATION",
        model,
        run,
        sample,
        {
            "diagnosis_id": str(diagnosis.id),
            "status": diagnosis.status,
            "hypotheses": hypotheses,
            "explanations": _explain(payload, vector),
        },
        "Random Forest class probabilities over synthetic fault labels; not validated spacecraft failure modes.",
    )


def _run_samples(db: Session, run: SimulationRun, subsystem: str) -> list[WindowSample]:
    return [
        sample
        for sample in load_run_windows(db, run)
        if sample.subsystem == subsystem
    ]


def _feature_vector(sample: WindowSample, payload: dict[str, Any]) -> tuple[np.ndarray, WindowSample]:
    feature_values = dict(zip(sample.feature_names, sample.features, strict=True))
    expected_names = payload["feature_names"]
    missing_features = set(expected_names) - feature_values.keys()
    if missing_features:
        raise HTTPException(
            status_code=422,
            detail=f"Input profile is incompatible with model features: {', '.join(sorted(missing_features))}.",
        )
    vector = np.asarray([[feature_values[name] for name in expected_names]], dtype=np.float64)
    if np.all(np.isnan(vector)):
        raise HTTPException(status_code=422, detail="Insufficient valid telemetry features for model inference.")
    return vector, sample


def _anomaly_score(payload: dict[str, Any], vector: np.ndarray, samples: list[WindowSample]):
    sample = samples[-1]
    kind = payload["kind"]
    if kind == "statistical_threshold":
        values = payload["imputer"].transform(vector)
        z_scores = np.abs((values - payload["means"]) / payload["scales"])
        scores = z_scores[0]
        score = float(np.max(scores))
        explanations = _rank_features(payload["feature_names"], scores, "absolute training z-score")
        return score, score >= payload["threshold"], "maximum_absolute_training_z_score", explanations
    if kind == "isolation_forest":
        values = payload["pipeline"].named_steps["imputer"].transform(vector)
        values = payload["pipeline"].named_steps["scaler"].transform(values)
        score = float(-payload["pipeline"].named_steps["detector"].score_samples(values)[0])
        explanations = _explain(payload, vector)
        return score, score >= payload["score_threshold"], "negative_isolation_forest_score; higher_is_more_anomalous", explanations
    if kind == "lstm_autoencoder":
        from app.intelligence.torch_models import load_lstm_model, sequence_for_inference

        model = load_lstm_model(payload, task="ANOMALY_DETECTION")
        sequence = sequence_for_inference(samples, feature_names=payload["feature_names"], payload=payload)
        import torch

        with torch.no_grad():
            tensor = torch.tensor(sequence, dtype=torch.float32)
            residuals = torch.mean((model(tensor) - tensor) ** 2, dim=1)[0].cpu().numpy()
        score = float(np.mean(residuals))
        explanations = _rank_features(
            payload["feature_names"],
            residuals,
            "mean squared sequence reconstruction error",
        )
        return score, score >= payload["threshold"], "mean_squared_sequence_reconstruction_error", explanations
    raise HTTPException(status_code=503, detail="Anomaly artifact algorithm is not supported.")


def _class_probability(payload: dict[str, Any], vector: np.ndarray, target: int) -> float:
    probabilities = _class_probabilities(payload, vector)
    classes = list(payload["classes"])
    if target not in classes:
        raise HTTPException(status_code=503, detail="Risk model has no fault class.")
    return float(probabilities[classes.index(target)])


def _class_probabilities(payload: dict[str, Any], vector: np.ndarray) -> np.ndarray:
    probabilities = payload["pipeline"].predict_proba(vector)[0]
    if not np.all(np.isfinite(probabilities)):
        raise HTTPException(status_code=503, detail="Classification model returned non-finite scores.")
    return probabilities


def _explain(payload: dict[str, Any], vector: np.ndarray, limit: int = 5) -> list[dict[str, Any]]:
    weights = {
        item["feature"]: item["importance"]
        for item in payload.get("feature_importances", [])
    }
    names = payload["feature_names"]
    values = vector[0]
    medians = payload.get("training_medians", {})
    contributions = []
    for name, value in zip(names, values, strict=True):
        if not math.isfinite(float(value)):
            continue
        deviation = abs(float(value) - float(medians.get(name, value)))
        importance = float(weights.get(name, 0.0))
        contributions.append((name, deviation * importance, value, importance))
    ranked = sorted(contributions, key=lambda item: (-item[1], item[0]))[:limit]
    return [
        {
            "feature": name,
            "contribution": float(contribution),
            "value": float(value),
            "global_importance": float(importance),
            "explanation": f"{name} differs from its training median and has global importance {importance:.4f}.",
        }
        for name, contribution, value, importance in ranked
    ]


def _rank_features(names: list[str], scores: np.ndarray, semantics: str) -> list[dict[str, Any]]:
    order = np.argsort(scores)[::-1][:5]
    return [
        {
            "feature": names[int(index)],
            "contribution": float(scores[index]),
            "explanation": f"{names[int(index)]} contributed an {semantics} of {scores[index]:.3f}.",
        }
        for index in order
    ]


def _dominant_metric(explanations: list[dict[str, Any]], feature_names: list[str]) -> str | None:
    for item in explanations:
        feature = item["feature"]
        for suffix in ("__value", "__delta", "__rolling_mean"):
            if feature.endswith(suffix):
                return feature[: -len(suffix)]
    return next(
        (
            name[: -len(suffix)]
            for name in feature_names
            for suffix in ("__value", "__delta", "__rolling_mean")
            if name.endswith(suffix)
        ),
        None,
    )


def _input_window(sample: WindowSample) -> dict[str, Any]:
    return {
        "start": sample.timestamp.isoformat(),
        "end": sample.timestamp.isoformat(),
        "reading_ids": [str(item) for item in sample.reading_ids],
        "sample_id": sample.sample_id,
    }


def _has_contiguous_history(samples: list[WindowSample], window_size: int) -> bool:
    if len(samples) < window_size:
        return False
    selected = samples[-window_size:]
    return all(
        right.step_index == left.step_index + 1
        for left, right in zip(selected, selected[1:])
    )


def _pytorch_available() -> bool:
    try:
        import torch
    except ImportError:
        return False
    return torch is not None


def _result(
    task: str,
    model: ModelVersion,
    run: SimulationRun,
    sample: WindowSample,
    outputs: dict[str, Any],
    score_semantics: str,
) -> dict[str, Any]:
    return {
        "status": "AVAILABLE",
        "task": task,
        "model_status": model.status,
        "model_version_id": str(model.id),
        "feature_pipeline_version": model.feature_pipeline_version,
        "input_window": _input_window(sample),
        "outputs": outputs,
        "score_semantics": score_semantics,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "warnings": ["Synthetic simulation data only; not flight telemetry or validated spacecraft behavior."],
    }


def _unavailable(
    task: str,
    model_id: UUID | None,
    reason: str,
    model_status: str = "NOT_CONFIGURED",
) -> dict[str, Any]:
    return {
        "status": "UNAVAILABLE",
        "task": task,
        "model_status": model_status,
        "model_version_id": str(model_id) if model_id else None,
        "feature_pipeline_version": FEATURE_PIPELINE_VERSION,
        "input_window": None,
        "outputs": {},
        "score_semantics": None,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "warnings": [reason],
    }


def _insufficient(task: str, model: ModelVersion, reason: str) -> dict[str, Any]:
    return {
        "status": "INSUFFICIENT_DATA",
        "task": task,
        "model_status": model.status,
        "model_version_id": str(model.id),
        "feature_pipeline_version": model.feature_pipeline_version,
        "input_window": None,
        "outputs": {},
        "score_semantics": None,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "warnings": [reason],
    }
