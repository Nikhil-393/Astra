import hashlib
import json
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import TypeVar

from fastapi import HTTPException, status
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import IdempotencyRecord

T = TypeVar("T")
RETENTION = timedelta(hours=24)


def execute_idempotent(
    db: Session,
    *,
    key: str | None,
    actor_scope: str,
    request_body: BaseModel | dict,
    response_status: int,
    operation: Callable[[], T],
) -> T | dict:
    if key is not None and (not key.strip() or len(key) > 128):
        raise HTTPException(status_code=400, detail="Idempotency-Key must contain 1 to 128 characters.")

    request_json = request_body.model_dump(mode="json") if isinstance(request_body, BaseModel) else request_body
    request_hash = hashlib.sha256(
        json.dumps(request_json, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()

    if key is not None:
        existing = db.scalar(
            select(IdempotencyRecord).where(
                IdempotencyRecord.actor_scope == actor_scope,
                IdempotencyRecord.key == key,
                IdempotencyRecord.expires_at > datetime.now(timezone.utc),
            )
        )
        if existing is not None:
            if existing.request_hash != request_hash:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Idempotency-Key was already used with a different request body.",
                )
            return existing.response_body

    result = operation()
    db.flush()
    if key is None:
        db.commit()
        return result

    payload = jsonable_encoder(result)
    db.add(
        IdempotencyRecord(
            key=key,
            actor_scope=actor_scope,
            request_hash=request_hash,
            response_status=response_status,
            response_body=payload,
            expires_at=datetime.now(timezone.utc) + RETENTION,
        )
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(
            select(IdempotencyRecord).where(
                IdempotencyRecord.actor_scope == actor_scope,
                IdempotencyRecord.key == key,
            )
        )
        if existing is None:
            raise
        if existing.request_hash != request_hash:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Idempotency-Key was already used with a different request body.",
            )
        return existing.response_body
    return result
