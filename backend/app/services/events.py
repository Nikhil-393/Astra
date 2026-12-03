from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import RunEvent, SimulationRun


def append_run_event(db: Session, run: SimulationRun, event_type: str, payload: dict) -> RunEvent:
    current = db.scalar(select(func.max(RunEvent.sequence)).where(RunEvent.run_id == run.id)) or 0
    event = RunEvent(
        run_id=run.id,
        sequence=current + 1,
        event_type=event_type,
        schema_version="1.0",
        correlation_id=uuid4(),
        payload=payload,
    )
    db.add(event)
    db.flush()
    return event
