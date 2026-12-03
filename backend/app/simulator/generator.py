from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from app.domain.enums import DataQuality
from app.simulator import communication, power, propulsion, thermal
from app.simulator.signals import Signal

GENERATOR_REVISION = "astra-x-synthetic-telemetry-v1"
DEFAULT_OPERATING_PROFILE = {
    "noise_scale": 1.0,
    "electrical_load": 1.0,
    "solar_scale": 1.0,
    "thermal_load": 1.0,
    "thermal_bias_c": 0.0,
    "communication_link_quality": 1.0,
    "propulsion_activity": 0.25,
}
METRIC_CATALOG = {
    (subsystem, metric_key): signal.unit
    for subsystem, generate in {
        "POWER": power.generate,
        "THERMAL": thermal.generate,
        "COMMUNICATION": communication.generate,
        "PROPULSION": propulsion.generate,
    }.items()
    for metric_key, signal in generate(0, 0, 0, DEFAULT_OPERATING_PROFILE).items()
}


@dataclass(frozen=True)
class GeneratedReading:
    id: UUID
    mission_id: UUID
    subsystem: str
    metric_key: str
    value: float | None
    unit: str
    observed_at: datetime
    quality: str
    sensor_validity: bool


MODULES = {
    "POWER": power.generate,
    "THERMAL": thermal.generate,
    "COMMUNICATION": communication.generate,
    "PROPULSION": propulsion.generate,
}


def generate_step(
    *,
    mission_id: UUID,
    seed: int | str,
    step_index: int,
    interval_seconds: float,
    observed_at: datetime,
    metric_definitions: list[dict[str, Any]],
    operating_profile: dict[str, Any],
    faults: list[dict[str, Any]],
) -> list[GeneratedReading]:
    elapsed = step_index * interval_seconds
    signals: dict[tuple[str, str], Signal] = {}
    for subsystem, generate in MODULES.items():
        for key, signal in generate(step_index, elapsed, seed, operating_profile).items():
            signals[(subsystem, key)] = signal

    definitions = {(item["subsystem"], item["metric_key"]): item["unit"] for item in metric_definitions}
    for key, unit in definitions.items():
        expected_unit = METRIC_CATALOG.get(key)
        if expected_unit is None:
            raise ValueError(f"Unsupported synthetic metric: {key[0]}.{key[1]}.")
        if unit != expected_unit:
            raise ValueError(f"Metric unit mismatch for {key[0]}.{key[1]}: expected {expected_unit}.")
    readings = []
    for (subsystem, metric_key), unit in definitions.items():
        signal = signals.get((subsystem, metric_key))
        if signal is None:
            continue
        value = signal.value
        quality = DataQuality.VALID.value
        valid = True
        for fault in faults:
            if (
                step_index < fault["injection_step"]
                or fault["subsystem"] != subsystem
                or fault["metric_key"] != metric_key
            ):
                continue
            if value is None:
                continue
            value, fault_quality, fault_validity = _apply_fault(
                fault=fault,
                value=value,
                step_index=step_index,
                seed=seed,
                interval_seconds=interval_seconds,
                operating_profile=operating_profile,
            )
            if fault_quality == DataQuality.MISSING.value:
                quality, valid = DataQuality.MISSING.value, False
            elif fault_quality == DataQuality.SUSPECT.value and quality != DataQuality.MISSING.value:
                quality, valid = DataQuality.SUSPECT.value, False
            else:
                valid = valid and fault_validity
        readings.append(
            GeneratedReading(
                id=uuid4(),
                mission_id=mission_id,
                subsystem=subsystem,
                metric_key=metric_key,
                value=value,
                unit=unit,
                observed_at=observed_at,
                quality=quality,
                sensor_validity=valid,
            )
        )
    return readings


def _apply_fault(
    *,
    fault: dict[str, Any],
    value: float,
    step_index: int,
    seed: int | str,
    interval_seconds: float,
    operating_profile: dict[str, Any],
) -> tuple[float | None, str, bool]:
    fault_type = fault["fault_type"]
    parameters = fault["parameters"]
    elapsed = step_index - fault["injection_step"]
    if fault_type == "GRADUAL_DEGRADATION":
        reduction = min(0.95, parameters["rate_per_step"] * (elapsed + 1))
        value -= abs(value) * reduction
        return value, DataQuality.VALID.value, True
    if fault_type == "SUDDEN_VALUE_CHANGE":
        return value + parameters["delta"], DataQuality.VALID.value, True
    if fault_type == "SENSOR_DRIFT":
        return value + parameters["drift_per_step"] * (elapsed + 1), DataQuality.SUSPECT.value, False
    if fault_type == "SENSOR_SPIKE" and elapsed == 0:
        return value + parameters["delta"], DataQuality.SUSPECT.value, False
    if fault_type == "STUCK_SENSOR":
        stuck_value = parameters.get("stuck_value")
        if stuck_value is None:
            previous_step = max(0, fault["injection_step"] - 1)
            module = MODULES[fault["subsystem"]]
            prior = module(
                previous_step,
                previous_step * interval_seconds,
                seed,
                operating_profile,
            )[fault["metric_key"]]
            stuck_value = prior.value
        return stuck_value, DataQuality.SUSPECT.value, False
    if fault_type == "MISSING_TELEMETRY":
        return None, DataQuality.MISSING.value, False
    if fault_type == "COMMUNICATION_PACKET_LOSS":
        return value * (1.0 - parameters["loss_fraction"]), DataQuality.VALID.value, True
    return value, DataQuality.VALID.value, True
