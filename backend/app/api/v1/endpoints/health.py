from fastapi import APIRouter, HTTPException, status
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import get_settings
from app.db.session import SchemaRevisionError, check_database_connection
from app.schemas.health import HealthResponse
from app.schemas.common import API_ERROR_RESPONSES

router = APIRouter(responses=API_ERROR_RESPONSES)


@router.get("/live", response_model=HealthResponse)
def liveness() -> HealthResponse:
    return HealthResponse(status="ok")


@router.get("/ready", response_model=HealthResponse)
def readiness() -> HealthResponse:
    try:
        check_database_connection()
    except (SQLAlchemyError, SchemaRevisionError) as exc:
        settings = get_settings()
        if settings.app_env == "development":
            detail = (
                "Database schema revision is not ready."
                if isinstance(exc, SchemaRevisionError)
                else "Database connection is unavailable."
            )
        else:
            detail = "Service is not ready."
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=detail,
        ) from exc

    return HealthResponse(status="ok")
