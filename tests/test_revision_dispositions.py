"""修订稿复查逐项人工处置（P1-A 第三阶段）：迁移 0099、接口权限/404/409、
upsert/删除幂等、审计脱敏、租户隔离、整单确认锁定与三格式报告同步。

仅原审查的旧问题可逐项处置；处置只写 revision_finding_dispositions，
不改整单确认、整改任务、原 finding 决策或审查状态。
"""

import json
import os
import sqlite3
import subprocess
import sys
import uuid
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import TENANT_A, TENANT_B, auth_header
from docx import Document as DocxDocument
from pypdf import PdfReader
from sqlalchemy import func, select, update

from idca.domains.reviews import report as report_module
from idca.domains.reviews.report import ReportBranding, build_docx, build_markdown, build_pdf
from idca.domains.reviews.revision_checks import (
    DECISION_INSUFFICIENT,
    DECISION_LABELS,
    DECISION_RESOLVED,
    DECISION_STILL_OPEN,
    DISCLAIMER,
    DISPOSITION_CONFIRMED_MESSAGE,
    RevisionCheckService,
)
from idca.domains.reviews.revision_report import (
    SECTION_TITLE,
    render_docx_section,
    render_markdown_section,
)
from idca.platform import pdf as pdf_service
from idca.platform.audit import list_audit_logs
from idca.platform.errors import PdfRenderUnavailableError
from idca.platform.models import (
    Evidence,
    Finding,
    FindingDecision,
    RemediationEvent,
    RemediationTask,
    Review,
    RevisionCheck,
    RevisionFindingDisposition,
)

RULE_17 = "CN-PIPL-17-001"  # high，新旧稿再次命中
RULE_23 = "CN-PIPL-23-001"  # high，新稿未再次命中
RULE_17_2 = "CN-PIPL-17-002"  # medium
RULE_44 = "CN-PIPL-44-001"  # high，新稿新增
RULE_UNKNOWN = "CN-LEGACY-99-001"  # 不在当前内置规则集

TASK_CHECKS = "/api/v1/remediation/tasks/{task_id}/revision-checks"
CHECK_DETAIL = "/api/v1/remediation/revision-checks/{check_id}"
CHECK_CONFIRM = "/api/v1/remediation/revision-checks/{check_id}/confirm"
CHECK_DISPOSITION = (
    "/api/v1/remediation/revision-checks/{check_id}/dispositions/{finding_id}"
)


class _FrozenDateTime(datetime):
    """冻结报告内生成时间，便于「无处置时与旧版输出一致」比较。"""

    @classmethod
    def now(cls, tz=None):
        fixed = cls(2026, 12, 30, 12, 0, 0)
        return fixed.replace(tzinfo=tz) if tz is not None else fixed


def _freeze_report_clock(monkeypatch) -> None:
    monkeypatch.setattr(report_module, "datetime", _FrozenDateTime)


def _require_font() -> None:
    try:
        pdf_service.resolve_pdf_font()
    except PdfRenderUnavailableError:
        pytest.skip("测试环境没有可用的中文字体")


def _uuid(prefix: str = "doc") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


def _compact(text: str) -> str:
    """去掉全部空白：PDF 抽取可能因换行/字距插入空白，用紧凑文本核对。"""
    return "".join(text.split())


def _docx_text(content) -> str:
    if isinstance(content, bytes):
        document = DocxDocument(BytesIO(content))
    else:
        document = content
    parts = [paragraph.text for paragraph in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            parts.extend(cell.text for cell in row.cells)
    return "\n".join(parts)


def _pdf_text(content: bytes) -> str:
    return "\n".join(page.extract_text() for page in PdfReader(BytesIO(content)).pages)


def _report_text(fmt: str, content: bytes) -> str:
    if fmt == "md":
        return content.decode("utf-8")
    if fmt == "docx":
        return _docx_text(content)
    return _pdf_text(content)


# ---------------------------------------------------------------------------
# 数据准备辅助
# ---------------------------------------------------------------------------


async def _add_finding(session, review: Review, item: dict) -> Finding:
    finding = Finding(
        tenant_id=review.tenant_id,
        review_id=review.id,
        rule_id=item.get("rule_id", RULE_17),
        rule_name=item.get("rule_name", "未告知处理目的"),
        category=item.get("category", "告知与同意"),
        severity=item.get("severity", "high"),
        law=item.get("law", "中华人民共和国个人信息保护法"),
        article=item.get("article", "第十七条"),
        law_code=item.get("law_code", "PIPL"),
        source=item.get("source", "rule"),
        confidence=item.get("confidence", 0.99),
        suggestion=item.get("suggestion", "补充告知"),
        conflict=False,
        semantic_reason="",
        status=item.get("status", "pending"),
        decision_note=item.get("decision_note", ""),
        decided_by=item.get("decided_by", ""),
        decided_at=item.get("decided_at"),
        segment_index=item.get("segment_index"),
        char_start=0,
        char_end=0,
    )
    session.add(finding)
    await session.flush()
    quote = item.get("quote")
    if quote:
        session.add(
            Evidence(
                tenant_id=review.tenant_id,
                finding_id=finding.id,
                quote=quote,
                char_start=0,
                char_end=len(quote),
            )
        )
    await session.flush()
    return finding


async def _seed_review(
    session,
    findings: list[dict] | None = None,
    *,
    tenant_id: str = TENANT_A,
    status: str = "completed",
    version: str = "2026.12.24",
    filename: str = "隐私政策.txt",
) -> tuple[Review, list[Finding]]:
    review = Review(
        tenant_id=tenant_id,
        document_id=_uuid("doc"),
        document_filename=filename,
        status=status,
        rule_set_version=version,
        findings_count=len(findings or []),
    )
    session.add(review)
    await session.flush()
    created: list[Finding] = []
    for item in findings or []:
        created.append(await _add_finding(session, review, item))
    await session.commit()
    return review, created


async def _seed_task(
    session,
    *,
    tenant_id: str = TENANT_A,
    source: str = "review",
    source_id: str = "",
    finding_id: str = "",
    status: str = "open",
    verification_note: str = "",
    verified_by: str = "",
    verified_at: datetime | None = None,
) -> RemediationTask:
    task = RemediationTask(
        tenant_id=tenant_id,
        title="修订稿复查整改任务",
        source=source,
        source_id=source_id,
        finding_id=finding_id,
        severity="high",
        owner_email="owner@idca.local",
        status=status,
        verification_note=verification_note,
        verified_by=verified_by,
        verified_at=verified_at,
    )
    session.add(task)
    await session.commit()
    await session.refresh(task)
    return task


async def _create_check(client, token: str, task_id: str, new_review_id: str):
    return await client.post(
        TASK_CHECKS.format(task_id=task_id),
        json={"new_review_id": new_review_id},
        headers=auth_header(token),
    )


async def _confirm(
    client,
    token: str,
    check_id: str,
    decision: str = DECISION_RESOLVED,
    note: str = "已核对修订稿，同意确认。",
):
    return await client.post(
        CHECK_CONFIRM.format(check_id=check_id),
        json={"decision": decision, "note": note},
        headers=auth_header(token),
    )


async def _put(client, token: str, check_id: str, finding_id: str, **payload):
    return await client.put(
        CHECK_DISPOSITION.format(check_id=check_id, finding_id=finding_id),
        json=payload,
        headers=auth_header(token),
    )


async def _delete(client, token: str, check_id: str, finding_id: str):
    return await client.delete(
        CHECK_DISPOSITION.format(check_id=check_id, finding_id=finding_id),
        headers=auth_header(token),
    )


async def _detail(client, token: str, check_id: str):
    return await client.get(
        CHECK_DETAIL.format(check_id=check_id), headers=auth_header(token)
    )


async def _report(client, token: str, review_id: str, fmt: str, template: str):
    return await client.get(
        f"/api/v1/reviews/{review_id}/report",
        params={"format": fmt, "template": template},
        headers=auth_header(token),
    )


async def _custom_role_token(
    client,
    session,
    *,
    code: str,
    permissions: list[str],
    email: str,
    password: str = "Custom#12345",
) -> str:
    from idca.platform.models import Role, User, UserRole
    from idca.platform.security import hash_password

    role = await session.scalar(
        select(Role).where(Role.tenant_id == TENANT_A, Role.code == code)
    )
    if role is None:
        role = Role(
            tenant_id=TENANT_A, code=code, name=code, permissions=permissions
        )
        session.add(role)
        await session.flush()
    user = await session.scalar(select(User).where(User.email == email))
    if user is None:
        user = User(
            tenant_id=TENANT_A,
            email=email,
            password_hash=hash_password(password),
            display_name=code,
        )
        session.add(user)
        await session.flush()
        session.add(UserRole(user_id=user.id, role_id=role.id))
    await session.commit()
    login = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}
    )
    assert login.status_code == 200, login.text
    return login.json()["data"]["access_token"]


