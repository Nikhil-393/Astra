from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import (
    AnomalyEvent,
    FaultDiagnosis,
    RecoveryAction,
    RecoveryPlan,
    Scenario,
    SimulationProfile,
    SimulationRecoveryState,
    SimulationRun,
    TelemetryReading,
)
from app.domain.enums import ActionStatus, PlanStatus, RunStatus
from app.schemas.recovery import RecoveryActionRead
from app.services.audit import record_audit
from app.services.events import append_run_event
from app.services.fdir import assess_recovery
from app.services.recovery_policy import CATALOG_REVISION, RECOVERY_ACTIONS
from app.simulator.generator import DEFAULT_OPERATING_PROFILE, GeneratedReading


def begin_pending_recoveries(
    db: Session,
    *,
    run: SimulationRun,
    scenario: Scenario,
) -> dict[str, Any]:
    state = db.get(SimulationRecoveryState, run.id)
    if state is None:
        state = SimulationRecoveryState(run_id=run.id, operating_profile_overlay={}, action_counts={})
        db.add(state)
        db.flush()
    base_profile = {**DEFAULT_OPERATING_PROFILE, **(scenario.operating_profile or {})}
    effective_profile = {**base_profile, **state.operating_profile_overlay}
    plans = list(
        db.scalars(
            select(RecoveryPlan)
            .where(RecoveryPlan.run_id == run.id, RecoveryPlan.status == PlanStatus.EXECUTING.value)
            .order_by(RecoveryPlan.created_at)
        ).all()
    )
    pending = [
        action
        for plan in plans
        for action in db.scalars(
            select(RecoveryAction).where(
                RecoveryAction.plan_id == plan.id,
                RecoveryAction.status == ActionStatus.PENDING.value,
            )
        ).all()
    ]
    for action_record in pending:
        plan = db.get(RecoveryPlan, action_record.plan_id)
        action = RECOVERY_ACTIONS.get(action_record.action_id)
        profile = db.get(SimulationProfile, run.profile_revision_id)
        anomaly = db.get(AnomalyEvent, plan.anomaly_id) if plan and plan.anomaly_id else None
        diagnosis = db.get(FaultDiagnosis, plan.diagnosis_id) if plan and plan.diagnosis_id else None
        assessment = assess_recovery(
            db,
            run=run,
            profile=profile,
            anomaly=anomaly,
            diagnosis=diagnosis,
            exclude_plan_id=plan.id if plan else None,
        )
        requires_approval = assessment["requires_human_approval"]
        approval_is_valid = not requires_approval or (
            plan is not None
            and plan.approved_by is not None
            and plan.approval_at is not None
        )
        if (
            action is None
            or plan is None
            or run.status != RunStatus.RUNNING.value
            or assessment["blocked"]
            or assessment["selected_action_id"] != action_record.action_id
            or not approval_is_valid
            or plan.action_catalog_revision != CATALOG_REVISION
        ):
            reason = "Execution-time safety revalidation failed; action was not applied."
            action_record.status = ActionStatus.ABORTED.value
            action_record.completed_at = datetime.now(timezone.utc)
            action_record.error_code = "EXECUTION_SAFETY_REVALIDATION_FAILED"
            action_record.verification_result = {
                "status": "BLOCKED",
                "checks": assessment["checks"],
                "reason": reason,
            }
            if plan is not None:
                plan.status = PlanStatus.BLOCKED.value
                plan.safety_checks = assessment["checks"]
                plan.evidence = {**plan.evidence, "fault_assessment": assessment["fault_assessment"]}
                _record_transition(db, run, plan, action_record, "BLOCKED", reason)
            continue

        timeout = min(
            int(action["timeout_seconds"]),
            int(profile.fdir_policy.get("execution_timeout_seconds", 30)),
            int(get_settings().recovery_execution_timeout_seconds),
        )
        effect = dict(action["effect"])
        verification_policy = action.get("verification_policy")
        verification_baselines, baseline_errors = _build_verification_baselines(
            db,
            run=run,
            scenario=scenario,
            profile=profile,
            action=action,
        )
        updated_profile = _apply_effect(effective_profile, effect)
        previous_overlay = dict(state.operating_profile_overlay)
        next_overlay = {
            key: updated_profile[key]
            for key in effect
        }
        state.operating_profile_overlay = {**previous_overlay, **next_overlay}
        state.action_counts = {
            **state.action_counts,
            action_record.action_id: int(state.action_counts.get(action_record.action_id, 0)) + 1,
        }
        state.updated_at = datetime.now(timezone.utc)
        action_record.status = ActionStatus.RUNNING.value
        action_record.started_at = datetime.now(timezone.utc)
        action_record.simulated_effect = {
            "executor": "IN_PROCESS_VIRTUAL_SIMULATOR",
            "catalog_revision": CATALOG_REVISION,
            "effect": effect,
            "before_overlay": previous_overlay,
            "applied_overlay": next_overlay,
            "applied_step": run.step_index,
            "timeout_seconds": timeout,
            "verification_window_steps": int(
                verification_policy.get("required_consecutive_stable_samples", 3)
                if verification_policy
                else profile.fdir_policy.get("verification_window_steps", 3)
            ),
            "verification_metric_keys": action["verification_metric_keys"],
            "target_metric_key": anomaly.metric_key,
            "observations": [],
            "rollback_supported": action["rollback_supported"],
            "verification_policy": verification_policy,
            "verification_baselines": verification_baselines,
            "verification_baseline_errors": baseline_errors,
        }
        _record_transition(
            db,
            run,
            plan,
            action_record,
            "RUNNING",
            "Allowlisted simulation-only effect applied to this run's virtual operating profile.",
        )
        effective_profile = updated_profile
    return effective_profile


