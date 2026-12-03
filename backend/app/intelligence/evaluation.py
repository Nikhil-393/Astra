from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Sequence

import numpy as np
from sklearn.metrics import (
    confusion_matrix,
    f1_score,
    precision_recall_fscore_support,
)

from app.intelligence.data import WindowSample


@dataclass(frozen=True)
class RunSplit:
    train_run_ids: tuple[str, ...]
    validation_run_ids: tuple[str, ...]
    test_run_ids: tuple[str, ...]


def chronological_group_split(
    samples: Sequence[WindowSample],
    *,
    train_fraction: float = 0.6,
    validation_fraction: float = 0.2,
) -> RunSplit:
    if not 0 < train_fraction < 1 or not 0 < validation_fraction < 1:
        raise ValueError("Train and validation fractions must be between zero and one.")
    if train_fraction + validation_fraction >= 1:
        raise ValueError("Train and validation fractions must sum to less than one.")
    first_seen: dict[str, float] = {}
    for sample in samples:
        key = str(sample.run_id)
        first_seen[key] = min(first_seen.get(key, sample.timestamp.timestamp()), sample.timestamp.timestamp())
    ordered = sorted(first_seen, key=lambda run_id: (first_seen[run_id], run_id))
    if len(ordered) < 3:
        raise ValueError("At least three complete simulation runs are required for grouped train/validation/test splits.")
    train_end = max(1, int(len(ordered) * train_fraction))
    validation_end = max(train_end + 1, int(len(ordered) * (train_fraction + validation_fraction)))
    validation_end = min(validation_end, len(ordered) - 1)
    split = RunSplit(
        train_run_ids=tuple(ordered[:train_end]),
        validation_run_ids=tuple(ordered[train_end:validation_end]),
        test_run_ids=tuple(ordered[validation_end:]),
    )
    train_set, validation_set, test_set = map(
        set,
        (split.train_run_ids, split.validation_run_ids, split.test_run_ids),
    )
    if train_set & validation_set or train_set & test_set or validation_set & test_set:
        raise RuntimeError("Run-group split contains overlapping run IDs.")
    return split


def binary_metrics(
    y_true: Sequence[int],
    y_pred: Sequence[int],
    *,
    samples: Sequence[WindowSample] | None = None,
    simulated_seconds_by_run: dict[str, float] | None = None,
) -> dict[str, Any]:
    if len(y_true) != len(y_pred) or not y_true:
        raise ValueError("Metrics require non-empty, equally sized truth and prediction arrays.")
    precision, recall, f1, _ = precision_recall_fscore_support(
        y_true,
        y_pred,
        labels=[0, 1],
        zero_division=0,
    )
    matrix = confusion_matrix(y_true, y_pred, labels=[0, 1])
    tn, fp, fn, tp = (int(value) for value in matrix.ravel())
    result: dict[str, Any] = {
        "precision": float(precision[1]),
        "recall": float(recall[1]),
        "f1": float(f1[1]),
        "macro_f1": float(f1_score(y_true, y_pred, average="macro", zero_division=0)),
        "false_alarm_rate": float(fp / (fp + tn)) if fp + tn else None,
        "confusion_matrix": {
            "labels": ["NOMINAL", "FAULT"],
            "matrix": matrix.tolist(),
        },
        "support": {"nominal": int(tn + fp), "fault": int(tp + fn)},
        "detection_latency_steps": None,
        "detection_latency_seconds": None,
        "prediction_lead_time_steps": None,
        "false_alarms_per_simulated_hour": None,
    }
    if samples is None:
        return result
    by_run: dict[str, list[tuple[int, int, int, float]]] = defaultdict(list)
    for sample, truth, prediction in zip(samples, y_true, y_pred, strict=True):
        by_run[str(sample.run_id)].append(
            (sample.step_index, int(truth), int(prediction), sample.timestamp.timestamp())
        )
    detection_latencies = []
    false_alarm_count = 0
    simulated_seconds = 0.0
    for rows in by_run.values():
        rows.sort(key=lambda row: row[0])
        negative_steps = {step for step, truth, _, _ in rows if truth == 0}
        false_alarm_count += sum(
            prediction == 1 and step in negative_steps
            for step, _, prediction, _ in rows
        )
        timestamps = sorted({timestamp for _, _, _, timestamp in rows})
        if len(timestamps) > 1:
            intervals = np.diff(timestamps)
            simulated_seconds += timestamps[-1] - timestamps[0] + float(np.median(intervals))
        actual_steps = [step for step, truth, _, _ in rows if truth == 1]
        predicted_steps = [step for step, _, prediction, _ in rows if prediction == 1]
        if actual_steps and predicted_steps:
            onset = min(actual_steps)
            detection = min(
                (row for row in rows if row[2] == 1 and row[0] >= onset),
                default=None,
                key=lambda row: row[0],
            )
            if detection is not None:
                onset_timestamp = next(row[3] for row in rows if row[0] == onset)
                detection_latencies.append((detection[0] - onset, detection[3] - onset_timestamp))
    if detection_latencies:
        result["detection_latency_steps"] = float(np.mean([item[0] for item in detection_latencies]))
        result["detection_latency_seconds"] = float(np.mean([item[1] for item in detection_latencies]))
    if simulated_seconds > 0:
        result["false_alarms_per_simulated_hour"] = false_alarm_count / (simulated_seconds / 3600.0)
    return result


def prediction_lead_time(
    samples: Sequence[WindowSample],
    y_pred: Sequence[int],
) -> float | None:
    by_run: dict[str, list[tuple[int, int, int | None, int | None]]] = defaultdict(list)
    for sample, prediction in zip(samples, y_pred, strict=True):
        by_run[str(sample.run_id)].append(
            (sample.step_index, int(prediction), sample.future_fault_label, sample.fault_onset_step)
        )
    lead_times = []
    for rows in by_run.values():
        onset_steps = [onset for _, _, _, onset in rows if onset is not None]
        if not onset_steps:
            continue
        fault_step = min(onset_steps)
        alarms = [step for step, pred, label, _ in rows if pred == 1 and label == 1 and step < fault_step]
        if alarms:
            lead_times.append(fault_step - min(alarms))
    return float(np.mean(lead_times)) if lead_times else None


def classification_metrics(
    y_true: Sequence[str],
    y_pred: Sequence[str],
    labels: Sequence[str],
) -> dict[str, Any]:
    if len(y_true) != len(y_pred) or not y_true:
        raise ValueError("Metrics require non-empty, equally sized truth and prediction arrays.")
    precision, recall, f1, support = precision_recall_fscore_support(
        y_true, y_pred, labels=list(labels), zero_division=0
    )
    return {
        "precision_by_class": {name: float(value) for name, value in zip(labels, precision, strict=True)},
        "recall_by_class": {name: float(value) for name, value in zip(labels, recall, strict=True)},
        "f1_by_class": {name: float(value) for name, value in zip(labels, f1, strict=True)},
        "support_by_class": {name: int(value) for name, value in zip(labels, support, strict=True)},
        "macro_f1": float(f1_score(y_true, y_pred, labels=list(labels), average="macro", zero_division=0)),
        "confusion_matrix": {
            "labels": list(labels),
            "matrix": confusion_matrix(y_true, y_pred, labels=list(labels)).tolist(),
        },
    }
