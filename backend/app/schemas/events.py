from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import Field

from app.schemas.common import APIModel


class RunEventEnvelope(APIModel):
    event_id: UUID
    schema_version: str = "1.0"
    event_type: str
    occurred_at: datetime
    spacecraft_id: UUID
    run_id: UUID
    sequence: int = Field(ge=1)
    correlation_id: UUID
    payload: dict[str, Any]
