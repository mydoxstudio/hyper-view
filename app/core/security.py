import hmac

from fastapi import Header, HTTPException, Query, status

from app.core.config import get_settings


def _matches(provided: str | None, expected: str | None) -> bool:
    return bool(provided and expected and hmac.compare_digest(provided, expected))


def require_private_key(authorization: str | None = Header(default=None)) -> None:
    expected = get_settings().private_api_key
    expected_value = expected.get_secret_value() if expected else None
    token = authorization.removeprefix("Bearer ").strip() if authorization else None
    if not _matches(token, expected_value):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or missing private API key")


def require_ingest_key(x_ingest_key: str | None = Header(default=None)) -> None:
    expected = get_settings().ingest_api_key
    expected_value = expected.get_secret_value() if expected else None
    if not _matches(x_ingest_key, expected_value):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or missing ingestion key")


def websocket_token_is_valid(token: str | None = Query(default=None)) -> bool:
    expected = get_settings().private_api_key
    return _matches(token, expected.get_secret_value() if expected else None)
