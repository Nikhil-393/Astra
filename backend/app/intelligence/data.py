from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    Scenario,
    SimulationProfile,
    SimulationRun,
    TelemetryGap,
    TelemetryReading,
)
from app.domain.enums import DataSourceType
from app.intelligence import FEATURE_PIPELINE_VERSION


@dataclass(frozen=True)
class WindowSample:
    sample_id: str
    run_id: UUID
    scenario_id: UUID
    spacecraft_id: UUID
    subsystem: str
    step_index: int
    timestamp: datetime
    reading_ids: tuple[UUID, ...]
    feature_names: tuple[str, ...]
    features: tuple[float, ...]
    anomaly_label: int
    fault_class: str
    future_fault_label: int | None
    fault_onset_step: int | None
    fault_injections: tuple[dict[str, Any], ...]
    source_type: str
    generator_revision: str | None
    profile_revision_id: UUID


def _fault_active(fault: dict[str, Any], step: int) -> bool:
    if step < fault["injection_step"]:
        return False
    if fault["fault_type"] == "SENSOR_SPIKE":
        return step == fault["injection_step"]
    return True


def _fault_class(fault: dict[str, Any]) -> str:
    labels = fault.get("ground_truth_labels") or []
    return str(labels[0]).upper() if labels else f"{fault['subsystem']}:{fault['fault_type']}"