def verify_running_recoveries(
    db: Session,
    *,
    run: SimulationRun,
    generated: list[GeneratedReading],
) -> None:
    state = db.get(SimulationRecoveryState, run.id)
    if state is None:
        return
    actions = list(
        db.scalars(
            select(RecoveryAction)
            .join(RecoveryPlan, RecoveryAction.plan_id == RecoveryPlan.id)
            .where(
                RecoveryPlan.run_id == run.id,
                RecoveryAction.status == ActionStatus.RUNNING.value,
            )
        ).all()
    )
    now = datetime.now(timezone.utc)
    for action_record in actions:
        plan = db.get(RecoveryPlan, action_record.plan_id)
        if plan is None:
            continue
        effect = dict(action_record.simulated_effect or {})
        if action_record.started_at is None:
            _finish(
                db,
                run,
                state,
                plan,
                action_record,
                action_status=ActionStatus.INCOMPLETE.value,
                plan_status=PlanStatus.INCOMPLETE.value,
                result_status="INCOMPLETE",
                reason="Action start time was not persisted; outcome cannot be verified.",
                now=now,
            )
            continue
        started_at = _aware(action_record.started_at)
        timeout = int(effect.get("timeout_seconds", 0))
        if timeout <= 0 or (now - started_at).total_seconds() > timeout:
            _finish(
                db,
                run,
                state,
                plan,
                action_record,
                action_status=ActionStatus.INCOMPLETE.value,
                plan_status=PlanStatus.INCOMPLETE.value,
                result_status="INCOMPLETE",
                reason="Configured simulation execution timeout elapsed before verification completed.",
                now=now,
            )
            continue

        verification_policy = effect.get("verification_policy")
        objectives = verification_policy.get("objectives", []) if verification_policy else []
        metric_keys = {
            objective["metric_key"]
            for objective in objectives
            if (
                objective.get("metric_key") in effect.get("verification_baselines", {})
                and effect["verification_baselines"][objective["metric_key"]].get("configured") is True
            )
        }
        current = [
            reading
            for reading in generated
            if reading.subsystem == action_record.target_subsystem
            and reading.metric_key in metric_keys
        ]
        observations = list(effect.get("observations", []))
        observations.append(
            {
                "step_index": run.step_index,
                "readings": {
                    item.metric_key: {
                        "value": item.value,
                        "quality": item.quality,
                        "sensor_validity": item.sensor_validity,
                    }
                    for item in current
                },
            }
        )
        effect["observations"] = observations
        action_record.simulated_effect = effect
        policy = effect.get("verification_policy")
        minimum_samples = int(
            policy.get("minimum_verification_samples", 3)
            if policy
            else effect.get("verification_window_steps", 3)
        )
        required_steps = int(
            policy.get("required_consecutive_stable_samples", minimum_samples)
            if policy
            else effect.get("verification_window_steps", minimum_samples)
        )
        verification_timeout = int(
            policy.get("verification_timeout_seconds", effect.get("timeout_seconds", 0))
            if policy
            else effect.get("timeout_seconds", 0)
        )
        if verification_timeout <= 0 or (now - started_at).total_seconds() > verification_timeout:
            _finish(
                db,
                run,
                state,
                plan,
                action_record,
                action_status=ActionStatus.INCOMPLETE.value,
                plan_status=PlanStatus.INCOMPLETE.value,
                result_status="INCOMPLETE",
                reason="The objective-based verification window exceeded its configured timeout.",
                now=now,
            )
            continue
        if len(observations) < max(minimum_samples, required_steps):
            continue

        verification = evaluate_recovery_window(
            policy=policy,
            baselines=effect.get("verification_baselines", {}),
            baseline_errors=effect.get("verification_baseline_errors", []),
            observations=observations[-required_steps:],
        )
        status = verification["status"]
        reason = verification["reason"]
        action_status = (
            ActionStatus.SUCCEEDED.value
            if status == "VERIFIED"
            else ActionStatus.FAILED.value
            if status == "FAILED"
            else ActionStatus.INCOMPLETE.value
        )
        plan_status = (
            PlanStatus.VERIFIED.value
            if status == "VERIFIED"
            else PlanStatus.FAILED.value
            if status == "FAILED"
            else PlanStatus.INCOMPLETE.value
        )
        _finish(
            db,
            run,
            state,
            plan,
            action_record,
            action_status=action_status,
            plan_status=plan_status,
            result_status=status,
            reason=reason,
            now=now,
            verification_details=verification,
        )


