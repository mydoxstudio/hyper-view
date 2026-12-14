from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

Timeframe = Literal["5s", "15s", "30s", "1m", "5m", "15m"]
MarketType = Literal["Regular", "OTC"]


class MarketCreate(BaseModel):
    symbol: str = Field(min_length=1, max_length=80)
    market_type: MarketType
    timeframe: Timeframe = "1m"
    enabled: bool = True
    source: str = Field(default="cloud-ingest", max_length=120)

    @field_validator("symbol")
    @classmethod
    def normalize_symbol(cls, value: str) -> str:
        return value.strip().upper()


class MarketUpdate(BaseModel):
    enabled: bool | None = None
    timeframe: Timeframe | None = None


class MarketOut(BaseModel):
    id: str
    symbol: str
    market_type: str
    timeframe: str
    enabled: bool
    source: str
    status: str
    last_event_at: datetime | None

    model_config = {"from_attributes": True}


class TickIn(BaseModel):
    symbol: str = Field(min_length=1, max_length=80)
    market_type: MarketType
    price: float = Field(gt=0)
    timestamp: datetime
    volume: float = Field(default=0, ge=0)
    source: str = Field(default="external-connector", min_length=1, max_length=120)

    @field_validator("symbol")
    @classmethod
    def tick_symbol(cls, value: str) -> str:
        return value.strip().upper()

    @field_validator("timestamp")
    @classmethod
    def timestamp_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("timestamp must include a timezone")
        return value.astimezone(timezone.utc)


class CandleIn(BaseModel):
    symbol: str = Field(min_length=1, max_length=80)
    market_type: MarketType
    timeframe: Timeframe
    open_time: datetime
    open: float = Field(gt=0)
    high: float = Field(gt=0)
    low: float = Field(gt=0)
    close: float = Field(gt=0)
    volume: float = Field(default=0, ge=0)
    is_closed: bool = True
    source_timestamp: datetime | None = None
    source: str = Field(default="external-connector", min_length=1, max_length=120)

    @field_validator("symbol")
    @classmethod
    def candle_symbol(cls, value: str) -> str:
        return value.strip().upper()

    @field_validator("open_time")
    @classmethod
    def candle_timestamp_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("open_time must include a timezone")
        return value.astimezone(timezone.utc)

    @field_validator("source_timestamp")
    @classmethod
    def source_timestamp_timezone(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            raise ValueError("source_timestamp must include a timezone")
        return value.astimezone(timezone.utc) if value else value

    @model_validator(mode="after")
    def valid_ohlc(self) -> "CandleIn":
        if self.high < max(self.open, self.close) or self.low > min(self.open, self.close) or self.high < self.low:
            raise ValueError("high/low must contain open and close")
        return self


class SettingsUpdate(BaseModel):
    confidence_threshold: float = Field(ge=50, le=99)


class SubscriptionMessage(BaseModel):
    action: Literal["subscribe", "unsubscribe"]
    market_ids: list[str] = Field(default_factory=list, max_length=100)
