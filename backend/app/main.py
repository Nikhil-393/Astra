import hashlib
import json
import logging
import threading
import time
from collections import OrderedDict, deque
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse

from app.api.v1.api import api_router
from app.core.config import get_settings
from app.core.middleware import RequestSizeLimitMiddleware
from app.db.session import initialize_database
from app.schemas.errors import ApiError, ApiErrorDetail, ApiErrorEnvelope
from app.db.session import SessionLocal
from app.simulator import SimulationManager
from app.simulator.runtime import mark_interrupted_runs


class JsonLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return json.dumps(
            {
                "timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
                "level": record.levelname,
                "logger": record.name,
                "message": record.getMessage(),
            },
            separators=(",", ":"),
        )


logging.basicConfig(level=logging.INFO, handlers=[logging.StreamHandler()])
for handler in logging.getLogger().handlers:
    handler.setFormatter(JsonLogFormatter())
logger = logging.getLogger("astra_x.api")
_rate_lock = threading.Lock()
_rate_events: OrderedDict[str, deque[float]] = OrderedDict()


@asynccontextmanager
async def lifespan(application: FastAPI):
    initialize_database()
    interrupted_run_ids = mark_interrupted_runs(SessionLocal)
    application.state.simulator = SimulationManager(SessionLocal)
    logger.info(
        "database_initialized interrupted_runs=%s",
        len(interrupted_run_ids),
    )
    try:
        yield
    finally:
        application.state.simulator.close()


settings = get_settings()
app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    description="ASTRA-X simulation-only research API. No real spacecraft command interface is present.",
    lifespan=lifespan,
)

app.add_middleware(RequestSizeLimitMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Simulator-Token", "X-Request-ID"],
    expose_headers=["X-Request-ID"],
)

app.include_router(api_router, prefix=settings.api_v1_prefix)


@app.middleware("http")
async def request_context(request: Request, call_next):
    request_id = str(uuid4())
    request.state.request_id = request_id
    started = time.perf_counter()
    credentials = request.headers.get("authorization", "")
    client_host = request.client.host if request.client else "unknown"
    rate_key = hashlib.sha256((credentials or client_host).encode()).hexdigest()
    now = time.monotonic()
    with _rate_lock:
        events = _rate_events.get(rate_key)
        if events is None:
            if len(_rate_events) >= 4096:
                _rate_events.popitem(last=False)
            events = deque()
            _rate_events[rate_key] = events
        else:
            _rate_events.move_to_end(rate_key)
        while events and events[0] <= now - 60:
            events.popleft()
        if len(events) >= settings.rate_limit_per_minute:
            return _error_response(request_id, 429, "RATE_LIMITED", "Request rate limit exceeded.")
        events.append(now)
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    logger.info(
        json.dumps(
            {
                "event": "http_request",
                "request_id": request_id,
                "method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
                "duration_ms": round((time.perf_counter() - started) * 1000, 2),
            },
            separators=(",", ":"),
        )
    )
    return response


def _error_response(request_id: str, status_code: int, code: str, message: str) -> JSONResponse:
    envelope = ApiErrorEnvelope(
        error=ApiError(code=code, message=message, request_id=request_id, details=[])
    )
    return JSONResponse(
        status_code=status_code,
        content=envelope.model_dump(),
        headers={"X-Request-ID": request_id},
    )


@app.exception_handler(StarletteHTTPException)
async def api_http_exception_handler(
    request: Request,
    exc: StarletteHTTPException,
) -> JSONResponse:
    codes = {
        400: "INVALID_REQUEST",
        401: "UNAUTHENTICATED",
        403: "FORBIDDEN",
        404: "NOT_FOUND",
        409: "STATE_CONFLICT",
        422: "VALIDATION_ERROR",
        429: "RATE_LIMITED",
        503: "SERVICE_UNAVAILABLE",
    }
    error = ApiErrorEnvelope(
        error=ApiError(
            code=codes.get(exc.status_code, "REQUEST_FAILED"),
            message=str(exc.detail),
            request_id=getattr(request.state, "request_id", str(uuid4())),
            details=[],
        )
    )
    return JSONResponse(
        status_code=exc.status_code,
        content=error.model_dump(),
        headers=exc.headers,
    )


@app.exception_handler(RequestValidationError)
async def request_validation_exception_handler(
    request: Request,
    exc: RequestValidationError,
) -> JSONResponse:
    error = ApiErrorEnvelope(
        error=ApiError(
            code="VALIDATION_ERROR",
            message="Request validation failed.",
            request_id=getattr(request.state, "request_id", str(uuid4())),
            details=[
                ApiErrorDetail(
                    field=".".join(str(part) for part in item["loc"]),
                    reason=item["msg"],
                )
                for item in exc.errors()
            ],
        )
    )
    return JSONResponse(status_code=422, content=error.model_dump())


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    request_id = getattr(request.state, "request_id", str(uuid4()))
    logger.exception("Unhandled request error. request_id=%s", request_id)
    error = ApiErrorEnvelope(
        error=ApiError(
            code="INTERNAL_SERVER_ERROR",
            message="An unexpected server error occurred.",
            request_id=request_id,
            details=[],
        )
    )
    return JSONResponse(status_code=500, content=error.model_dump())