def load_run_windows(
    db: Session,
    run: SimulationRun,
    *,
    future_horizon_steps: int = 5,
) -> list[WindowSample]:
    scenario = db.get(Scenario, run.scenario_id)
    profile = db.get(SimulationProfile, run.profile_revision_id)
    if scenario is None or profile is None:
        raise ValueError(f"Run {run.id} is missing its scenario or profile.")
    if profile.source_policy != "SIMULATED_ONLY":
        raise ValueError("ML training currently accepts SIMULATED_ONLY profiles only.")

    readings = list(
        db.scalars(
            select(TelemetryReading)
            .where(
                TelemetryReading.run_id == run.id,
                TelemetryReading.source_type == DataSourceType.SIMULATED.value,
            )
            .order_by(TelemetryReading.observed_at, TelemetryReading.id)
        ).all()
    )
    gaps = list(
        db.scalars(
            select(TelemetryGap)
            .where(TelemetryGap.run_id == run.id)
            .order_by(TelemetryGap.observed_at, TelemetryGap.id)
        ).all()
    )
    interval = float(scenario.step_policy["interval_seconds"])
    origin = run.started_at or run.created_at
    origin = _aware(origin)

    values_by_subsystem_step: dict[tuple[str, int], dict[str, float]] = defaultdict(dict)
    qualities_by_subsystem_step: dict[tuple[str, int], dict[str, str]] = defaultdict(dict)
    ids_by_subsystem_step: dict[tuple[str, int], list[UUID]] = defaultdict(list)
    timestamp_by_subsystem_step: dict[tuple[str, int], datetime] = {}
    metric_units: dict[str, dict[str, str]] = defaultdict(dict)
    for metric in profile.metric_definitions:
        metric_units[metric["subsystem"]][metric["metric_key"]] = metric["unit"]

    for reading in readings:
        step = max(0, round((_aware(reading.observed_at) - origin).total_seconds() / interval))
        key = (reading.subsystem, step)
        values_by_subsystem_step[key][reading.metric_key] = float(reading.value)
        qualities_by_subsystem_step[key][reading.metric_key] = reading.quality
        ids_by_subsystem_step[key].append(reading.id)
        timestamp_by_subsystem_step[key] = _aware(reading.observed_at)
    for gap in gaps:
        step = max(0, round((_aware(gap.observed_at) - origin).total_seconds() / interval))
        key = (gap.subsystem, step)
        qualities_by_subsystem_step[key][gap.metric_key] = "MISSING"
        timestamp_by_subsystem_step[key] = _aware(gap.observed_at)

    faults = scenario.faults or []
    max_step = max(
        [run.step_index - 1]
        + [step for _, step in values_by_subsystem_step]
        + [step for _, step in timestamp_by_subsystem_step]
    )
    metric_keys_by_subsystem = {
        subsystem: tuple(sorted(metrics))
        for subsystem, metrics in metric_units.items()
    }
    samples: list[WindowSample] = []
    for subsystem, metric_keys in metric_keys_by_subsystem.items():
        history: dict[str, list[float]] = {metric: [] for metric in metric_keys}
        for step in range(max_step + 1):
            key = (subsystem, step)
            if key not in values_by_subsystem_step and key not in qualities_by_subsystem_step:
                continue
            values = values_by_subsystem_step.get(key, {})
            qualities = qualities_by_subsystem_step.get(key, {})
            features = []
            names = []
            valid_count = 0
            missing_count = 0
            suspect_count = 0
            for metric in metric_keys:
                current = values.get(metric)
                quality = qualities.get(metric, "MISSING")
                names.extend((f"{metric}__value", f"{metric}__delta", f"{metric}__rolling_mean"))
                if current is None or quality in {"INVALID", "MISSING"}:
                    features.extend((float("nan"), float("nan"), float("nan")))
                    missing_count += 1
                    continue
                previous = history[metric]
                delta = current - previous[-1] if previous else float("nan")
                rolling = previous[-5:] + [current]
                features.extend((current, delta, float(np.mean(rolling))))
                history[metric].append(current)
                valid_count += 1
                suspect_count += quality == "SUSPECT"
            feature_names = tuple(names + ["missing_fraction", "suspect_fraction"])
            features.extend(
                (
                    missing_count / max(1, len(metric_keys)),
                    suspect_count / max(1, len(metric_keys)),
                )
            )
            active_faults = [
                fault for fault in faults
                if fault["subsystem"] == subsystem and _fault_active(fault, step)
            ]
            anomaly = int(bool(active_faults) or missing_count > 0 or suspect_count > 0)
            fault_class = _fault_class(active_faults[0]) if active_faults else "NOMINAL"
            future_faults = [
                fault for fault in faults
                if fault["subsystem"] == subsystem
                and step < fault["injection_step"] <= step + future_horizon_steps
            ]
            future_target = None
            if step + future_horizon_steps <= max_step:
                future_target = int(bool(future_faults))
            fault_onsets = [
                fault["injection_step"]
                for fault in faults
                if fault["subsystem"] == subsystem
            ]
            subsystem_injections = tuple(
                {
                    "fault_id": fault["fault_id"],
                    "fault_type": fault["fault_type"],
                    "injection_step": fault["injection_step"],
                    "injection_time": datetime.fromtimestamp(
                        origin.timestamp() + fault["injection_step"] * interval,
                        tz=timezone.utc,
                    ).isoformat(),
                    "severity": fault["severity"],
                    "ground_truth_labels": fault.get("ground_truth_labels") or [],
                }
                for fault in faults
                if fault["subsystem"] == subsystem
            )
            if valid_count == 0 and missing_count == 0:
                continue
            timestamp = timestamp_by_subsystem_step.get(
                key,
                datetime.fromtimestamp(origin.timestamp() + step * interval, tz=timezone.utc),
            )
            feature_hash = f"{run.id}:{subsystem}:{step}:{FEATURE_PIPELINE_VERSION}"
            samples.append(
                WindowSample(
                    sample_id=feature_hash,
                    run_id=run.id,
                    scenario_id=run.scenario_id,
                    spacecraft_id=run.spacecraft_id,
                    subsystem=subsystem,
                    step_index=step,
                    timestamp=timestamp,
                    reading_ids=tuple(ids_by_subsystem_step.get(key, [])),
                    feature_names=feature_names,
                    features=tuple(features),
                    anomaly_label=anomaly,
                    fault_class=fault_class,
                    future_fault_label=future_target,
                    fault_onset_step=min(fault_onsets) if fault_onsets else None,
                    fault_injections=subsystem_injections,
                    source_type="SIMULATED",
                    generator_revision=readings[0].generator_revision if readings else None,
                    profile_revision_id=run.profile_revision_id,
                )
            )
    return samples


def _aware(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
