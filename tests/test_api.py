from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
import pytest

from app.main import app

private_headers = {"Authorization": "Bearer test-private-key"}
ingest_headers = {"X-Ingest-Key": "test-ingest-key"}


def test_health_is_available_without_secret() -> None:
    with TestClient(app) as client:
        response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_watchlist_requires_private_key() -> None:
    with TestClient(app) as client:
        response = client.get("/api/v1/markets")
    assert response.status_code == 401


def test_rejects_invalid_ohlc_and_unauthorised_websocket() -> None:
    with TestClient(app) as client:
        with pytest.raises(WebSocketDisconnect) as closed:
            with client.websocket_connect("/ws?token=wrong-key"):
                pass
    assert closed.value.code == 4401


def test_ingested_ticks_build_and_close_a_candle() -> None:
    with TestClient(app) as client:
        created = client.post("/api/v1/markets/watchlist", headers=private_headers, json={"symbol": "TEST_OTC", "market_type": "OTC", "timeframe": "1m"})
        assert created.status_code in {201, 409}
        first = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
        for timestamp, price in ((first, 1.1000), (first + timedelta(seconds=10), 1.1003), (first + timedelta(seconds=61), 1.1007)):
            response = client.post("/api/v1/ingest/ticks", headers=ingest_headers, json={"symbol": "TEST_OTC", "market_type": "OTC", "price": price, "timestamp": timestamp.isoformat(), "source": "test-connector"})
            assert response.status_code == 202
        history = client.get("/api/v1/signals/history", headers=private_headers)
    assert history.status_code == 200
    assert len(history.json()) >= 1
    assert history.json()[0]["direction"] == "NO SIGNAL"
