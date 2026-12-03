import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.db.models import Scenario, SimulationRun
from app.domain.enums import RunStatus
from app.services.audit import record_audit
from app.services.events import append_run_event
from app.simulator.service import advance_run, mark_run_failed

logger = logging.getLogger("astra_x.simulator.runtime")
INTERRUPTED_RUN_REASON = "PROCESS_RESTART_INTERRUPTED"


def mark_interrupted_runs(session_factory: sessionmaker) -> list[UUID]:
    interrupted_ids: list[UUID] = []
    with session_factory() as db:
        runs = db.scalars(
            select(SimulationRun)
            .where(SimulationRun.status == RunStatus.RUNNING.value)
            .with_for_update()
        ).all()
        now = datetime.now(timezone.utc)
        for run in runs:
            previous_status = run.status
            run.status = RunStatus.FAILED.value
            run.ended_at = now
            run.terminal_reason = INTERRUPTED_RUN_REASON
            append_run_event(
                db,
                run,
                "simulation.status",
                {
                    "status": RunStatus.FAILED.value,
                    "previous_status": previous_status,
                    "reason": INTERRUPTED_RUN_REASON,
                    "simulated_at": run.simulated_at.isoformat() if run.simulated_at else None,
                    "step_index": run.step_index,
                },
            )
            record_audit(
                db,
                action="SIMULATION_RUN_INTERRUPTED_ON_STARTUP",
                entity_type="SIMULATION_RUN",
                entity_id=run.id,
                spacecraft_id=run.spacecraft_id,
                run_id=run.id,
                reason=INTERRUPTED_RUN_REASON,
                details={"previous_status": previous_status, "step_index": run.step_index},
            )
            interrupted_ids.append(run.id)
        db.commit()
    return interrupted_ids


@dataclass
class RunControl:
    condition: threading.Condition = field(default_factory=threading.Condition)
    step_lock: threading.RLock = field(default_factory=threading.RLock)
    speed_multiplier: float = 1.0
    enabled: bool = True
    stopped: bool = False
    thread: threading.Thread | None = None


class SimulationManager:
    def __init__(self, session_factory: sessionmaker, *, run_workers: bool = True):
        self._session_factory = session_factory
        self._run_workers = run_workers
        self._controls: dict[UUID, RunControl] = {}
        self._lock = threading.Lock()

    def serialized(self, run_id: UUID):
        with self._lock:
            control = self._controls.setdefault(run_id, RunControl())
        return control.step_lock

    def start(self, run_id: UUID) -> None:
        with self._lock:
            control = self._controls.get(run_id)
            if control is None or control.stopped:
                control = RunControl()
                self._controls[run_id] = control
            if self._run_workers and control.thread is None:
                control.thread = threading.Thread(
                    target=self._worker,
                    args=(run_id, control),
                    name=f"astra-x-sim-{run_id}",
                    daemon=True,
                )
                control.thread.start()
            elif control.thread is not None:
                with control.condition:
                    control.enabled = True
                    control.condition.notify_all()

    def pause(self, run_id: UUID) -> None:
        control = self._controls.get(run_id)
        if control is not None:
            with control.condition:
                control.enabled = False
                control.condition.notify_all()

    def stop(self, run_id: UUID) -> None:
        control = self._controls.get(run_id)
        if control is not None:
            with control.condition:
                control.stopped = True
                control.condition.notify_all()

    def set_speed(self, run_id: UUID, speed_multiplier: float) -> None:
        control = self._controls.get(run_id)
        if control is None:
            self.start(run_id)
            control = self._controls[run_id]
        with control.condition:
            control.speed_multiplier = speed_multiplier
            control.condition.notify_all()

    def speed(self, run_id: UUID) -> float:
        control = self._controls.get(run_id)
        return control.speed_multiplier if control is not None else 1.0

    def close(self) -> None:
        with self._lock:
            controls = list(self._controls.values())
        for control in controls:
            with control.condition:
                control.stopped = True
                control.condition.notify_all()
        for control in controls:
            if control.thread is not None:
                control.thread.join(timeout=2)

    def _worker(self, run_id: UUID, control: RunControl) -> None:
        while True:
            with control.condition:
                while not control.enabled and not control.stopped:
                    control.condition.wait()
                if control.stopped:
                    return

            try:
                with control.step_lock:
                    with self._session_factory() as db:
                        run = db.get(SimulationRun, run_id)
                        if run is None:
                            return
                        if run.status in {RunStatus.COMPLETED.value, RunStatus.STOPPED.value, RunStatus.FAILED.value}:
                            return
                        scenario = db.get(Scenario, run.scenario_id)
                        if scenario is None:
                            raise RuntimeError("Run scenario is unavailable.")
                        interval = float(scenario.step_policy["interval_seconds"])
                        status = advance_run(db, run_id)
                if status in {RunStatus.COMPLETED.value, RunStatus.STOPPED.value, RunStatus.FAILED.value}:
                    return
            except Exception:
                logger.exception("simulation_step_failed run_id=%s", run_id)
                with control.step_lock:
                    try:
                        with self._session_factory() as db:
                            db.rollback()
                            mark_run_failed(db, run_id, "SIMULATOR_STEP_FAILED")
                    except Exception:
                        logger.exception("simulation_failure_state_persist_failed run_id=%s", run_id)
                return

            with control.condition:
                if control.stopped:
                    return
                control.condition.wait(timeout=interval / control.speed_multiplier)
