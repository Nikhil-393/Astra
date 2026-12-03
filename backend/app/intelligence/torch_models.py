from __future__ import annotations

from collections import defaultdict
from typing import Any, Sequence

import numpy as np
import torch
from sklearn.preprocessing import StandardScaler
from torch import nn
from torch.utils.data import DataLoader, TensorDataset

from app.intelligence.data import WindowSample
from app.intelligence.evaluation import binary_metrics, prediction_lead_time

WINDOW_SIZE = 8
HIDDEN_SIZE = 32


class LSTMAutoencoder(nn.Module):
    def __init__(self, feature_count: int, hidden_size: int = HIDDEN_SIZE):
        super().__init__()
        self.encoder = nn.LSTM(feature_count, hidden_size, batch_first=True)
        self.decoder = nn.LSTM(hidden_size, hidden_size, batch_first=True)
        self.output = nn.Linear(hidden_size, feature_count)

    def forward(self, sequence):
        _, (hidden, _) = self.encoder(sequence)
        repeated = hidden[-1].unsqueeze(1).expand(-1, sequence.size(1), -1)
        decoded, _ = self.decoder(repeated)
        return self.output(decoded)


class LSTMRiskClassifier(nn.Module):
    def __init__(self, feature_count: int, hidden_size: int = HIDDEN_SIZE):
        super().__init__()
        self.lstm = nn.LSTM(feature_count, hidden_size, batch_first=True)
        self.output = nn.Linear(hidden_size, 1)

    def forward(self, sequence):
        encoded, _ = self.lstm(sequence)
        return self.output(encoded[:, -1, :]).squeeze(-1)


