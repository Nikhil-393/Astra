from __future__ import annotations

from typing import Any, Sequence

import numpy as np
from sklearn.ensemble import IsolationForest
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from app.intelligence.evaluation import binary_metrics
from ml.astra_ml.loaders.nasa_smap_msl import BenchmarkChannel


def evaluate_nasa_benchmark(
    channels: Sequence[BenchmarkChannel],
    *,
    random_state: int = 42,
) -> dict[str, Any]:
    if not channels:
        raise ValueError("At least one labeled SMAP/MSL channel is required.")
    channel_results = []
    for channel in channels:
        model = Pipeline(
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
        ).fit(channel.train)
        train_values = model.named_steps["scaler"].transform(
            model.named_steps["imputer"].transform(channel.train)
        )
        threshold = float(
            np.quantile(
                -model.named_steps["detector"].score_samples(train_values),
                0.95,
            )
        )
        test_values = model.named_steps["scaler"].transform(
            model.named_steps["imputer"].transform(channel.test)
        )
        scores = -model.named_steps["detector"].score_samples(test_values)
        predictions = (scores >= threshold).astype(np.int8)
        metrics = binary_metrics(channel.test_labels.tolist(), predictions.tolist())
        channel_results.append(
            {
                "dataset": channel.dataset,
                "channel_id": channel.channel_id,
                "source_type": channel.source_type,
                "subsystem": None,
                "train_samples": int(len(channel.train)),
                "test_samples": int(len(channel.test)),
                "threshold": threshold,
                "metrics": metrics,
            }
        )
    return {
        "status": "EVALUATED",
        "benchmark": "NASA SMAP/MSL",
        "source_type": "IMPORTED_DATASET",
        "subsystem_mapping": None,
        "algorithm": "ISOLATION_FOREST",
        "threshold_policy": "95th percentile of training-set anomaly scores",
        "random_state": random_state,
        "channel_count": len(channel_results),
        "macro_metrics": {
            key: float(np.mean([item["metrics"][key] for item in channel_results]))
            for key in ("precision", "recall", "f1")
        },
        "channels": channel_results,
        "limitations": [
            "Results apply only to the locally supplied benchmark channels and labels.",
            "Anonymized channels are not mapped to ASTRA-X spacecraft subsystems.",
            "This benchmark evaluation does not register models for ASTRA-X inference.",
        ],
    }
