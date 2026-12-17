import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID

import bcrypt
import jwt
from jwt import PyJWTError
from pydantic import ValidationError

from backend.core.config import get_settings
from backend.models.schemas import TokenData

settings = get_settings()

ALGORITHM = "HS256"
BCRYPT_MAX_BYTES = 72
FULL_PASSWORD_HASH_PREFIX = "bcrypt-sha256:"


def hash_password(plain_password: str) -> str:
    digest = hashlib.sha256(plain_password.encode("utf-8")).hexdigest().encode("ascii")
    return FULL_PASSWORD_HASH_PREFIX + bcrypt.hashpw(digest, bcrypt.gensalt()).decode("ascii")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    pw_bytes = plain_password.encode("utf-8")
    if hashed_password.startswith(FULL_PASSWORD_HASH_PREFIX):
        digest = hashlib.sha256(pw_bytes).hexdigest().encode("ascii")
        return bcrypt.checkpw(digest, hashed_password.removeprefix(FULL_PASSWORD_HASH_PREFIX).encode("ascii"))
    # Legacy hashes can verify only the exact byte sequence bcrypt stored.
    return len(pw_bytes) <= BCRYPT_MAX_BYTES and bcrypt.checkpw(pw_bytes, hashed_password.encode("utf-8"))


def create_access_token(user_id: UUID, role: str, session_id: UUID | None = None) -> str:
    expire = datetime.now(timezone.utc) + timedelta(minutes=settings.access_token_expire_minutes)
    payload = {
        "sub": str(user_id),
        "role": role,
        "exp": expire,
    }
    if session_id is not None:
        payload["sid"] = str(session_id)
    return jwt.encode(payload, settings.jwt_secret, algorithm=ALGORITHM)


def generate_refresh_token() -> str:
    return secrets.token_urlsafe(32)


def hash_refresh_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def decode_access_token(token: str) -> TokenData | None:
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[ALGORITHM])
        user_id: str | None = payload.get("sub")
        role: str | None = payload.get("role")
        if user_id is None:
            return None
        return TokenData(user_id=UUID(user_id), role=role, session_id=payload.get("sid"))
    except (PyJWTError, ValueError, ValidationError):
        return None
