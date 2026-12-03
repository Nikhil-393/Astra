import asyncio
from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.api.v1.endpoints import intelligence, models, nasa, recovery, results, runs, spacecraft, simulator, telemetry
from app.api.v1.endpoints import health
from app.core.config import get_settings
from app.core.security import _token_role
from app.db.models import RunEvent, SimulationRun
from app.db.session import get_db
from app.schemas.events import RunEventEnvelope

api_router = APIRouter()
api_router.include_router(health.router, prefix="/health", tags=["health"])
api_router.include_router(spacecraft.router)
api_router.include_router(runs.router)
api_router.include_router(telemetry.router)
api_router.include_router(simulator.router)
api_router.include_router(results.router)
api_router.include_router(recovery.router)
api_router.include_router(models.router)
api_router.include_router(intelligence.router)
api_router.include_router(nasa.router)


@api_router.websocket("/ws")
async def run_event_stream(
    websocket: WebSocket,
    run_id: UUID,
    after_sequence: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    settings = get_settings()
    authorization = websocket.headers.get("authorization")
    subprotocols = [
        protocol.strip()
        for protocol in websocket.headers.get("sec-websocket-protocol", "").split(",")
        if protocol.strip()
    ]
    subprotocol_token = subprotocols[1] if len(subprotocols) >= 2 and subprotocols[0] == "astra-x-auth" else None
    token = (
        authorization.removeprefix("Bearer ").strip()
        if authorization and authorization.startswith("Bearer ")
        else subprotocol_token
    )
    dev_open = settings.app_env == "development" and not any(
        (settings.admin_api_token, settings.approver_api_token, settings.researcher_api_token)
    )
    if not dev_open and (not token or _token_role(token) is None):
        await websocket.close(code=4401, reason="Authentication required.")
        return

    run = db.get(SimulationRun, run_id)
    if run is None:
        await websocket.close(code=4404, reason="Simulation run not found.")
        return
    await websocket.accept(subprotocol="astra-x-auth" if subprotocol_token else None)
    current_sequence = after_sequence
    try:
        polling_session_factory = sessionmaker(bind=db.get_bind(), autoflush=False, expire_on_commit=False)
        earliest = db.scalar(
            select(RunEvent.sequence)
            .where(RunEvent.run_id == run_id)
            .order_by(RunEvent.sequence.asc())
            .limit(1)
        )
        if earliest is not None and current_sequence < earliest - 1:
            resync = RunEventEnvelope(
                event_id=uuid4(),
                event_type="stream.resync_required",
                occurred_at=datetime.now(timezone.utc),
                spacecraft_id=run.spacecraft_id,
                run_id=run.id,
                sequence=earliest,
                correlation_id=uuid4(),
                payload={
                    "requested_after_sequence": current_sequence,
                    "earliest_available_sequence": earliest,
                    "snapshot_url": f"{settings.api_v1_prefix}/runs/{run_id}",
                },
            )
            await websocket.send_json(resync.model_dump(mode="json"))
            await websocket.close(code=1013, reason="Event history requires resynchronization.")
            return

        while True:
            with polling_session_factory() as polling_session:
                events = list(
                    polling_session.scalars(
                        select(RunEvent)
                        .where(RunEvent.run_id == run_id, RunEvent.sequence > current_sequence)
                        .order_by(RunEvent.sequence.asc())
                        .limit(250)
                    ).all()
                )
                for event in events:
                    envelope = RunEventEnvelope(
                        event_id=event.id,
                        schema_version=event.schema_version,
                        event_type=event.event_type,
                        occurred_at=event.occurred_at,
                        spacecraft_id=run.spacecraft_id,
                        run_id=event.run_id,
                        sequence=event.sequence,
                        correlation_id=event.correlation_id,
                        payload=event.payload,
                    )
                    await websocket.send_json(envelope.model_dump(mode="json"))
                    current_sequence = event.sequence
            try:
                await asyncio.wait_for(websocket.receive_text(), timeout=0.25)
            except TimeoutError:
                continue
    except WebSocketDisconnect:
        return
