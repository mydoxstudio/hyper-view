from datetime import UTC, datetime, timedelta

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import Candle, Market
from app.schemas import CandleIn, TickIn

TIMEFRAME_SECONDS = {"5s": 5, "15s": 15, "30s": 30, "1m": 60, "5m": 300, "15m": 900}


def _utc(value: datetime) -> datetime:
    """SQLite returns naive datetimes even for timezone-aware model columns."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def find_market(db: Session, symbol: str, market_type: str) -> Market:
    market = db.scalar(select(Market).where(Market.symbol == symbol, Market.market_type == market_type))
    if market is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Market is not in the active watchlist")
    return market


def _bucket(timestamp: datetime, timeframe: str) -> datetime:
    seconds = TIMEFRAME_SECONDS[timeframe]
    epoch = int(timestamp.timestamp())
    return datetime.fromtimestamp(epoch - epoch % seconds, tz=UTC)


def _validate_tick_price(db: Session, market: Market, price: float) -> None:
    last = db.scalar(select(Candle).where(Candle.market_id == market.id, Candle.timeframe == market.timeframe).order_by(Candle.open_time.desc()))
    if last is not None and last.close > 0 and abs(price - last.close) / last.close > 0.30:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Price change exceeds the configured sanity limit")


def ingest_tick(db: Session, tick: TickIn) -> tuple[Market, Candle, Candle | None]:
    now = datetime.now(UTC)
    if tick.timestamp > now + timedelta(seconds=5):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Future tick timestamp rejected")
    market = find_market(db, tick.symbol, tick.market_type)
    if not market.enabled:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Market analysis is disabled")
    _validate_tick_price(db, market, tick.price)
    open_time = _bucket(tick.timestamp, market.timeframe)
    active = db.scalar(select(Candle).where(Candle.market_id == market.id, Candle.timeframe == market.timeframe, Candle.open_time == open_time))
    closed: Candle | None = None
    if active is None:
        previous = db.scalar(select(Candle).where(Candle.market_id == market.id, Candle.timeframe == market.timeframe, Candle.is_closed.is_(False)).order_by(Candle.open_time.desc()))
        if previous is not None and _utc(previous.open_time) < open_time:
            previous.is_closed = True
            closed = previous
        active = Candle(market_id=market.id, timeframe=market.timeframe, open_time=open_time, open=tick.price, high=tick.price, low=tick.price, close=tick.price, volume=tick.volume, is_closed=False, source_time=tick.timestamp)
        db.add(active)
    else:
        active_source_time = _utc(active.source_time)
        if tick.timestamp < active_source_time:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Out-of-order tick rejected")
        if tick.timestamp == active_source_time and tick.price == active.close and tick.volume == 0:
            return market, active, None
        active.high = max(active.high, tick.price)
        active.low = min(active.low, tick.price)
        active.close = tick.price
        active.volume += tick.volume
        active.source_time = tick.timestamp
    market.source = tick.source
    market.status = "live"
    market.last_event_at = tick.timestamp
    db.commit()
    db.refresh(active)
    if closed:
        db.refresh(closed)
    return market, active, closed


def ingest_candle(db: Session, data: CandleIn) -> tuple[Market, Candle]:
    market = find_market(db, data.symbol, data.market_type)
    if not market.enabled:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Market analysis is disabled")
    if data.low > min(data.open, data.close) or data.high < max(data.open, data.close):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="OHLC relationship is invalid")
    candle = db.scalar(select(Candle).where(Candle.market_id == market.id, Candle.timeframe == data.timeframe, Candle.open_time == data.open_time))
    values = {"open": data.open, "high": data.high, "low": data.low, "close": data.close, "volume": data.volume, "is_closed": data.is_closed, "source_time": data.source_timestamp or datetime.now(UTC)}
    if candle is None:
        candle = Candle(market_id=market.id, timeframe=data.timeframe, open_time=data.open_time, **values)
        db.add(candle)
    else:
        for key, value in values.items():
            setattr(candle, key, value)
    market.source, market.status, market.last_event_at = data.source, "live", datetime.now(UTC)
    db.commit(); db.refresh(candle)
    return market, candle


def mark_stale_markets(db: Session) -> list[str]:
    cutoff = datetime.now(UTC) - timedelta(seconds=get_settings().stale_after_seconds)
    stale = db.scalars(select(Market).where(Market.enabled.is_(True), Market.last_event_at.is_not(None), Market.last_event_at < cutoff, Market.status == "live")).all()
    ids = [market.id for market in stale]
    for market in stale:
        market.status = "stale"
    if stale:
        db.commit()
    return ids
