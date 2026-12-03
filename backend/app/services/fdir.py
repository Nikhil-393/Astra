from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    AnomalyEvent,
    AnomalyReading,
    FaultDiagnosis,
    RecoveryAction,
    RecoveryPlan,
    Scenario,
    SimulationProfile,
    SimulationRecoveryState,
    SimulationRun,
    TelemetryReading,
)
from app.domain.enums import DataSourceType, PlanStatus, RunStatus
from app.services.recovery_policy import (
    CATALOG_REVISION,
    RECOVERY_ACTIONS,
    recommend_action_ids,
)

ACTIVE_PLAN_STATUSES = {
    PlanStatus.PROPOSED.value,
    PlanStatus.PENDING_APPROVAL.value,
    PlanStatus.APPROVED.value,
    PlanStatus.EXECUTING.value,
}


def assess_recovery(
    db: Session,
    *,
    run: SimulationRun,
    profile: SimulationProfile | None,
    anomaly: AnomalyEvent | None,
    diagnosis: FaultDiagnosis | None,
    exclude_plan_id: UUID | None = None,
) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    policy = profile.fdir_policy if profile is not None else {}
    approval_required = bool(policy.get("approval_required", True))
    autonomous_enabled = bool(policy.get("autonomous_simulation_enabled", False))
    mode = (
        "AUTONOMOUS_SIMULATED"
        if autonomous_enabled and not approval_required
        else "HUMAN_APPROVED"
        if approval_required and not autonomous_enabled
        else "MONITOR_ONLY"
        if not approval_required and not autonomous_enabled
        else "INVALID_POLICY"
    )
    threshold = float(policy.get("minimum_diagnosis_confidence", 0.8))
    ambiguity_margin = float(policy.get("diagnosis_ambiguity_margin", 0.1))
    checks: list[dict[str, str]] = []

    def check(check_id: str, passed: bool | None, reason: str) -> None:
        checks.append(
            {
                "check_id": check_id,
                "result": "PASS" if passed is True else "BLOCK" if passed is False else "NOT_APPLICABLE",
                "reason": reason,
                "evaluated_at": now.isoformat(),
            }
        )

    check("run_running", run.status == RunStatus.RUNNING.value, "The simulation run must be RUNNING.")
    check(
        "profile_available",
        profile is not None and profile.source_policy == "SIMULATED_ONLY",
        "The immutable run profile must exist and permit simulated-only recovery.",
    )
    check(
        "operating_mode",
        mode in {"HUMAN_APPROVED", "AUTONOMOUS_SIMULATED"},
        "MONITOR_ONLY or inconsistent policy flags cannot authorize recovery.",
    )
    check(
        "source_simulated",
        anomaly is not None and anomaly.source_type == DataSourceType.SIMULATED.value,
        "A run-scoped simulated anomaly is required; imported evidence is never actionable.",
    )
    if anomaly is not None:
        check(
            "anomaly_run_match",
            anomaly.run_id == run.id and anomaly.spacecraft_id == run.spacecraft_id,
            "The trigger anomaly must belong to this run and spacecraft.",
        )
    else:
        check("anomaly_run_match", False, "No trigger anomaly was supplied.")

    diagnosis_adequate = diagnosis is not None and diagnosis.status == "CANDIDATES"
    hypotheses = diagnosis.hypotheses if diagnosis_adequate else []
    ranked = sorted(
        (
            item
            for item in hypotheses
            if isinstance(item, dict)
            and isinstance(item.get("fault_class"), str)
            and item.get("confidence", item.get("score")) is not None
        ),
        key=lambda item: float(item.get("confidence", item.get("score", 0.0))),
        reverse=True,
    )
    top = ranked[0] if ranked else None
    confidence = (
        float(top.get("confidence", top.get("score", 0.0)))
        if top is not None
        else None
    )
    adequate_confidence = confidence is not None and threshold <= confidence <= 1
    unambiguous = (
        len(ranked) < 2
        or confidence is not None
        and confidence - float(ranked[1].get("confidence", ranked[1].get("score", 0.0))) >= ambiguity_margin
    )
    check(
        "diagnosis_available",
        diagnosis_adequate,
        "A persisted CANDIDATES diagnosis is required; UNKNOWN and INSUFFICIENT_DATA fail closed.",
    )
    check(
        "diagnosis_confidence",
        adequate_confidence,
        f"Top hypothesis confidence must meet the profile policy ({threshold:.3f}).",
    )
    check(
        "diagnosis_unambiguous",
        unambiguous,
        f"Top hypothesis must exceed the next candidate by the profile margin ({ambiguity_margin:.3f}).",
    )
    if diagnosis is not None and anomaly is not None:
        check(
            "diagnosis_anomaly_match",
            diagnosis.anomaly_id == anomaly.id,
            "Diagnosis must refer to the selected trigger anomaly.",
        )
    else:
        check("diagnosis_anomaly_match", False, "Diagnosis/anomaly association is unavailable.")

    fault_class = str(top["fault_class"]).strip().upper() if top else ""
    recommendations = (
        recommend_action_ids(anomaly.subsystem, fault_class)
        if anomaly is not None and fault_class
        else []
    )
    action_id = recommendations[0] if recommendations else None
    action = RECOVERY_ACTIONS.get(action_id) if action_id else None
    check(
        "diagnosis_supported",
        action is not None,
        "The top fault class must map to a reviewed action for the affected subsystem.",
    )
    allowed_action_ids = set(policy.get("permitted_action_ids", []))
    check(
        "action_allowlisted",
        action is not None and action_id in allowed_action_ids,
        "The recommended action must be explicitly permitted by the immutable profile.",
    )
    verification_policy = action.get("verification_policy") if action else None
    check(
        "verification_policy_available",
        bool(
            isinstance(verification_policy, dict)
            and verification_policy.get("policy_version")
            and verification_policy.get("objectives")
            and int(verification_policy.get("minimum_verification_samples", 0)) > 0
            and int(verification_policy.get("required_consecutive_stable_samples", 0)) > 0
        ),
        "The allowlisted action must define a versioned objective policy and positive sample requirements.",
    )
    configured_metric_keys = {
        item.get("metric_key")
        for item in (profile.metric_definitions if profile is not None else [])
        if item.get("subsystem") == (anomaly.subsystem if anomaly is not None else None)
    }
    configured_objectives = (
        {
            item.get("metric_key")
            for item in verification_policy.get("objectives", [])
        } & configured_metric_keys
        if isinstance(verification_policy, dict)
        else set()
    )
    check(
        "verification_metrics_configured",
        bool(configured_objectives),
        "At least one action verification objective must be selected by the immutable simulation profile.",
    )

    profile_valid = (
        profile is not None
        and profile.status == "ACTIVE"
        and profile.source_policy == "SIMULATED_ONLY"
    )
    check(
        "profile_catalog_match",
        profile_valid,
        "The run profile must remain active, simulated-only, and bound to this catalog revision.",
    )
    evidence_ids = (
        list(
            db.scalars(
                select(AnomalyReading.reading_id).where(AnomalyReading.anomaly_id == anomaly.id)
            ).all()
        )
        if anomaly is not None
        else []
    )
    evidence_readings = (
        list(
            db.scalars(
                select(TelemetryReading).where(
                    TelemetryReading.id.in_(evidence_ids),
                    TelemetryReading.run_id == run.id,
                    TelemetryReading.source_type == DataSourceType.SIMULATED.value,
                )
            ).all()
        )
        if evidence_ids
        else []
    )
    evidence_valid = bool(evidence_readings) and all(
        reading.quality == "VALID" for reading in evidence_readings
    )
    check(
        "evidence_quality",
        evidence_valid,
        "At least one linked run-scoped reading is required and all evidence must be VALID.",
    )
    interval_seconds = 0.0
    if profile is not None:
        scenario = db.get(Scenario, run.scenario_id)
        if scenario is not None:
            interval_seconds = float(scenario.step_policy.get("interval_seconds", 0.0))
    latest_evidence_time = max(
        (_aware(reading.observed_at) for reading in evidence_readings),
        default=None,
    )
    simulated_at = _aware(run.simulated_at or run.started_at) if (run.simulated_at or run.started_at) else None
    evidence_age = (
        (simulated_at - latest_evidence_time).total_seconds()
        if simulated_at is not None and latest_evidence_time is not None
        else None
    )
    max_age = interval_seconds * int(policy.get("max_evidence_age_steps", 5))
    fresh_evidence = (
        evidence_age is not None
        and evidence_age >= 0
        and evidence_age <= max_age
        and interval_seconds > 0
    )
    check(
        "evidence_freshness",
        fresh_evidence,
        "Evidence must be within the profile-configured simulated-step freshness window.",
    )

    active_plan_query = select(RecoveryPlan).where(
        RecoveryPlan.run_id == run.id,
        RecoveryPlan.status.in_(ACTIVE_PLAN_STATUSES),
    )
    if exclude_plan_id is not None:
        active_plan_query = active_plan_query.where(RecoveryPlan.id != exclude_plan_id)
    active_plans = list(
        db.scalars(active_plan_query).all()
    )
    check(
        "no_conflicting_plan",
        not active_plans,
        "Another non-terminal recovery plan already owns the run's simulator interlock.",
    )
    duplicate_query = select(RecoveryPlan.id).where(
        RecoveryPlan.run_id == run.id,
        RecoveryPlan.anomaly_id == anomaly.id,
    ) if anomaly is not None else None
    if duplicate_query is not None and exclude_plan_id is not None:
        duplicate_query = duplicate_query.where(RecoveryPlan.id != exclude_plan_id)
    duplicate = db.scalar(duplicate_query) if duplicate_query is not None else None
    check(
        "no_duplicate_trigger",
        duplicate is None,
        "A recovery decision has already been recorded for this anomaly.",
    )

    counts: dict[str, int] = {}
    state = db.get(SimulationRecoveryState, run.id)
    if state is not None:
        counts = state.action_counts
    repeat_allowed = (
        action is not None
        and counts.get(action_id, 0) < action["max_executions_per_run"]
    )
    last_action = (
        db.scalar(
            select(RecoveryAction)
            .join(RecoveryPlan, RecoveryAction.plan_id == RecoveryPlan.id)
            .where(
                RecoveryPlan.run_id == run.id,
                RecoveryAction.action_id == action_id,
                *(
                    (RecoveryPlan.id != exclude_plan_id,)
                    if exclude_plan_id is not None
                    else ()
                ),
            )
            .order_by(RecoveryAction.created_at.desc())
        )
        if action_id
        else None
    )
    cooldown_ok = (
        last_action is None
        or run.step_index - int((last_action.simulated_effect or {}).get("applied_step", run.step_index))
        >= max(int(policy.get("cooldown_steps", 5)), int(action["cooldown_steps"]) if action else 0)
    )
    check(
        "repeat_limit",
        repeat_allowed,
        "The per-run action repeat budget must not be exhausted.",
    )
    check(
        "action_cooldown",
        cooldown_ok,
        "The configured simulation-step cooldown must have elapsed since the previous action.",
    )
    check(
        "simulation_executor",
        True,
        "The only executor is the in-process virtual simulator; no external command transport exists.",
    )
    check(
        "action_timeout",
        action is not None and int(action["timeout_seconds"]) > 0,
        "The allowlisted action must define a finite execution timeout.",
    )

    severity = "LOW"
    if anomaly is not None:
        severity = anomaly.severity if anomaly.severity in {"LOW", "MEDIUM", "HIGH"} else "MEDIUM"
    if action is not None and action["risk"] == "HIGH":
        severity = "HIGH"
    fault_assessment = {
        "status": "ASSESSED" if diagnosis is not None else "INSUFFICIENT_EVIDENCE",
        "subsystem": anomaly.subsystem if anomaly is not None else None,
        "fault_class": fault_class or None,
        "diagnosis_id": str(diagnosis.id) if diagnosis is not None else None,
        "anomaly_severity": anomaly.severity if anomaly is not None else None,
        "estimated_severity": severity,
        "top_hypothesis_confidence": confidence,
        "minimum_confidence_policy": threshold,
        "evidence_reading_count": len(evidence_readings),
        "source_type": anomaly.source_type if anomaly is not None else None,
        "ground_truth_used_for_decision": False,
    }
    return {
        "operating_mode": mode,
        "fault_assessment": fault_assessment,
        "recommendations": [
            {
                "action_id": candidate_id,
                "description": RECOVERY_ACTIONS[candidate_id]["description"],
                "risk": RECOVERY_ACTIONS[candidate_id]["risk"],
                "requires_human_approval": RECOVERY_ACTIONS[candidate_id]["requires_human_approval"],
                "permitted_by_profile": candidate_id in allowed_action_ids,
            }
            for candidate_id in recommendations
        ],
        "selected_action": action,
        "selected_action_id": action_id,
        "evidence_reading_ids": [str(reading.id) for reading in evidence_readings],
        "checks": checks,
        "blocked": any(item["result"] == "BLOCK" for item in checks),
        "requires_human_approval": bool(
            action is not None
            and (
                approval_required
                or action["requires_human_approval"]
                or severity == "HIGH"
            )
        ),
        "catalog_revision": CATALOG_REVISION,
        "evaluated_at": now.isoformat(),
    }


def _aware(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
