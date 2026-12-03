from enum import StrEnum
from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import Field, field_validator, model_validator

from app.domain.enums import Subsystem
from app.schemas.common import APIModel


class FaultType(StrEnum):
    GRADUAL_DEGRADATION = "GRADUAL_DEGRADATION"
    SUDDEN_VALUE_CHANGE = "SUDDEN_VALUE_CHANGE"
    SENSOR_DRIFT = "SENSOR_DRIFT"
    SENSOR_SPIKE = "SENSOR_SPIKE"
    STUCK_SENSOR = "STUCK_SENSOR"
    MISSING_TELEMETRY = "MISSING_TELEMETRY"
    COMMUNICATION_PACKET_LOSS = "COMMUNICATION_PACKET_LOSS"


class FaultSeverity(StrEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class ExpectedDetection(APIModel):
    expected_detected: bool
    detection_window_steps: int | None = Field(default=None, ge=0)
    expected_detector: str | None = Field(default=None, min_length=1, max_length=96)
    rationale: str | None = Field(default=None, max_length=500)


class FaultInjection(APIModel):
    fault_id: str = Field(min_length=1, max_length=96)
    subsystem: Subsystem
    metric_key: str = Field(min_length=1, max_length=100)
    fault_type: FaultType
    severity: FaultSeverity
    injection_step: int = Field(ge=0)
    parameters: dict[str, Any] = Field(default_factory=dict)
    expected_detection: ExpectedDetection
    ground_truth_labels: list[str] = Field(min_length=1, max_length=20)

    @field_validator("fault_id", "metric_key")
    @classmethod
    def trim_required(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Value cannot be blank.")
        return value.strip()

    @field_validator("ground_truth_labels")
    @classmethod
    def labels_are_nonblank(cls, values: list[str]) -> list[str]:
        labels = [label.strip() for label in values]
        if any(not label for label in labels) or len(set(labels)) != len(labels):
            raise ValueError("Ground-truth labels must be nonblank and unique.")
        return labels

    @model_validator(mode="after")
    def parameters_match_fault(self) -> "FaultInjection":
        required: dict[FaultType, set[str]] = {
            FaultType.GRADUAL_DEGRADATION: {"rate_per_step"},
            FaultType.SUDDEN_VALUE_CHANGE: {"delta"},
            FaultType.SENSOR_DRIFT: {"drift_per_step"},
            FaultType.SENSOR_SPIKE: {"delta"},
            FaultType.STUCK_SENSOR: set(),
            FaultType.MISSING_TELEMETRY: set(),
            FaultType.COMMUNICATION_PACKET_LOSS: {"loss_fraction"},
        }
        missing = required[self.fault_type] - self.parameters.keys()
        if missing:
            raise ValueError(f"Missing fault parameter(s): {', '.join(sorted(missing))}.")
        allowed = {
            FaultType.GRADUAL_DEGRADATION: {"rate_per_step"},
            FaultType.SUDDEN_VALUE_CHANGE: {"delta"},
            FaultType.SENSOR_DRIFT: {"drift_per_step"},
            FaultType.SENSOR_SPIKE: {"delta"},
            FaultType.STUCK_SENSOR: {"stuck_value"},
            FaultType.MISSING_TELEMETRY: set(),
            FaultType.COMMUNICATION_PACKET_LOSS: {"loss_fraction"},
        }
        unknown = self.parameters.keys() - allowed[self.fault_type]
        if unknown:
            raise ValueError(f"Unsupported parameter(s) for {self.fault_type}: {', '.join(sorted(unknown))}.")
        for key in ("rate_per_step", "delta", "drift_per_step", "loss_fraction", "stuck_value"):
            if key in self.parameters and (
                isinstance(self.parameters[key], bool)
                or not isinstance(self.parameters[key], (int, float))
                or not float("-inf") < float(self.parameters[key]) < float("inf")
            ):
                raise ValueError(f"{key} must be a finite number.")
        if "rate_per_step" in self.parameters and not 0 < self.parameters["rate_per_step"] <= 1:
            raise ValueError("rate_per_step must be greater than 0 and no greater than 1.")
        if "loss_fraction" in self.parameters and not 0 <= self.parameters["loss_fraction"] <= 1:
            raise ValueError("loss_fraction must be between 0 and 1.")
        if self.fault_type is FaultType.COMMUNICATION_PACKET_LOSS:
            if self.subsystem is not Subsystem.COMMUNICATION:
                raise ValueError("Packet loss can only target COMMUNICATION.")
            if self.metric_key != "packet_delivery_ratio":
                raise ValueError("Packet loss must target packet_delivery_ratio.")
        return self


class OperatingProfile(APIModel):
    noise_scale: float = Field(default=1.0, ge=0, le=5, allow_inf_nan=False)
    electrical_load: float = Field(default=1.0, gt=0, le=3, allow_inf_nan=False)
    solar_scale: float = Field(default=1.0, ge=0, le=2, allow_inf_nan=False)
    thermal_load: float = Field(default=1.0, gt=0, le=3, allow_inf_nan=False)
    thermal_bias_c: float = Field(default=0.0, ge=-50, le=50, allow_inf_nan=False)
    communication_link_quality: float = Field(default=1.0, gt=0, le=1, allow_inf_nan=False)
    propulsion_activity: float = Field(default=0.25, ge=0, le=1, allow_inf_nan=False)


class SimulationSpeedRequest(APIModel):
    speed_multiplier: float = Field(gt=0, le=50, allow_inf_nan=False)


class SimulationControlRead(APIModel):
    run_id: UUID
    status: str
    speed_multiplier: float
    step_index: int


class TelemetryGapRead(APIModel):
    id: UUID
    mission_id: UUID
    run_id: UUID
    spacecraft_id: UUID
    scenario_id: UUID
    subsystem: Subsystem
    metric_key: str
    unit: str
    observed_at: datetime
    received_at: datetime
    quality: str = "MISSING"
    sensor_validity: bool = False
    generator_revision: str


class ScenarioPreset(APIModel):
    preset_id: str
    name: str
    description: str
    faults: list[FaultInjection]
    operating_profile: OperatingProfile
