from dataclasses import dataclass


@dataclass(frozen=True)
class AnalysisResult:
    direction: str
    probability: float | None
    trend: str
    explanation: str
    indicators: dict[str, float | str | list[str] | None]
    data_quality: str


def _ema(values: list[float], period: int) -> float:
    multiplier = 2 / (period + 1)
    result = values[0]
    for value in values[1:]:
        result = (value * multiplier) + (result * (1 - multiplier))
    return result


def _rsi(values: list[float], period: int = 14) -> float | None:
    if len(values) <= period:
        return None
    changes = [values[index] - values[index - 1] for index in range(len(values) - period, len(values))]
    gains = [change for change in changes if change > 0]
    losses = [-change for change in changes if change < 0]
    average_gain = sum(gains) / period
    average_loss = sum(losses) / period
    if average_loss == 0:
        return 100.0
    return 100 - (100 / (1 + average_gain / average_loss))


def analyze_closed_candles(rows: list[dict]) -> AnalysisResult:
    """Transparent rules analysis. It never claims calibrated model probability."""
    if len(rows) < 55:
        return AnalysisResult("NO SIGNAL", None, "Neutral", "At least 55 closed candles are required.", {}, "insufficient")
    required = {"open", "high", "low", "close"}
    if any(not required.issubset(row) or any(row[key] is None for key in required) for row in rows):
        return AnalysisResult("NO SIGNAL", None, "Neutral", "Candle data is incomplete.", {}, "invalid")
    close = [float(row["close"]) for row in rows]
    ema9, ema21, ema50 = _ema(close, 9), _ema(close, 21), _ema(close, 50)
    rsi = _rsi(close)
    macd = _ema(close, 12) - _ema(close, 26)
    ranges = [max(float(rows[index]["high"]) - float(rows[index]["low"]), abs(float(rows[index]["high"]) - close[index - 1]), abs(float(rows[index]["low"]) - close[index - 1])) for index in range(1, len(rows))]
    atr = sum(ranges[-14:]) / 14
    latest, previous = rows[-1], rows[-2]
    body = abs(float(latest["close"]) - float(latest["open"]))
    candle_range = max(float(latest["high"]) - float(latest["low"]), 1e-12)
    patterns: list[str] = []
    if body / candle_range < 0.1:
        patterns.append("Doji")
    if latest["close"] > latest["open"] and previous["close"] < previous["open"] and latest["open"] <= previous["close"] and latest["close"] >= previous["open"]:
        patterns.append("Bullish Engulfing")
    if latest["close"] < latest["open"] and previous["close"] > previous["open"] and latest["open"] >= previous["close"] and latest["close"] <= previous["open"]:
        patterns.append("Bearish Engulfing")
    bullish = ema9 > ema21 > ema50
    bearish = ema9 < ema21 < ema50
    trend = "Bullish" if bullish else "Bearish" if bearish else "Neutral"
    up, down = int(bullish) * 2, int(bearish) * 2
    up += int(macd > 0) + int(rsi is not None and 52 <= rsi < 70) + int("Bullish Engulfing" in patterns)
    down += int(macd < 0) + int(rsi is not None and 30 < rsi <= 48) + int("Bearish Engulfing" in patterns)
    indicators: dict[str, float | str | list[str] | None] = {"rsi_14": rsi, "ema_9": ema9, "ema_21": ema21, "ema_50": ema50, "macd": macd, "atr_14": atr, "support_20": min(float(row["low"]) for row in rows[-20:]), "resistance_20": max(float(row["high"]) for row in rows[-20:]), "patterns": patterns}
    if max(up, down) < 4 or up == down:
        return AnalysisResult("NO SIGNAL", None, trend, "Technical checks do not agree strongly enough.", indicators, "ready")
    candidate = "UP" if up > down else "DOWN"
    # This is explicitly an agreement score, not calibrated predictive probability.
    agreement = min(50 + max(up, down) * 8, 82)
    return AnalysisResult(candidate, float(agreement), trend, f"{candidate} technical confluence is uncalibrated and must pass the production signal gate.", indicators, "ready")
