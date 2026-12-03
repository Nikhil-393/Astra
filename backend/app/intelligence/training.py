from __future__ import annotations

import hashlib
import json
import platform
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence
from uuid import UUID, uuid4

import joblib
import numpy as np
import sklearn
from sklearn.ensemble import IsolationForest, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import (
    ModelEvaluationRecord,
    ModelVersion,
    SimulationRun,
)
from app.domain.enums import ModelStatus
from app.intelligence import FEATURE_PIPELINE_VERSION
from app.intelligence.data import WindowSample, load_run_windows
from app.intelligence.evaluation import (
    RunSplit,
    binary_metrics,
    chronological_group_split,
    classification_metrics,
    prediction_lead_time,
)

ANOMALY_TASK = "ANOMALY_DETECTION"
DIAGNOSIS_TASK = "FAULT_CLASSIFICATION"
PREDICTION_TASK = "RISK_ESTIMATION"


def train_experiments(
    db: Session,
    *,
    artifact_dir: str | Path | None = None,
    results_dir: str | Path = "data/processed",
    future_horizon_steps: int = 5,
    random_state: int = 42,
    include_lstm: bool = False,
) -> dict[str, Any]:
    if not 1 <= future_horizon_steps <= 10000:
        raise ValueError("future_horizon_steps must be between 1 and 10000.")
    if random_state < 0:
        raise ValueError("random_state must be non-negative.")
    runs = list(
        db.scalars(
            select(SimulationRun)
            .where(SimulationRun.status == "COMPLETED")
            .order_by(SimulationRun.started_at, SimulationRun.created_at, SimulationRun.id)
        ).all()
    )
    samples = [
        sample
        for run in runs
        for sample in load_run_windows(db, run, future_horizon_steps=future_horizon_steps)
    ]
    if not samples:
        raise ValueError("No completed synthetic simulation runs with telemetry are available for training.")
    split = chronological_group_split(samples)
    artifact_root = Path(artifact_dir or get_settings().model_artifact_dir).resolve()
    artifact_root.mkdir(parents=True, exist_ok=True)
    output_root = Path(results_dir).resolve()
    output_root.mkdir(parents=True, exist_ok=True)
    dataset_id = uuid4()
    dataset_path = output_root / f"synthetic_windows_{dataset_id}.jsonl"
    _write_dataset(dataset_path, samples, dataset_id)
    split_manifest = {
        "strategy": "chronological_complete_run_groups",
        "train_run_ids": list(split.train_run_ids),
        "validation_run_ids": list(split.validation_run_ids),
        "test_run_ids": list(split.test_run_ids),
    }
    dataset_manifest = {
        "dataset_id": str(dataset_id),
        "schema_version": "1.0",
        "source_type": "SIMULATED",
        "provenance": "ASTRA-X synthetic telemetry simulator; not flight telemetry",
        "generator_revisions": sorted(
            {sample.generator_revision for sample in samples if sample.generator_revision is not None}
        ),
        "profile_revisions": sorted({str(sample.profile_revision_id) for sample in samples}),
        "feature_schemas": {
            subsystem: list(_feature_order([sample for sample in samples if sample.subsystem == subsystem]))
            for subsystem in sorted({sample.subsystem for sample in samples})
        },
        "feature_pipeline_version": FEATURE_PIPELINE_VERSION,
        "label_taxonomy_revision": "synthetic-ground-truth-labels-v1",
        "future_horizon_steps": future_horizon_steps,
        "run_count": len({str(sample.run_id) for sample in samples}),
        "scenario_count": len({str(sample.scenario_id) for sample in samples}),
        "sample_count": len(samples),
        "class_counts": dict(Counter(sample.fault_class for sample in samples)),
        "label_counts": _label_counts(samples),
        "split_manifest": split_manifest,
        "data_file": dataset_path.name,
        "sha256": hashlib.sha256(dataset_path.read_bytes()).hexdigest(),
        "time_range": {
            "start": min(sample.timestamp for sample in samples).isoformat(),
            "end": max(sample.timestamp for sample in samples).isoformat(),
        },
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    manifest_path = output_root / f"dataset_{dataset_id}.manifest.json"
    manifest_path.write_text(json.dumps(dataset_manifest, indent=2, allow_nan=False), encoding="utf-8")

    experiment_id = uuid4()
    result: dict[str, Any] = {
        "experiment_id": str(experiment_id),
        "status": "TRAINED",
        "source_type": "SIMULATED",
        "dataset_id": str(dataset_id),
        "dataset_ref": dataset_path.as_posix(),
        "dataset_manifest_ref": manifest_path.as_posix(),
        "dataset_sha256": dataset_manifest["sha256"],
        "feature_pipeline_version": FEATURE_PIPELINE_VERSION,
        "future_horizon_steps": future_horizon_steps,
        "seed": random_state,
        "split": split_manifest,
        "run_count": len({str(sample.run_id) for sample in samples}),
        "sample_count": len(samples),
        "class_counts": dict(Counter(sample.fault_class for sample in samples)),
        "label_counts": _label_counts(samples),
        "models": [],
        "limitations": [
            "Synthetic generator distribution only; not flight telemetry performance.",
            "Ground-truth injection metadata is used for labels and excluded from features.",
            "Only completed runs are used; full runs are assigned to a single chronological split.",
            "Fault diagnosis is single-label; simultaneous active faults use the first configured active label.",
        ],
    }

    for subsystem in sorted({sample.subsystem for sample in samples}):
        subsystem_samples = [sample for sample in samples if sample.subsystem == subsystem]
        feature_names = _feature_order(subsystem_samples)
        train_samples = _select(subsystem_samples, split.train_run_ids)
        validation_samples = _select(subsystem_samples, split.validation_run_ids)
        test_samples = _select(subsystem_samples, split.test_run_ids)
        if not train_samples or not validation_samples or not test_samples:
            continue
        x_train = _matrix(train_samples, feature_names)
        x_validation = _matrix(validation_samples, feature_names)
        x_test = _matrix(test_samples, feature_names)
        train_labels = np.asarray([sample.anomaly_label for sample in train_samples], dtype=np.int64)
        validation_labels = np.asarray([sample.anomaly_label for sample in validation_samples], dtype=np.int64)
        test_labels = np.asarray([sample.anomaly_label for sample in test_samples], dtype=np.int64)

        statistical = _fit_statistical_baseline(x_train)
        stat_predictions, stat_scores = _predict_statistical(statistical, x_test)
        stat_metrics = binary_metrics(test_labels.tolist(), stat_predictions.tolist(), samples=test_samples)
        stat_metrics["validation"] = binary_metrics(
            validation_labels.tolist(),
            _predict_statistical(statistical, x_validation)[0].tolist(),
            samples=validation_samples,
        )
        stat_metrics["algorithm"] = "STATISTICAL_THRESHOLD"
        stat_metrics["score_semantics"] = "maximum_absolute_training_z_score"
        stat_model_id = _save_model(
            db,
            artifact_root,
            model_payload={
                "kind": "statistical_threshold",
                "subsystem": subsystem,
                "feature_names": feature_names,
                **statistical,
            },
            task=ANOMALY_TASK,
            name=f"ASTRA-X statistical anomaly baseline ({subsystem})",
            algorithm="STATISTICAL_THRESHOLD",
            dataset_ref=dataset_path.as_posix(),
            dataset_manifest_ref=manifest_path.as_posix(),
            metrics=stat_metrics,
            seed=random_state,
            split=split,
        )
        result["models"].append(
            _model_result(stat_model_id, ANOMALY_TASK, subsystem, "STATISTICAL_THRESHOLD", stat_metrics)
        )

        isolation = _fit_isolation_forest(x_train, random_state)
        if_threshold = _isolation_threshold(isolation, x_train)
        if_predictions, if_scores = _predict_isolation_forest(isolation, x_test, if_threshold)
        if_validation_predictions, _ = _predict_isolation_forest(isolation, x_validation, if_threshold)
        if_metrics = binary_metrics(test_labels.tolist(), if_predictions.tolist(), samples=test_samples)
        if_metrics["validation"] = binary_metrics(
            validation_labels.tolist(), if_validation_predictions.tolist(), samples=validation_samples
        )
        if_metrics["algorithm"] = "ISOLATION_FOREST"
        if_metrics["score_semantics"] = "negative_isolation_forest_score; higher_is_more_anomalous"
        if_metrics["baseline_comparison"] = {
            "statistical_threshold_f1": stat_metrics["f1"],
            "f1_delta_vs_statistical": if_metrics["f1"] - stat_metrics["f1"],
        }
        if_model_id = _save_model(
            db,
            artifact_root,
            model_payload={
                "kind": "isolation_forest",
                "subsystem": subsystem,
                "feature_names": feature_names,
                "pipeline": isolation,
                "score_threshold": if_threshold,
                "training_medians": _medians(x_train, feature_names),
                "contamination": 0.05,
            },
            task=ANOMALY_TASK,
            name=f"ASTRA-X Isolation Forest ({subsystem})",
            algorithm="ISOLATION_FOREST",
            dataset_ref=dataset_path.as_posix(),
            dataset_manifest_ref=manifest_path.as_posix(),
            metrics=if_metrics,
            seed=random_state,
            split=split,
        )
        result["models"].append(
            _model_result(if_model_id, ANOMALY_TASK, subsystem, "ISOLATION_FOREST", if_metrics)
        )

        class_labels = np.asarray([sample.fault_class for sample in train_samples], dtype=str)
        test_class_labels = np.asarray([sample.fault_class for sample in test_samples], dtype=str)
        validation_class_labels = np.asarray([sample.fault_class for sample in validation_samples], dtype=str)
        labels = sorted(set(class_labels.tolist()))
        if len(labels) >= 2:
            classifier = _fit_random_forest(x_train, class_labels, random_state)
            diagnosis_prediction = classifier.predict(x_test).astype(str)
            diagnosis_validation_prediction = classifier.predict(x_validation).astype(str)
            diagnosis_metrics = classification_metrics(
                test_class_labels.tolist(),
                diagnosis_prediction.tolist(),
                sorted(set(labels) | set(test_class_labels.tolist())),
            )
            diagnosis_metrics["validation_macro_f1"] = classification_metrics(
                validation_class_labels.tolist(),
                diagnosis_validation_prediction.tolist(),
                sorted(set(labels) | set(validation_class_labels.tolist())),
            )["macro_f1"]
            diagnosis_metrics["algorithm"] = "RANDOM_FOREST"
            diagnosis_metrics["majority_baseline_macro_f1"] = _majority_baseline_f1(
                class_labels, test_class_labels
            )
            diagnosis_metrics["feature_importance"] = _top_importances(
                classifier, feature_names
            )
            diagnosis_id = _save_model(
                db,
                artifact_root,
                model_payload={
                    "kind": "random_forest_classifier",
                    "subsystem": subsystem,
                    "feature_names": feature_names,
                    "pipeline": classifier,
                    "classes": classifier.named_steps["classifier"].classes_.tolist(),
                    "training_medians": _medians(x_train, feature_names),
                    "feature_importances": _top_importances(classifier, feature_names),
                },
                task=DIAGNOSIS_TASK,
                name=f"ASTRA-X fault diagnosis Random Forest ({subsystem})",
                algorithm="RANDOM_FOREST",
                dataset_ref=dataset_path.as_posix(),
                dataset_manifest_ref=manifest_path.as_posix(),
                metrics=diagnosis_metrics,
                seed=random_state,
                split=split,
            )
            result["models"].append(
                _model_result(diagnosis_id, DIAGNOSIS_TASK, subsystem, "RANDOM_FOREST", diagnosis_metrics)
            )

        prediction_samples = [sample for sample in train_samples if sample.future_fault_label is not None]
        validation_prediction_samples = [sample for sample in validation_samples if sample.future_fault_label is not None]
        test_prediction_samples = [sample for sample in test_samples if sample.future_fault_label is not None]
        if prediction_samples and validation_prediction_samples and test_prediction_samples:
            y_train = np.asarray([sample.future_fault_label for sample in prediction_samples], dtype=np.int64)
            y_validation = np.asarray(
                [sample.future_fault_label for sample in validation_prediction_samples], dtype=np.int64
            )
            y_test = np.asarray([sample.future_fault_label for sample in test_prediction_samples], dtype=np.int64)
            if len(np.unique(y_train)) >= 2:
                predictor = _fit_random_forest(_matrix(prediction_samples, feature_names), y_train, random_state)
                risk_predictions = predictor.predict(_matrix(test_prediction_samples, feature_names))
                risk_validation_predictions = predictor.predict(_matrix(validation_prediction_samples, feature_names))
                risk_probability = predictor.predict_proba(_matrix(test_prediction_samples, feature_names))[:, list(predictor.named_steps["classifier"].classes_).index(1)]
                risk_metrics = binary_metrics(
                    y_test.tolist(),
                    risk_predictions.astype(int).tolist(),
                    samples=test_prediction_samples,
                )
                risk_metrics["validation"] = binary_metrics(
                    y_validation.tolist(),
                    risk_validation_predictions.astype(int).tolist(),
                    samples=validation_prediction_samples,
                )
                risk_metrics["prediction_lead_time_steps"] = prediction_lead_time(
                    test_prediction_samples,
                    risk_predictions.astype(int).tolist(),
                )
                risk_metrics["brier_score"] = float(np.mean((risk_probability - y_test) ** 2))
                risk_metrics["algorithm"] = "RANDOM_FOREST"
                risk_metrics["target"] = f"subsystem_fault_within_next_{future_horizon_steps}_steps"
                risk_metrics["feature_importance"] = _top_importances(predictor, feature_names)
                risk_id = _save_model(
                    db,
                    artifact_root,
                    model_payload={
                        "kind": "random_forest_risk",
                        "subsystem": subsystem,
                        "feature_names": feature_names,
                        "pipeline": predictor,
                        "classes": predictor.named_steps["classifier"].classes_.tolist(),
                        "horizon_steps": future_horizon_steps,
                        "training_medians": _medians(_matrix(prediction_samples, feature_names), feature_names),
                        "feature_importances": _top_importances(predictor, feature_names),
                    },
                    task=PREDICTION_TASK,
                    name=f"ASTRA-X future fault Random Forest ({subsystem})",
                    algorithm="RANDOM_FOREST",
                    dataset_ref=dataset_path.as_posix(),
                    dataset_manifest_ref=manifest_path.as_posix(),
                    metrics=risk_metrics,
                    seed=random_state,
                    split=split,
                )
                result["models"].append(
                    _model_result(risk_id, PREDICTION_TASK, subsystem, "RANDOM_FOREST", risk_metrics)
                )

        if include_lstm:
            lstm_result = _train_lstm_autoencoder_if_available(
                db,
                artifact_root,
                dataset_path,
                manifest_path,
                subsystem,
                feature_names,
                train_samples,
                validation_samples,
                test_samples,
                random_state,
                split,
                future_horizon_steps,
            )
            if lstm_result:
                for lstm_model in lstm_result:
                    if lstm_model["task"] == ANOMALY_TASK:
                        baseline_f1 = stat_metrics["f1"]
                    else:
                        baseline = next(
                            (
                                model
                                for model in result["models"]
                                if model["task"] == PREDICTION_TASK
                                and model["subsystem"] == subsystem
                            ),
                            None,
                        )
                        baseline_f1 = baseline["metrics"]["f1"] if baseline else None
                    lstm_model["metrics"]["baseline_comparison"] = {
                        "baseline_algorithm": (
                            "STATISTICAL_THRESHOLD"
                            if lstm_model["task"] == ANOMALY_TASK
                            else "RANDOM_FOREST"
                        ),
                        "baseline_f1": baseline_f1,
                        "f1_delta_vs_baseline": (
                            lstm_model["metrics"]["f1"] - baseline_f1
                            if baseline_f1 is not None
                            else None
                        ),
                    }
                    registered = db.get(ModelVersion, UUID(lstm_model["model_version_id"]))
                    if registered is not None:
                        registered.metrics = lstm_model["metrics"]
                        evaluation = db.scalar(
                            select(ModelEvaluationRecord).where(
                                ModelEvaluationRecord.model_version_id == registered.id
                            )
                        )
                        if evaluation is not None:
                            evaluation.metrics = lstm_model["metrics"]
                result["models"].extend(lstm_result)
            else:
                result.setdefault("optional_experiments", {})[f"{subsystem}:LSTM"] = (
                    "SKIPPED: torch unavailable or insufficient sequence data"
                )

    result["status"] = "TRAINED" if result["models"] else "NO_TRAINABLE_MODELS"
    result_path = output_root / f"experiment_{experiment_id}.json"
    result["result_ref"] = result_path.as_posix()
    result_path.write_text(json.dumps(result, indent=2, allow_nan=False), encoding="utf-8")
    db.commit()
    return result


def _select(samples: Sequence[WindowSample], run_ids: Sequence[str]) -> list[WindowSample]:
    accepted = set(run_ids)
    return [sample for sample in samples if str(sample.run_id) in accepted]


def _feature_order(samples: Sequence[WindowSample]) -> tuple[str, ...]:
    return tuple(sorted({name for sample in samples for name in sample.feature_names}))


def _label_counts(samples: Sequence[WindowSample]) -> dict[str, dict[str, int]]:
    return {
        "anomaly": dict(Counter(str(sample.anomaly_label) for sample in samples)),
        "fault_class": dict(Counter(sample.fault_class for sample in samples)),
        "future_fault": dict(
            Counter(
                "CENSORED" if sample.future_fault_label is None else str(sample.future_fault_label)
                for sample in samples
            )
        ),
    }


def _matrix(samples: Sequence[WindowSample], feature_names: Sequence[str]) -> np.ndarray:
    columns = {name: index for index, name in enumerate(feature_names)}
    matrix = np.full((len(samples), len(feature_names)), np.nan, dtype=np.float64)
    for row_index, sample in enumerate(samples):
        for name, value in zip(sample.feature_names, sample.features, strict=True):
            matrix[row_index, columns[name]] = value
    return matrix


def _fit_statistical_baseline(x_train: np.ndarray) -> dict[str, Any]:
    imputer = SimpleImputer(strategy="median", keep_empty_features=True)
    fitted = imputer.fit_transform(x_train)
    means = np.mean(fitted, axis=0)
    scales = np.std(fitted, axis=0)
    scales[scales < 1e-9] = 1.0
    return {
        "imputer": imputer,
        "means": means,
        "scales": scales,
        "threshold": 3.0,
    }


def _predict_statistical(payload: dict[str, Any], matrix: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    values = payload["imputer"].transform(matrix)
    z_scores = np.abs((values - payload["means"]) / payload["scales"])
    scores = np.max(z_scores, axis=1)
    return (scores >= payload["threshold"]).astype(int), scores


def _fit_isolation_forest(x_train: np.ndarray, random_state: int) -> Pipeline:
    return Pipeline(
        [
            ("imputer", SimpleImputer(strategy="median", keep_empty_features=True)),
            ("scaler", StandardScaler()),
            (
                "detector",
                IsolationForest(
                    n_estimators=200,
                    contamination=0.05,
                    random_state=random_state,
                    n_jobs=1,
                ),
            ),
        ]
    ).fit(x_train)


def _isolation_threshold(pipeline: Pipeline, train_matrix: np.ndarray) -> float:
    transformed = pipeline.named_steps["scaler"].transform(
        pipeline.named_steps["imputer"].transform(train_matrix)
    )
    train_score = -pipeline.named_steps["detector"].score_samples(transformed)
    return float(np.quantile(train_score, 0.95))


def _predict_isolation_forest(
    pipeline: Pipeline,
    matrix: np.ndarray,
    threshold: float,
) -> tuple[np.ndarray, np.ndarray]:
    values = pipeline.named_steps["imputer"].transform(matrix)
    values = pipeline.named_steps["scaler"].transform(values)
    raw_scores = pipeline.named_steps["detector"].score_samples(values)
    score = -raw_scores
    return (score >= threshold).astype(int), score


def _fit_random_forest(x_train: np.ndarray, y_train: np.ndarray, random_state: int) -> Pipeline:
    return Pipeline(
        [
            ("imputer", SimpleImputer(strategy="median", keep_empty_features=True)),
            (
                "classifier",
                RandomForestClassifier(
                    n_estimators=250,
                    class_weight="balanced_subsample",
                    random_state=random_state,
                    n_jobs=1,
                    min_samples_leaf=2,
                ),
            ),
        ]
    ).fit(x_train, y_train)


def _medians(matrix: np.ndarray, feature_names: Sequence[str]) -> dict[str, float]:
    medians = np.nanmedian(matrix, axis=0)
    return {
        name: float(value) if np.isfinite(value) else 0.0
        for name, value in zip(feature_names, medians, strict=True)
    }


def _top_importances(model: Pipeline, feature_names: Sequence[str], limit: int = 12) -> list[dict[str, Any]]:
    classifier = model.named_steps["classifier"]
    importances = getattr(classifier, "feature_importances_", None)
    if importances is None:
        return []
    ranked = sorted(
        zip(feature_names, importances, strict=True),
        key=lambda item: (-float(item[1]), item[0]),
    )[:limit]
    return [
        {"feature": name, "importance": float(value)}
        for name, value in ranked
    ]


def _majority_baseline_f1(y_train: np.ndarray, y_test: np.ndarray) -> float:
    majority = Counter(y_train.tolist()).most_common(1)[0][0]
    prediction = np.full(len(y_test), majority)
    labels = sorted(set(y_train.tolist()) | set(y_test.tolist()))
    return classification_metrics(y_test.tolist(), prediction.tolist(), labels)["macro_f1"]


def _write_dataset(path: Path, samples: Sequence[WindowSample], dataset_id: UUID) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as output:
        for sample in samples:
            record = {
                "schema_version": "1.0",
                "sample_id": sample.sample_id,
                "dataset_id": str(dataset_id),
                "spacecraft_id": str(sample.spacecraft_id),
                "scenario_id": str(sample.scenario_id),
                "run_id": str(sample.run_id),
                "subsystem": sample.subsystem,
                "window_start": sample.timestamp.isoformat(),
                "window_end": sample.timestamp.isoformat(),
                "reading_ids": [str(reading_id) for reading_id in sample.reading_ids],
                "source_type": sample.source_type,
                "metric_schema_revision": str(sample.profile_revision_id),
                "features": {
                    name: (None if not np.isfinite(value) else float(value))
                    for name, value in zip(sample.feature_names, sample.features, strict=True)
                },
                "labels": {
                    "anomaly": sample.anomaly_label,
                    "fault_class": sample.fault_class,
                    "future_fault": sample.future_fault_label,
                    "confidence": "GROUND_TRUTH_SYNTHETIC",
                },
                "injection": list(sample.fault_injections) or None,
                "generator_revision": sample.generator_revision,
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
            output.write(json.dumps(record, separators=(",", ":"), allow_nan=False) + "\n")


def _save_model(
    db: Session,
    artifact_root: Path,
    *,
    model_payload: dict[str, Any],
    task: str,
    name: str,
    algorithm: str,
    dataset_ref: str,
    dataset_manifest_ref: str,
    metrics: dict[str, Any],
    seed: int,
    split: RunSplit,
) -> UUID:
    model_id = uuid4()
    artifact_name = f"{task.lower()}_{model_payload['subsystem'].lower()}_{algorithm.lower()}_{model_id}.joblib"
    artifact_path = artifact_root / artifact_name
    joblib.dump(model_payload, artifact_path, compress=3)
    checksum = hashlib.sha256(artifact_path.read_bytes()).hexdigest()
    framework = "pytorch" if str(model_payload.get("kind", "")).startswith("lstm_") else "scikit-learn"
    framework_version = sklearn.__version__
    if framework == "pytorch":
        import torch

        framework_version = torch.__version__
    split_manifest = {
        "strategy": "chronological_complete_run_groups",
        "train_run_ids": list(split.train_run_ids),
        "validation_run_ids": list(split.validation_run_ids),
        "test_run_ids": list(split.test_run_ids),
    }
    db.add(
        ModelVersion(
            id=model_id,
            name=name,
            task=task,
            framework=framework,
            artifact_ref=artifact_name,
            checksum=checksum,
            feature_pipeline_version=FEATURE_PIPELINE_VERSION,
            training_dataset_ref=dataset_ref,
            training_data_source_type="SIMULATED",
            metrics=metrics,
            status=ModelStatus.REGISTERED.value,
            metadata_json={
                "experiment_state": "TRAINED",
                "algorithm": algorithm,
                "subsystem": model_payload["subsystem"],
                "dataset_manifest_ref": dataset_manifest_ref,
                "random_state": seed,
                "split_manifest": split_manifest,
                "python_version": platform.python_version(),
                "framework_version": framework_version,
            },
        )
    )
    db.flush()
    db.add(
        ModelEvaluationRecord(
            model_version_id=model_id,
            dataset_ref=dataset_ref,
            split_manifest_ref=json.dumps(split_manifest, separators=(",", ":")),
            metrics=metrics,
        )
    )
    return model_id


def _model_result(
    model_id: UUID,
    task: str,
    subsystem: str,
    algorithm: str,
    metrics: dict[str, Any],
) -> dict[str, Any]:
    return {
        "model_version_id": str(model_id),
        "task": task,
        "subsystem": subsystem,
        "algorithm": algorithm,
        "status": "REGISTERED",
        "metrics": metrics,
    }


def _train_lstm_autoencoder_if_available(
    db: Session,
    artifact_root: Path,
    dataset_path: Path,
    dataset_manifest_path: Path,
    subsystem: str,
    feature_names: Sequence[str],
    train_samples: Sequence[WindowSample],
    validation_samples: Sequence[WindowSample],
    test_samples: Sequence[WindowSample],
    random_state: int,
    split: RunSplit,
    horizon_steps: int,
) -> list[dict[str, Any]] | None:
    try:
        from app.intelligence.torch_models import train_lstm_autoencoder, train_lstm_risk
    except ImportError as exc:
        if exc.name == "torch":
            return None
        raise
    autoencoder = train_lstm_autoencoder(
        train_samples,
        validation_samples,
        test_samples,
        feature_names=feature_names,
        random_state=random_state,
    )
    if autoencoder is None:
        return None
    risk = train_lstm_risk(
        train_samples,
        validation_samples,
        test_samples,
        feature_names=feature_names,
        random_state=random_state,
        horizon_steps=horizon_steps,
    )
    saved = []
    for payload, metrics, task, algorithm, name, kind in [
        (
            *autoencoder,
            ANOMALY_TASK,
            "LSTM_AUTOENCODER",
            f"ASTRA-X LSTM autoencoder ({subsystem})",
            "lstm_autoencoder",
        )
    ]:
        model_id = _save_model(
            db,
            artifact_root,
            model_payload={
                "kind": kind,
                "subsystem": subsystem,
                "feature_names": list(feature_names),
                **payload,
            },
            task=task,
            name=name,
            algorithm=algorithm,
            dataset_ref=dataset_path.as_posix(),
            dataset_manifest_ref=dataset_manifest_path.as_posix(),
            metrics=metrics,
            seed=random_state,
            split=split,
        )
        saved.append(_model_result(model_id, task, subsystem, algorithm, metrics))
    if risk is not None:
        payload, metrics = risk
        risk_id = _save_model(
            db,
            artifact_root,
            model_payload={
                "kind": "lstm_risk_classifier",
                "subsystem": subsystem,
                "feature_names": list(feature_names),
                **payload,
            },
            task=PREDICTION_TASK,
            name=f"ASTRA-X LSTM future risk classifier ({subsystem})",
            algorithm="LSTM_RISK_CLASSIFIER",
            dataset_ref=dataset_path.as_posix(),
            dataset_manifest_ref=dataset_manifest_path.as_posix(),
            metrics=metrics,
            seed=random_state,
            split=split,
        )
        saved.append(_model_result(risk_id, PREDICTION_TASK, subsystem, "LSTM_RISK_CLASSIFIER", metrics))
    return saved
