import base64
import binascii
import math
import re
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.platform.audit import AuditContext, record_audit
from idca.platform.config import get_settings
from idca.platform.errors import UnauthorizedError
from idca.platform.models import RevokedToken, Role, User, UserRole
from idca.platform.permissions import ROLE_NAMES, ROLE_PRESETS
from idca.platform.security import hash_password, verify_password

PASSWORD_MIN_LENGTH = 8

# 资料字段校验（CR-356）：邮箱形态、头像 data URL 前缀与解码后大小上限
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_AVATAR_PREFIXES = (
    "data:image/png;base64,",
    "data:image/jpeg;base64,",
    "data:image/jpg;base64,",
    "data:image/webp;base64,",
)
AVATAR_MAX_BYTES = 200 * 1024


def _check_password_policy(password: str) -> str:
    """新密码的基础策略：至少 8 位、不超过 128 位（CR-331）。"""
    if len(password) < PASSWORD_MIN_LENGTH:
        raise ValueError(f"密码至少 {PASSWORD_MIN_LENGTH} 位")
    if len(password) > 128:
        raise ValueError("密码不能超过 128 位")
    return password


def is_user_locked(user: User, now: datetime | None = None) -> bool:
    locked_until = _aware(user.locked_until)
    if locked_until is None:
        return False
    return locked_until > (now or datetime.now(UTC))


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

    async def change_password(
        self, user: User, current_password: str, new_password: str
    ) -> None:
        """修改自己的密码：校验当前密码与新密码策略（CR-331）。"""
        if not verify_password(current_password or "", user.password_hash):
            raise ValueError("当前密码不正确")
        _check_password_policy(new_password)
        if verify_password(new_password, user.password_hash):
            raise ValueError("新密码不能与当前密码相同")
        user.password_hash = hash_password(new_password)
        user.failed_attempts = 0
        user.locked_until = None
        await self.session.commit()
        await self._audit(
            "password_changed",
            tenant_id=user.tenant_id,
            actor_id=user.id,
            actor_email=user.email,
        )

    async def update_profile(
        self,
        user: User,
        display_name: str | None = None,
        *,
        email: str | None = None,
        phone: str | None = None,
        wechat: str | None = None,
    ) -> User:
        """更新自己的资料（CR-331/CR-356）：账号名称 / 邮箱 / 手机号 / 微信。

        仅更新显式传入（非 None）的字段；邮箱须合法且未被其他账号占用。
        """
        detail: dict = {}
        if display_name is not None:
            name = display_name.strip()
            if not name:
                raise ValueError("显示名不能为空")
            user.display_name = name[:100]
            detail["display_name"] = user.display_name
        if email is not None:
            address = email.strip().lower()
            if not _EMAIL_RE.match(address):
                raise ValueError("邮箱格式不正确")
            if address != user.email:
                taken = await self.session.scalar(
                    select(User.id).where(User.email == address, User.id != user.id)
                )
                if taken:
                    raise ValueError("该邮箱已被其他账号使用")
                user.email = address
                detail["email_changed"] = True
        if phone is not None:
            user.phone = phone.strip()[:30]
            detail["phone_chars"] = len(user.phone)
        if wechat is not None:
            user.wechat = wechat.strip()[:60]
            detail["wechat_chars"] = len(user.wechat)
        await self.session.commit()
        await self._audit(
            "profile_updated",
            tenant_id=user.tenant_id,
            actor_id=user.id,
            actor_email=user.email,
            detail=detail,
        )
        return user

    async def update_avatar(self, user: User, avatar: str) -> User:
        """上传 / 替换头像（data URL）：校验前缀与解码后大小（≤200KB）后入库（CR-356）。"""
        text = (avatar or "").strip()
        prefix = next((item for item in _AVATAR_PREFIXES if text.startswith(item)), "")
        if not prefix:
            raise ValueError("头像格式不支持（仅限 PNG / JPEG / WebP）")
        try:
            raw = base64.b64decode(text[len(prefix) :], validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError("头像数据不是合法的 base64") from exc
        if not raw:
            raise ValueError("头像数据为空")
        if len(raw) > AVATAR_MAX_BYTES:
            raise ValueError("头像图片过大（上限 200 KB）")
        user.avatar = text
        await self.session.commit()
        await self._audit(
            "profile_updated",
            tenant_id=user.tenant_id,
            actor_id=user.id,
            actor_email=user.email,
            detail={"avatar_chars": len(text)},
        )
        return user

    async def clear_avatar(self, user: User) -> User:
        """移除自己的头像（CR-356）。"""
        user.avatar = ""
        await self.session.commit()
        await self._audit(
            "profile_updated",
            tenant_id=user.tenant_id,
            actor_id=user.id,
            actor_email=user.email,
            detail={"avatar_cleared": True},
        )
        return user

    async def list_users(
        self,
        tenant_id: str,
        *,
        keyword: str = "",
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[User], int]:
        """租户内用户列表（管理员视角），按创建时间升序（CR-331）。"""
        conditions = [User.tenant_id == tenant_id]
        kw = (keyword or "").strip()
        if kw:
            like = f"%{kw}%"
            conditions.append(or_(User.email.ilike(like), User.display_name.ilike(like)))
        total = await self.session.scalar(
            select(func.count()).select_from(User).where(*conditions)
        )
        rows = list(
            await self.session.scalars(
                select(User)
                .where(*conditions)
                .order_by(User.created_at.asc(), User.email.asc())
                .limit(limit)
                .offset(offset)
            )
        )
        return rows, int(total or 0)

    async def list_roles(self, tenant_id: str) -> list[Role]:
        roles = await self.ensure_roles(tenant_id)
        order = {code: i for i, code in enumerate(ROLE_PRESETS)}
        return sorted(roles.values(), key=lambda r: (order.get(r.code, 99), r.code))

    @staticmethod
    def role_names() -> dict[str, str]:
        return dict(ROLE_NAMES)

    async def admin_update_user(
        self,
        tenant_id: str,
        user_id: str,
        *,
        actor: User,
        display_name: str | None = None,
        role_codes: list[str] | None = None,
        is_active: bool | None = None,
    ) -> User:
        """管理员修改用户（显示名 / 角色 / 启停）；不能停用或改自己的角色（CR-331）。"""
        target = await self.session.get(User, user_id)
        if target is None or target.tenant_id != tenant_id:
            raise LookupError("用户不存在")
        if display_name is not None:
            name = display_name.strip()
            if not name:
                raise ValueError("显示名不能为空")
            target.display_name = name[:100]
        if is_active is not None:
            if target.id == actor.id and not is_active:
                raise ValueError("不能停用当前登录的账号")
            target.is_active = is_active
        if role_codes is not None:
            codes = list(dict.fromkeys(role_codes))
            if not codes:
                raise ValueError("至少保留一个角色")
            current = sorted(role.code for role in target.roles)
            if target.id == actor.id and sorted(codes) != current:
                raise ValueError("不能修改自己的角色")
            roles = await self.ensure_roles(tenant_id)
            unknown = [code for code in codes if code not in roles]
            if unknown:
                raise ValueError(f"未知角色：{', '.join(unknown)}")
            await self.session.execute(
                delete(UserRole).where(UserRole.user_id == target.id)
            )
            for code in codes:
                self.session.add(UserRole(user_id=target.id, role_id=roles[code].id))
        await self.session.commit()
        await self.session.refresh(target)
        await self._audit(
            "user_updated",
            tenant_id=tenant_id,
            actor_id=actor.id,
            actor_email=actor.email,
            detail={
                "target_user_id": target.id,
                "target_email": target.email,
                "display_name": target.display_name,
                "is_active": target.is_active,
                "roles": [role.code for role in target.roles],
            },
        )
        return target

    async def admin_create_user(
        self,
        tenant_id: str,
        *,
        actor: User,
        email: str,
        password: str,
        display_name: str = "",
        role_codes: list[str],
    ) -> User:
        """管理员新建用户（CR-331）：校验邮箱格式与密码策略，角色至少一个。"""
        normalized = (email or "").strip().lower()
        if "@" not in normalized or len(normalized) > 255:
            raise ValueError("邮箱格式不正确")
        _check_password_policy(password)
        codes = list(dict.fromkeys(role_codes))
        if not codes:
            raise ValueError("至少选择一个角色")
        user = await self.create_user(
            tenant_id=tenant_id,
            email=normalized,
            password=password,
            display_name=(display_name or "").strip()[:100],
            role_codes=tuple(codes),
        )
        await self._audit(
            "user_created",
            tenant_id=tenant_id,
            actor_id=actor.id,
            actor_email=actor.email,
            detail={
                "target_user_id": user.id,
                "target_email": user.email,
                "roles": [role.code for role in user.roles],
            },
        )
        return user

    async def reset_user_password(
        self, tenant_id: str, user_id: str, *, actor: User, new_password: str
    ) -> User:
        """管理员重置用户密码：同时解除登录锁定（CR-331）。"""
        target = await self.session.get(User, user_id)
        if target is None or target.tenant_id != tenant_id:
            raise LookupError("用户不存在")
        _check_password_policy(new_password)
        target.password_hash = hash_password(new_password)
        target.failed_attempts = 0
        target.locked_until = None
        await self.session.commit()
        await self.session.refresh(target)
        await self._audit(
            "user_password_reset",
            tenant_id=tenant_id,
            actor_id=actor.id,
            actor_email=actor.email,
            detail={"target_user_id": target.id, "target_email": target.email},
        )
        return target
