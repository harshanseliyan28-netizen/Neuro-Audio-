"""Clerk JWT verification, device credential verification, and pairing rate limits."""

import hashlib
import hmac
import secrets
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

import jwt
from fastapi import Depends, Header, HTTPException
from jwt import PyJWKClient

from .config import settings
from .db import DeviceRow, UserRow, get_db
from .security import SecurityValidationError, validate_token_id

PAIRING_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

_jwks_client: Optional[PyJWKClient] = None
_jwks_url_cached: str = ""


def _get_jwks_client() -> PyJWKClient:
    global _jwks_client, _jwks_url_cached
    url = settings.effective_clerk_jwks_url
    if not url:
        raise HTTPException(
            status_code=503,
            detail="Clerk authentication is not configured on this server.",
        )
    if _jwks_client is None or _jwks_url_cached != url:
        _jwks_client = PyJWKClient(url, cache_keys=True, lifespan=3600)
        _jwks_url_cached = url
    return _jwks_client


@dataclass
class ClerkPrincipal:
    clerk_user_id: str
    email: Optional[str] = None


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def generate_pairing_code() -> str:
    chars = [secrets.choice(PAIRING_ALPHABET) for _ in range(8)]
    return f"{''.join(chars[:4])}-{''.join(chars[4:])}"


def normalize_pairing_code(code: str) -> str:
    cleaned = "".join(ch for ch in code.upper().strip() if ch.isalnum())
    if len(cleaned) != 8:
        raise HTTPException(status_code=400, detail="Invalid pairing code format.")
    return f"{cleaned[:4]}-{cleaned[4:]}"


def generate_device_secret() -> str:
    return secrets.token_urlsafe(32)


def verify_clerk_jwt(token: str) -> ClerkPrincipal:
    """Verify Clerk JWT signature, issuer, audience (if configured), and expiration."""
    if not settings.auth_configured:
        raise HTTPException(
            status_code=503,
            detail="Clerk authentication is not configured on this server.",
        )

    try:
        jwks_client = _get_jwks_client()
        signing_key = jwks_client.get_signing_key_from_jwt(token)

        decode_kwargs: dict = {
            "algorithms": ["RS256"],
            "issuer": settings.clerk_issuer.strip().rstrip("/"),
            "options": {"require": ["exp", "sub", "iss"]},
        }
        if settings.clerk_audience.strip():
            decode_kwargs["audience"] = settings.clerk_audience.strip()
        else:
            decode_kwargs["options"]["verify_aud"] = False

        payload = jwt.decode(token, signing_key.key, **decode_kwargs)
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(status_code=401, detail="Authentication token has expired.") from exc
    except jwt.InvalidIssuerError as exc:
        raise HTTPException(status_code=401, detail="Invalid authentication token issuer.") from exc
    except jwt.InvalidAudienceError as exc:
        raise HTTPException(status_code=401, detail="Invalid authentication token audience.") from exc
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=401, detail="Invalid authentication token.") from exc

    sub = payload.get("sub")
    if not sub or not isinstance(sub, str):
        raise HTTPException(status_code=401, detail="Authentication token missing subject.")

    email = payload.get("email") if isinstance(payload.get("email"), str) else None
    _upsert_user(sub, email)
    return ClerkPrincipal(clerk_user_id=sub, email=email)


def _upsert_user(clerk_user_id: str, email: Optional[str]) -> None:
    now = datetime.now(timezone.utc)
    with get_db() as db:
        row = db.get(UserRow, clerk_user_id)
        if row is None:
            row = UserRow(
                clerk_user_id=clerk_user_id,
                email=email,
                created_at=now,
                last_seen_at=now,
            )
            db.add(row)
        else:
            row.last_seen_at = now
            if email and not row.email:
                row.email = email
        db.commit()


def require_clerk_user(authorization: Optional[str] = Header(default=None)) -> ClerkPrincipal:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing Bearer authentication token.")
    token = authorization[len("Bearer "):].strip()
    if not token:
        raise HTTPException(status_code=401, detail="Empty authentication token.")
    return verify_clerk_jwt(token)


def optional_clerk_user(authorization: Optional[str] = Header(default=None)) -> Optional[ClerkPrincipal]:
    if not authorization:
        return None
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Invalid Authorization header format.")
    token = authorization[len("Bearer "):].strip()
    if not token:
        return None
    return verify_clerk_jwt(token)


def verify_device_credentials(authorization: Optional[str]) -> DeviceRow:
    """Verify agent 'Bearer <device_id>.<secret>' against non-revoked DeviceRow."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing device credential.")
    raw = authorization[len("Bearer "):].strip()
    device_id, sep, secret = raw.partition(".")
    if not sep or not device_id or not secret:
        raise HTTPException(status_code=401, detail="Malformed device credential.")

    try:
        validate_token_id(device_id)
    except SecurityValidationError as exc:
        raise HTTPException(status_code=401, detail="Invalid device identifier.") from exc

    with get_db() as db:
        device = db.get(DeviceRow, device_id)
        if device is None or device.revoked_at is not None:
            raise HTTPException(status_code=401, detail="Device credential is invalid or revoked.")
        expected = device.credential_hash
        provided = hash_token(secret)
        if not hmac.compare_digest(expected, provided):
            raise HTTPException(status_code=401, detail="Device credential verification failed.")
        return device


class SlidingWindowRateLimiter:
    """In-memory sliding-window rate limiter for pairing endpoints."""

    def __init__(self, max_requests: int, window_seconds: int) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> None:
        now = time.monotonic()
        bucket = self._hits[key]
        cutoff = now - self.window_seconds
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= self.max_requests:
            raise HTTPException(
                status_code=429,
                detail="Too many pairing attempts. Please wait a minute and try again.",
            )
        bucket.append(now)


pair_code_limiter = SlidingWindowRateLimiter(max_requests=10, window_seconds=60)
pair_exchange_limiter = SlidingWindowRateLimiter(max_requests=8, window_seconds=60)
