from __future__ import annotations

import ast
import csv
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np


@dataclass(frozen=True)
class BenchmarkChannel:
    dataset: str
    channel_id: str
    train: np.ndarray
    test: np.ndarray
    test_labels: np.ndarray
    source_type: str = "IMPORTED_DATASET"
    subsystem: None = None


def load_nasa_smap_msl(root: str | Path) -> list[BenchmarkChannel]:
    """Load a locally obtained NASA SMAP/MSL benchmark layout for generic anomaly detection.

    Accepted layouts include train/test directories directly below root,
    below root/data, or grouped by SMAP/MSL. Metadata may be in root or one
    ancestor. No channel is assigned to an ASTRA-X subsystem.
    """
    root_path = Path(root)
    metadata_path = _find_metadata(root_path)
    if metadata_path is None:
        raise FileNotFoundError(f"SMAP/MSL metadata file not found under: {root_path}")
    if not metadata_path.is_file():
        raise FileNotFoundError(f"SMAP/MSL metadata file not found: {metadata_path}")
    with metadata_path.open(newline="", encoding="utf-8-sig") as file:
        metadata = {row["chan_id"]: row for row in csv.DictReader(file)}

    nested_roots = [
        (name, dataset_base)
        for name in ("SMAP", "MSL")
        for dataset_base in (
            root_path / name,
            root_path / "data" / name,
        )
        if (dataset_base / "train").is_dir() and (dataset_base / "test").is_dir()
    ]
    flat_roots = [
        candidate
        for candidate in (
            root_path,
            root_path / "data",
            root_path / "data" / "data",
            root_path.parent,
        )
        if (candidate / "train").is_dir() and (candidate / "test").is_dir()
    ]
    dataset_roots = nested_roots or [("", candidate) for candidate in flat_roots]
    results = []
    for root_dataset_name, dataset_root in dataset_roots:
        train_dir = dataset_root / "train"
        test_dir = dataset_root / "test"
        if not train_dir.is_dir() or not test_dir.is_dir():
            continue
        for test_path in sorted(test_dir.glob("*.npy")):
            channel_id = test_path.stem
            metadata_row = metadata.get(channel_id)
            if metadata_row is None:
                continue
            dataset_name = root_dataset_name or metadata_row.get("spacecraft", "").upper()
            if dataset_name not in {"SMAP", "MSL"}:
                continue
            train_path = train_dir / test_path.name
            if not train_path.is_file():
                continue
            train = _load_array(train_path)
            test = _load_array(test_path)
            if train.ndim == 1:
                train = train[:, None]
            if test.ndim == 1:
                test = test[:, None]
            if train.ndim != 2 or test.ndim != 2 or train.shape[1] != test.shape[1]:
                raise ValueError(f"Invalid train/test shape for anonymized channel {channel_id}.")
            if not len(train) or not len(test) or np.isinf(train).any() or np.isinf(test).any():
                raise ValueError(f"Invalid numeric values for anonymized channel {channel_id}.")
            label_path = dataset_root / "test_label" / test_path.name
            if label_path.is_file():
                labels = _binary_labels(_load_array(label_path).reshape(-1), channel_id)
                if len(labels) != len(test):
                    raise ValueError(f"Label length mismatch for anonymized channel {channel_id}.")
            else:
                labels = _labels_from_metadata(metadata_row, len(test), channel_id)
            results.append(
                BenchmarkChannel(
                    dataset=dataset_name,
                    channel_id=channel_id,
                    train=train.astype(np.float64, copy=False),
                    test=test.astype(np.float64, copy=False),
                    test_labels=labels,
                )
            )
    if not results:
        raise ValueError(f"No supported SMAP/MSL channel arrays were found under {root_path}.")
    return results


def _find_metadata(root_path: Path) -> Path | None:
    candidates = (
        root_path / "labeled_anomalies.csv",
        root_path / "data" / "labeled_anomalies.csv",
        root_path.parent / "labeled_anomalies.csv",
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _load_array(path: Path) -> np.ndarray:
    try:
        values = np.load(path, allow_pickle=False)
    except (OSError, ValueError) as exc:
        raise ValueError(f"Unable to load benchmark array {path}.") from exc
    if not np.issubdtype(values.dtype, np.number):
        raise ValueError(f"Benchmark array is not numeric: {path}.")
    return values


def _labels_from_metadata(row: dict[str, str] | None, length: int, channel_id: str) -> np.ndarray:
    if row is None:
        raise ValueError(f"No labels or metadata exist for anonymized channel {channel_id}.")
    raw = row.get("anomaly_sequences", "[]")
    try:
        sequences: Any = json.loads(raw)
    except json.JSONDecodeError:
        try:
            sequences = ast.literal_eval(raw)
        except (ValueError, SyntaxError) as exc:
            raise ValueError(f"Invalid anomaly sequence metadata for {channel_id}.") from exc
    labels = np.zeros(length, dtype=np.int8)
    for sequence in sequences:
        if not isinstance(sequence, (list, tuple)) or len(sequence) != 2:
            raise ValueError(f"Invalid anomaly range in metadata for {channel_id}.")
        start, end = int(sequence[0]), int(sequence[1])
        if start < 0 or end < start or end >= length:
            raise ValueError(f"Anomaly range is out of bounds for {channel_id}.")
        labels[start : end + 1] = 1
    return labels


def _binary_labels(values: np.ndarray, channel_id: str) -> np.ndarray:
    if not np.isfinite(values).all() or not np.isin(values, (0, 1)).all():
        raise ValueError(f"Labels for anonymized channel {channel_id} must contain only 0 and 1.")
    return values.astype(np.int8)
