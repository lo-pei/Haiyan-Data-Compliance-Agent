from typing import Annotated

from fastapi import Depends, Header
from sqlalchemy.ext.asyncio import AsyncSession

from idca.platform.config import get_settings
from idca.platform.db import get_session
from idca.platform.errors import TenantMissingError


async def get_tenant_id(
    x_tenant_id: str | None = Header(default=None, alias="X-Tenant-Id"),
) -> str:
    """单租户形态下固定回落到默认租户，多租户形态强制要求显式传入。"""
    settings = get_settings()
    if x_tenant_id:
        return x_tenant_id
    if settings.edition == "single":
        return settings.default_tenant_id
    raise TenantMissingError()


SessionDep = Annotated[AsyncSession, Depends(get_session)]
TenantDep = Annotated[str, Depends(get_tenant_id)]
