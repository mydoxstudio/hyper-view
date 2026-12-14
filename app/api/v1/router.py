from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import require_ingest_key, require_private_key
from app.database import get_db
from app.models import Market, Signal
from app.schemas import CandleIn, MarketCreate, MarketOut, MarketUpdate, SettingsUpdate, TickIn
from app.services.market_service import ingest_candle, ingest_tick
from app.services.signal_service import evaluate_closed_candle, performance_summary
from app.websocket.manager import manager

router = APIRouter(dependencies=[Depends(require_private_key)])
ingest_router = APIRouter(dependencies=[Depends(require_ingest_key)])


def _signal_out(row: Signal) -> dict:
    return {"id": row.id, "market_id": row.market_id, "symbol": row.symbol, "market_type": row.market_type, "direction": row.direction, "probability": row.probability, "confidence_class": row.confidence_class, "timeframe": row.timeframe, "decision_at": row.decision_at, "target_open_at": row.target_open_at, "target_close_at": row.target_close_at, "price_at_decision": row.price_at_decision, "data_source": row.data_source, "data_quality": row.data_quality, "model_version": row.model_version, "explanation": row.explanation, "indicator_summary": row.indicator_summary, "status": row.status, "actual_outcome": row.actual_outcome, "is_correct": row.is_correct}


@router.get("/status")
def status_endpoint(db: Session = Depends(get_db)) -> dict:
    markets = db.scalars(select(Market)).all()
    return {"server_time": datetime.now(UTC), "websocket_clients": manager.count, "markets": {"total": len(markets), "enabled": sum(item.enabled for item in markets), "live": sum(item.status == "live" for item in markets), "stale": sum(item.status == "stale" for item in markets)}, "data_source": "awaiting authorised ingestion", "model": get_settings().model_version}


@router.get("/markets", response_model=list[MarketOut])
def list_markets(query: str | None = Query(default=None, max_length=80), db: Session = Depends(get_db)) -> list[Market]:
    statement = select(Market).order_by(Market.symbol)
    if query:
        statement = statement.where(Market.symbol.contains(query.strip().upper()))
    return list(db.scalars(statement))


@router.get("/markets/search", response_model=list[MarketOut])
def search_markets(q: str = Query(min_length=1, max_length=80), db: Session = Depends(get_db)) -> list[Market]:
    return list(db.scalars(select(Market).where(Market.symbol.contains(q.strip().upper())).order_by(Market.symbol)))


@router.get("/markets/watchlist", response_model=list[MarketOut])
def active_watchlist(db: Session = Depends(get_db)) -> list[Market]:
    return list(db.scalars(select(Market).where(Market.enabled.is_(True)).order_by(Market.symbol)))


@router.post("/markets/watchlist", response_model=MarketOut, status_code=status.HTTP_201_CREATED)
def add_watchlist_market(payload: MarketCreate, db: Session = Depends(get_db)) -> Market:
    existing = db.scalar(select(Market).where(Market.symbol == payload.symbol, Market.market_type == payload.market_type))
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Market already exists in watchlist")
    market = Market(**payload.model_dump())
    db.add(market); db.commit(); db.refresh(market)
    return market


@router.patch("/markets/{market_id}", response_model=MarketOut)
def update_market(market_id: str, payload: MarketUpdate, db: Session = Depends(get_db)) -> Market:
    market = db.get(Market, market_id)
    if market is None:
        raise HTTPException(status_code=404, detail="Market not found")
    for name, value in payload.model_dump(exclude_none=True).items():
        setattr(market, name, value)
    db.commit(); db.refresh(market)
    return market


@router.delete("/markets/{market_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_market(market_id: str, db: Session = Depends(get_db)) -> None:
    market = db.get(Market, market_id)
    if market is None:
        raise HTTPException(status_code=404, detail="Market not found")
    db.delete(market); db.commit()


@router.get("/analysis/latest")
def latest_analysis(db: Session = Depends(get_db)) -> list[dict]:
    rows = db.scalars(select(Signal).order_by(Signal.decision_at.desc()).limit(100)).all()
    return [_signal_out(row) for row in rows]


@router.get("/analysis/history")
@router.get("/signals/history")
@router.get("/signals")
def signals(limit: int = Query(default=100, ge=1, le=1000), db: Session = Depends(get_db)) -> list[dict]:
    rows = db.scalars(select(Signal).order_by(Signal.decision_at.desc()).limit(limit)).all()
    return [_signal_out(row) for row in rows]


@router.get("/performance")
def performance(db: Session = Depends(get_db)) -> dict:
    return performance_summary(db)


@router.get("/settings")
def settings_endpoint() -> dict:
    config = get_settings()
    return {"confidence_threshold": config.confidence_threshold, "allow_uncalibrated_signals": config.allow_uncalibrated_signals, "stale_after_seconds": config.stale_after_seconds}


@router.put("/settings")
def update_settings(_: SettingsUpdate) -> dict:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Runtime settings are environment-managed. Update environment variables and redeploy.")


@router.get("/model/status")
def model_status() -> dict:
    config = get_settings()
    return {"version": config.model_version, "calibrated": False, "production_signals_enabled": False, "message": "No calibrated model artifact is installed. The rules engine records NO SIGNAL decisions until one is validated."}


@ingest_router.post("/ticks", status_code=status.HTTP_202_ACCEPTED)
async def receive_tick(payload: TickIn, db: Session = Depends(get_db)) -> dict:
    market, candle, closed = ingest_tick(db, payload)
    await manager.broadcast({"type": "tick", "market_id": market.id, "symbol": market.symbol, "price": candle.close, "timestamp": payload.timestamp, "timeframe": market.timeframe}, market.id)
    await manager.broadcast({"type": "candle", "market_id": market.id, "candle": {"open_time": candle.open_time, "open": candle.open, "high": candle.high, "low": candle.low, "close": candle.close, "volume": candle.volume, "is_closed": candle.is_closed}}, market.id)
    signal: Signal | None = None
    if closed:
        signal = evaluate_closed_candle(db, market, closed)
        await manager.broadcast({"type": "analysis", "market_id": market.id, "signal": _signal_out(signal)}, market.id)
    return {"accepted": True, "market_id": market.id, "candle_open_time": candle.open_time, "previous_candle_closed": bool(closed), "signal_id": signal.id if signal else None}


@ingest_router.post("/candles", status_code=status.HTTP_202_ACCEPTED)
async def receive_candle(payload: CandleIn, db: Session = Depends(get_db)) -> dict:
    market, candle = ingest_candle(db, payload)
    signal = evaluate_closed_candle(db, market, candle) if candle.is_closed else None
    await manager.broadcast({"type": "candle", "market_id": market.id, "candle": {"open_time": candle.open_time, "open": candle.open, "high": candle.high, "low": candle.low, "close": candle.close, "volume": candle.volume, "is_closed": candle.is_closed}}, market.id)
    if signal:
        await manager.broadcast({"type": "analysis", "market_id": market.id, "signal": _signal_out(signal)}, market.id)
    return {"accepted": True, "market_id": market.id, "signal_id": signal.id if signal else None}
