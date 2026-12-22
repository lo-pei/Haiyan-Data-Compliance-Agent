"""租户 MCP 服务器 token 的 AES-256-GCM 加密存储（CR-377）。

密钥材料优先级：`IDCA_ASSISTANT_MCP_SECRET_KEY`，留空时用
`SHA-256("idca-assistant-mcp:" + JWT_SECRET)` 派生（避免部署方额外配置）。
生产建议显式设置独立密钥；轮换 / 更改 JWT secret 会使旧密文无法解密（返回空
token，该服务器连接可能失败但不会崩）。
"""

from __future__ import annotations

import base64
import hashlib
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from idca.platform.config import get_settings

_PREFIX = "v1:"
_AAD = b"idca-assistant-mcp-token"


def _key() -> bytes:
    settings = get_settings()
    material = (
        getattr(settings, "assistant_mcp_secret_key", "") or settings.jwt_secret
    )
    return hashlib.sha256(
        ("idca-assistant-mcp:" + material).encode("utf-8")
    ).digest()


def encrypt_secret(value: str) -> str:
    if not value:
        return ""
    nonce = os.urandom(12)
    ciphertext = AESGCM(_key()).encrypt(nonce, value.encode("utf-8"), _AAD)
    return _PREFIX + base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")


def decrypt_secret(token: str) -> str:
    if not token or not token.startswith(_PREFIX):
        return ""
    try:
        raw = base64.urlsafe_b64decode(token[len(_PREFIX) :].encode("ascii"))
        nonce, ciphertext = raw[:12], raw[12:]
        return AESGCM(_key()).decrypt(nonce, ciphertext, _AAD).decode("utf-8")
    except Exception:
        return ""