def abort_active_recoveries(db: Session, *, run: SimulationRun, reason: str) -> None:
    now = datetime.now(timezone.utc)
    plans = list(
        db.scalars(
            select(RecoveryPlan).where(
                RecoveryPlan.run_id == run.id,
                RecoveryPlan.status == PlanStatus.EXECUTING.value,
            )
        ).all()
    )
    for plan in plans:
        actions = list(
            db.scalars(
                select(RecoveryAction).where(
                    RecoveryAction.plan_id == plan.id,
                    RecoveryAction.status.in_(
                        [ActionStatus.PENDING.value, ActionStatus.RUNNING.value]
                    ),
                )
            ).all()
        )
        for action in actions:
            action.status = ActionStatus.ABORTED.value
            action.completed_at = now
            action.error_code = "RUN_TERMINATED"
            action.verification_result = {"status": "ABORTED", "reason": reason}
            append_run_event(
                db,
                run,
                "recovery.action.updated",
                {"action": RecoveryActionRead.model_validate(action).model_dump(mode="json")},
            )
        plan.status = PlanStatus.ABORTED.value
        record_audit(
            db,
            action="RECOVERY_EXECUTION_ABORTED",
            entity_type="recovery_plan",
            entity_id=plan.id,
            spacecraft_id=plan.spacecraft_id,
            run_id=run.id,
            outcome="ABORTED",
            reason=reason,
            details={"action_ids": [str(item.id) for item in actions]},
        )
        append_run_event(
            db,
            run,
            "recovery.plan.updated",
            {"plan_id": str(plan.id), "status": plan.status, "safety_checks": plan.safety_checks, "reason": reason},
        )


