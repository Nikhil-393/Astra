from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.db.models import AuditEvent


def record_audit(
    db: Session,
    *,
    action: str,
    entity_type: str,
    entity_id: UUID,
    outcome: str = "SUCCESS",
    actor_id: UUID | None = None,
    spacecraft_id: UUID | None = None,
    run_id: UUID | None = None,
    request_id: UUID | None = None,
    reason: str | None = None,
    details: dict | None = None,
) -> AuditEvent:
    event = AuditEvent(
        actor_type="USER" if actor_id else "SERVICE",
        actor_user_id=actor_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        spacecraft_id=spacecraft_id,
        run_id=run_id,
        correlation_id=uuid4(),
        request_id=request_id,
        outcome=outcome,
        reason=reason,
        details=details or {},
    )
    db.add(event)
    return event