async def _preset_user_token(
    client, session, *, email: str, password: str, role_codes: tuple[str, ...]
) -> str:
    from idca.domains.auth.service import AuthService

    try:
        await AuthService(session).create_user(
            tenant_id=TENANT_A,
            email=email,
            password=password,
            display_name=email.split("@")[0],
            role_codes=role_codes,
        )
    except ValueError:
        await session.rollback()
    login = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}
    )
    assert login.status_code == 200, login.text
    return login.json()["data"]["access_token"]


async def _ready_check(
    client,
    session,
    token: str,
    *,
    old_items: list[dict],
    new_items: list[dict] | None = None,
    filename: str = "隐私政策.txt",
    new_filename: str = "隐私政策-修订稿.txt",
    tenant_id: str = TENANT_A,
    task_kwargs: dict | None = None,
):
    original, old_findings = await _seed_review(
        session, old_items, filename=filename, tenant_id=tenant_id
    )
    new_review, new_findings = await _seed_review(
        session,
        new_items if new_items is not None else [],
        filename=new_filename,
        tenant_id=tenant_id,
    )
    task = await _seed_task(
        session,
        source_id=original.id,
        finding_id=old_findings[0].id if old_findings else "",
        tenant_id=tenant_id,
        **(task_kwargs or {}),
    )
    created = await _create_check(client, token, task.id, new_review.id)
    assert created.status_code == 201, created.text
    return {
        "original": original,
        "old_findings": old_findings,
        "new_review": new_review,
        "new_findings": new_findings,
        "task": task,
        "check_id": created.json()["data"]["id"],
        "check": created.json()["data"],
    }


def _default_old_items() -> list[dict]:
    return [
        {
            "rule_id": RULE_17,
            "rule_name": "未告知处理目的",
            "severity": "high",
            "status": "accepted",
            "decision_note": "确认需整改",
            "quote": "旧证据：我们会收集您的姓名与手机号。",
        },
        {
            "rule_id": RULE_23,
            "rule_name": "向第三方提供未告知",
            "severity": "high",
            "status": "rejected",
            "decision_note": "误报",
            "quote": "旧证据：我们会与第三方共享您的信息。",
        },
        {
            "rule_id": RULE_UNKNOWN,
            "rule_name": "未指定个人信息保护负责人",
            "severity": "medium",
            "status": "pending",
            "quote": "旧证据：未指定负责人。",
        },
    ]


def _default_new_items() -> list[dict]:
    return [
        {
            "rule_id": RULE_17,
            "rule_name": "未告知处理目的",
            "severity": "high",
            "quote": "新证据：我们会收集您的姓名与手机号，用于服务改进。",
        },
        {
            "rule_id": RULE_44,
            "rule_name": "未提供撤回方式",
            "severity": "medium",
            "quote": "新增证据：您可以通过客服邮箱撤回同意。",
        },
    ]


# ---------------------------------------------------------------------------
# 1) 迁移 0099：head / 链 / 升级降级 / PostgreSQL DDL
# ---------------------------------------------------------------------------


def _alembic(root: Path, database_url: str, *args: str) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["IDCA_DATABASE_URL"] = database_url
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=str(root),
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )


def test_migration_head_0101_and_chain():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    root = Path(__file__).resolve().parents[1]
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "alembic"))
    script = ScriptDirectory.from_config(config)
    assert script.get_heads() == ["0102_revision_check_amendments"]
    head = script.get_revision("0102_revision_check_amendments")
    assert head is not None
    assert head.down_revision == "0101_tenant_time_indexes"
    tenant_time = script.get_revision("0101_tenant_time_indexes")
    assert tenant_time is not None
    assert tenant_time.down_revision == "0100_index_hygiene"
    hygiene = script.get_revision("0100_index_hygiene")
    assert hygiene is not None
    assert hygiene.down_revision == "0099_revision_finding_dispositions"
    dispositions = script.get_revision("0099_revision_finding_dispositions")
    assert dispositions is not None
    assert dispositions.down_revision == "0098_knowledge_qa_records"
    # 0098 → 0093 链保留
    expected = [
        "0098_knowledge_qa_records",
        "0097_law_impact_notices",
        "0096_revision_confirmations",
        "0095_revision_checks",
        "0094_report_snapshots",
        "0093_review_citation_snapshot",
        "0092_data_integrity",
    ]
    chain = []
    revision = head
    while revision is not None:
        chain.append(revision.revision)
        revision = (
            script.get_revision(revision.down_revision)
            if revision.down_revision
            else None
        )
    assert chain[:11] == [
        "0102_revision_check_amendments",
        "0101_tenant_time_indexes",
        "0100_index_hygiene",
        "0099_revision_finding_dispositions",
        *expected,
    ]


