from abc import ABC, abstractmethod
from collections.abc import AsyncIterator

from app.schemas import TickIn


class MarketDataProvider(ABC):
    """A provider contract. Production providers must be authorised and source-labelled."""

    name: str

    @abstractmethod
    async def stream_ticks(self, symbols: list[str]) -> AsyncIterator[TickIn]:
        raise NotImplementedError


class QuotexProvider(MarketDataProvider):
    """Reserved for an authorised Quotex integration; no undocumented connection is implemented."""

    name = "quotex-unconfigured"

    async def stream_ticks(self, symbols: list[str]) -> AsyncIterator[TickIn]:
        raise RuntimeError("No authorised Quotex provider is configured")
        yield  # pragma: no cover
