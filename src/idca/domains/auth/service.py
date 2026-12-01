from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.platform.errors import UnauthorizedError
from idca.platform.models import Role, User, UserRole
from idca.platform.permissions import ROLE_NAMES, ROLE_PRESETS
from idca.platform.security import hash_password, verify_password


class AuthService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def authenticate(self, email: str, password: str) -> User:
        user = await self.session.scalar(select(User).where(User.email == email.strip().lower()))
        if user is None or not user.is_active or not verify_password(password, user.password_hash):
            raise UnauthorizedError("邮箱或密码错误")
        return user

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
