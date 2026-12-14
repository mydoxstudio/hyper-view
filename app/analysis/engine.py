from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class AnalysisResult:
    direction: str
    probability: float | None
    trend: str
    explanation: str
    indicators: dict[str, float | str | list[str] | None]
    data_quality: str


def _ema(values: pd.Series, period: int) -> float:
    return float(values.ewm(span=period, adjust=False).mean().iloc[-1])


def _rsi(values: pd.Series, period: int = 14) -> float | None:
    delta = values.diff()
    gain = delta.clip(lower=0).rolling(period).mean()
    loss = -delta.clip(upper=0).rolling(period).mean()
    if pd.isna(loss.iloc[-1]) or pd.isna(gain.iloc[-1]):
        return None
    if loss.iloc[-1] == 0:
        return 100.0
    return float(100 - (100 / (1 + gain.iloc[-1] / loss.iloc[-1])))


def analyze_closed_candles(rows: list[dict]) -> AnalysisResult:
    """Transparent rules analysis. It never claims calibrated model probability."""
    if len(rows) < 55:
        return AnalysisResult("NO SIGNAL", None, "Neutral", "At least 55 closed candles are required.", {}, "insufficient")
    frame = pd.DataFrame(rows)
    required = {"open", "high", "low", "close"}
    if not required.issubset(frame) or frame[list(required)].isna().any().any():
        return AnalysisResult("NO SIGNAL", None, "Neutral", "Candle data is incomplete.", {}, "invalid")
    close = frame["close"].astype(float)
    ema9, ema21, ema50 = _ema(close, 9), _ema(close, 21), _ema(close, 50)
    rsi = _rsi(close)
    macd = _ema(close, 12) - _ema(close, 26)
    true_range = pd.concat([frame.high - frame.low, (frame.high - frame.close.shift()).abs(), (frame.low - frame.close.shift()).abs()], axis=1).max(axis=1)
    atr = float(true_range.rolling(14).mean().iloc[-1])
    latest, previous = frame.iloc[-1], frame.iloc[-2]
    body = abs(float(latest.close - latest.open))
    candle_range = max(float(latest.high - latest.low), np.finfo(float).eps)
    patterns: list[str] = []
    if body / candle_range < 0.1:
        patterns.append("Doji")
    if latest.close > latest.open and previous.close < previous.open and latest.open <= previous.close and latest.close >= previous.open:
        patterns.append("Bullish Engulfing")
    if latest.close < latest.open and previous.close > previous.open and latest.open >= previous.close and latest.close <= previous.open:
        patterns.append("Bearish Engulfing")
    bullish = ema9 > ema21 > ema50
    bearish = ema9 < ema21 < ema50
    trend = "Bullish" if bullish else "Bearish" if bearish else "Neutral"
    up, down = int(bullish) * 2, int(bearish) * 2
    up += int(macd > 0) + int(rsi is not None and 52 <= rsi < 70) + int("Bullish Engulfing" in patterns)
    down += int(macd < 0) + int(rsi is not None and 30 < rsi <= 48) + int("Bearish Engulfing" in patterns)
    indicators: dict[str, float | str | list[str] | None] = {"rsi_14": rsi, "ema_9": ema9, "ema_21": ema21, "ema_50": ema50, "macd": macd, "atr_14": atr, "support_20": float(frame.low.tail(20).min()), "resistance_20": float(frame.high.tail(20).max()), "patterns": patterns}
    if max(up, down) < 4 or up == down:
        return AnalysisResult("NO SIGNAL", None, trend, "Technical checks do not agree strongly enough.", indicators, "ready")
    candidate = "UP" if up > down else "DOWN"
    # This is explicitly an agreement score, not calibrated predictive probability.
    agreement = min(50 + max(up, down) * 8, 82)
    return AnalysisResult(candidate, float(agreement), trend, f"{candidate} technical confluence is uncalibrated and must pass the production signal gate.", indicators, "ready")
