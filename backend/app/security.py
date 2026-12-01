"""Password hashing and token handling."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.config import Settings, resolve_jwt_secret

_hasher = PasswordHasher()
JWT_ALGORITHM = "HS256"
# A pre-computed hash used to equalise timing when the e-mail address is unknown.
_DUMMY_HASH = _hasher.hash("researchpilot-timing-equaliser")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def password_needs_rehash(password_hash: str) -> bool:
    try:
        return _hasher.check_needs_rehash(password_hash)
    except InvalidHashError:
        return False


def create_access_token(settings: Settings, user_id: str, token_version: int) -> tuple[str, int]:
    now = datetime.now(UTC)
    expires = now + timedelta(minutes=settings.access_token_minutes)
    payload = {
        "sub": user_id,
        "type": "access",
        "ver": token_version,
        "iat": int(now.timestamp()),
        "exp": int(expires.timestamp()),
        "jti": uuid.uuid4().hex,
    }
    token = jwt.encode(payload, resolve_jwt_secret(settings), algorithm=JWT_ALGORITHM)
    return token, settings.access_token_minutes * 60


def decode_access_token(settings: Settings, token: str) -> dict[str, Any] | None:
    try:
        payload = jwt.decode(
            token,
            resolve_jwt_secret(settings),
            algorithms=[JWT_ALGORITHM],
            options={"require": ["exp", "sub", "type", "iat"]},
        )
    except jwt.PyJWTError:
        return None
    if payload.get("type") != "access":
        return None
    return payload


def new_opaque_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
