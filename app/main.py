import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1.router import ingest_router, router
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.security import websocket_token_is_valid
from app.database import Base, SessionLocal, engine
from app.schemas import SubscriptionMessage
from app.services.market_service import mark_stale_markets
from app.websocket.manager import manager

logger = logging.getLogger(__name__)


async def stale_monitor() -> None:
    while True:
        await asyncio.sleep(5)
        db = SessionLocal()
        try:
            stale_ids = mark_stale_markets(db)
            for market_id in stale_ids:
                await manager.broadcast({"type": "market_status", "market_id": market_id, "status": "stale", "timestamp": datetime.now(UTC)}, market_id)
        except Exception:
            logger.exception("stale_market_monitor_failed")
        finally:
            db.close()


@asynccontextmanager
async def lifespan(_: FastAPI):
    configure_logging()
    config = get_settings()
    if config.sqlite_path:
        config.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(bind=engine)
    if config.environment.lower() == "production" and (not config.private_api_key or not config.ingest_api_key):
        raise RuntimeError("PRIVATE_API_KEY and INGEST_API_KEY are required in production")
    if not config.private_api_key or not config.ingest_api_key:
        logger.warning("authentication_keys_missing_server_is_not_ready_for_private_use")
    task = asyncio.create_task(stale_monitor())
    yield
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task
    engine.dispose()


config = get_settings()
app = FastAPI(title="Hyper View Cloud", version="0.1.0", description="Private, read-only market-analysis backend. It does not execute trades.", lifespan=lifespan)
if config.origin_list:
    app.add_middleware(CORSMiddleware, allow_origins=config.origin_list, allow_credentials=False, allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"], allow_headers=["Authorization", "Content-Type", "X-Ingest-Key"])


@app.get("/api/v1/health", tags=["health"])
def health() -> JSONResponse:
    return JSONResponse({"status": "ok", "service": "hyper-view-cloud", "time": datetime.now(UTC).isoformat()})


app.include_router(router, prefix="/api/v1", tags=["private-api"])
app.include_router(ingest_router, prefix="/api/v1/ingest", tags=["market-ingestion"])


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    token = websocket.query_params.get("token")
    if not websocket_token_is_valid(token):
        await websocket.close(code=4401, reason="Unauthorized")
        return
    await manager.connect(websocket)
    await websocket.send_json({"type": "connected", "server_time": datetime.now(UTC).isoformat(), "message": "Subscribe with {'action':'subscribe','market_ids':['...']}."})
    try:
        while True:
            incoming = await websocket.receive_json()
            if incoming.get("action") == "ping":
                await websocket.send_json({"type": "heartbeat", "server_time": datetime.now(UTC).isoformat()})
                continue
            command = SubscriptionMessage.model_validate(incoming)
            await manager.set_subscriptions(websocket, command.market_ids, command.action == "subscribe")
            await websocket.send_json({"type": "subscription", "action": command.action, "market_ids": command.market_ids})
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        logger.warning("websocket_protocol_error", extra={"error": str(exc)})
        with suppress(Exception):
            await websocket.send_json({"type": "error", "message": "Invalid WebSocket message"})
    finally:
        await manager.disconnect(websocket)
