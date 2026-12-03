import hashlib
import hmac
import threading
from dataclasses import dataclass
from uuid import UUID, uuid5, NAMESPACE_URL

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import User
from app.db.session import get_db

bearer_scheme = HTTPBearer(auto_error=False)
_actor_creation_lock = threading.Lock()


@dataclass(frozen=True)
class Actor:
    id: UUID
    role: str


def _token_role(token: str) -> str | None:
    settings = get_settings()
    for role, expected in (
        ("ADMIN", settings.admin_api_token),
        ("APPROVER", settings.approver_api_token),
        ("RESEARCHER", settings.researcher_api_token),
    ):
        if expected and hmac.compare_digest(token, expected):
            return role
    if settings.app_env == "development" and not any(
        (settings.admin_api_token, settings.approver_api_token, settings.researcher_api_token)
    ) and token == "development-researcher":
        return "RESEARCHER"
    return None


def get_actor(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> Actor:
    settings = get_settings()
    if credentials is None:
        if settings.app_env == "development" and not any(
            (settings.admin_api_token, settings.approver_api_token, settings.researcher_api_token)
        ):
            token = "development-researcher"
        else:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="A valid bearer token is required.")
    else:
        token = credentials.credentials

    role = _token_role(token)
    if role is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="A valid bearer token is required.")
    actor_id = uuid5(NAMESPACE_URL, f"astra-x:{role}:{hashlib.sha256(token.encode()).hexdigest()}")
    email = f"{actor_id}@local.invalid"
    with _actor_creation_lock:
        user = db.scalar(select(User).where(User.id == actor_id))
        if user is None:
            db.add(User(id=actor_id, email=email, display_name=f"ASTRA-X {role.title()}", role=role, is_active=True))
            try:
                db.commit()
            except IntegrityError:
                db.rollback()
                user = db.scalar(select(User).where(User.id == actor_id))
                if user is None:
                    raise
    if user is not None and (not user.is_active or user.role != role):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Actor is not permitted.")
    return Actor(id=actor_id, role=role)


def require_roles(*allowed: str):
    def dependency(actor: Actor = Depends(get_actor)) -> Actor:
        if actor.role not in allowed:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Actor is not permitted.")
        return actor

    return dependency
