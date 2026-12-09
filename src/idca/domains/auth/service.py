import math
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.platform.audit import AuditContext, record_audit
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
    def __init__(self, session: AsyncSession, context: AuditContext | None = None) -> None:
        self.session = session
        self.context = context

    async def _audit(
        self,
        event: str,
        *,
        tenant_id: str = "",
        actor_id: str = "",
        actor_email: str = "",
        detail: dict | None = None,
    ) -> None:
        await record_audit(
            self.session,
            event=event,
            context=self.context,
            tenant_id=tenant_id,
            actor_id=actor_id,
            actor_email=actor_email,
            detail=detail,
        )

    async def authenticate(self, email: str, password: str) -> User:
        normalized = email.strip().lower()
        user = await self.session.scalar(select(User).where(User.email == normalized))
        if user is None:
            await self._audit("login_failed", actor_email=normalized, detail={"reason": "unknown"})
            raise UnauthorizedError("邮箱或密码错误")

        now = datetime.now(UTC)
        locked_until = _aware(user.locked_until)
        if locked_until is not None and locked_until > now:
            minutes = max(1, math.ceil((locked_until - now).total_seconds() / 60))
            await self._audit(
                "login_failed",
                tenant_id=user.tenant_id,
                actor_id=user.id,
                actor_email=user.email,
                detail={"reason": "locked", "minutes": minutes},
            )
            raise UnauthorizedError(f"账号已锁定，请 {minutes} 分钟后重试")

        if not user.is_active:
            await self._audit(
                "login_failed",
                tenant_id=user.tenant_id,
                actor_id=user.id,
                actor_email=user.email,
                detail={"reason": "inactive"},
            )
            raise UnauthorizedError("邮箱或密码错误")
        if not verify_password(password, user.password_hash):
            locked = await self._record_failure(user)
            # 先取好字段：审计写失败会回滚并让 ORM 对象过期，后续不能再读属性
            tenant_id, actor_id, actor_email = user.tenant_id, user.id, user.email
            await self._audit(
                "login_failed",
                tenant_id=tenant_id,
                actor_id=actor_id,
                actor_email=actor_email,
                detail={"reason": "bad_password"},
            )
            if locked:
                await self._audit(
                    "account_locked",
                    tenant_id=tenant_id,
                    actor_id=actor_id,
                    actor_email=actor_email,
                    detail={"minutes": get_settings().login_lock_minutes},
                )
            raise UnauthorizedError("邮箱或密码错误")

        if user.failed_attempts or user.locked_until is not None:
            user.failed_attempts = 0
            user.locked_until = None
            await self.session.commit()
        return user

    async def unlock_login(
        self, email: str, *, dry_run: bool = False
    ) -> tuple[User | None, bool]:
        """运维解锁：清零失败次数与锁定时间。

        返回 (账号, 是否需要解锁)；dry_run 只判断不落库，也不写审计；
        仅在实际发生清零时写 `account_unlocked` 审计。
        """
        normalized = (email or "").strip().lower()
        user = await self.session.scalar(select(User).where(User.email == normalized))
        if user is None:
            return None, False
        needs_unlock = user.locked_until is not None or (user.failed_attempts or 0) > 0
        if needs_unlock and not dry_run:
            user.failed_attempts = 0
            user.locked_until = None
            await self.session.commit()
            await self._audit(
                "account_unlocked",
                tenant_id=user.tenant_id,
                actor_id=user.id,
                actor_email="ops-script",
                detail={"target_email": user.email},
            )
        return user, needs_unlock

    async def list_locked_accounts(self) -> list[User]:
        """当前处于锁定期的账号（按锁定截止时间升序）。"""
        now = datetime.now(UTC)
        rows = await self.session.scalars(
            select(User)
            .where(User.locked_until.is_not(None))
            .order_by(User.locked_until)
        )
        return [user for user in rows if (_aware(user.locked_until) or now) > now]

    async def audit_login_success(self, user: User) -> None:
        """登录成功的流水放在路由层最后写，避免审计失败牵连已签发的响应。"""
        await self._audit(
            "login_success",
            tenant_id=user.tenant_id,
            actor_id=user.id,
            actor_email=user.email,
        )

    async def _record_failure(self, user: User) -> bool:
        """累计失败次数，达到阈值即锁定；返回本次是否触发锁定。"""
        settings = get_settings()
        user.failed_attempts = (user.failed_attempts or 0) + 1
        locked = user.failed_attempts >= settings.login_max_attempts
        if locked:
            user.locked_until = datetime.now(UTC) + timedelta(
                minutes=settings.login_lock_minutes
            )
            # 计数清零，锁定期结束后重新从 0 开始累计
            user.failed_attempts = 0
        await self.session.commit()
        return locked

    async def is_refresh_revoked(self, jti: str | None) -> bool:
        if not jti:
            return False
        return await self.session.get(RevokedToken, jti) is not None

    async def revoke_refresh(self, payload: dict, reason: str = "logout") -> None:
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
        await self._audit(
            "token_revoked",
            tenant_id=payload.get("tid", ""),
            actor_id=payload.get("sub", ""),
            detail={"reason": reason},
        )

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

    async def sync_role_presets(self) -> int:
        """把内置角色定义同步到库，返回更新条数。

        项目没有角色编辑入口，预置权限随版本升级时要能作用到已存在的租户；
        只更新 code 命中预置的角色，自建角色不受影响。
        """
        roles = list(await self.session.scalars(select(Role).where(Role.code.in_(ROLE_PRESETS))))
        changed = 0
        for role in roles:
            preset = sorted(ROLE_PRESETS[role.code])
            name = ROLE_NAMES.get(role.code, role.code)
            if sorted(role.permissions or []) == preset and role.name == name:
                continue
            role.permissions = preset
            role.name = name
            changed += 1
        if changed:
            await self.session.commit()
        return changed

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