def finalize_recoveries_at_run_end(db: Session, *, run: SimulationRun) -> None:
    now = datetime.now(timezone.utc)
    actions = list(
        db.scalars(
            select(RecoveryAction)
            .join(RecoveryPlan, RecoveryAction.plan_id == RecoveryPlan.id)
            .where(
                RecoveryPlan.run_id == run.id,
                RecoveryPlan.status == PlanStatus.EXECUTING.value,
                RecoveryAction.status.in_([ActionStatus.PENDING.value, ActionStatus.RUNNING.value]),
            )
        ).all()
    )
    for action in actions:
        plan = db.get(RecoveryPlan, action.plan_id)
        if plan is None:
            continue
        action.status = ActionStatus.INCOMPLETE.value
        action.completed_at = now
        action.error_code = "RUN_COMPLETED_BEFORE_VERIFICATION"
        action.verification_result = {
            "status": "INCOMPLETE",
            "stabilized": None,
            "reason": "The run ended before the complete post-recovery verification window was observed.",
            "observations": (action.simulated_effect or {}).get("observations", []),
        }
        plan.status = PlanStatus.INCOMPLETE.value
        record_audit(
            db,
            action="RECOVERY_INCOMPLETE",
            entity_type="recovery_plan",
            entity_id=plan.id,
            spacecraft_id=plan.spacecraft_id,
            run_id=run.id,
            outcome="INCOMPLETE",
            reason=action.verification_result["reason"],
            details={"action_id": str(action.id)},
        )
        append_run_event(
            db,
            run,
            "recovery.action.updated",
            {"action": RecoveryActionRead.model_validate(action).model_dump(mode="json")},
        )
        append_run_event(
            db,
            run,
            "recovery.plan.updated",
            {
                "plan_id": str(plan.id),
                "status": plan.status,
                "safety_checks": plan.safety_checks,
                "reason": action.verification_result["reason"],
            },
        )


def _apply_effect(profile: dict[str, Any], effect: dict[str, str]) -> dict[str, Any]:
    updated = dict(profile)
    for key, operation in effect.items():
        if key not in updated or not isinstance(updated[key], (int, float)):
            raise ValueError(f"Recovery effect references unsupported synthetic profile field: {key}.")
        operator, raw_value = operation.split(":", maxsplit=1)
        operand = float(raw_value)
        current = float(updated[key])
        if operator == "multiply":
            value = current * operand
        elif operator == "subtract":
            value = current - operand
        elif operator == "set":
            value = operand
        elif operator == "add":
            value = current + operand
        elif operator == "min":
            value = min(current, operand)
        else:
            raise ValueError(f"Unsupported catalog effect operation: {operator}.")
        if key in {"electrical_load", "thermal_load"}:
            value = max(0.1, value)
        if key == "communication_link_quality":
            value = min(1.0, max(0.0, value))
        if key == "propulsion_activity":
            value = min(1.0, max(0.0, value))
        updated[key] = value
    return updated