def test_migration_0099_upgrade_downgrade_roundtrip(tmp_path):
    root = Path(__file__).resolve().parents[1]
    db_file = tmp_path / "revision-dispositions-migrate.db"
    url = f"sqlite+aiosqlite:///{db_file.as_posix()}"

    # 先只升到 0098：逐项处置表尚不存在
    parent = _alembic(root, url, "upgrade", "0098_knowledge_qa_records")
    assert parent.returncode == 0, parent.stderr + parent.stdout
    with sqlite3.connect(db_file) as conn:
        assert conn.execute("select version_num from alembic_version").fetchall() == [
            ("0098_knowledge_qa_records",)
        ]
        assert (
            conn.execute(
                "select name from sqlite_master "
                "where name='revision_finding_dispositions'"
            ).fetchone()
            is None
        )

    # 0098 → head（0099 → 0100 → 0101）
    upgraded = _alembic(root, url, "upgrade", "head")
    assert upgraded.returncode == 0, upgraded.stderr + upgraded.stdout
    with sqlite3.connect(db_file) as conn:
        assert conn.execute("select version_num from alembic_version").fetchall() == [
            ("0102_revision_check_amendments",)
        ]
        info = conn.execute(
            "pragma table_info(revision_finding_dispositions)"
        ).fetchall()
        assert {row[1]: row[2] for row in info} == {
            "id": "VARCHAR(36)",
            "tenant_id": "VARCHAR(36)",
            "revision_check_id": "VARCHAR(36)",
            "finding_id": "VARCHAR(36)",
            "decision": "VARCHAR(16)",
            "note": "TEXT",
            "decided_by": "VARCHAR(255)",
            "decided_at": "DATETIME",
            "created_at": "DATETIME",
            "updated_at": "DATETIME",
        }
        not_null = {row[1]: row[3] for row in info}
        assert all(value == 1 for value in not_null.values()), not_null
        defaults = {row[1]: row[4] for row in info}
        assert defaults["decision"] == "''"
        assert defaults["note"] == "''"
        assert defaults["decided_by"] == "''"
        assert defaults["decided_at"] is None
        assert "CURRENT_TIMESTAMP" in (defaults["created_at"] or "").upper()
        assert "CURRENT_TIMESTAMP" in (defaults["updated_at"] or "").upper()

        # 唯一约束 (revision_check_id, finding_id)
        unique_columns = []
        for index in conn.execute(
            "pragma index_list(revision_finding_dispositions)"
        ).fetchall():
            if index[2]:
                unique_columns.append(
                    tuple(
                        item[2]
                        for item in conn.execute(f"pragma index_info('{index[1]}')")
                    )
                )
        assert ("revision_check_id", "finding_id") in unique_columns

        indexes = {
            row[0]
            for row in conn.execute(
                "select name from sqlite_master where type='index' "
                "and tbl_name='revision_finding_dispositions'"
            )
        }
        assert {
            "ix_revision_finding_dispositions_tenant_id",
            "ix_revision_finding_dispositions_revision_check_id",
            "ix_revision_finding_dispositions_tenant_check",
        } <= indexes
        composite = tuple(
            item[2]
            for item in conn.execute(
                "pragma index_info('ix_revision_finding_dispositions_tenant_check')"
            )
        )
        assert composite == ("tenant_id", "revision_check_id")

        # 外键：仅 revision_check_id → revision_checks CASCADE；finding_id 不设外键
        fks = {
            (row[3], row[2], row[6])
            for row in conn.execute(
                "pragma foreign_key_list(revision_finding_dispositions)"
            )
        }
        assert fks == {("revision_check_id", "revision_checks", "CASCADE")}

        # 默认值真实生效；同一 (check, finding) 第二次插入被唯一约束拒绝
        insert_sql = (
            "insert into revision_finding_dispositions "
            "(id, tenant_id, revision_check_id, finding_id, decision, decided_at) "
            "values (?, ?, ?, ?, ?, ?)"
        )
        row = (
            "disp-1",
            "tenant-1",
            "check-1",
            "finding-1",
            "resolved",
            "2026-12-30 10:00:00.000000",
        )
        conn.execute(insert_sql, row)
        conn.commit()
        legacy = conn.execute(
            "select note, decided_by, created_at, updated_at "
            "from revision_finding_dispositions where id='disp-1'"
        ).fetchone()
        assert legacy[0] == ""
        assert legacy[1] == ""
        assert legacy[2] and legacy[3]
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(insert_sql, ("disp-2", *row[1:]))
        conn.rollback()
        # 不同 finding 或不同 check 不冲突
        conn.execute(
            insert_sql,
            ("disp-3", "tenant-1", "check-1", "finding-2", "still_open", row[5]),
        )
        conn.execute(
            insert_sql,
            ("disp-4", "tenant-1", "check-2", "finding-1", "insufficient", row[5]),
        )
        conn.commit()

    # 降级回 0098：只删除逐项处置表，0098 问答记录与 0097/0096 表保持
    downgraded = _alembic(root, url, "downgrade", "0098_knowledge_qa_records")
    assert downgraded.returncode == 0, downgraded.stderr + downgraded.stdout
    with sqlite3.connect(db_file) as conn:
        assert conn.execute("select version_num from alembic_version").fetchall() == [
            ("0098_knowledge_qa_records",)
        ]
        assert (
            conn.execute(
                "select name from sqlite_master "
                "where name='revision_finding_dispositions'"
            ).fetchone()
            is None
        )
        assert (
            conn.execute(
                "select name from sqlite_master where type='index' "
                "and name like 'ix_revision_finding_dispositions%'"
            ).fetchall()
            == []
        )
        for table in ("revision_checks", "knowledge_qa_records", "law_impact_notices"):
            assert (
                conn.execute(
                    "select name from sqlite_master where name=?", (table,)
                ).fetchone()
                is not None
            ), table

    # 再次升级到 head：表恢复且为空
    reupgraded = _alembic(root, url, "upgrade", "head")
    assert reupgraded.returncode == 0, reupgraded.stderr + reupgraded.stdout
    with sqlite3.connect(db_file) as conn:
        assert conn.execute("select version_num from alembic_version").fetchall() == [
            ("0102_revision_check_amendments",)
        ]
        assert (
            conn.execute(
                "select name from sqlite_master "
                "where name='revision_finding_dispositions'"
            ).fetchone()
            is not None
        )
        assert conn.execute(
            "select count(*) from revision_finding_dispositions"
        ).fetchone() == (0,)


def test_migration_0099_renders_postgres_ddl_offline():
    """离线生成 PostgreSQL DDL（不连接数据库）：验证类型/唯一约束/索引/CASCADE。"""
    root = Path(__file__).resolve().parents[1]
    postgres_url = "postgresql+asyncpg://idca:idca@127.0.0.1:5432/idca"
    upgraded = _alembic(
        root,
        postgres_url,
        "upgrade",
        "0098_knowledge_qa_records:0099_revision_finding_dispositions",
        "--sql",
    )
    if upgraded.returncode != 0 and "asyncpg" in (upgraded.stderr or ""):
        pytest.skip("未安装 asyncpg，跳过离线 PostgreSQL DDL 渲染")
    assert upgraded.returncode == 0, upgraded.stderr + upgraded.stdout
    ddl = upgraded.stdout
    assert "CREATE TABLE revision_finding_dispositions" in ddl
    assert "decided_at TIMESTAMP WITH TIME ZONE NOT NULL" in ddl
    assert "created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL" in ddl
    assert "updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL" in ddl
    assert (
        "CONSTRAINT uq_revision_finding_dispositions_check_finding UNIQUE "
        "(revision_check_id, finding_id)" in ddl
    )
    assert ddl.count("ON DELETE CASCADE") == 1
    for name in (
        "ix_revision_finding_dispositions_tenant_id",
        "ix_revision_finding_dispositions_revision_check_id",
        "ix_revision_finding_dispositions_tenant_check",
    ):
        assert f"CREATE INDEX {name}" in ddl, name

    downgraded = _alembic(
        root,
        postgres_url,
        "downgrade",
        "0099_revision_finding_dispositions:0098_knowledge_qa_records",
        "--sql",
    )
    assert downgraded.returncode == 0, downgraded.stderr + downgraded.stdout
    assert "DROP TABLE revision_finding_dispositions" in downgraded.stdout
    for name in (
        "ix_revision_finding_dispositions_tenant_check",
        "ix_revision_finding_dispositions_revision_check_id",
        "ix_revision_finding_dispositions_tenant_id",
    ):
        assert f"DROP INDEX {name}" in downgraded.stdout, name


# ---------------------------------------------------------------------------
# 2) 权限、输入校验、404 与未 ready 的 409
# ---------------------------------------------------------------------------


