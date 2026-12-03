import csv

import numpy as np
import pytest

from app.telemetry.nasa_loader import NASALoader, NASADataUnavailable


def write_nasa_layout(root):
    root.mkdir()
    (root / "train").mkdir()
    (root / "test").mkdir()
    np.save(root / "train" / "P-1.npy", np.array([[0.1], [0.2], [0.3]], dtype=np.float64))
    np.save(root / "test" / "P-1.npy", np.array([[0.2], [0.9], [0.3]], dtype=np.float64))
    with (root / "labeled_anomalies.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=["chan_id", "spacecraft", "anomaly_sequences", "class", "num_values"])
        writer.writeheader()
        writer.writerow({"chan_id": "P-1", "spacecraft": "SMAP", "anomaly_sequences": "[[1, 1]]", "class": "point", "num_values": 3})


def test_nasa_loader_loads_valid_channel(tmp_path):
    root = tmp_path / "nasa"
    write_nasa_layout(root)

    loader = NASALoader(root)
    channel = loader.get_channel("P-1")

    assert channel["dataset"] == "SMAP"
    assert channel["channel_id"] == "P-1"
    assert channel["unit"] is None
    assert channel["subsystem_mapping"] is None
    assert [reading["anomaly_label"] for reading in channel["readings"]] == [0, 1, 0]


def test_nasa_loader_missing_file_is_controlled(tmp_path):
    with pytest.raises(NASADataUnavailable, match="metadata"):
        NASALoader(tmp_path / "missing")


def test_nasa_loader_rejects_malformed_channel(tmp_path):
    root = tmp_path / "nasa"
    write_nasa_layout(root)
    np.save(root / "test" / "P-1.npy", np.array([[np.nan], [0.2]], dtype=np.float64))

    with pytest.raises(NASADataUnavailable, match="Malformed numeric"):
        NASALoader(root).get_channel("P-1")