def _build_verification_baselines(
    db: Session,
    *,
    run: SimulationRun,
    scenario: Scenario,
    profile: SimulationProfile,
    action: dict[str, Any],
) -> tuple[dict[str, dict[str, Any]], list[str]]:
    policy = action.get("verification_policy")
    if not isinstance(policy, dict) or not policy.get("policy_version"):
        return {}, ["No versioned objective verification policy is defined for this action."]

    subsystem = action["subsystem"]
    configured_metrics = {
        item["metric_key"]: item
        for item in profile.metric_definitions
        if item.get("subsystem") == subsystem
    }
    subsystem_fault_steps = [
        int(fault["injection_step"])
        for fault in (scenario.faults or [])
        if fault.get("subsystem") == subsystem
    ]
    interval_seconds = float(scenario.step_policy["interval_seconds"])
    fault_onset = (
        _aware(run.started_at) + timedelta(seconds=min(subsystem_fault_steps) * interval_seconds)
        if subsystem_fault_steps and run.started_at is not None
        else None
    )
    contexts: dict[str, dict[str, Any]] = {}
    errors: list[str] = []
    baseline_minimum = int(policy.get("baseline_minimum_samples", 5))

    for objective in policy.get("objectives", []):
        metric_key = objective.get("metric_key")
        metric = configured_metrics.get(metric_key)
        if metric is None:
            contexts[metric_key] = {"configured": False}
            continue

        direction = objective.get("direction")
        limits = next(
            (
                limit
                for limit in (profile.synthetic_limits or [])
                if limit.get("enabled", True)
                and limit.get("metric_key") == metric_key
                and limit.get("unit") == metric["unit"]
            ),
            None,
        )
        lower = limits.get("lower_bound") if limits else None
        upper = limits.get("upper_bound") if limits else None
        source = "PROFILE_SYNTHETIC_LIMIT"
        reading_ids: list[str] = []
        sample_count = 0

        needs_lower = direction in {"WITHIN_BASELINE_ENVELOPE", "AT_LEAST_BASELINE_MINIMUM"}
        needs_upper = direction in {"WITHIN_BASELINE_ENVELOPE", "AT_MOST_BASELINE_MAXIMUM"}
        has_configured_bounds = (
            (not needs_lower or lower is not None)
            and (not needs_upper or upper is not None)
        )
        if not has_configured_bounds:
            source = "PRE_INJECTION_BASELINE"
            if fault_onset is None:
                reason = f"{metric_key}: no subsystem fault onset is available for a pre-injection baseline."
                contexts[metric_key] = {"configured": True, "available": False, "reason": reason}
                errors.append(reason)
                continue
            readings = list(
                db.scalars(
                    select(TelemetryReading)
                    .where(
                        TelemetryReading.run_id == run.id,
                        TelemetryReading.subsystem == subsystem,
                        TelemetryReading.metric_key == metric_key,
                        TelemetryReading.observed_at < fault_onset,
                        TelemetryReading.quality == "VALID",
                        TelemetryReading.source_type == "SIMULATED",
                    )
                    .order_by(TelemetryReading.observed_at.desc())
                    .limit(max(100, baseline_minimum))
                ).all()
            )
            readings.reverse()
            if len(readings) < baseline_minimum:
                reason = (
                    f"{metric_key}: {len(readings)} valid pre-injection samples; "
                    f"{baseline_minimum} required."
                )
                contexts[metric_key] = {"configured": True, "available": False, "reason": reason}
                errors.append(reason)
                continue
            values = [float(reading.value) for reading in readings]
            baseline_lower, baseline_upper = min(values), max(values)
            lower = lower if lower is not None else baseline_lower
            upper = upper if upper is not None else baseline_upper
            sample_count = len(readings)
            reading_ids = [str(reading.id) for reading in readings]

        missing_bound = (needs_lower and lower is None) or (needs_upper and upper is None)
        if missing_bound:
            reason = f"{metric_key}: required objective bounds are not configured or available from baseline."
            contexts[metric_key] = {"configured": True, "available": False, "reason": reason}
            errors.append(reason)
            continue

        contexts[metric_key] = {
            "configured": True,
            "available": True,
            "direction": direction,
            "unit": metric["unit"],
            "source": source,
            "lower_bound": float(lower) if lower is not None else None,
            "upper_bound": float(upper) if upper is not None else None,
            "baseline_sample_count": sample_count,
            "baseline_reading_ids": reading_ids,
            "synthetic_limit_rule_id": limits.get("rule_id") if limits else None,
            "synthetic_limit_provenance": limits.get("provenance") if limits else None,
        }
    return contexts, errors


