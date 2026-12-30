"""工作台「继续处理」只读汇总接口（task-19）测试。

每个用例使用独立租户 + 独立账号，并在 finally 中按租户清理自己创建的业务行、
账号与审计；不依赖也不改写其他测试的数据，不读写真实 var/idca.db。
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

import pytest_asyncio
from conftest import auth_header
from sqlalchemy import delete, func, select

from idca.api.schemas import WorkbenchContinueItemRead
from idca.domains.auth.service import AuthService
from idca.domains.workbench_next import collect_continue_items
from idca.platform.db import get_session_factory
from idca.platform.models import (
    AssistantRun,
    AssistantSession,
    AuditLog,
    Finding,
    RemediationEvent,
    RemediationTask,
    Review,
    Role,
    User,
    UserRole,
)

CONTINUE_URL = "/api/v1/workbench/continue"
PASSWORD = "Workbench#12345"


def _utc(year: int, month: int, day: int, hour: int = 0, minute: int = 0, second: int = 0):
    return datetime(year, month, day, hour, minute, second, tzinfo=UTC)


def _parse_ts(value: str) -> datetime:
    """解析响应时间戳并断言它带时区且为 UTC。"""
    assert isinstance(value, str), value
    assert value.endswith("Z") or value.endswith("+00:00"), value
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    assert parsed.tzinfo is not None and parsed.utcoffset() == timedelta(0), value
    return parsed


@dataclass(frozen=True)
class Account:
    id: str
    email: str
    tenant_id: str


class WorkbenchEnv:
    """测试账号/租户工厂：只记录本用例创建的数据，方便整体清理。"""

    def __init__(self) -> None:
        self.tenant_ids: list[str] = []
        self.user_ids: list[str] = []

    def tenant(self) -> str:
        tenant_id = str(uuid.uuid4())
        self.tenant_ids.append(tenant_id)
        return tenant_id

    async def user(
        self,
        tenant_id: str,
        *,
        role_codes: tuple[str, ...] = ("reviewer",),
        is_superuser: bool = False,
        permissions: list[str] | None = None,
    ) -> Account:
        email = f"wb-{uuid.uuid4().hex[:14]}@idca.local"
        async with get_session_factory()() as db:
            created = await AuthService(db).create_user(
                tenant_id=tenant_id,
                email=email,
                password=PASSWORD,
                display_name="workbench-test",
                role_codes=role_codes,
                is_superuser=is_superuser,
            )
            user_id = created.id
            if permissions is not None:
                # 自建角色只带指定权限：用于精确验证某一权限缺失时的省略行为
                role = Role(
                    tenant_id=tenant_id,
                    code=f"wb-{uuid.uuid4().hex[:10]}",
                    name="workbench custom",
                    permissions=list(permissions),
                )
                db.add(role)
                await db.flush()
                db.add(UserRole(user_id=user_id, role_id=role.id))
                await db.commit()
        self.user_ids.append(user_id)
        return Account(id=user_id, email=email, tenant_id=tenant_id)


async def _cleanup(environment: WorkbenchEnv) -> None:
    if not environment.tenant_ids:
        return
    async with get_session_factory()() as db:
        for model in (
            AssistantRun,
            AssistantSession,
            Finding,
            Review,
            RemediationTask,
            RemediationEvent,
            AuditLog,
        ):
            await db.execute(delete(model).where(model.tenant_id.in_(environment.tenant_ids)))
        if environment.user_ids:
            await db.execute(delete(UserRole).where(UserRole.user_id.in_(environment.user_ids)))
        await db.execute(delete(Role).where(Role.tenant_id.in_(environment.tenant_ids)))
        await db.execute(delete(User).where(User.tenant_id.in_(environment.tenant_ids)))
        await db.commit()


@pytest_asyncio.fixture
async def env():
    environment = WorkbenchEnv()
    try:
        yield environment
    finally:
        await _cleanup(environment)


async def _add_review(
    tenant_id: str,
    *,
    review_id: str,
    filename: str,
    status: str,
    created_at: datetime,
    findings: tuple[str, ...] = (),
) -> str:
    async with get_session_factory()() as db:
        db.add(
            Review(
                id=review_id,
                tenant_id=tenant_id,
                document_id=f"doc-{review_id}",
                document_filename=filename,
                status=status,
                # 当前 Review 无指派人模型：故意写别人创建，证明 review 项不是“指派给我”
                created_by="someone-else",
                created_at=created_at,
            )
        )
        for index, finding_status in enumerate(findings):
            db.add(
                Finding(
                    id=f"{review_id}-finding-{index}",
                    tenant_id=tenant_id,
                    review_id=review_id,
                    rule_id=f"R-{index}",
                    status=finding_status,
                )
            )
        await db.commit()
    return review_id


async def _add_task(
    tenant_id: str,
    *,
    owner_email: str,
    due_at: datetime | None,
    task_id: str | None = None,
    status: str = "open",
    title: str = "整改任务",
) -> str:
    task_id = task_id or f"task-{uuid.uuid4().hex[:12]}"
    async with get_session_factory()() as db:
        db.add(
            RemediationTask(
                id=task_id,
                tenant_id=tenant_id,
                title=title,
                owner_email=owner_email,
                status=status,
                due_at=due_at,
            )
        )
        await db.commit()
    return task_id


async def _add_session(
    tenant_id: str,
    user_id: str,
    *,
    updated_at: datetime,
    session_id: str | None = None,
    title: str = "",
) -> str:
    session_id = session_id or f"sess-{uuid.uuid4().hex[:12]}"
    async with get_session_factory()() as db:
        db.add(
            AssistantSession(
                id=session_id,
                tenant_id=tenant_id,
                user_id=user_id,
                title=title,
                created_at=updated_at,
                updated_at=updated_at,
            )
        )
        await db.commit()
    return session_id


async def _add_run(
    tenant_id: str,
    user_id: str,
    session_id: str,
    *,
    created_at: datetime,
    status: str = "failed",
    run_id: str | None = None,
) -> str:
    run_id = run_id or f"run-{uuid.uuid4().hex[:12]}"
    async with get_session_factory()() as db:
        db.add(
            AssistantRun(
                id=run_id,
                session_id=session_id,
                tenant_id=tenant_id,
                user_id=user_id,
                status=status,
                created_at=created_at,
            )
        )
        await db.commit()
    return run_id


async def _token(client, account: Account) -> str:
    response = await client.post(
        "/api/v1/auth/login", json={"email": account.email, "password": PASSWORD}
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]["access_token"]


async def _continue(client, token: str) -> list[dict]:
    response = await client.get(CONTINUE_URL, headers=auth_header(token))
    assert response.status_code == 200, response.text
    return response.json()["data"]["items"]


async def test_continue_requires_auth_and_returns_empty_without_data(client, env):
    anonymous = await client.get(CONTINUE_URL)
    assert anonymous.status_code == 401

    tenant_id = env.tenant()
    account = await env.user(tenant_id)
    token = await _token(client, account)

    response = await client.get(CONTINUE_URL, headers=auth_header(token))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["code"] == 0
    assert body["data"]["items"] == []
    assert response.headers["X-Trace-Id"]


async def test_continue_returns_three_kinds_in_fixed_order(client, env):
    tenant_id = env.tenant()
    account = await env.user(tenant_id)
    token = await _token(client, account)

    review_at = _utc(2026, 3, 1, 10, 0, 0)
    due_at = datetime.now(UTC) + timedelta(days=2)
    run_at = _utc(2026, 3, 2, 3, 4, 5)

    await _add_review(
        tenant_id,
        review_id="review-pick",
        filename="年度隐私报告.docx",
        status="completed",
        created_at=review_at,
        findings=("pending", "pending", "accepted"),
    )
    await _add_review(
        tenant_id,
        review_id="review-older",
        filename="更早的审查.docx",
        status="completed",
        created_at=_utc(2026, 2, 1),
        findings=("pending",),
    )
    await _add_task(
        tenant_id,
        task_id="task-pick",
        owner_email=account.email.upper(),
        due_at=due_at,
        title="补充单独同意",
    )
    await _add_task(
        tenant_id,
        task_id="task-later",
        owner_email=account.email,
        due_at=due_at + timedelta(days=1),
        title="更晚到期",
    )
    await _add_session(
        tenant_id,
        account.id,
        session_id="sess/pick 1",
        title="上次的合规问答",
        updated_at=run_at + timedelta(minutes=10),
    )
    await _add_run(
        tenant_id,
        account.id,
        "sess/pick 1",
        run_id="run-pick",
        status="failed",
        created_at=run_at,
    )
    # 更早的中断会话：即使也有 failed 运行，也不是最近更新的那个
    await _add_session(
        tenant_id,
        account.id,
        session_id="sess-older",
        title="更早的中断",
        updated_at=run_at - timedelta(hours=1),
    )
    await _add_run(
        tenant_id,
        account.id,
        "sess-older",
        run_id="run-older",
        status="failed",
        created_at=run_at - timedelta(hours=1),
    )

    items = await _continue(client, token)
    assert [item["kind"] for item in items] == ["review", "remediation", "assistant"]
    # 每类最多一项：即使每类都有多个候选，最多 3 项
    assert len(items) == 3

    review, remediation, assistant = items
    assert review["target_id"] == "review-pick"
    assert review["title"] == "年度隐私报告.docx"
    assert review["detail"] == "尚有 2 条审查结论待复核"
    assert review["badge"] == "待复核"
    assert review["href"] == "/reviews/review-pick"
    assert _parse_ts(review["timestamp"]) == review_at

    assert remediation["target_id"] == "task-pick"
    assert remediation["title"] == "补充单独同意"
    assert remediation["detail"] == "责任人是你 · 请尽快处理"
    assert remediation["badge"] == "临近到期"
    assert remediation["href"] == "/remediation?task=task-pick"
    assert _parse_ts(remediation["timestamp"]) == due_at

    assert assistant["target_id"] == "sess/pick 1"
    assert assistant["title"] == "上次的合规问答"
    assert assistant["detail"] == "上次运行失败，可继续该会话"
    assert assistant["badge"] == "上次中断"
    assert assistant["href"] == "/?session=" + quote("sess/pick 1", safe="")
    assert "%2F" in assistant["href"] and "%20" in assistant["href"]
    assert _parse_ts(assistant["timestamp"]) == run_at


async def test_partial_kinds_are_omitted(client, env):
    tenant_id = env.tenant()
    account = await env.user(tenant_id)
    token = await _token(client, account)

    now = datetime.now(UTC)
    await _add_task(
        tenant_id,
        task_id="task-only",
        owner_email=account.email,
        due_at=now + timedelta(days=1),
    )
    items = await _continue(client, token)
    assert [item["kind"] for item in items] == ["remediation"]

    failed_at = _utc(2026, 4, 1, 9, 0, 0)
    await _add_session(tenant_id, account.id, session_id="sess-only", updated_at=failed_at)
    await _add_run(tenant_id, account.id, "sess-only", created_at=failed_at)
    items = await _continue(client, token)
    assert [item["kind"] for item in items] == ["remediation", "assistant"]
    assert items[1]["title"] == "未命名会话"
    assert items[1]["detail"] == "上次运行失败，可继续该会话"


async def test_review_picks_latest_completed_with_pending_only(client, env):
    tenant_id = env.tenant()
    account = await env.user(tenant_id)
    token = await _token(client, account)

    picked_at = _utc(2026, 5, 1, 12, 0, 0)
    # 更早的待复核审查
    await _add_review(
        tenant_id,
        review_id="review-old",
        filename="旧文档.docx",
        status="completed",
        created_at=_utc(2026, 4, 1),
        findings=("pending",),
    )
    # 同一完成时刻：id 更大的 review-z 胜出（id desc 兜底）
    await _add_review(
        tenant_id,
        review_id="review-a",
        filename="同刻.docx",
        status="completed",
        created_at=picked_at,
        findings=("pending",),
    )
    await _add_review(
        tenant_id,
        review_id="review-z",
        filename="中期报告.docx",
        status="completed",
        created_at=picked_at,
        findings=("pending", "accepted", "pending"),
    )
    # 更晚完成但没有待复核结论：不入选
    await _add_review(
        tenant_id,
        review_id="review-later",
        filename="更晚无待复核.docx",
        status="completed",
        created_at=_utc(2026, 5, 2),
        findings=("accepted", "rejected"),
    )
    # 更晚但未完成：不入选
    await _add_review(
        tenant_id,
        review_id="review-running",
        filename="运行中.docx",
        status="running",
        created_at=_utc(2026, 5, 3),
        findings=("pending",),
    )
    await _add_review(
        tenant_id,
        review_id="review-failed",
        filename="失败.docx",
        status="failed",
        created_at=_utc(2026, 5, 4),
        findings=("pending",),
    )
    # 其他租户：即使更新也不入选
    other_tenant = env.tenant()
    await _add_review(
        other_tenant,
        review_id="review-other",
        filename="他租户.docx",
        status="completed",
        created_at=_utc(2026, 5, 5),
        findings=("pending",),
    )

    items = await _continue(client, token)
    assert [item["kind"] for item in items] == ["review"]
    review = items[0]
    assert review["target_id"] == "review-z"
    assert review["title"] == "中期报告.docx"
    assert review["detail"] == "尚有 2 条审查结论待复核"
    assert review["badge"] == "待复核"
    assert review["href"] == "/reviews/review-z"
    assert _parse_ts(review["timestamp"]) == picked_at


async def test_review_title_falls_back_and_counts_only_pending(client, env):
    tenant_id = env.tenant()
    account = await env.user(tenant_id)
    token = await _token(client, account)
    at = _utc(2026, 5, 6, 8, 0, 0)
    await _add_review(
        tenant_id,
        review_id="review-noname",
        filename="",
        status="completed",
        created_at=at,
        findings=("pending", "accepted"),
    )
    items = await _continue(client, token)
    assert [item["kind"] for item in items] == ["review"]
    assert items[0]["title"] == "未命名文档"
    assert items[0]["detail"] == "尚有 1 条审查结论待复核"


async def test_permissions_omit_sections_without_403_and_superuser_sees_both(client, env):
    tenant_id = env.tenant()
    review_account = await env.user(tenant_id, role_codes=(), permissions=["review:read"])
    workflow_account = await env.user(tenant_id, role_codes=(), permissions=["workflow:read"])
    nobody = await env.user(tenant_id, role_codes=())
    superuser = await env.user(tenant_id, role_codes=(), is_superuser=True)

    now = datetime.now(UTC)
    await _add_review(
        tenant_id,
        review_id="review-perm",
        filename="权限.docx",
        status="completed",
        created_at=_utc(2026, 5, 7),
        findings=("pending",),
    )
    task_ids: dict[str, str] = {}
    for account in (review_account, workflow_account, nobody, superuser):
        task_ids[account.id] = await _add_task(
            tenant_id,
            owner_email=account.email,
            due_at=now + timedelta(days=1),
        )

    review_only = await _continue(client, await _token(client, review_account))
    assert [item["kind"] for item in review_only] == ["review"]
    assert review_only[0]["target_id"] == "review-perm"

    # 有 workflow:read 但无 review:read：省略 review，不返回 403
    workflow_only = await _continue(client, await _token(client, workflow_account))
    assert [item["kind"] for item in workflow_only] == ["remediation"]
    assert workflow_only[0]["target_id"] == task_ids[workflow_account.id]

    nobody_items = await _continue(client, await _token(client, nobody))
    assert nobody_items == []

    # 超级管理员不受角色权限码限制，两类都计算
    super_items = await _continue(client, await _token(client, superuser))
    assert [item["kind"] for item in super_items] == ["review", "remediation"]
    assert super_items[0]["target_id"] == "review-perm"
    assert super_items[1]["target_id"] == task_ids[superuser.id]


async def test_remediation_filters_owner_status_window_and_tenant(client, env):
    tenant_id = env.tenant()
    account = await env.user(tenant_id)
    token = await _token(client, account)

    now = datetime.now(UTC)
    other_tenant = env.tenant()
    overdue_due = now - timedelta(days=2)
    await _add_task(
        tenant_id,
        task_id="remed-overdue",
        owner_email=account.email.upper(),
        due_at=overdue_due,
        status="open",
        title="逾期整改",
    )
    await _add_task(
        tenant_id,
        task_id="remed-soon",
        owner_email=account.email,
        due_at=now + timedelta(days=1),
        status="in_progress",
    )
    await _add_task(
        tenant_id,
        task_id="remed-beyond",
        owner_email=account.email,
        due_at=now + timedelta(days=8),
        status="open",
    )
    await _add_task(
        tenant_id,
        task_id="remed-verified",
        owner_email=account.email,
        due_at=now - timedelta(days=5),
        status="verified",
    )
    await _add_task(
        tenant_id,
        task_id="remed-closed",
        owner_email=account.email,
        due_at=now - timedelta(days=5),
        status="closed",
    )
    await _add_task(
        tenant_id,
        task_id="remed-other-owner",
        owner_email="someone-else@idca.local",
        due_at=now - timedelta(days=4),
        status="open",
    )
    await _add_task(
        tenant_id,
        task_id="remed-no-due",
        owner_email=account.email,
        due_at=None,
        status="open",
    )
    await _add_task(
        other_tenant,
        task_id="remed-other-tenant",
        owner_email=account.email,
        due_at=now - timedelta(days=6),
        status="open",
    )

    items = await _continue(client, token)
    assert [item["kind"] for item in items] == ["remediation"]
    remediation = items[0]
    assert remediation["target_id"] == "remed-overdue"
    assert remediation["title"] == "逾期整改"
    assert remediation["badge"] == "已逾期"
    assert remediation["detail"] == "责任人是你 · 请尽快处理"
    assert remediation["href"] == "/remediation?task=remed-overdue"
    assert _parse_ts(remediation["timestamp"]) == overdue_due

    # 另一位责任人：pending_review 且临近到期入选；更早的 verified/closed/他人/他租户/无期限都排除
    soon_account = await env.user(tenant_id)
    soon_due = now + timedelta(days=2)
    await _add_task(
        tenant_id,
        task_id="soon-pick",
        owner_email=soon_account.email.swapcase(),
        due_at=soon_due,
        status="pending_review",
        title="",
    )
    await _add_task(
        tenant_id,
        task_id="soon-beyond",
        owner_email=soon_account.email,
        due_at=now + timedelta(days=7, hours=1),
        status="open",
    )
    await _add_task(
        tenant_id,
        task_id="soon-verified",
        owner_email=soon_account.email,
        due_at=now - timedelta(days=1),
        status="verified",
    )
    await _add_task(
        tenant_id,
        task_id="soon-closed",
        owner_email=soon_account.email,
        due_at=now - timedelta(days=2),
        status="closed",
    )
    await _add_task(
        tenant_id,
        task_id="soon-other-owner",
        owner_email="other@idca.local",
        due_at=now - timedelta(days=3),
        status="open",
    )
    await _add_task(
        tenant_id,
        task_id="soon-no-due",
        owner_email=soon_account.email,
        due_at=None,
        status="open",
    )

    items = await _continue(client, await _token(client, soon_account))
    assert [item["kind"] for item in items] == ["remediation"]
    soon = items[0]
    assert soon["target_id"] == "soon-pick"
    assert soon["title"] == "未命名整改任务"
    assert soon["badge"] == "临近到期"
    assert _parse_ts(soon["timestamp"]) == soon_due


async def test_remediation_picks_earliest_due_then_id_and_encodes_href(client, env):
    tenant_id = env.tenant()
    account = await env.user(tenant_id)
    token = await _token(client, account)
    now = datetime.now(UTC)
    due = now + timedelta(days=2)
    await _add_task(tenant_id, task_id="remed-b", owner_email=account.email, due_at=due, title="B")
    await _add_task(tenant_id, task_id="remed-a", owner_email=account.email, due_at=due, title="A")
    await _add_task(
        tenant_id,
        task_id="remed-later",
        owner_email=account.email,
        due_at=due + timedelta(hours=1),
        title="更晚",
    )
    items = await _continue(client, token)
    assert [item["kind"] for item in items] == ["remediation"]
    # 同一 due_at 按 id 升序取 rem-a
    assert items[0]["target_id"] == "remed-a"

    # 含 / 空格 ? 的任务 id：href 必须整体 URL 编码，target_id 保留原值
    encoded_account = await env.user(tenant_id)
    special_id = "task/甲 乙?x=1"
    await _add_task(
        tenant_id,
        task_id=special_id,
        owner_email=encoded_account.email,
        due_at=now + timedelta(days=1),
        title="特殊编号",
    )
    items = await _continue(client, await _token(client, encoded_account))
    assert [item["kind"] for item in items] == ["remediation"]
    remediation = items[0]
    assert remediation["target_id"] == special_id
    assert remediation["href"] == "/remediation?task=" + quote(special_id, safe="")
    assert "%2F" in remediation["href"]
    assert "%20" in remediation["href"]
    assert "%3F" in remediation["href"]


async def test_remediation_window_boundary_with_fixed_now(client, env):
    """直接调用领域函数固定 now：恰好 7 天入选、多 1 秒排除、逾期 1 秒仍纳入。"""
    tenant_id = env.tenant()
    exact = await env.user(tenant_id)
    beyond = await env.user(tenant_id)
    overdue = await env.user(tenant_id)
    fixed_now = _utc(2026, 6, 1, 8, 0, 0)
    await _add_task(
        tenant_id,
        task_id="remed-exact",
        owner_email=exact.email.upper(),
        due_at=fixed_now + timedelta(days=7),
        status="open",
    )
    await _add_task(
        tenant_id,
        task_id="remed-beyond",
        owner_email=beyond.email,
        due_at=fixed_now + timedelta(days=7, seconds=1),
        status="open",
    )
    await _add_task(
        tenant_id,
        task_id="remed-past",
        owner_email=overdue.email,
        due_at=fixed_now - timedelta(seconds=1),
        status="pending_review",
    )

    async with get_session_factory()() as db:
        exact_user = await db.get(User, exact.id)
        beyond_user = await db.get(User, beyond.id)
        overdue_user = await db.get(User, overdue.id)
        exact_items = await collect_continue_items(db, user=exact_user, now=fixed_now)
        beyond_items = await collect_continue_items(db, user=beyond_user, now=fixed_now)
        overdue_items = await collect_continue_items(db, user=overdue_user, now=fixed_now)

    assert [item.kind for item in exact_items] == ["remediation"]
    assert exact_items[0].target_id == "remed-exact"
    assert exact_items[0].badge == "临近到期"
    assert exact_items[0].timestamp == fixed_now + timedelta(days=7)
    assert exact_items[0].timestamp.tzinfo is not None
    assert beyond_items == []
    assert [item.kind for item in overdue_items] == ["remediation"]
    assert overdue_items[0].target_id == "remed-past"
    assert overdue_items[0].badge == "已逾期"
    assert overdue_items[0].timestamp == fixed_now - timedelta(seconds=1)
    assert overdue_items[0].timestamp.tzinfo is not None


async def test_assistant_only_counts_interrupted_latest_run(client, env):
    tenant_id = env.tenant()
    account = await env.user(tenant_id, role_codes=())
    token = await _token(client, account)

    base = _utc(2026, 6, 1, 8, 0, 0)
    # 会话 A：更早失败，但最新一次是 completed → 不算中断
    await _add_session(
        tenant_id, account.id, session_id="sess-a", updated_at=base + timedelta(hours=3)
    )
    await _add_run(
        tenant_id, account.id, "sess-a", run_id="run-a1", status="failed", created_at=base
    )
    await _add_run(
        tenant_id,
        account.id,
        "sess-a",
        run_id="run-a2",
        status="completed",
        created_at=base + timedelta(hours=1),
    )
    # 会话 B：最新一次仍在 running → 不算中断
    await _add_session(
        tenant_id, account.id, session_id="sess-b", updated_at=base + timedelta(hours=4)
    )
    await _add_run(
        tenant_id,
        account.id,
        "sess-b",
        run_id="run-b1",
        status="failed",
        created_at=base + timedelta(minutes=30),
    )
    await _add_run(
        tenant_id,
        account.id,
        "sess-b",
        run_id="run-b2",
        status="running",
        created_at=base + timedelta(hours=2),
    )
    assert await _continue(client, token) == []

    # 会话 C：最新一次 cancelled → 入选
    cancelled_at = base + timedelta(hours=5)
    await _add_session(
        tenant_id,
        account.id,
        session_id="sess-c",
        title="被取消的会话",
        updated_at=cancelled_at + timedelta(minutes=1),
    )
    await _add_run(
        tenant_id,
        account.id,
        "sess-c",
        run_id="run-c1",
        status="completed",
        created_at=base + timedelta(hours=2, minutes=30),
    )
    await _add_run(
        tenant_id,
        account.id,
        "sess-c",
        run_id="run-c2",
        status="cancelled",
        created_at=cancelled_at,
    )
    items = await _continue(client, token)
    assert [item["kind"] for item in items] == ["assistant"]
    assistant = items[0]
    assert assistant["target_id"] == "sess-c"
    assert assistant["title"] == "被取消的会话"
    assert assistant["detail"] == "上次运行已取消，可继续该会话"
    assert assistant["badge"] == "上次中断"
    assert assistant["href"] == "/?session=sess-c"
    assert _parse_ts(assistant["timestamp"]) == cancelled_at


async def test_assistant_orders_by_session_updated_at_and_is_isolated(client, env):
    tenant_id = env.tenant()
    account = await env.user(tenant_id, role_codes=())
    other_account = await env.user(tenant_id, role_codes=())
    token = await _token(client, account)

    base = _utc(2026, 7, 1, 8, 0, 0)
    special_session = "sess/中断 1?x=1"
    # 更新时间最新的会话：最新运行已 completed，跳过
    await _add_session(
        tenant_id,
        account.id,
        session_id="sess-new-ok",
        updated_at=base + timedelta(hours=5),
    )
    await _add_run(
        tenant_id,
        account.id,
        "sess-new-ok",
        status="completed",
        created_at=base + timedelta(hours=4, minutes=50),
    )
    # 更新时间居中：最新运行 failed → 应入选（按会话 updated_at，不按运行 created_at）
    await _add_session(
        tenant_id,
        account.id,
        session_id=special_session,
        title="最近中断",
        updated_at=base + timedelta(hours=3),
    )
    await _add_run(
        tenant_id,
        account.id,
        special_session,
        run_id="run-mid-old",
        status="cancelled",
        created_at=base + timedelta(hours=1),
    )
    await _add_run(
        tenant_id,
        account.id,
        special_session,
        run_id="run-mid-new",
        status="failed",
        created_at=base + timedelta(hours=6),
    )
    # 更新时间更早、但最新运行时间更新的会话：排在后面，不入选
    await _add_session(
        tenant_id,
        account.id,
        session_id="sess-older",
        updated_at=base + timedelta(hours=1),
    )
    await _add_run(
        tenant_id,
        account.id,
        "sess-older",
        run_id="run-older",
        status="failed",
        created_at=base + timedelta(hours=8),
    )
    # 同一租户的其他用户：不可见
    await _add_session(
        tenant_id,
        other_account.id,
        session_id="sess-other-user",
        updated_at=base + timedelta(hours=9),
    )
    await _add_run(
        tenant_id,
        other_account.id,
        "sess-other-user",
        status="failed",
        created_at=base + timedelta(hours=9),
    )
    # 其他租户里伪造同 user_id 的会话：按 tenant_id 排除
    other_tenant = env.tenant()
    await _add_session(
        other_tenant,
        account.id,
        session_id="sess-other-tenant",
        updated_at=base + timedelta(hours=10),
    )
    await _add_run(
        other_tenant,
        account.id,
        "sess-other-tenant",
        status="failed",
        created_at=base + timedelta(hours=10),
    )

    items = await _continue(client, token)
    assert [item["kind"] for item in items] == ["assistant"]
    assistant = items[0]
    assert assistant["target_id"] == special_session
    assert assistant["title"] == "最近中断"
    assert assistant["detail"] == "上次运行失败，可继续该会话"
    assert assistant["href"] == "/?session=" + quote(special_session, safe="")
    assert "%2F" in assistant["href"]
    assert "%20" in assistant["href"]
    assert "%3F" in assistant["href"]
    assert _parse_ts(assistant["timestamp"]) == base + timedelta(hours=6)


async def test_assistant_only_self_even_for_superuser(client, env):
    tenant_id = env.tenant()
    superuser = await env.user(tenant_id, role_codes=(), is_superuser=True)
    member = await env.user(tenant_id, role_codes=())
    at = _utc(2026, 8, 1, 8, 0, 0)

    await _add_session(tenant_id, member.id, session_id="sess-member", updated_at=at)
    await _add_run(tenant_id, member.id, "sess-member", status="failed", created_at=at)

    # 超级管理员没有自己的会话：不返回他人的中断会话
    assert await _continue(client, await _token(client, superuser)) == []

    # 成员本人可见；登录即可，无任何角色权限
    member_items = await _continue(client, await _token(client, member))
    assert [item["kind"] for item in member_items] == ["assistant"]
    assert member_items[0]["target_id"] == "sess-member"

    # 超级管理员自己的中断会话才可见
    own_at = at + timedelta(hours=1)
    await _add_session(
        tenant_id,
        superuser.id,
        session_id="sess-super",
        title="管理员会话",
        updated_at=own_at,
    )
    await _add_run(tenant_id, superuser.id, "sess-super", status="cancelled", created_at=own_at)
    super_items = await _continue(client, await _token(client, superuser))
    assert [item["kind"] for item in super_items] == ["assistant"]
    assert super_items[0]["target_id"] == "sess-super"
    assert super_items[0]["detail"] == "上次运行已取消，可继续该会话"


async def test_assistant_tie_breaks_by_id_desc(client, env):
    tenant_id = env.tenant()
    account = await env.user(tenant_id, role_codes=())
    token = await _token(client, account)
    at = _utc(2026, 9, 1, 8, 0, 0)

    # 同一 updated_at：会话 id 更大者优先
    for session_id in ("sess-tie-a", "sess-tie-b"):
        await _add_session(tenant_id, account.id, session_id=session_id, updated_at=at)
        await _add_run(tenant_id, account.id, session_id, status="failed", created_at=at)
    items = await _continue(client, token)
    assert [item["kind"] for item in items] == ["assistant"]
    assert items[0]["target_id"] == "sess-tie-b"

    # 同一会话最新 run 同一 created_at：按 run id desc 取最新；id 更大的 run 是 completed → 不算中断
    await _add_session(
        tenant_id,
        account.id,
        session_id="sess-run-tie",
        updated_at=at + timedelta(hours=1),
    )
    await _add_run(
        tenant_id,
        account.id,
        "sess-run-tie",
        run_id="run-tie-a",
        status="failed",
        created_at=at + timedelta(hours=1),
    )
    await _add_run(
        tenant_id,
        account.id,
        "sess-run-tie",
        run_id="run-tie-b",
        status="completed",
        created_at=at + timedelta(hours=1),
    )
    items = await _continue(client, token)
    assert [item["kind"] for item in items] == ["assistant"]
    assert items[0]["target_id"] == "sess-tie-b"


async def test_timestamps_are_utc_aware(client, env):
    tenant_id = env.tenant()
    account = await env.user(tenant_id)
    token = await _token(client, account)
    review_at = _utc(2026, 3, 1, 10, 0, 0)
    due_at = (datetime.now(UTC) + timedelta(days=2)).replace(microsecond=0)
    run_at = _utc(2026, 3, 2, 3, 4, 5)
    await _add_review(
        tenant_id,
        review_id="review-time",
        filename="时间.docx",
        status="completed",
        created_at=review_at,
        findings=("pending",),
    )
    await _add_task(tenant_id, task_id="task-time", owner_email=account.email, due_at=due_at)
    await _add_session(
        tenant_id,
        account.id,
        session_id="sess-time",
        title="时间会话",
        updated_at=run_at + timedelta(minutes=1),
    )
    await _add_run(tenant_id, account.id, "sess-time", status="failed", created_at=run_at)

    items = await _continue(client, token)
    assert [item["kind"] for item in items] == ["review", "remediation", "assistant"]
    timestamps = [item["timestamp"] for item in items]
    assert all(
        isinstance(value, str) and (value.endswith("Z") or value.endswith("+00:00"))
        for value in timestamps
    ), timestamps
    parsed = [_parse_ts(value) for value in timestamps]
    assert parsed == [review_at, due_at, run_at]
    assert all(value.tzinfo is not None and value.utcoffset() == timedelta(0) for value in parsed)

    # 直接构造 read schema 时，naive datetime 同样按 UTC 输出带时区
    naive = WorkbenchContinueItemRead(
        kind="review",
        target_id="x",
        title="t",
        detail="d",
        href="/reviews/x",
        badge="待复核",
        timestamp=datetime(2026, 1, 2, 3, 4, 5),
    )
    serialized = naive.model_dump_json()
    assert "2026-01-02T03:04:05Z" in serialized or "2026-01-02T03:04:05+00:00" in serialized


async def test_continue_is_read_only_and_writes_no_audit(client, env):
    tenant_id = env.tenant()
    account = await env.user(tenant_id)
    # 登录本身会写审计；之后的 GET 不应再写任何流水
    token = await _token(client, account)
    now = datetime.now(UTC)
    await _add_review(
        tenant_id,
        review_id="review-ro",
        filename="只读.docx",
        status="completed",
        created_at=_utc(2026, 5, 1),
        findings=("pending", "pending"),
    )
    await _add_task(
        tenant_id,
        task_id="task-ro",
        owner_email=account.email,
        due_at=now + timedelta(days=1),
        status="open",
    )
    await _add_session(
        tenant_id, account.id, session_id="sess-ro", title="只读会话", updated_at=_utc(2026, 5, 2)
    )
    await _add_run(tenant_id, account.id, "sess-ro", status="failed", created_at=_utc(2026, 5, 2))

    counted_models = (
        Review,
        Finding,
        RemediationTask,
        AssistantSession,
        AssistantRun,
        RemediationEvent,
        AuditLog,
    )

    async def counts() -> dict[str, int]:
        async with get_session_factory()() as db:
            result: dict[str, int] = {}
            for model in counted_models:
                total = await db.scalar(select(func.count()).select_from(model))
                result[model.__tablename__] = int(total or 0)
            return result

    before = await counts()
    items = await _continue(client, token)
    assert [item["kind"] for item in items] == ["review", "remediation", "assistant"]
    after = await counts()
    assert after == before

    # 业务字段也未被改写（状态、提醒/升级标记、会话活跃运行、运行状态）
    async with get_session_factory()() as db:
        review = await db.get(Review, "review-ro")
        task = await db.get(RemediationTask, "task-ro")
        assistant_session = await db.get(AssistantSession, "sess-ro")
        run = await db.scalar(select(AssistantRun).where(AssistantRun.session_id == "sess-ro"))
        assert review.status == "completed"
        assert review.findings_count == 0
        assert task.status == "open"
        assert task.reminder_sent_at is None and task.escalated_at is None
        assert assistant_session.active_run_id is None
        assert run.status == "failed"
