from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analysis.engine import analyze_closed_candles
from app.core.config import get_settings
from app.models import Candle, Market, Signal
from app.services.market_service import TIMEFRAME_SECONDS


def _candle_row(candle: Candle) -> dict:
    return {"open": candle.open, "high": candle.high, "low": candle.low, "close": candle.close, "volume": candle.volume}


def evaluate_closed_candle(db: Session, market: Market, closed_candle: Candle) -> Signal:
    candles = db.scalars(select(Candle).where(Candle.market_id == market.id, Candle.timeframe == market.timeframe, Candle.is_closed.is_(True)).order_by(Candle.open_time.desc()).limit(200)).all()
    result = analyze_closed_candles([_candle_row(candle) for candle in reversed(candles)])
    settings = get_settings()
    seconds = TIMEFRAME_SECONDS[market.timeframe]
    target_open = closed_candle.open_time + timedelta(seconds=seconds)
    target_close = target_open + timedelta(seconds=seconds)
    direction = result.direction
    status = "not_issued"
    explanation = result.explanation
    # Do not convert a rules score into a production trade signal without calibration.
    if settings.allow_uncalibrated_signals and result.direction in {"UP", "DOWN"} and (result.probability or 0) >= settings.confidence_threshold:
        status = "pending"
    elif result.direction in {"UP", "DOWN"}:
        direction = "NO SIGNAL"
        explanation = "Candidate rejected: no calibrated production model is enabled. " + explanation
    signal = Signal(market_id=market.id, symbol=market.symbol, market_type=market.market_type, direction=direction, probability=result.probability, confidence_class="uncalibrated" if result.probability else "not-qualified", timeframe=market.timeframe, decision_at=target_open, target_open_at=target_open, target_close_at=target_close, price_at_decision=closed_candle.close, data_source=market.source, data_quality=result.data_quality, model_version=settings.model_version, explanation=explanation, indicator_summary=result.indicators, status=status)
    db.add(signal); db.commit(); db.refresh(signal)
    return signal


def performance_summary(db: Session) -> dict:
    rows = db.scalars(select(Signal)).all()
    settled = [row for row in rows if row.is_correct is not None]
    correct = sum(bool(row.is_correct) for row in settled)
    return {"total_decisions": len(rows), "issued_signals": sum(row.status == "pending" for row in rows), "settled_signals": len(settled), "correct": correct, "incorrect": len(settled) - correct, "accuracy": correct / len(settled) if settled else None, "coverage": sum(row.status == "pending" for row in rows) / len(rows) if rows else 0}