def evaluate_recovery_window(
    *,
    policy: dict[str, Any] | None,
    baselines: dict[str, dict[str, Any]],
    baseline_errors: list[str],
    observations: list[dict[str, Any]],
) -> dict[str, Any]:
    if not isinstance(policy, dict) or not policy.get("policy_version"):
        return {
            "status": "INCOMPLETE",
            "reason": "No versioned objective verification policy is available.",
            "objective_results": [],
        }
    minimum_samples = int(policy.get("minimum_verification_samples", 0))
    consecutive_samples = int(policy.get("required_consecutive_stable_samples", 0))
    if minimum_samples < 1 or consecutive_samples < 1:
        return {
            "status": "INCOMPLETE",
            "reason": "The verification policy does not define positive sample requirements.",
            "objective_results": [],
        }
    if len(observations) < max(minimum_samples, consecutive_samples):
        return {
            "status": "INCOMPLETE",
            "reason": "The required consecutive objective-verification sample window is incomplete.",
            "objective_results": [],
        }

    objectives = []
    for objective in policy.get("objectives", []):
        metric_key = objective.get("metric_key")
        baseline = baselines.get(metric_key, {})
        if baseline.get("configured") is False:
            continue
        objectives.append((objective, baseline))
    if not objectives:
        return {
            "status": "INCOMPLETE",
            "reason": "No configured subsystem telemetry objective is available for verification.",
            "objective_results": [],
        }
    if baseline_errors or any(not baseline.get("available") for _, baseline in objectives):
        return {
            "status": "INCOMPLETE",
            "reason": "A valid synthetic limit or sufficiently sampled pre-injection baseline is unavailable.",
            "objective_results": [
                {
                    "metric_key": objective["metric_key"],
                    "status": "INCOMPLETE",
                    "reason": baseline.get("reason", "Verification baseline unavailable."),
                    "baseline": baseline,
                }
                for objective, baseline in objectives
                if not baseline.get("available")
            ],
        }

    window = observations[-consecutive_samples:]
    results: list[dict[str, Any]] = []
    missing: list[str] = []
    failed: list[str] = []
    for objective, baseline in objectives:
        metric_key = objective["metric_key"]
        direction = objective["direction"]
        failures = []
        sample_values = []
        for observation in window:
            reading = observation.get("readings", {}).get(metric_key)
            if (
                not isinstance(reading, dict)
                or reading.get("quality") != "VALID"
                or reading.get("sensor_validity") is not True
                or reading.get("value") is None
            ):
                missing.append(metric_key)
                continue
            try:
                value = float(reading["value"])
            except (TypeError, ValueError):
                missing.append(metric_key)
                continue
            if not math.isfinite(value):
                missing.append(metric_key)
                continue
            sample_values.append(value)
            lower, upper = baseline.get("lower_bound"), baseline.get("upper_bound")
            compliant = (
                value >= lower
                if direction == "AT_LEAST_BASELINE_MINIMUM"
                else value <= upper
                if direction == "AT_MOST_BASELINE_MAXIMUM"
                else lower <= value <= upper
                if direction == "WITHIN_BASELINE_ENVELOPE" and lower is not None and upper is not None
                else False
            )
            if not compliant:
                failures.append(value)
        result_status = "INCOMPLETE" if len(sample_values) != consecutive_samples else "FAILED" if failures else "VERIFIED"
        if result_status == "INCOMPLETE":
            missing.append(metric_key)
        elif result_status == "FAILED":
            failed.append(metric_key)
        results.append(
            {
                "metric_key": metric_key,
                "direction": direction,
                "unit": baseline["unit"],
                "status": result_status,
                "baseline": baseline,
                "observed_values": sample_values,
                "out_of_objective_values": failures,
                "consecutive_samples_required": consecutive_samples,
            }
        )

    if missing:
        status = "INCOMPLETE"
        reason = "Required objective telemetry is missing, invalid, or sensor-invalid in the verification window."
    elif failed:
        status = "FAILED"
        reason = "One or more subsystem objectives remained outside configured synthetic conditions or the pre-injection baseline."
    else:
        status = "VERIFIED"
        reason = "All configured subsystem objectives met their reference conditions for every required consecutive sample."
    return {"status": status, "reason": reason, "objective_results": results}