def train_lstm_autoencoder(
    train_samples: Sequence[WindowSample],
    validation_samples: Sequence[WindowSample],
    test_samples: Sequence[WindowSample],
    *,
    feature_names: Sequence[str],
    random_state: int,
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    torch.manual_seed(random_state)
    train_sequences, train_labels, _ = _sequences(train_samples, feature_names, "anomaly")
    validation_sequences, validation_labels, aligned_validation = _sequences(validation_samples, feature_names, "anomaly")
    test_sequences, test_labels, aligned_test = _sequences(test_samples, feature_names, "anomaly")
    nominal_train = train_sequences[train_labels == 0]
    if len(nominal_train) < 10:
        return None
    if not len(test_sequences) or not len(validation_sequences):
        return None

    imputer_values = _finite_medians(nominal_train)
    train_filled = np.nan_to_num(nominal_train, nan=imputer_values)
    scaler = StandardScaler().fit(train_filled.reshape(-1, train_filled.shape[-1]))
    x_train = _scale(train_filled, scaler)
    x_validation = _scale(_fill(validation_sequences, imputer_values), scaler)
    x_test = _scale(_fill(test_sequences, imputer_values), scaler)
    model = LSTMAutoencoder(len(feature_names))
    _fit_torch(model, x_train, None, random_state)
    train_errors = _reconstruction_errors(model, x_train)
    threshold = float(np.quantile(train_errors, 0.95))
    predictions = (_reconstruction_errors(model, x_test) >= threshold).astype(int)
    validation_predictions = (_reconstruction_errors(model, x_validation) >= threshold).astype(int)
    metrics = binary_metrics(
        test_labels.tolist(),
        predictions.tolist(),
        samples=aligned_test,
    )
    metrics["validation"] = binary_metrics(
        validation_labels.tolist(),
        validation_predictions.tolist(),
        samples=aligned_validation,
    )
    metrics["algorithm"] = "LSTM_AUTOENCODER"
    metrics["score_semantics"] = "mean_squared_sequence_reconstruction_error; threshold=training_nominal_95th_percentile"
    metrics["sequence_window_steps"] = WINDOW_SIZE
    metrics["threshold"] = threshold
    payload = {
        "state_dict": _state_dict_numpy(model),
        "imputer_values": imputer_values.tolist(),
        "scale_mean": scaler.mean_.tolist(),
        "scale_scale": scaler.scale_.tolist(),
        "threshold": threshold,
        "window_size": WINDOW_SIZE,
        "hidden_size": HIDDEN_SIZE,
        "input_size": len(feature_names),
    }
    return payload, metrics


def train_lstm_risk(
    train_samples: Sequence[WindowSample],
    validation_samples: Sequence[WindowSample],
    test_samples: Sequence[WindowSample],
    *,
    feature_names: Sequence[str],
    random_state: int,
    horizon_steps: int,
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    torch.manual_seed(random_state)
    train_sequences, train_labels, _ = _sequences(train_samples, feature_names, "future")
    validation_sequences, validation_labels, aligned_validation = _sequences(validation_samples, feature_names, "future")
    test_sequences, test_labels, aligned_test = _sequences(test_samples, feature_names, "future")
    if len(np.unique(train_labels)) < 2:
        return None
    if not len(test_sequences) or not len(validation_sequences):
        return None

    medians = _finite_medians(train_sequences)
    train_filled = _fill(train_sequences, medians)
    scaler = StandardScaler().fit(train_filled.reshape(-1, train_filled.shape[-1]))
    x_train = _scale(train_filled, scaler)
    x_validation = _scale(_fill(validation_sequences, medians), scaler)
    x_test = _scale(_fill(test_sequences, medians), scaler)
    model = LSTMRiskClassifier(len(feature_names))
    _fit_torch(model, x_train, train_labels, random_state)
    probabilities = _risk_probabilities(model, x_test)
    validation_probabilities = _risk_probabilities(model, x_validation)
    predictions = (probabilities >= 0.5).astype(int)
    validation_predictions = (validation_probabilities >= 0.5).astype(int)
    metrics = binary_metrics(test_labels.tolist(), predictions.tolist(), samples=aligned_test)
    metrics["validation"] = binary_metrics(
        validation_labels.tolist(), validation_predictions.tolist(), samples=aligned_validation
    )
    metrics["prediction_lead_time_steps"] = prediction_lead_time(aligned_test, predictions.tolist())
    metrics["brier_score"] = float(np.mean((probabilities - test_labels) ** 2))
    metrics["algorithm"] = "LSTM_RISK_CLASSIFIER"
    metrics["target"] = f"subsystem_fault_within_next_{horizon_steps}_steps"
    metrics["sequence_window_steps"] = WINDOW_SIZE
    payload = {
        "state_dict": _state_dict_numpy(model),
        "imputer_values": medians.tolist(),
        "scale_mean": scaler.mean_.tolist(),
        "scale_scale": scaler.scale_.tolist(),
        "window_size": WINDOW_SIZE,
        "hidden_size": HIDDEN_SIZE,
        "input_size": len(feature_names),
        "horizon_steps": horizon_steps,
    }
    return payload, metrics


def load_lstm_model(payload: dict[str, Any], *, task: str):
    model_class = LSTMAutoencoder if task == "ANOMALY_DETECTION" else LSTMRiskClassifier
    model = model_class(payload["input_size"], payload["hidden_size"])
    state = {
        name: torch.as_tensor(value)
        for name, value in payload["state_dict"].items()
    }
    model.load_state_dict(state)
    model.eval()
    return model


def sequence_for_inference(
    samples: Sequence[WindowSample],
    *,
    feature_names: Sequence[str],
    payload: dict[str, Any],
) -> np.ndarray:
    selected = list(samples[-payload["window_size"] :])
    if len(selected) != payload["window_size"]:
        raise ValueError("Insufficient sequence history for the selected LSTM model.")
    if any(right.step_index != left.step_index + 1 for left, right in zip(selected, selected[1:])):
        raise ValueError("LSTM inference requires a contiguous telemetry sequence.")
    matrix = _feature_matrix(selected, feature_names)
    matrix = _fill(matrix[:, None, :], np.asarray(payload["imputer_values"]))[:, 0, :]
    scale = np.asarray(payload["scale_scale"])
    scale[scale == 0] = 1.0
    return ((matrix - np.asarray(payload["scale_mean"])) / scale)[None, :, :]


def _sequences(samples: Sequence[WindowSample], feature_names: Sequence[str], label_kind: str):
    grouped: dict[str, list[WindowSample]] = defaultdict(list)
    for sample in samples:
        grouped[str(sample.run_id)].append(sample)
    sequences = []
    labels = []
    endpoints = []
    for rows in grouped.values():
        rows.sort(key=lambda item: item.step_index)
        for end in range(WINDOW_SIZE - 1, len(rows)):
            window = rows[end - WINDOW_SIZE + 1 : end + 1]
            if any(right.step_index != left.step_index + 1 for left, right in zip(window, window[1:])):
                continue
            target = window[-1].anomaly_label if label_kind == "anomaly" else window[-1].future_fault_label
            if target is None:
                continue
            sequences.append(_feature_matrix(window, feature_names))
            labels.append(int(target))
            endpoints.append(window[-1])
    if not sequences:
        return np.empty((0, WINDOW_SIZE, len(feature_names))), np.empty(0, dtype=np.int64), []
    return np.asarray(sequences), np.asarray(labels, dtype=np.int64), endpoints


def _feature_matrix(samples: Sequence[WindowSample], feature_names: Sequence[str]) -> np.ndarray:
    columns = {name: index for index, name in enumerate(feature_names)}
    matrix = np.full((len(samples), len(feature_names)), np.nan, dtype=np.float64)
    for row_index, sample in enumerate(samples):
        for name, value in zip(sample.feature_names, sample.features, strict=True):
            if name in columns:
                matrix[row_index, columns[name]] = value
    return matrix


def _finite_medians(sequences: np.ndarray) -> np.ndarray:
    flat = sequences.reshape(-1, sequences.shape[-1])
    medians = np.nanmedian(flat, axis=0)
    return np.where(np.isfinite(medians), medians, 0.0)


def _fill(sequences: np.ndarray, medians: np.ndarray) -> np.ndarray:
    return np.where(np.isfinite(sequences), sequences, medians.reshape(1, 1, -1))


def _scale(sequences: np.ndarray, scaler: StandardScaler) -> np.ndarray:
    shape = sequences.shape
    return scaler.transform(sequences.reshape(-1, shape[-1])).reshape(shape)


def _fit_torch(model: nn.Module, x_train: np.ndarray, y_train: np.ndarray | None, seed: int) -> None:
    generator = torch.Generator().manual_seed(seed)
    x = torch.tensor(x_train, dtype=torch.float32)
    if y_train is None:
        dataset = TensorDataset(x)
        criterion = nn.MSELoss()
    else:
        y = torch.tensor(y_train, dtype=torch.float32)
        dataset = TensorDataset(x, y)
        criterion = nn.BCEWithLogitsLoss()
    loader = DataLoader(dataset, batch_size=32, shuffle=True, generator=generator)
    optimizer = torch.optim.Adam(model.parameters(), lr=0.001)
    model.train()
    for _ in range(12):
        for batch in loader:
            optimizer.zero_grad()
            if y_train is None:
                prediction = model(batch[0])
                loss = criterion(prediction, batch[0])
            else:
                prediction = model(batch[0])
                loss = criterion(prediction, batch[1])
            loss.backward()
            optimizer.step()


def _reconstruction_errors(model: nn.Module, sequences: np.ndarray) -> np.ndarray:
    model.eval()
    with torch.no_grad():
        tensor = torch.tensor(sequences, dtype=torch.float32)
        return torch.mean((model(tensor) - tensor) ** 2, dim=(1, 2)).cpu().numpy()


def _risk_probabilities(model: nn.Module, sequences: np.ndarray) -> np.ndarray:
    model.eval()
    with torch.no_grad():
        tensor = torch.tensor(sequences, dtype=torch.float32)
        return torch.sigmoid(model(tensor)).cpu().numpy()


def _state_dict_numpy(model: nn.Module) -> dict[str, list]:
    return {
        name: tensor.detach().cpu().numpy().tolist()
        for name, tensor in model.state_dict().items()
    }
