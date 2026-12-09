"""登录锁定运维解锁：清零计数/时间、dry-run、幂等与审计。"""

from datetime import UTC, datetime, timedelta

import pytest_asyncio
from conftest import TENANT_A
from sqlalchemy import func, select

from idca.domains.auth.service import AuthService
from idca.platform.audit import AuditContext
from idca.platform.db import init_db
from idca.platform.models import AuditLog

EMAIL = "locked-demo@idca.local"


@pytest_asyncio.fixture(autouse=True)
async def _seed_locked(session):
    await init_db()
    service = AuthService(session, AuditContext(trace_id="unlock-test"))
    user = await service.create_user(
        tenant_id=TENANT_A,
        email=EMAIL,
        password="Locked#12345",
        display_name="locked",
        role_codes=("reviewer",),
    )
    user.failed_attempts = 5
    user.locked_until = datetime.now(UTC) + timedelta(minutes=15)
    await session.commit()
    yield user


async def _unlock_events(session) -> int:
    return int(
        await session.scalar(
            select(func.count())
            .select_from(AuditLog)
            .where(AuditLog.event == "account_unlocked")
        )
        or 0
    )


async def test_list_locked_dry_run_and_unlock(session, _seed_locked):
    user = _seed_locked
    service = AuthService(session, AuditContext(trace_id="unlock-test"))

    listed = await service.list_locked_accounts()
    assert any(item.email == EMAIL for item in listed)

    # dry-run 不改库、不写审计
    same, needs = await service.unlock_login(EMAIL, dry_run=True)
    assert same is not None and needs is True
    await session.refresh(user)
    assert user.locked_until is not None and user.failed_attempts == 5
    assert await _unlock_events(session) == 0

    # 实际解锁：清零 + 审计
    unlocked, changed = await service.unlock_login(EMAIL)
    assert unlocked is not None and changed is True
    await session.refresh(user)
    assert user.failed_attempts == 0 and user.locked_until is None
    assert await _unlock_events(session) == 1

    # 幂等：再次解锁不再写审计
    _, changed_again = await service.unlock_login(EMAIL)
    assert changed_again is False
    assert await _unlock_events(session) == 1

    # 未知账号
    unknown, changed_unknown = await service.unlock_login("nobody@idca.local")
    assert unknown is None and changed_unknown is False