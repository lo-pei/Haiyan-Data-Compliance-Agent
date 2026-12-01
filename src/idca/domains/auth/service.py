import math
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.platform.config import get_settings
from idca.platform.errors import UnauthorizedError
from idca.platform.models import RevokedToken, Role, User, UserRole
from idca.platform.permissions import ROLE_NAMES, ROLE_PRESETS
from idca.platform.security import hash_password, verify_password


def _aware(value: datetime | None) -> datetime | None:
    """SQLite 不保存时区，读回来是 naive，比较前统一按 UTC 处理。"""
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


class AuthService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def authenticate(self, email: str, password: str) -> User:
        user = await self.session.scalar(select(User).where(User.email == email.strip().lower()))
        if user is None:
            raise UnauthorizedError("邮箱或密码错误")

        now = datetime.now(UTC)
        locked_until = _aware(user.locked_until)
        if locked_until is not None and locked_until > now:
            minutes = max(1, math.ceil((locked_until - now).total_seconds() / 60))
            raise UnauthorizedError(f"账号已锁定，请 {minutes} 分钟后重试")

        if not user.is_active:
            raise UnauthorizedError("邮箱或密码错误")
        if not verify_password(password, user.password_hash):
            await self._record_failure(user)
            raise UnauthorizedError("邮箱或密码错误")

        if user.failed_attempts or user.locked_until is not None:
            user.failed_attempts = 0
            user.locked_until = None
            await self.session.commit()
        return user

    async def _record_failure(self, user: User) -> None:
        settings = get_settings()
        user.failed_attempts = (user.failed_attempts or 0) + 1
        if user.failed_attempts >= settings.login_max_attempts:
            user.locked_until = datetime.now(UTC) + timedelta(
                minutes=settings.login_lock_minutes
            )
            # 计数清零，锁定期结束后重新从 0 开始累计
            user.failed_attempts = 0
        await self.session.commit()

    async def is_refresh_revoked(self, jti: str | None) -> bool:
        if not jti:
            return False
        return await self.session.get(RevokedToken, jti) is not None

    async def revoke_refresh(self, payload: dict) -> None:
        """把刷新令牌的 jti 写入吊销名单；旧版本无 jti 的令牌不做记录。"""
        jti = payload.get("jti")
        if not jti or await self.session.get(RevokedToken, jti):
            return
        now = datetime.now(UTC)
        # 顺手清理已经过期、不可能再被重放的记录
        await self.session.execute(delete(RevokedToken).where(RevokedToken.expires_at < now))
        exp = payload.get("exp")
        expires_at = datetime.fromtimestamp(exp, UTC) if exp else now
        self.session.add(
            RevokedToken(
                jti=jti,
                user_id=payload.get("sub", ""),
                tenant_id=payload.get("tid", ""),
                expires_at=expires_at,
            )
        )
        await self.session.commit()

    async def ensure_roles(self, tenant_id: str) -> dict[str, Role]:
        roles = (
            await self.session.scalars(select(Role).where(Role.tenant_id == tenant_id))
        ).all()
        by_code = {role.code: role for role in roles}
        for code, permissions in ROLE_PRESETS.items():
            if code in by_code:
                continue
            role = Role(
                tenant_id=tenant_id,
                code=code,
                name=ROLE_NAMES.get(code, code),
                permissions=permissions,
            )
            self.session.add(role)
            by_code[code] = role
        await self.session.flush()
        return by_code

    async def create_user(
        self,
        tenant_id: str,
        email: str,
        password: str,
        display_name: str = "",
        role_codes: tuple[str, ...] = ("tenant_admin",),
        is_superuser: bool = False,
    ) -> User:
        normalized = email.strip().lower()
        if await self.session.scalar(select(User).where(User.email == normalized)):
            raise ValueError(f"邮箱已存在：{normalized}")

        roles = await self.ensure_roles(tenant_id)
        unknown = [code for code in role_codes if code not in roles]
        if unknown:
            raise ValueError(f"未知角色：{', '.join(unknown)}")

        user = User(
            tenant_id=tenant_id,
            email=normalized,
            password_hash=hash_password(password),
            display_name=display_name,
            is_superuser=is_superuser,
        )
        self.session.add(user)
        await self.session.flush()
        for code in role_codes:
            self.session.add(UserRole(user_id=user.id, role_id=roles[code].id))
        await self.session.commit()
        await self.session.refresh(user)
        return user

    async def bootstrap(self, tenant_id: str, email: str, password: str) -> User | None:
        """首次启动创建管理员；已存在同邮箱用户则跳过。"""
        if not email or not password:
            return None
        if await self.session.scalar(select(User).where(User.email == email.strip().lower())):
            return None
        return await self.create_user(
            tenant_id=tenant_id,
            email=email,
            password=password,
            display_name="初始管理员",
            role_codes=("tenant_admin",),
            is_superuser=True,
        )
