from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Query
from sklearn.ensemble import IsolationForest
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import confusion_matrix, precision_recall_fscore_support

from app.core.security import get_actor
from app.telemetry.nasa_loader import NASALoader, NASADataUnavailable


router = APIRouter(dependencies=[Depends(get_actor)])


@router.get("/nasa/status")
def nasa_status():
    try:
        return NASALoader().status()
    except NASADataUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@router.get("/nasa/channels")
def nasa_channels(dataset: str | None = Query(default=None, pattern="^(SMAP|MSL)$")):
    try:
        channels = NASALoader().channels()
    except NASADataUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    items = []
    for channel in channels:
        if dataset and channel.dataset != dataset:
            continue
        items.append({
            "dataset": channel.dataset,
            "channel_id": channel.channel_id,
            "train_samples": channel.train_samples,
            "test_samples": channel.test_samples,
            "anomaly_sequences": [list(sequence) for sequence in channel.labeled_anomaly_sequences],
        })
    return {"items": items, "count": len(items), "subsystem_mapping": None}


@router.get("/nasa/channels/{channel_id}")
def nasa_channel(channel_id: str):
    try:
        return NASALoader().get_channel(channel_id)
    except NASADataUnavailable as exc:
        raise HTTPException(status_code=404 if "unavailable" in str(exc).lower() or "missing" in str(exc).lower() else 422, detail=str(exc))


@router.post("/nasa/evaluate")
def evaluate_nasa(dataset: str | None = Query(default=None, pattern="^(SMAP|MSL)$"), channel_limit: int = Query(default=81, ge=1, le=82)):
    try:
        loader = NASALoader()
        channels = loader.channels()
        if dataset:
            channels = [channel for channel in channels if channel.dataset == dataset]
        if not channels:
            raise NASADataUnavailable("No labeled NASA channels matched the requested dataset.")

        channel_results = []
        for summary in channels[:channel_limit]:
            train_path = loader.train_dir / f"{summary.channel_id}.npy"
            test_path = loader.test_dir / f"{summary.channel_id}.npy"
            train = loader._load_array(train_path, summary.channel_id)
            test = loader._load_array(test_path, summary.channel_id)
            labels = loader.labels_for(summary.channel_id)

            model = Pipeline([
                ("imputer", SimpleImputer(strategy="median", keep_empty_features=True)),
                ("scaler", StandardScaler()),
                ("detector", IsolationForest(n_estimators=200, contamination=0.05, random_state=42, n_jobs=1)),
            ]).fit(train)
            train_values = model.named_steps["scaler"].transform(model.named_steps["imputer"].transform(train))
            threshold = float(np.quantile(-model.named_steps["detector"].score_samples(train_values), 0.95))
            test_values = model.named_steps["scaler"].transform(model.named_steps["imputer"].transform(test))
            scores = -model.named_steps["detector"].score_samples(test_values)
            predictions = (scores >= threshold).astype(np.int8)

            precision, recall, f1, _ = precision_recall_fscore_support(labels, predictions, labels=[0, 1], zero_division=0)
            matrix = confusion_matrix(labels, predictions, labels=[0, 1])
            tn, fp, fn, tp = (int(value) for value in matrix.ravel())
            channel_results.append({
                "dataset": summary.dataset,
                "channel_id": summary.channel_id,
                "train_samples": len(train),
                "test_samples": len(test),
                "threshold": threshold,
                "metrics": {
                    "precision": float(precision[1]),
                    "recall": float(recall[1]),
                    "f1": float(f1[1]),
                    "false_alarm_rate": float(fp / (fp + tn)) if fp + tn else None,
                    "confusion_matrix": {"labels": ["NOMINAL", "FAULT"], "matrix": matrix.tolist()},
                    "detection_count": int(tp),
                    "ground_truth_anomaly_count": int(tp + fn),
                },
            })

        result = {
            "experiment_id": str(uuid4()),
            "status": "EVALUATED",
            "benchmark": "NASA SMAP/MSL",
            "dataset_filter": dataset,
            "data_source": "REAL_BENCHMARK_TELEMETRY",
            "model": "ASTRA-X Isolation Forest benchmark configuration",
            "algorithm": "ISOLATION_FOREST",
            "threshold_policy": "95th percentile of training-set anomaly scores",
            "random_state": 42,
            "channel_count": len(channel_results),
            "subsystem_mapping": None,
            "train_test_method": "Original NASA pre-split train/test arrays; test anomalies not used for training.",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "macro_metrics": {
                key: float(np.mean([item["metrics"][key] for item in channel_results]))
                for key in ("precision", "recall", "f1", "false_alarm_rate")
            } if channel_results else {},
            "channels": channel_results,
            "limitations": [
                "Anonymized NASA channels are not mapped to ASTRA-X subsystems.",
                "NASA benchmark anomalies do not trigger FDIR or recovery actions.",
                "No timestamps exist in the source arrays; channel records use sequence indexes.",
            ],
        }
        output = Path(__file__).resolve().parents[5] / "data" / "processed" / f"nasa_benchmark_{result['experiment_id']}.json"
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(result, indent=2, allow_nan=False), encoding="utf-8")
        result["result_ref"] = output.as_posix()
        return result
    except NASADataUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc))