async def test_disposition_permissions_and_validation(client, tokens, session):
    token = tokens["reviewer"]
    scenario = await _ready_check(
        client,
        session,
        token,
        old_items=_default_old_items(),
        new_items=_default_new_items(),
    )
    check_id = scenario["check_id"]
    old_findings = scenario["old_findings"]
    new_findings = scenario["new_findings"]
    finding_id = old_findings[0].id

    # 只读审计员：缺 review:write → 403
    denied = await _put(
        client, tokens["auditor"], check_id, finding_id,
        decision=DECISION_RESOLVED, note="越权",
    )
    assert denied.status_code == 403, denied.text
    assert "review:write" in denied.json()["message"]
    assert (
        await _delete(client, tokens["auditor"], check_id, finding_id)
    ).status_code == 403

    # 业务提交人：有 workflow:write 但缺 review:write → 403
    submitter = await _preset_user_token(
        client,
        session,
        email="disposition-submitter@idca.local",
        password="Submitter#12345",
        role_codes=("submitter",),
    )
    denied = await _put(
        client, submitter, check_id, finding_id,
        decision=DECISION_RESOLVED, note="越权",
    )
    assert denied.status_code == 403
    assert "review:write" in denied.json()["message"]
    assert (await _delete(client, submitter, check_id, finding_id)).status_code == 403

    # 仅有 review:write（缺 workflow:write）→ 403
    review_only = await _custom_role_token(
        client,
        session,
        code="disposition_review_write_only",
        permissions=["review:write"],
        email="disposition-review-only@idca.local",
    )
    denied = await _put(
        client, review_only, check_id, finding_id,
        decision=DECISION_RESOLVED, note="越权",
    )
    assert denied.status_code == 403
    assert "workflow:write" in denied.json()["message"]
    assert (
        await _delete(client, review_only, check_id, finding_id)
    ).status_code == 403

    # 未认证 → 401
    unauthenticated = await client.put(
        CHECK_DISPOSITION.format(check_id=check_id, finding_id=finding_id),
        json={"decision": DECISION_RESOLVED, "note": "未认证"},
        headers=auth_header("not-a-valid-token"),
    )
    assert unauthenticated.status_code == 401

    # 非法 decision / 缺字段 / note 超 1000 → 422
    bad_decision = await _put(
        client, token, check_id, finding_id, decision="closed", note="x"
    )
    assert bad_decision.status_code == 422, bad_decision.text
    missing_decision = await _put(client, token, check_id, finding_id, note="x")
    assert missing_decision.status_code == 422
    too_long = await _put(
        client, token, check_id, finding_id,
        decision=DECISION_RESOLVED, note="字" * 1001,
    )
    assert too_long.status_code == 422, too_long.text
    assert "1000" in too_long.text
    missing_note = await _put(
        client, token, check_id, finding_id, decision=DECISION_RESOLVED
    )
    # note 可为空：缺省 note 使用默认空串，应成功而不是 422
    assert missing_note.status_code == 200, missing_note.text
    assert missing_note.json()["data"]["dispositions"][0]["note"] == ""
    # 清掉刚才成功写入的条目，继续验证 404
    cleared = await _delete(client, token, check_id, finding_id)
    assert cleared.status_code == 200

    # check 不存在 / 跨租户 → 404
    missing_check = await _put(
        client, token, "check-missing", finding_id,
        decision=DECISION_RESOLVED, note="x",
    )
    assert missing_check.status_code == 404
    outside_check = await _put(
        client, tokens["outsider"], check_id, finding_id,
        decision=DECISION_RESOLVED, note="x",
    )
    assert outside_check.status_code == 404
    assert check_id not in outside_check.text
    assert (
        await _delete(client, tokens["outsider"], check_id, finding_id)
    ).status_code == 404
    assert (
        await _delete(client, token, "check-missing", finding_id)
    ).status_code == 404

    # finding 不存在 / 属于新审查（新问题）/ 属于其他审查 → 404
    for bad_finding in (
        "finding-missing",
        new_findings[0].id,
    ):
        response = await _put(
            client, token, check_id, bad_finding,
            decision=DECISION_RESOLVED, note="x",
        )
        assert response.status_code == 404, (bad_finding, response.text)
        assert "原审查风险项不存在" in response.json()["message"]
        assert (
            await _delete(client, token, check_id, bad_finding)
        ).status_code == 404
    other_original, other_findings = await _seed_review(
        session, [{"rule_id": RULE_17, "quote": "其他审查的证据"}], filename="其他.txt"
    )
    response = await _put(
        client, token, check_id, other_findings[0].id,
        decision=DECISION_RESOLVED, note="x",
    )
    assert response.status_code == 404
    assert "原审查风险项不存在" in response.json()["message"]
    assert other_original.id  # 旧审查存在，只是不属于该 check

    # 失败的 403/422/404 请求都没有落任何处置；只有此前两次成功写/删各记一条审计
    data = (await _detail(client, token, check_id)).json()["data"]
    assert data["dispositions"] == []
    assert data["disposition_summary"] == {
        "total": 3,
        "resolved": 0,
        "still_open": 0,
        "insufficient": 0,
        "undisposed": 3,
    }
    saved_rows, _ = await list_audit_logs(
        session, TENANT_A, event="revision_finding_disposition_saved", limit=200
    )
    removed_rows, _ = await list_audit_logs(
        session, TENANT_A, event="revision_finding_disposition_removed", limit=200
    )
    saved = [
        row
        for row in saved_rows
        if (row.detail or {}).get("revision_check_id") == check_id
    ]
    removed = [
        row
        for row in removed_rows
        if (row.detail or {}).get("revision_check_id") == check_id
    ]
    assert len(saved) == 1
    assert saved[0].detail["finding_id"] == finding_id
    assert saved[0].detail["decision"] == DECISION_RESOLVED
    assert saved[0].detail["has_note"] is False
    assert saved[0].detail["note_chars"] == 0
    assert len(removed) == 1
    assert removed[0].detail["finding_id"] == finding_id
    assert removed[0].detail["previous_decision"] == DECISION_RESOLVED
    await session.rollback()


