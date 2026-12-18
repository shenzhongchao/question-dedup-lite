"""Authentication utilities: admin signed cookie session and X-API-Key."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from datetime import UTC, datetime

from fastapi import Cookie, Depends, Header, HTTPException, status
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import ApiKey
from app.db.session import get_db_session

SESSION_COOKIE_NAME = "qdedup_session"
SESSION_MAX_AGE_SECONDS = 7 * 24 * 3600
_api_key_last_touched: dict[int, float] = {}


def _get_serializer() -> URLSafeTimedSerializer:
    settings = get_settings()
    return URLSafeTimedSerializer(settings.session_secret, salt="qdedup-admin-session")


def create_session_token(username: str = "admin") -> str:
    return _get_serializer().dumps({"sub": username})


def verify_session_token(token: str) -> str | None:
    try:
        data = _get_serializer().loads(token, max_age=SESSION_MAX_AGE_SECONDS)
        sub = data.get("sub")
        return str(sub) if sub else None
    except (BadSignature, SignatureExpired):
        return None


def verify_admin_password(password: str) -> bool:
    expected = get_settings().admin_password
    return hmac.compare_digest(password.encode("utf-8"), expected.encode("utf-8"))


def generate_api_key() -> tuple[str, str, str]:
    """Return (plaintext_key, key_prefix, sha256_hex_hash)."""
    raw = f"qdk_{secrets.token_urlsafe(32)}"
    prefix = raw[:12]
    key_hash = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return raw, prefix, key_hash


def hash_api_key(plaintext: str) -> str:
    return hashlib.sha256(plaintext.encode("utf-8")).hexdigest()


async def require_auth(
    session: AsyncSession = Depends(get_db_session),
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    qdedup_session: str | None = Cookie(default=None, alias=SESSION_COOKIE_NAME),
) -> str:
    """Allow either valid X-API-Key or valid admin session cookie."""
    if x_api_key:
        key_hash = hash_api_key(x_api_key.strip())
        api_key = await session.scalar(
            select(ApiKey).where(ApiKey.key_hash == key_hash, ApiKey.is_active.is_(True))
        )
        if api_key is not None:
            interval = get_settings().api_key_touch_interval_seconds
            now_mono = time.monotonic()
            last_touched = _api_key_last_touched.get(api_key.id)
            if interval <= 0 or last_touched is None or (now_mono - last_touched) >= interval:
                api_key.last_used_at = datetime.now(UTC)
                await session.commit()
                _api_key_last_touched[api_key.id] = now_mono
            return f"api_key:{api_key.name}"
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or inactive API key",
        )

    if qdedup_session:
        sub = verify_session_token(qdedup_session)
        if sub:
            return f"session:{sub}"

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required (X-API-Key or admin session)",
    )
