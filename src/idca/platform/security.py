import uuid
from datetime import UTC, datetime, timedelta

import jwt
from pwdlib import PasswordHash

from idca.platform.config import get_settings
from idca.platform.errors import UnauthorizedError

_hasher = PasswordHash.recommended()

# 浏览器侧凭证走 Cookie，不再落到 localStorage
ACCESS_COOKIE = "idca_access"
REFRESH_COOKIE = "idca_refresh"


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    return _hasher.verify(password, password_hash)


def create_access_token(user_id: str, tenant_id: str, roles: list[str]) -> tuple[str, int]:
    settings = get_settings()
    expires_in = settings.access_token_minutes * 60
    now = datetime.now(UTC)
    payload = {
        "sub": user_id,
        "tid": tenant_id,
        "roles": roles,
        "typ": "access",
        "jti": str(uuid.uuid4()),
        "iat": now,
        "exp": now + timedelta(seconds=expires_in),
    }
    token = jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)
    return token, expires_in


def create_refresh_token(user_id: str, tenant_id: str) -> tuple[str, int]:
    settings = get_settings()
    expires_in = settings.refresh_token_days * 24 * 3600
    now = datetime.now(UTC)
    payload = {
        "sub": user_id,
        "tid": tenant_id,
        "typ": "refresh",
        # jti 是吊销名单的主键：登出与轮换按它作废旧刷新令牌
        "jti": str(uuid.uuid4()),
        "iat": now,
        "exp": now + timedelta(seconds=expires_in),
    }
    token = jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)
    return token, expires_in


def _decode(token: str, expected_type: str) -> dict:
    settings = get_settings()
    try:
        payload = jwt.decode(
            token, settings.jwt_secret, algorithms=[settings.jwt_algorithm]
        )
    except jwt.PyJWTError as exc:
        raise UnauthorizedError("凭证无效或已过期") from exc
    if payload.get("typ", "access") != expected_type:
        raise UnauthorizedError("凭证类型不匹配")
    return payload


def decode_access_token(token: str) -> dict:
    return _decode(token, "access")


def decode_refresh_token(token: str) -> dict:
    return _decode(token, "refresh")
