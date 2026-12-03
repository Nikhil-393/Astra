from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import Field, field_validator

from app.domain.enums import ActionStatus, PlanStatus, Subsystem
from app.schemas.common import APIModel


class RecoveryPlanCreate(APIModel):
    anomaly_id: UUID | None = None
    diagnosis_id: UUID | None = None


class RecoveryPlanDecision(APIModel):
    comment: str | None = Field(default=None, max_length=1000)


class RecoveryPlanRejection(APIModel):
    reason: str = Field(min_length=1, max_length=1000)


class RecoveryPlanCancellation(APIModel):
    reason: str | None = Field(default=None, max_length=1000)


class SafetyCheck(APIModel):
    check_id: str
    result: str
    reason: str
    evaluated_at: datetime


class RecoveryPlanRead(APIModel):
    id: UUID
    spacecraft_id: UUID
    run_id: UUID
    anomaly_id: UUID | None
    diagnosis_id: UUID | None
    status: PlanStatus
    action_catalog_revision: str
    rationale: str
    evidence_reading_ids: list[UUID]
    safety_checks: list[dict]
    proposed_at: datetime
    expires_at: datetime | None
    created_by: UUID | None
    approved_by: UUID | None
    approval_at: datetime | None
    rejection_reason: str | None
    fault_assessment: dict = Field(default_factory=dict)
    recommendations: list[dict] = Field(default_factory=list)
    operating_mode: str
    actions: list["RecoveryActionRead"] = Field(default_factory=list)


class RecoveryActionRead(APIModel):
    id: UUID
    plan_id: UUID
    action_id: str
    target_subsystem: Subsystem
    parameters: dict
    status: ActionStatus
    started_at: datetime | None
    completed_at: datetime | None
    simulated_effect: dict | None
    verification_result: dict | None
    error_code: str | None


class AuditEventRead(APIModel):
    id: UUID
    actor_type: str
    actor_user_id: UUID | None
    action: str
    entity_type: str
    entity_id: UUID
    spacecraft_id: UUID | None
    run_id: UUID | None
    correlation_id: UUID
    request_id: UUID | None
    outcome: str
    reason: str | None
    details: dict
    occurred_at: datetime
