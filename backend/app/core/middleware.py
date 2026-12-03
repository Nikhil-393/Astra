from uuid import uuid4

from starlette.responses import JSONResponse

from app.core.config import get_settings
from app.schemas.errors import ApiError, ApiErrorEnvelope


class RequestSizeLimitMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        max_body_bytes = get_settings().max_request_body_bytes
        content_length = next(
            (value for name, value in scope["headers"] if name.lower() == b"content-length"),
            None,
        )
        if content_length is not None:
            try:
                if int(content_length) > max_body_bytes:
                    await self._reject(scope, receive, send)
                    return
            except ValueError:
                await self._respond_error(
                    scope,
                    receive,
                    send,
                    status_code=400,
                    code="INVALID_REQUEST",
                    message="Invalid Content-Length header.",
                )
                return

        chunks = []
        total_size = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            total_size += len(chunk)
            if total_size > max_body_bytes:
                await self._reject(scope, receive, send)
                return
            chunks.append(chunk)
            if not message.get("more_body", False):
                break

        body = b"".join(chunks)
        replayed = False

        async def replay_receive():
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay_receive, send)

    async def _reject(self, scope, receive, send):
        await self._respond_error(
            scope,
            receive,
            send,
            status_code=413,
            code="PAYLOAD_TOO_LARGE",
            message="Request body exceeds the configured limit.",
        )

    async def _respond_error(self, scope, receive, send, *, status_code: int, code: str, message: str):
        request_id = str(uuid4())
        envelope = ApiErrorEnvelope(
            error=ApiError(
                code=code,
                message=message,
                request_id=request_id,
                details=[],
            )
        )
        response = JSONResponse(
            status_code=status_code,
            content=envelope.model_dump(),
            headers={"X-Request-ID": request_id},
        )
        await response(scope, receive, send)
