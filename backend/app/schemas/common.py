from datetime import datetime, timezone
from typing import Generic, TypeVar
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_serializer

T = TypeVar("T")


class APIModel(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        extra="forbid",
    )

    @field_serializer("*", mode="wrap", when_used="json", check_fields=False)
    def serialize_utc_datetime(self, value, handler):
        if isinstance(value, datetime):
            normalized = value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
            return handler(normalized)
        return handler(value)


class Page(APIModel, Generic[T]):
    items: list[T]
    next_cursor: str | None
    limit: int


class MutationReceipt(APIModel):
    request_id: UUID


class EmptyRequest(APIModel):
    pass


class HealthResponse(APIModel):
    status: str


class ApiErrorDetail(APIModel):
    field: str
    reason: str


class ApiError(APIModel):
    code: str
    message: str
    request_id: str
    details: list[ApiErrorDetail] = Field(default_factory=list)


class ApiErrorEnvelope(APIModel):
    error: ApiError


API_ERROR_RESPONSES = {
    400: {"model": ApiErrorEnvelope, "description": "Malformed request or invalid cursor."},
    401: {"model": ApiErrorEnvelope, "description": "Authentication required."},
    403: {"model": ApiErrorEnvelope, "description": "Actor is not permitted."},
    404: {"model": ApiErrorEnvelope, "description": "Resource not found."},
    409: {"model": ApiErrorEnvelope, "description": "State or idempotency conflict."},
    422: {"model": ApiErrorEnvelope, "description": "Request validation or safety-gate rejection."},
    413: {"model": ApiErrorEnvelope, "description": "Request body exceeds the configured limit."},
    429: {"model": ApiErrorEnvelope, "description": "Rate limit exceeded."},
    500: {"model": ApiErrorEnvelope, "description": "Unexpected server error."},
    503: {"model": ApiErrorEnvelope, "description": "Service is unavailable."},
}


def json_datetime(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Timestamp must include a timezone.")
    return value