async def test_pending_and_failed_reject_dispositions(client, tokens, session):
    token = tokens["reviewer"]
    original, [old] = await _seed_review(
        session, [{"rule_id": RULE_17, "quote": "旧稿证据"}]
    )
    new_review, _ = await _seed_review(session, [], status="running")
    task = await _seed_task(session, source_id=original.id, finding_id=old.id)
    created = await _create_check(client, token, task.id, new_review.id)
    assert created.status_code == 201, created.text
    check_id = created.json()["data"]["id"]
    assert created.json()["data"]["status"] == "pending"

    pending = await _put(
        client, token, check_id, old.id,
        decision=DECISION_RESOLVED, note="尚未就绪",
    )
    assert pending.status_code == 409, pending.text
    assert pending.json()["code"] == 1015
    assert "尚未完成" in pending.json()["message"]
    assert "不能填写逐项处置" in pending.json()["message"]
    assert (
        await _delete(client, token, check_id, old.id)
    ).status_code == 409

    new_review.status = "failed"
    await session.commit()
    failed = await _put(
        client, token, check_id, old.id,
        decision=DECISION_RESOLVED, note="审查失败",
    )
    assert failed.status_code == 409, failed.text
    assert failed.json()["code"] == 1015
    assert "失败" in failed.json()["message"]
    assert (
        await _delete(client, token, check_id, old.id)
    ).status_code == 409

    data = (await _detail(client, token, check_id)).json()["data"]
    assert data["status"] == "new_review_failed"
    assert data["dispositions"] == []

    # 完成后恢复可写
    new_review.status = "completed"
    await session.commit()
    saved = await _put(
        client, token, check_id, old.id,
        decision=DECISION_STILL_OPEN, note="仍需处理",
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["data"]["dispositions"][0]["finding_id"] == old.id


# ---------------------------------------------------------------------------
# 3) upsert、读模型顺序/统计、审计脱敏、只读性与不改变其它状态
# ---------------------------------------------------------------------------


async def test_put_upsert_order_summary_audit_and_no_side_effects(
    client, tokens, session
):
    token = tokens["reviewer"]
    scenario = await _ready_check(
        client, session, token, old_items=_default_old_items()
    )
    check_id = scenario["check_id"]
    old_findings = scenario["old_findings"]
    first, second, third = (item.id for item in old_findings)
    task = scenario["task"]
    task_id = task.id
    original_review_id = scenario["original"].id
    new_review_id = scenario["new_review"].id

    writer = await _custom_role_token(
        client,
        session,
        code="disposition_both_write",
        permissions=["review:write", "workflow:write"],
        email="disposition-writer@idca.local",
    )

    async def state() -> tuple:
        await session.refresh(task)
        for finding in old_findings:
            await session.refresh(finding)
        decision_count = await session.scalar(
            select(func.count())
            .select_from(FindingDecision)
            .where(FindingDecision.review_id == original_review_id)
        )
        event_count = await session.scalar(
            select(func.count())
            .select_from(RemediationEvent)
            .where(RemediationEvent.task_id == task_id)
        )
        finding_count = await session.scalar(
            select(func.count())
            .select_from(Finding)
            .where(
                Finding.review_id.in_(
                    [original_review_id, new_review_id]
                )
            )
        )
        check_row = await session.get(RevisionCheck, check_id)
        values = (
            task.status,
            task.verification_note,
            task.verified_by,
            task.verified_at,
            task.updated_at,
            tuple(
                (
                    finding.status,
                    finding.decision_note,
                    finding.decided_by,
                    finding.decided_at,
                )
                for finding in old_findings
            ),
            decision_count,
            event_count,
            finding_count,
            check_row.confirmed_decision if check_row else None,
            check_row.confirmed_note if check_row else None,
            check_row.confirmed_by if check_row else None,
            check_row.confirmed_at if check_row else None,
            check_row.task_id if check_row else None,
            check_row.original_review_id if check_row else None,
            check_row.new_review_id if check_row else None,
        )
        await session.rollback()
        return values

    before = await state()
    assert before[0] == "open"

    # 先处置第 3 条旧问题，再处置第 1 条
    third_resp = await _put(
        client, token, check_id, third,
        decision=DECISION_STILL_OPEN, note="第三条备注",
    )
    assert third_resp.status_code == 200, third_resp.text
    first_resp = await _put(
        client, token, check_id, first,
        decision=DECISION_RESOLVED, note="  第一条备注  ",
    )
    assert first_resp.status_code == 200, first_resp.text
    data = first_resp.json()["data"]
    assert data["confirmation"] is None
    # 顺序按原问题顺序（第 1 条、第 3 条），不是保存顺序
    assert [item["finding_id"] for item in data["dispositions"]] == [first, third]
    first_disp, third_disp = data["dispositions"]
    assert first_disp["note"] == "第一条备注"  # strip 后保存
    assert first_disp["decision"] == DECISION_RESOLVED
    assert first_disp["decision_label"] == DECISION_LABELS[DECISION_RESOLVED]
    assert first_disp["decided_by"] == "reviewer@idca.local"
    assert third_disp["decision"] == DECISION_STILL_OPEN
    assert third_disp["decision_label"] == "仍需处理"
    for item in data["dispositions"]:
        moment = datetime.fromisoformat(item["decided_at"].replace("Z", "+00:00"))
        assert moment.tzinfo is not None
        assert moment.utcoffset().total_seconds() == 0
    assert data["disposition_summary"] == {
        "total": 3,
        "resolved": 1,
        "still_open": 1,
        "insufficient": 0,
        "undisposed": 1,
    }

    # 同一 finding 再次保存：更新结论/备注/处置人，不新增行
    updated = await _put(
        client, writer, check_id, third,
        decision=DECISION_STILL_OPEN, note="第三条备注-更新",
    )
    assert updated.status_code == 200, updated.text
    updated_third = updated.json()["data"]["dispositions"][1]
    assert updated_third["finding_id"] == third
    assert updated_third["note"] == "第三条备注-更新"
    assert updated_third["decided_by"] == "disposition-writer@idca.local"
    assert updated.json()["data"]["disposition_summary"]["still_open"] == 1

    # 改成 insufficient 且清空备注
    changed = await _put(
        client, token, check_id, first,
        decision=DECISION_INSUFFICIENT, note="",
    )
    assert changed.status_code == 200, changed.text
    changed_first = changed.json()["data"]["dispositions"][0]
    assert changed_first["decision"] == DECISION_INSUFFICIENT
    assert changed_first["decision_label"] == "材料不足，无法确认"
    assert changed_first["note"] == ""
    assert changed.json()["data"]["disposition_summary"] == {
        "total": 3,
        "resolved": 0,
        "still_open": 1,
        "insufficient": 1,
        "undisposed": 1,
    }

    # 空白备注允许；1000 字边界可保存，1001 字被拒绝且不覆盖已有值
    blank = await _put(
        client, token, check_id, first,
        decision=DECISION_INSUFFICIENT, note="  \n\t  ",
    )
    assert blank.status_code == 200, blank.text
    assert blank.json()["data"]["dispositions"][0]["note"] == ""
    exact = "注" * 1000
    boundary = await _put(
        client, token, check_id, first,
        decision=DECISION_INSUFFICIENT, note=f"  {exact}\n",
    )
    assert boundary.status_code == 200, boundary.text
    assert boundary.json()["data"]["dispositions"][0]["note"] == exact
    over = await _put(
        client, token, check_id, first,
        decision=DECISION_RESOLVED, note="长" * 1001,
    )
    assert over.status_code == 422, over.text
    still = (await _detail(client, token, check_id)).json()["data"]
    assert still["dispositions"][0]["decision"] == DECISION_INSUFFICIENT
    assert still["dispositions"][0]["note"] == exact

    # 数据库里只有 2 条（upsert 未产生重复行）
    rows = list(
        await session.scalars(
            select(RevisionFindingDisposition).where(
                RevisionFindingDisposition.revision_check_id == check_id
            )
        )
    )
    assert len(rows) == 2
    assert {row.finding_id for row in rows} == {first, third}

    # 审计：每次成功保存一条，created 标志正确，detail 只含元数据、绝不含备注原文
    saved_rows, _ = await list_audit_logs(
        session, TENANT_A, event="revision_finding_disposition_saved", limit=200
    )
    saved = [
        row for row in saved_rows if (row.detail or {}).get("revision_check_id") == check_id
    ]
    assert len(saved) == 6  # 上面的 6 次成功 PUT（422 的 1001 字不写审计）
    details = [row.detail for row in saved]
    assert all(
        set(detail)
        <= {
            "revision_check_id",
            "finding_id",
            "decision",
            "has_note",
            "note_chars",
            "created",
            "trace_id",
        }
        for detail in details
    )
    assert all("note" not in detail for detail in details)
    serialized = json.dumps(details, ensure_ascii=False, default=str)
    for raw_note in ("第一条备注", "第三条备注", "第三条备注-更新", exact[:20]):
        assert raw_note not in serialized
    by_finding: dict[str, list[dict]] = {}
    for detail in details:
        by_finding.setdefault(detail["finding_id"], []).append(detail)
    for finding_id in (first, third):
        flags = [detail["created"] for detail in by_finding[finding_id]]
        assert flags.count(True) == 1
        assert flags.count(False) == len(flags) - 1
    assert len(by_finding[first]) == 4
    assert len(by_finding[third]) == 2
    assert {detail["has_note"] for detail in details} == {True, False}
    assert max(detail["note_chars"] for detail in details) == 1000
    assert all(
        detail["note_chars"] == (0 if not detail["has_note"] else detail["note_chars"])
        for detail in details
    )

    # PUT / DELETE 不改变整改任务、验收字段、原 finding 决策、流转事件或整单确认
    after = await state()
    assert after == before

    # 列表与详情都实时装配 dispositions / summary
    listing = await client.get(
        TASK_CHECKS.format(task_id=task_id), headers=auth_header(token)
    )
    assert listing.status_code == 200, listing.text
    item = listing.json()["data"]["items"][0]
    assert item["dispositions"] == still["dispositions"]
    assert item["disposition_summary"] == still["disposition_summary"]

    # 只读详情 / 列表不写审计
    saved_before_read = len(
        (
            await list_audit_logs(
                session, TENANT_A, event="revision_finding_disposition_saved", limit=200
            )
        )[0]
    )
    await session.rollback()
    assert (await _detail(client, token, check_id)).status_code == 200
    assert (
        await client.get(
            TASK_CHECKS.format(task_id=task_id), headers=auth_header(token)
        )
    ).status_code == 200
    saved_after_read = len(
        (
            await list_audit_logs(
                session, TENANT_A, event="revision_finding_disposition_saved", limit=200
            )
        )[0]
    )
    await session.rollback()
    assert saved_after_read == saved_before_read

    # DELETE：删除存在项、幂等、审计仅含元数据
    removed = await _delete(client, token, check_id, first)
    assert removed.status_code == 200, removed.text
    removed_data = removed.json()["data"]
    assert [item["finding_id"] for item in removed_data["dispositions"]] == [third]
    assert removed_data["disposition_summary"] == {
        "total": 3,
        "resolved": 0,
        "still_open": 1,
        "insufficient": 0,
        "undisposed": 2,
    }
    removed_rows, _ = await list_audit_logs(
        session, TENANT_A, event="revision_finding_disposition_removed", limit=200
    )
    removed_audit = [
        row for row in removed_rows if (row.detail or {}).get("revision_check_id") == check_id
    ]
    assert len(removed_audit) == 1
    removed_detail = removed_audit[0].detail
    assert set(removed_detail) <= {
        "revision_check_id",
        "finding_id",
        "previous_decision",
        "trace_id",
    }
    assert removed_detail["finding_id"] == first
    assert removed_detail["previous_decision"] == DECISION_INSUFFICIENT
    assert "note" not in removed_detail
    assert exact[:20] not in json.dumps(removed_detail, ensure_ascii=False, default=str)
    await session.rollback()

    again = await _delete(client, token, check_id, first)
    assert again.status_code == 200, again.text
    assert again.json()["data"]["dispositions"] == removed_data["dispositions"]
    removed_rows, _ = await list_audit_logs(
        session, TENANT_A, event="revision_finding_disposition_removed", limit=200
    )
    assert len(
        [
            row
            for row in removed_rows
            if (row.detail or {}).get("revision_check_id") == check_id
        ]
    ) == 1  # 幂等删除不再写审计
    await session.rollback()

    # 删除后其它状态依然不变、整单仍未确认
    final_state = await state()
    assert final_state == before


# ---------------------------------------------------------------------------
# 4) 整单确认锁定：确认前有处置仍可确认；确认后 PUT/DELETE 409 且只读
# ---------------------------------------------------------------------------


async def test_confirm_with_dispositions_then_lock(client, tokens, session):
    token = tokens["reviewer"]
    scenario = await _ready_check(
        client, session, token, old_items=_default_old_items()
    )
    check_id = scenario["check_id"]
    first, second, third = (item.id for item in scenario["old_findings"])

    # 只处置 2/3，确认不强制要求逐项处置全部完成
    assert (
        await _put(
            client, token, check_id, first,
            decision=DECISION_RESOLVED, note="逐项备注一",
        )
    ).status_code == 200
    assert (
        await _put(
            client, token, check_id, second,
            decision=DECISION_STILL_OPEN, note="逐项备注二",
        )
    ).status_code == 200

    confirmed = await _confirm(client, token, check_id, DECISION_RESOLVED, "整单确认意见")
    assert confirmed.status_code == 200, confirmed.text
    data = confirmed.json()["data"]
    assert data["confirmation"]["decision"] == DECISION_RESOLVED
    assert data["confirmation"]["note"] == "整单确认意见"
    assert [item["finding_id"] for item in data["dispositions"]] == [first, second]
    assert [item["note"] for item in data["dispositions"]] == ["逐项备注一", "逐项备注二"]
    assert data["disposition_summary"] == {
        "total": 3,
        "resolved": 1,
        "still_open": 1,
        "insufficient": 0,
        "undisposed": 1,
    }
    confirmation_before = data["confirmation"]

    # 确认后 PUT / DELETE 一律 409，提示明确；不覆盖已有处置或整单确认
    for method in ("put", "delete"):
        if method == "put":
            blocked = await _put(
                client, token, check_id, third,
                decision=DECISION_RESOLVED, note="确认后试图写入",
            )
        else:
            blocked = await _delete(client, token, check_id, first)
        assert blocked.status_code == 409, (method, blocked.text)
        assert blocked.json()["code"] == 1015
        assert blocked.json()["message"] == DISPOSITION_CONFIRMED_MESSAGE
        assert "已人工确认" in blocked.json()["message"]
        assert "不可修改" in blocked.json()["message"]

    after = (await _detail(client, token, check_id)).json()["data"]
    assert after["confirmation"] == confirmation_before
    assert [item["finding_id"] for item in after["dispositions"]] == [first, second]
    assert after["disposition_summary"]["undisposed"] == 1

    # 确认后读取仍可用（只读）
    assert (await _detail(client, token, check_id)).status_code == 200
    assert after["status"] == "ready"

    # 另一个 check：确认前未逐项处置也可确认；确认后返回空 dispositions
    scenario2 = await _ready_check(
        client, session, token, old_items=_default_old_items()
    )
    confirmed2 = await _confirm(
        client, token, scenario2["check_id"], DECISION_INSUFFICIENT, "材料不足"
    )
    assert confirmed2.status_code == 200, confirmed2.text
    data2 = confirmed2.json()["data"]
    assert data2["dispositions"] == []
    assert data2["disposition_summary"] == {
        "total": 3,
        "resolved": 0,
        "still_open": 0,
        "insufficient": 0,
        "undisposed": 3,
    }
    blocked2 = await _put(
        client, token, scenario2["check_id"], scenario2["old_findings"][0].id,
        decision=DECISION_RESOLVED, note="确认后写入",
    )
    assert blocked2.status_code == 409


# ---------------------------------------------------------------------------
# 5) 租户隔离 / 其它审查 finding
# ---------------------------------------------------------------------------


async def test_tenant_isolation_and_other_tenant_findings(client, tokens, session):
    token = tokens["reviewer"]
    outsider = tokens["outsider"]
    scenario_a = await _ready_check(
        client,
        session,
        token,
        old_items=[{"rule_id": RULE_17, "quote": "A旧证据"}],
    )
    check_a = scenario_a["check_id"]
    finding_a = scenario_a["old_findings"][0].id

    # 租户 B 用户对 A 的 check PUT/DELETE/GET 全部 404
    for response in (
        await _put(
            client, outsider, check_a, finding_a,
            decision=DECISION_RESOLVED, note="越权租户",
        ),
        await _delete(client, outsider, check_a, finding_a),
        await _detail(client, outsider, check_a),
    ):
        assert response.status_code == 404, response.text
        assert check_a not in response.text

    # 租户 B 自己的复查与处置互不可见
    scenario_b = await _ready_check(
        client,
        session,
        outsider,
        old_items=[{"rule_id": RULE_17, "quote": "B旧证据"}],
        new_items=[],
        filename="B政策.txt",
        new_filename="B政策-修订稿.txt",
        tenant_id=TENANT_B,
    )
    check_b = scenario_b["check_id"]
    finding_b = scenario_b["old_findings"][0].id
    saved_b = await _put(
        client, outsider, check_b, finding_b,
        decision=DECISION_STILL_OPEN, note="B租户的处置",
    )
    assert saved_b.status_code == 200, saved_b.text
    assert saved_b.json()["data"]["dispositions"][0]["decided_by"] == (
        "outsider@idca.local"
    )

    # 租户 A 看不到 B 的 check，也不能拿 B 的 finding 写到 A 的 check
    assert (await _detail(client, token, check_b)).status_code == 404
    cross = await _put(
        client, token, check_a, finding_b,
        decision=DECISION_RESOLVED, note="跨租户 finding",
    )
    assert cross.status_code == 404
    assert "原审查风险项不存在" in cross.json()["message"]

    # A 的 check 仍未落任何处置；B 的处置只属于 B
    data_a = (await _detail(client, token, check_a)).json()["data"]
    assert data_a["dispositions"] == []
    data_b = (await _detail(client, outsider, check_b)).json()["data"]
    assert [item["finding_id"] for item in data_b["dispositions"]] == [finding_b]

    rows = list(
        await session.scalars(
            select(RevisionFindingDisposition).where(
                RevisionFindingDisposition.revision_check_id.in_([check_a, check_b])
            )
        )
    )
    assert [(row.revision_check_id, row.finding_id, row.tenant_id) for row in rows] == [
        (check_b, finding_b, TENANT_B)
    ]
    await session.rollback()


# ---------------------------------------------------------------------------
# 6) 报告：有逐项处置的已确认复查在三格式中追加摘要与逐项处置
# ---------------------------------------------------------------------------


def _disposition_summary_text(data: dict) -> str:
    summary = data["disposition_summary"]
    return (
        f"逐项处置摘要：已逐项处置 {len(data['dispositions'])}/{summary['total']} 项"
        f"（确认已整改 {summary['resolved']} 项、仍需处理 {summary['still_open']} 项、"
        f"材料不足 {summary['insufficient']} 项；未逐项处置 {summary['undisposed']} 项）。"
    )


def _disposition_time(value: str) -> str:
    moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return moment.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")


def _assert_disposition_report(data: dict, text: str) -> None:
    compact = _compact(text)
    confirmation = data["confirmation"]
    comparison = data["comparison"]

    def has(needle: str) -> None:
        target = _compact(needle)
        assert target and target in compact, needle

    has(SECTION_TITLE)
    has(f"人工确认结论：{confirmation['decision_label']}")
    has(f"确认意见：{confirmation['note']}")
    has(_disposition_summary_text(data))
    for item in data["dispositions"]:
        has(
            f"人工处置：{item['decision_label']}；处置说明：{item['note']}；"
            f"处置人：{item['decided_by']}；处置时间：{_disposition_time(item['decided_at'])}"
        )
    disposed_ids = {item["finding_id"] for item in data["dispositions"]}
    for item in comparison["old_findings"]:
        if item["original"]["finding_id"] not in disposed_ids:
            has("人工处置：未逐项处置")
    has(f"免责声明：{DISCLAIMER}")


async def test_report_with_dispositions_in_markdown_docx_pdf(
    client, tokens, session, monkeypatch
):
    _require_font()
    _freeze_report_clock(monkeypatch)
    token = tokens["reviewer"]
    scenario = await _ready_check(
        client,
        session,
        token,
        old_items=_default_old_items(),
        new_items=_default_new_items(),
    )
    check_id = scenario["check_id"]
    first, second, third = (item.id for item in scenario["old_findings"])

    assert (
        await _put(
            client, token, check_id, first,
            decision=DECISION_RESOLVED, note="逐项备注：已补充告知目的",
        )
    ).status_code == 200
    assert (
        await _put(
            client, token, check_id, second,
            decision=DECISION_STILL_OPEN, note="逐项备注：仍需补充共享告知",
        )
    ).status_code == 200
    confirmed = await _confirm(
        client, token, check_id, DECISION_RESOLVED, "整单确认意见：已核对"
    )
    assert confirmed.status_code == 200, confirmed.text
    data = confirmed.json()["data"]
    assert data["disposition_summary"] == {
        "total": 3,
        "resolved": 1,
        "still_open": 1,
        "insufficient": 0,
        "undisposed": 1,
    }
    assert [item["finding_id"] for item in data["dispositions"]] == [first, second]

    for fmt in ("md", "docx", "pdf"):
        for template in ("standard", "executive", "audit"):
            if template != "standard" and fmt != "md":
                continue
            response = await _report(client, token, scenario["original"].id, fmt, template)
            assert response.status_code == 200, (fmt, template, response.text)
            text = _report_text(fmt, response.content)
            _assert_disposition_report(data, text)

    # 未处置的第 3 条旧问题明确标注「未逐项处置」，且不得显示为已整改
    md = (
        await _report(client, token, scenario["original"].id, "md", "standard")
    ).content.decode("utf-8")
    compact = _compact(md)
    third_heading = _compact(
        f"3. {scenario['old_findings'][2].rule_name}"
        f"（规则编号：{RULE_UNKNOWN}；严重度：中；本任务对应问题：否）"
    )
    start = compact.find(third_heading)
    end = compact.find(_compact("**新增问题**"), start)
    assert start != -1 and end > start
    block = compact[start:end]
    assert _compact("人工处置：未逐项处置") in block
    assert "确认已整改" not in block

    # 逐项处置只挂在对应的旧问题下：第 1 条块含第 1 条备注，不含第 2 条备注
    first_heading = _compact(
        f"1. {scenario['old_findings'][0].rule_name}"
        f"（规则编号：{RULE_17}；严重度：高；本任务对应问题：是）"
    )
    second_heading = _compact(
        f"2. {scenario['old_findings'][1].rule_name}"
        f"（规则编号：{RULE_23}；严重度：高；本任务对应问题：否）"
    )
    p1 = compact.find(first_heading)
    p2 = compact.find(second_heading)
    p3 = compact.find(third_heading)
    assert p1 < p2 < p3
    assert _compact("逐项备注：已补充告知目的") in compact[p1:p2]
    assert _compact("逐项备注：仍需补充共享告知") not in compact[p1:p2]
    assert _compact("逐项备注：仍需补充共享告知") in compact[p2:p3]


async def test_report_excludes_unconfirmed_or_unready_dispositions(
    client, tokens, session, monkeypatch
):
    _require_font()
    _freeze_report_clock(monkeypatch)
    token = tokens["reviewer"]
    scenario = await _ready_check(
        client,
        session,
        token,
        old_items=_default_old_items(),
        new_items=_default_new_items(),
    )
    check_id = scenario["check_id"]
    first = scenario["old_findings"][0].id
    marker = "UNCONFIRMED-DISPOSITION-NOTE-不应出现"
    assert (
        await _put(
            client, token, check_id, first,
            decision=DECISION_RESOLVED, note=marker,
        )
    ).status_code == 200

    # 复查已 ready 且有逐项处置，但整单未确认：报告不追加章节/处置
    for fmt in ("md", "docx", "pdf"):
        response = await _report(
            client, token, scenario["original"].id, fmt, "standard"
        )
        assert response.status_code == 200, (fmt, response.text)
        text = _report_text(fmt, response.content)
        compact = _compact(text)
        assert _compact(SECTION_TITLE) not in compact, fmt
        assert _compact(marker) not in compact, fmt
        assert _compact("逐项处置") not in compact, fmt

    # 确认后立即进入报告
    assert (
        await _confirm(client, token, check_id, DECISION_RESOLVED, "确认意见")
    ).status_code == 200
    md = (
        await _report(client, token, scenario["original"].id, "md", "standard")
    ).content.decode("utf-8")
    assert marker in md
    assert "逐项处置摘要" in md

    # 已确认但新审查之后失败：不再进入报告（不虚构处置）
    await session.execute(
        update(Review)
        .where(Review.id == scenario["new_review"].id)
        .values(status="failed")
    )
    await session.commit()
    hidden = (
        await _report(client, token, scenario["original"].id, "md", "standard")
    ).content.decode("utf-8")
    assert SECTION_TITLE not in hidden
    assert marker not in hidden
    assert "逐项处置" not in hidden

    # 恢复完成：已确认复查与逐项处置重新进入报告
    await session.execute(
        update(Review)
        .where(Review.id == scenario["new_review"].id)
        .values(status="completed")
    )
    await session.commit()
    restored = (
        await _report(client, token, scenario["original"].id, "md", "standard")
    ).content.decode("utf-8")
    assert SECTION_TITLE in restored
    assert marker in restored


# ---------------------------------------------------------------------------
# 7) 无逐项处置时三格式输出与旧版载荷完全一致
# ---------------------------------------------------------------------------


def _fake_review() -> SimpleNamespace:
    return SimpleNamespace(
        id="review-001",
        tenant_id=TENANT_A,
        document_filename="政策.txt",
        rule_set_version="v1",
        semantic_status="ok",
        document_profile={
            "scope": "full",
            "sections": ["notice", "rights", "security", "retention", "sharing"],
            "labels": [],
        },
        findings=[],
    )


def _legacy_payload() -> dict:
    """旧版 RevisionCheckRead 载荷形状：不含 dispositions / disposition_summary。"""
    return {
        "id": "check-001",
        "task_id": "task-001",
        "task_finding_id": "old-1",
        "original_review": {
            "id": "review-001",
            "document_filename": "政策.txt",
            "status": "completed",
            "rule_set_version": "v1",
        },
        "new_review": {
            "id": "review-002",
            "document_filename": "政策-修订稿.txt",
            "status": "completed",
            "rule_set_version": "v1",
        },
        "status": "ready",
        "comparison": {
            "rule_set_changed": False,
            "rule_set_warning": "",
            "summary": {
                "original_total": 1,
                "still_present": 1,
                "possibly_resolved": 0,
                "rule_unavailable": 0,
                "new_total": 0,
            },
            "old_findings": [
                {
                    "original": {
                        "finding_id": "old-1",
                        "rule_id": "R-1",
                        "rule_name": "未告知处理目的",
                        "category": "告知与同意",
                        "severity": "high",
                        "law": "法律",
                        "article": "第一条",
                        "law_code": "PIPL",
                        "status": "accepted",
                        "decision_note": "",
                        "evidence_quote": "旧证据",
                        "segment_index": 1,
                        "is_task_finding": True,
                    },
                    "outcome": "still_present",
                    "outcome_label": "仍需处理（新稿再次命中）",
                    "note": "人工复核",
                    "matched": {
                        "finding_id": "new-1",
                        "rule_id": "R-1",
                        "rule_name": "未告知处理目的",
                        "category": "告知与同意",
                        "severity": "high",
                        "law": "法律",
                        "article": "第一条",
                        "evidence_quote": "新证据",
                        "segment_index": 2,
                    },
                }
            ],
            "new_findings": [],
            "disclaimer": DISCLAIMER,
        },
        "confirmation": {
            "decision": "resolved",
            "decision_label": "确认已整改",
            "note": "确认意见",
            "confirmed_by": "u@example.test",
            "confirmed_at": datetime(2026, 12, 30, 8, 0, tzinfo=UTC),
        },
    }


def test_renderers_without_dispositions_match_legacy_payload(monkeypatch):
    """dispositions 为空时，Markdown/DOCX/PDF 输出与旧版载荷完全一致。"""
    _require_font()
    _freeze_report_clock(monkeypatch)
    review = _fake_review()
    brand = ReportBranding()
    legacy = _legacy_payload()
    current = {
        **legacy,
        "dispositions": [],
        "disposition_summary": {
            "total": 1,
            "resolved": 0,
            "still_open": 0,
            "insufficient": 0,
            "undisposed": 1,
        },
    }

    legacy_md = build_markdown(
        review, template="standard", branding=brand, revision_checks=[legacy]
    )
    current_md = build_markdown(
        review, template="standard", branding=brand, revision_checks=[current]
    )
    assert current_md == legacy_md
    assert "逐项处置" not in current_md

    legacy_docx = build_docx(
        review, template="standard", branding=brand, revision_checks=[legacy]
    )
    current_docx = build_docx(
        review, template="standard", branding=brand, revision_checks=[current]
    )
    assert _docx_text(current_docx) == _docx_text(legacy_docx)
    assert "逐项处置" not in _docx_text(current_docx)

    legacy_pdf = build_pdf(
        review, template="standard", branding=brand, revision_checks=[legacy]
    )
    current_pdf = build_pdf(
        review, template="standard", branding=brand, revision_checks=[current]
    )
    assert _compact(_pdf_text(current_pdf)) == _compact(_pdf_text(legacy_pdf))
    assert "逐项处置" not in _pdf_text(current_pdf)

    # 直接调用章节渲染器同样一致（空 dispositions 不追加任何行）
    assert render_markdown_section([current], "四") == render_markdown_section(
        [legacy], "四"
    )


def test_renderers_with_dispositions_add_summary_and_item_lines(monkeypatch):
    """带逐项处置载荷时，三个章节渲染器都在复查信息与旧问题下追加内容。"""
    _require_font()
    _freeze_report_clock(monkeypatch)
    review = _fake_review()
    brand = ReportBranding()
    payload = _legacy_payload()
    payload["dispositions"] = [
        {
            "finding_id": "old-1",
            "decision": "still_open",
            "decision_label": "仍需处理",
            "note": "",
            "decided_by": "u@example.test",
            "decided_at": datetime(2026, 12, 30, 9, 0, tzinfo=UTC),
        }
    ]
    payload["disposition_summary"] = {
        "total": 1,
        "resolved": 0,
        "still_open": 1,
        "insufficient": 0,
        "undisposed": 0,
    }
    expected_bits = (
        "逐项处置摘要：已逐项处置 1/1 项（确认已整改 0 项、仍需处理 1 项、"
        "材料不足 0 项；未逐项处置 0 项）。",
        "人工处置：仍需处理；处置说明：（未填写）；处置人：u@example.test；"
        "处置时间：2026-12-30 09:00:00 UTC",
    )
    md = build_markdown(
        review, template="standard", branding=brand, revision_checks=[payload]
    )
    for bit in expected_bits:
        assert bit in md, bit
    docx = build_docx(
        review, template="standard", branding=brand, revision_checks=[payload]
    )
    docx_text = _docx_text(docx)
    for bit in expected_bits:
        assert bit in docx_text, bit
    pdf = build_pdf(
        review, template="standard", branding=brand, revision_checks=[payload]
    )
    pdf_text = _compact(_pdf_text(pdf))
    for bit in expected_bits:
        assert _compact(bit) in pdf_text, bit

    # 直接渲染器：docx 段落与 PDF 文本同样含摘要与逐项处置
    document = DocxDocument()
    render_docx_section(document, [payload], "四")
    assert any("逐项处置摘要" in paragraph.text for paragraph in document.paragraphs)
    assert any("人工处置：仍需处理" in paragraph.text for paragraph in document.paragraphs)

    section_lines = render_markdown_section([payload], "四")
    assert any("逐项处置摘要" in line for line in section_lines)
    assert any("人工处置：仍需处理" in line for line in section_lines)
    assert RevisionCheckService is not None
    assert DECISION_LABELS[DECISION_INSUFFICIENT] == "材料不足，无法确认"
