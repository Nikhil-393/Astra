from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import Field, field_validator, model_validator

from app.domain.enums import ProfileStatus, SourcePolicy, Subsystem
from app.schemas.common import APIModel
from app.schemas.simulator import FaultInjection, OperatingProfile
from app.services.recovery_policy import RECOVERY_ACTIONS


class SpacecraftCreate(APIModel):
    name: str = Field(min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=4000)

    @field_validator("name")
    @classmethod
    def name_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("name cannot be blank.")
        return value.strip()


class SpacecraftUpdate(APIModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=4000)

    @model_validator(mode="after")
    def require_update(self) -> "SpacecraftUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided.")
        if "name" in self.model_fields_set and (self.name is None or not self.name.strip()):
            raise ValueError("name cannot be null or blank.")
        return self


class SpacecraftRead(APIModel):
    id: UUID
    name: str
    description: str | None
    status: str
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None


class MetricDefinition(APIModel):
    subsystem: Subsystem
    metric_key: str = Field(min_length=1, max_length=100)
    unit: str = Field(min_length=1, max_length=48)
    description: str | None = Field(default=None, max_length=500)

    @field_validator("metric_key", "unit")
    @classmethod
    def trim_required_strings(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Value cannot be blank.")
        return value.strip()


class SyntheticLimit(APIModel):
    metric_key: str = Field(min_length=1, max_length=100)
    unit: str = Field(min_length=1, max_length=48)
    lower_bound: float | None = None
    upper_bound: float | None = None
    rule_id: str = Field(min_length=1, max_length=96)
    provenance: str = Field(min_length=1, max_length=500)
    enabled: bool

    @field_validator("metric_key", "unit", "rule_id", "provenance")
    @classmethod
    def trim_required_values(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Value cannot be blank.")
        return value.strip()

    @field_validator("lower_bound", "upper_bound")
    @classmethod
    def finite_bound(cls, value: float | None) -> float | None:
        if value is not None and not (-float("inf") < value < float("inf")):
            raise ValueError("Bounds must be finite.")
        return value

    @model_validator(mode="after")
    def bounds_order(self) -> "SyntheticLimit":
        if self.lower_bound is not None and self.upper_bound is not None and self.lower_bound > self.upper_bound:
            raise ValueError("lower_bound must be less than or equal to upper_bound.")
        return self


class FdirPolicy(APIModel):
    autonomous_simulation_enabled: bool
    approval_required: bool
    permitted_action_ids: list[str]
    confidence_policy_ref: str = Field(min_length=1, max_length=128)
    rate_limit_policy_ref: str = Field(min_length=1, max_length=128)
    operating_mode: Literal["MONITOR_ONLY", "HUMAN_APPROVED", "AUTONOMOUS_SIMULATED"] | None = None
    minimum_diagnosis_confidence: float = Field(default=0.8, ge=0, le=1, allow_inf_nan=False)
    diagnosis_ambiguity_margin: float = Field(default=0.1, ge=0, le=1, allow_inf_nan=False)
    cooldown_steps: int = Field(default=5, ge=0, le=10000)
    max_evidence_age_steps: int = Field(default=5, ge=0, le=10000)
    execution_timeout_seconds: int = Field(default=30, ge=1, le=3600)
    verification_window_steps: int = Field(default=3, ge=2, le=1000)
    approval_timeout_seconds: int = Field(default=300, ge=1, le=86400)

    @model_validator(mode="after")
    def validate_mode(self) -> "FdirPolicy":
        derived_mode = (
            "AUTONOMOUS_SIMULATED"
            if self.autonomous_simulation_enabled and not self.approval_required
            else "HUMAN_APPROVED"
            if self.approval_required and not self.autonomous_simulation_enabled
            else "MONITOR_ONLY"
            if not self.approval_required and not self.autonomous_simulation_enabled
            else None
        )
        if derived_mode is None:
            raise ValueError("Autonomous simulation and mandatory approval cannot both be enabled.")
        if self.operating_mode is not None and self.operating_mode != derived_mode:
            raise ValueError("operating_mode must agree with the approval and autonomous policy flags.")
        self.operating_mode = derived_mode
        if len(set(self.permitted_action_ids)) != len(self.permitted_action_ids):
            raise ValueError("permitted_action_ids must be unique.")
        unknown_actions = set(self.permitted_action_ids) - RECOVERY_ACTIONS.keys()
        if unknown_actions:
            raise ValueError(f"Unknown recovery action IDs: {', '.join(sorted(unknown_actions))}.")
        return self


class SimulationProfileFields(APIModel):
    source_policy: SourcePolicy
    metric_definitions: list[MetricDefinition]
    synthetic_limits: list[SyntheticLimit]
    detector_policy: dict[str, Any]
    fdir_policy: FdirPolicy

    @model_validator(mode="after")
    def validate_profile_consistency(self) -> "SimulationProfileFields":
        definitions: dict[tuple[Subsystem, str], str] = {}
        for definition in self.metric_definitions:
            key = (definition.subsystem, definition.metric_key)
            if key in definitions:
                raise ValueError(f"Duplicate metric definition: {definition.metric_key}.")
            definitions[key] = definition.unit

        limit_keys: set[str] = set()
        for limit in self.synthetic_limits:
            if limit.metric_key in limit_keys:
                raise ValueError(f"Duplicate synthetic limit: {limit.metric_key}.")
            limit_keys.add(limit.metric_key)
            matching_units = {
                unit for (subsystem, metric_key), unit in definitions.items()
                if metric_key == limit.metric_key
            }
            if matching_units and limit.unit not in matching_units:
                raise ValueError(f"Synthetic limit unit does not match metric definition: {limit.metric_key}.")
        return self


class ProfileCreate(SimulationProfileFields):
    pass


class ProfileUpdate(APIModel):
    source_policy: SourcePolicy | None = None
    metric_definitions: list[MetricDefinition] | None = None
    synthetic_limits: list[SyntheticLimit] | None = None
    detector_policy: dict[str, Any] | None = None
    fdir_policy: FdirPolicy | None = None

    @model_validator(mode="after")
    def require_update(self) -> "ProfileUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided.")
        if any(getattr(self, field) is None for field in self.model_fields_set):
            raise ValueError("Profile fields cannot be null.")
        return self


class SimulationProfileRead(APIModel):
    id: UUID
    spacecraft_id: UUID
    revision: int
    status: ProfileStatus
    source_policy: SourcePolicy
    metric_definitions: list[MetricDefinition]
    synthetic_limits: list[SyntheticLimit]
    detector_policy: dict[str, Any]
    fdir_policy: FdirPolicy
    created_at: datetime
    created_by: UUID | None
    activated_at: datetime | None


class StepPolicy(APIModel):
    mode: str = Field(min_length=1, max_length=32)
    interval_seconds: float = Field(gt=0, allow_inf_nan=False)
    max_steps: int = Field(gt=0)


class ScenarioCreate(APIModel):
    name: str = Field(min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=4000)
    profile_revision_id: UUID
    seed: int | str
    step_policy: StepPolicy
    operating_profile: OperatingProfile = Field(default_factory=OperatingProfile)
    faults: list[FaultInjection] = Field(default_factory=list, max_length=20)

    @field_validator("name")
    @classmethod
    def scenario_name_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("name cannot be blank.")
        return value.strip()

    @field_validator("seed", mode="before")
    @classmethod
    def seed_is_int_or_string(cls, value):
        if type(value) not in (int, str):
            raise ValueError("seed must be an integer or string.")
        return value


class ScenarioRead(APIModel):
    id: UUID
    spacecraft_id: UUID
    name: str
    description: str | None
    profile_revision_id: UUID
    seed: int | str
    step_policy: StepPolicy
    operating_profile: OperatingProfile
    faults: list[FaultInjection]
    status: str
    created_at: datetime


class RunRead(APIModel):
    id: UUID
    scenario_id: UUID
    spacecraft_id: UUID
    profile_revision_id: UUID
    status: str
    seed: int | str = Field(validation_alias="seed_snapshot")
    started_at: datetime | None
    ended_at: datetime | None
    simulated_at: datetime | None
    step_index: int
    terminal_reason: str | None
    created_at: datetime
    updated_at: datetime


class RunCreateResponse(APIModel):
    run_id: UUID
    status: str
    request_id: UUID


class StopRunRequest(APIModel):
    reason: str | None = Field(default=None, max_length=1000)
