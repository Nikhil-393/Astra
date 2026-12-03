from __future__ import annotations

import csv
import json
import ast
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np


DEFAULT_NASA_ROOT = Path(__file__).resolve().parents[2] / "data" / "nasa"


class NASADataUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class NASAChannelSummary:
    dataset: str
    channel_id: str
    train_samples: int
    test_samples: int
    labeled_anomaly_sequences: tuple[tuple[int, int], ...]


class NASALoader:
    def __init__(self, root: str | Path | None = None):
        self.root = Path(root or DEFAULT_NASA_ROOT)
        self.metadata_path = self._find_metadata()
        self.train_dir = self._find_split_dir("train")
        self.test_dir = self._find_split_dir("test")

    def _find_metadata(self) -> Path:
        for candidate in (
            self.root / "labeled_anomalies.csv",
            self.root / "data" / "labeled_anomalies.csv",
            self.root.parent / "labeled_anomalies.csv",
        ):
            if candidate.is_file():
                return candidate
        raise NASADataUnavailable(
            "NASA SMAP/MSL metadata is not downloaded. Expected labeled_anomalies.csv under backend/data/nasa."
        )

    def _find_split_dir(self, split: str) -> Path:
        candidates = (
            self.root / split,
            self.root / "data" / split,
            self.root / "data" / "data" / split,
        )
        for candidate in candidates:
            if candidate.is_dir():
                return candidate
        raise NASADataUnavailable(
            f"NASA SMAP/MSL {split} directory is missing. Download the benchmark into backend/data/nasa."
        )

    def status(self) -> dict[str, Any]:
        try:
            channels = self.channels()
        except NASADataUnavailable as exc:
            return {"status": "UNAVAILABLE", "reason": str(exc)}
        datasets = sorted({channel.dataset for channel in channels})
        return {
            "status": "AVAILABLE",
            "source": "NASA_SMAP_MSL_TELEMANOM",
            "data_type": "REAL_BENCHMARK_TELEMETRY",
            "channel_count": len(channels),
            "datasets": datasets,
            "subsystem_mapping": None,
            "unit": None,
            "labels_available": True,
            "warning": "NASA anonymized channels are not mapped to ASTRA-X power, thermal, communication or propulsion subsystems.",
        }

    def channels(self) -> list[NASAChannelSummary]:
        metadata = self._metadata()
        summaries = []
        for test_path in sorted(self.test_dir.glob("*.npy")):
            channel_id = test_path.stem
            row = metadata.get(channel_id)
            if row is None:
                continue
            dataset = str(row.get("spacecraft", "")).upper()
            if dataset not in {"SMAP", "MSL"}:
                continue
            train_path = self.train_dir / test_path.name
            if not train_path.is_file():
                continue
            train = self._load_array(train_path, channel_id)
            test = self._load_array(test_path, channel_id)
            sequences = self._label_sequences(row.get("anomaly_sequences", "[]"), channel_id, len(test))
            summaries.append(NASAChannelSummary(dataset, channel_id, len(train), len(test), sequences))
        if not summaries:
            raise NASADataUnavailable("No labeled NASA SMAP/MSL channels were found.")
        return summaries

    def get_channel(self, channel_id: str) -> dict[str, Any]:
        if not channel_id or channel_id != channel_id.strip():
            raise NASADataUnavailable("Invalid NASA channel identifier.")
        self._validate_channel_id(channel_id)
        train_path = self.train_dir / f"{channel_id}.npy"
        test_path = self.test_dir / f"{channel_id}.npy"
        if not train_path.is_file() or not test_path.is_file():
            raise NASADataUnavailable(f"NASA channel is unavailable: {channel_id}")
        row = self._metadata().get(channel_id)
        if row is None:
            raise NASADataUnavailable(f"NASA channel has no anomaly metadata: {channel_id}")
        dataset = str(row.get("spacecraft", "")).upper()
        test = self._load_array(test_path, channel_id)
        train = self._load_array(train_path, channel_id)
        labels = self.labels_for(channel_id)
        readings = []
        for index, value in enumerate(test[:, 0].tolist()):
            readings.append({
                "index": index,
                "timestamp": None,
                "source": f"NASA_{dataset}",
                "dataset": dataset,
                "channel_id": channel_id,
                "value": float(value),
                "unit": None,
                "is_real_telemetry": True,
                "anomaly_label": int(labels[index]) if index < len(labels) else None,
            })
        return {
            "dataset": dataset,
            "channel_id": channel_id,
            "source": f"NASA_{dataset}",
            "unit": None,
            "train_samples": len(train),
            "test_samples": len(test),
            "readings": readings,
            "subsystem_mapping": None,
            "timestamp_method": "NONE; original test array has no timestamps and readings use sequence indexes.",
            "warning": "External benchmark telemetry. No FDIR or recovery action may be triggered.",
        }

    def labels_for(self, channel_id: str) -> np.ndarray:
        row = self._metadata().get(channel_id)
        if row is None:
            raise NASADataUnavailable(f"NASA channel has no anomaly metadata: {channel_id}")
        test_path = self.test_dir / f"{channel_id}.npy"
        test = self._load_array(test_path, channel_id)
        sequences = self._label_sequences(row.get("anomaly_sequences", "[]"), channel_id, len(test))
        labels = np.zeros(len(test), dtype=np.int8)
        for start, end in sequences:
            labels[start : end + 1] = 1
        return labels

    def _metadata(self) -> dict[str, dict[str, str]]:
        with self.metadata_path.open(newline="", encoding="utf-8-sig") as file:
            return {row["chan_id"]: row for row in csv.DictReader(file)}

    def _validate_channel_id(self, channel_id: str) -> None:
        if "/" in channel_id or "\\" in channel_id or channel_id in {".", ".."}:
            raise NASADataUnavailable("Invalid NASA channel identifier.")

    def _load_array(self, path: Path, channel_id: str) -> np.ndarray:
        try:
            values = np.load(path, allow_pickle=False)
        except (OSError, ValueError) as exc:
            raise NASADataUnavailable(f"Unable to load NASA channel {channel_id}: {path.name}") from exc
        if values.ndim == 1:
            values = values[:, None]
        if values.ndim != 2 or not np.isfinite(values).all():
            raise NASADataUnavailable(f"Malformed numeric NASA channel: {channel_id}")
        return values

    def _label_sequences(self, raw: str, channel_id: str, length: int) -> tuple[tuple[int, int], ...]:
        try:
            sequences = json.loads(raw)
        except json.JSONDecodeError:
            try:
                sequences = ast.literal_eval(raw)
            except (ValueError, SyntaxError) as exc:
                raise NASADataUnavailable(f"Malformed anomaly metadata for channel {channel_id}") from exc
        parsed = []
        for sequence in sequences:
            if not isinstance(sequence, (list, tuple)) or len(sequence) != 2:
                raise NASADataUnavailable(f"Malformed anomaly range for channel {channel_id}")
            start, end = int(sequence[0]), int(sequence[1])
            if start < 0 or end < start or end >= length:
                raise NASADataUnavailable(f"Anomaly range out of bounds for channel {channel_id}")
            parsed.append((start, end))
        return tuple(parsed)


def load_nasa_status(root: str | Path | None = None) -> dict[str, Any]:
    try:
        return NASALoader(root).status()
    except NASADataUnavailable as exc:
        return {"status": "UNAVAILABLE", "reason": str(exc)}
