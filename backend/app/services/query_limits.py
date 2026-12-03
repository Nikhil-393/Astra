from datetime import datetime, timedelta

from fastapi import HTTPException

from app.core.config import get_settings


def validate_query_window(from_time: datetime | None, to_time: datetime | None) -> None:
    for field, value in (("from", from_time), ("to", to_time)):
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise HTTPException(status_code=422, detail=f"{field} must include a timezone.")
    if from_time is None or to_time is None:
        return
    if from_time >= to_time:
        raise HTTPException(status_code=422, detail="from must be earlier than to.")
    maximum_range = timedelta(days=get_settings().max_query_range_days)
    if to_time - from_time > maximum_range:
        raise HTTPException(status_code=422, detail="Requested time window exceeds the configured maximum.")
