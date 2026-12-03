import base64
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.schemas.common import Page


def encode_cursor(record_id: UUID) -> str:
    return base64.urlsafe_b64encode(str(record_id).encode()).decode().rstrip("=")


def decode_cursor(cursor: str | None) -> UUID | None:
    if cursor is None:
        return None
    try:
        value = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        return UUID(value)
    except (ValueError, UnicodeDecodeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid pagination cursor.",
        ) from exc


def page_query(
    db: Session,
    model: type,
    *,
    limit: int,
    cursor: str | None,
    statement: Select | None = None,
) -> Page:
    query = statement if statement is not None else select(model)
    cursor_id = decode_cursor(cursor)
    if cursor_id is not None:
        query = query.where(model.id > cursor_id)
    records = list(db.scalars(query.order_by(model.id).limit(limit + 1)).all())
    has_more = len(records) > limit
    items = records[:limit]
    return Page(
        items=items,
        next_cursor=encode_cursor(items[-1].id) if has_more and items else None,
        limit=limit,
    )