def _finish(
    db: Session,
    run: SimulationRun,
    state: SimulationRecoveryState,
    plan: RecoveryPlan,
    action: RecoveryAction,
    *,
    action_status: str,
    plan_status: str,
    result_status: str,
    reason: str,
    now: datetime,
    verification_details: dict[str, Any] | None = None,
) -> None:
    effect = dict(action.simulated_effect or {})
    rollback = bool(effect.get("rollback_supported")) and result_status != "VERIFIED"
    if rollback:
        state.operating_profile_overlay = dict(effect.get("before_overlay", {}))
        effect["rollback_applied"] = True
    else:
        effect["rollback_applied"] = False
    effect["verification"] = {
        "status": result_status,
        "stabilized": result_status == "VERIFIED",
        "reason": reason,
        "method": "OBJECTIVE_BASELINE" if effect.get("verification_policy") else "LEGACY_VARIANCE_ONLY",
        "policy_version": (effect.get("verification_policy") or {}).get("policy_version"),
        "verification_window_steps": effect.get("verification_window_steps"),
        "observations": effect.get("observations", []),
        "objective_results": (verification_details or {}).get("objective_results", []),
        "rollback_applied": rollback,
    }
    action.simulated_effect = effect
    action.verification_result = effect["verification"]
    action.status = action_status
    action.completed_at = now
    if action_status != ActionStatus.SUCCEEDED.value:
        action.error_code = "RECOVERY_VERIFICATION_" + result_status
    plan.status = plan_status
    state.disposition = "MONITORING" if result_status == "VERIFIED" else "FDIR_SAFE_HOLD"
    state.updated_at = now
    record_audit(
        db,
        action=f"RECOVERY_{result_status}",
        entity_type="recovery_plan",
        entity_id=plan.id,
        spacecraft_id=plan.spacecraft_id,
        run_id=run.id,
        outcome="SUCCESS" if result_status == "VERIFIED" else result_status,
        reason=reason,
        details={
            "action_id": str(action.id),
            "catalog_action_id": action.action_id,
            "rollback_applied": rollback,
            "verification": action.verification_result,
        },
    )
    append_run_event(
        db,
        run,
        "recovery.action.updated",
        {"action": RecoveryActionRead.model_validate(action).model_dump(mode="json")},
    )
    append_run_event(
        db,
        run,
        "recovery.plan.updated",
        {"plan_id": str(plan.id), "status": plan.status, "safety_checks": plan.safety_checks, "reason": reason},
    )


def _record_transition(
    db: Session,
    run: SimulationRun,
    plan: RecoveryPlan,
    action: RecoveryAction,
    outcome: str,
    reason: str,
) -> None:
    record_audit(
        db,
        action=f"RECOVERY_ACTION_{outcome}",
        entity_type="recovery_action",
        entity_id=action.id,
        spacecraft_id=run.spacecraft_id,
        run_id=run.id,
        outcome=outcome,
        reason=reason,
        details={"plan_id": str(plan.id), "action_id": action.action_id},
    )
    append_run_event(
        db,
        run,
        "recovery.action.updated",
        {"action": RecoveryActionRead.model_validate(action).model_dump(mode="json")},
    )
    append_run_event(
        db,
        run,
        "recovery.plan.updated",
        {"plan_id": str(plan.id), "status": plan.status, "safety_checks": plan.safety_checks, "reason": reason},
    )


def _aware(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
