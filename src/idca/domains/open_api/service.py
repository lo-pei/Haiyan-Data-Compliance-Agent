"""开放接口 API Key 的签发、吊销、校验与限流配置维护。

密钥只在创建时返回一次明文，库里只保存 SHA-256 哈希；权限范围收敛为只读
（review:read / report:read）。按 Key 限流由 `ratelimit` 模块执行；请求级
审计与版本化策略仍属 GA 前工作。
"""

import hashlib
import secrets
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.platform.errors import AppError, NotFoundError, UnauthorizedError
from idca.platform.models import ApiKey

# Key 明文固定前缀，便于在日志/请求头里识别与检索
API_KEY_PREFIX = "idca_sk_"
# 开放接口只允许的只读权限范围；管理类权限（含 apikey:manage）不得下放到 Key
OPEN_API_SCOPES: frozenset[str] = frozenset({"review:read", "report:read"})
DEFAULT_SCOPES: tuple[str, ...] = ("review:read", "report:read")
# 单租户同时有效的 Key 上限，防止失控签发（限流属 GA 前工作）
MAX_ACTIVE_KEYS = 20
# 最近使用时间是旁路信息：60 秒内的重复命中不重复写库
TOUCH_INTERVAL_SECONDS = 60
# 列表展示的前缀长度（含 idca_sk_ 与 8 位随机字符）
PREFIX_LENGTH = 16


def generate_api_key() -> str:
    return API_KEY_PREFIX + secrets.token_urlsafe(32)


def hash_api_key(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def display_prefix(raw: str) -> str:
    return raw[:PREFIX_LENGTH]


def _as_utc(value: datetime) -> datetime:
    """SQLite 读回的时间无时区，按 UTC 解释（写入均为 UTC）。"""
    return value if value.tzinfo else value.replace(tzinfo=UTC)


class ApiKeyService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(
        self,
        *,
        tenant_id: str,
        name: str = "",
        permissions: list[str] | None = None,
        expires_at: datetime | None = None,
        rate_limit_qps: int | None = None,
        daily_quota: int | None = None,
        created_by: str = "",
        created_by_email: str = "",
    ) -> tuple[ApiKey, str]:
        """签发 Key，返回 (记录, 明文)；明文之后不可再取。"""
        scopes = sorted(set(permissions if permissions is not None else DEFAULT_SCOPES))
        if not scopes:
            raise AppError("权限范围不能为空")
        unknown = sorted(set(scopes) - OPEN_API_SCOPES)
        if unknown:
            raise AppError(
                f"不支持的权限范围：{', '.join(unknown)}，"
                f"可选 {', '.join(sorted(OPEN_API_SCOPES))}"
            )

        active = await self.session.scalar(
            select(func.count())
            .select_from(ApiKey)
            .where(ApiKey.tenant_id == tenant_id, ApiKey.revoked_at.is_(None))
        )
        if int(active or 0) >= MAX_ACTIVE_KEYS:
            raise AppError(
                f"有效 API Key 已达上限（{MAX_ACTIVE_KEYS} 个），请先吊销不用的 Key"
            )

        raw = generate_api_key()
        key = ApiKey(
            tenant_id=tenant_id,
            name=(name.strip() or "未命名")[:100],
            key_prefix=display_prefix(raw),
            key_hash=hash_api_key(raw),
            permissions=scopes,
            created_by=created_by,
            created_by_email=created_by_email,
            expires_at=expires_at,
            rate_limit_qps=rate_limit_qps,
            daily_quota=daily_quota,
        )
        self.session.add(key)
        await self.session.commit()
        return key, raw

    async def list_keys(self, tenant_id: str) -> list[ApiKey]:
        rows = await self.session.scalars(
            select(ApiKey)
            .where(ApiKey.tenant_id == tenant_id)
            .order_by(ApiKey.created_at.desc(), ApiKey.id.desc())
        )
        return list(rows)

    async def get(self, tenant_id: str, key_id: str) -> ApiKey:
        key = await self.session.scalar(
            select(ApiKey).where(ApiKey.tenant_id == tenant_id, ApiKey.id == key_id)
        )
        if key is None:
            raise NotFoundError("API Key 不存在")
        return key

    async def revoke(self, tenant_id: str, key_id: str) -> ApiKey:
        """吊销后立即失效；已吊销的重复调用保持幂等。"""
        key = await self.get(tenant_id, key_id)
        if key.revoked_at is None:
            key.revoked_at = datetime.now(UTC)
            await self.session.commit()
        return key

    async def update_limits(
        self,
        tenant_id: str,
        key_id: str,
        *,
        changes: dict[str, int | None],
    ) -> tuple[ApiKey, dict[str, int | None]]:
        """调整 Key 级限流覆盖；字段显式传 null 表示回落全局配置。

        返回 (更新后的记录, 变更前的旧值快照)，供审计留痕。
        """
        unknown = sorted(set(changes) - {"rate_limit_qps", "daily_quota"})
        if unknown or not changes:
            raise AppError("没有可更新的限流配置")
        key = await self.get(tenant_id, key_id)
        if key.revoked_at is not None:
            raise AppError("已吊销的 API Key 不能调整限流")
        before = {name: getattr(key, name) for name in changes}
        for name, value in changes.items():
            setattr(key, name, value)
        await self.session.commit()
        await self.session.refresh(key)
        return key, before

    async def authenticate(self, raw: str) -> ApiKey:
        """按明文校验 Key；成功时顺带刷新 last_used_at（60 秒节流）。"""
        if not raw.startswith(API_KEY_PREFIX):
            raise UnauthorizedError("API Key 无效或已失效")
        key = await self.session.scalar(
            select(ApiKey).where(ApiKey.key_hash == hash_api_key(raw))
        )
        if key is None:
            raise UnauthorizedError("API Key 无效或已失效")
        if key.revoked_at is not None:
            raise UnauthorizedError("API Key 已吊销")
        now = datetime.now(UTC)
        if key.expires_at is not None and _as_utc(key.expires_at) <= now:
            raise UnauthorizedError("API Key 已过期")
        if (
            key.last_used_at is None
            or (now - _as_utc(key.last_used_at)).total_seconds() >= TOUCH_INTERVAL_SECONDS
        ):
            key.last_used_at = now
            await self.session.commit()
        return key