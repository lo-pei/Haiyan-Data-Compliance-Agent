"""P1-B 第一阶段：法规更新单 → 当前租户历史审查/整改任务的只读精确影响清单。

覆盖 task-15 的 8 组场景：精确条号匹配与分组排序、changed_articles 口径与
added-only、旧/缺失快照不误纳入、租户隔离、整改任务排序与活跃计数、错误与
三权限交集、只读性（含审计/通知表无变化），以及既有 law updates 回归（另跑）。
"""

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest_asyncio
from conftest import TENANT_A, TENANT_B, auth_header
from sqlalchemy import select

from idca.domains.law.impact import (
    CLOSED_TASK_STATUSES,
    IMPACT_NOTES,
    build_impact,
    changed_articles,
    match_snapshot,
)
from idca.platform.models import (
    AlertDelivery,
    AuditLog,
    Finding,
    LawCorpusUpdate,
    RemediationEvent,
    RemediationTask,
    Review,
    Role,
    User,
    UserRole,
)
from idca.platform.security import hash_password

UPDATES_PATH = "/api/v1/law/updates"
IMPACT_PATH = UPDATES_PATH + "/{update_id}/impact"

# 固定基准时间（无微秒），避免 SQLite 时间精度带来断言歧义
BASE = datetime(2026, 12, 24, 9, 0, tzinfo=UTC)
_UNSET = object()


@pytest_asyncio.fixture(autouse=True)
async def _schema_ready():
    from idca.platform.db import init_db

    await init_db()


def _uuid(prefix: str = "obj") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


def _diff(*, updated=(), removed=(), added=()) -> dict:
    return {
        "added": [{"article_no": no, "topic": "新增", "fields": ["新增"]} for no in added],
        "updated": [
            {"article_no": no, "topic": "修订", "fields": ["content"]} for no in updated
        ],
        "removed": [
            {"article_no": no, "topic": "删除", "fields": ["删除"]} for no in removed
        ],
        "unchanged": 0,
    }


def _snapshot(
    law_code: str = "PIPL",
    article_no: str = "第四十五条",
    *,
    status: object = "captured",
    law_name: str = "测试法",
) -> dict:
    law = {
        "law_code": law_code,
        "law_name": law_name,
        "article_no": article_no,
        "article_text": "条文原文",
    }
    if status is not _UNSET:
        law["snapshot_status"] = status
    return {
        "schema": "idca-review-citation-v1",
        "captured_at": "2026-12-20T08:00:00+00:00",
        "law": law,
    }


def _dt(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


async def _seed_update(
    session, law_code: str, diff: dict, *, status: str = "pending"
) -> LawCorpusUpdate:
    item = LawCorpusUpdate(
        law_code=law_code,
        law_name=f"影响测试法（{law_code}）",
        corpus_version="2026.12.2",
        previous_version="2026.12.1",
        status=status,
        diff=diff,
        affected_rules=[],
        approvers=[],
        payload={},
    )
    session.add(item)
    await session.commit()
    await session.refresh(item)
    return item


async def _seed_review(
    session,
    *,
    tenant_id: str = TENANT_A,
    filename: str = "隐私政策.txt",
    status: str = "completed",
    created_at: datetime | None = None,
) -> Review:
    review = Review(
        tenant_id=tenant_id,
        document_id=_uuid("doc"),
        document_filename=filename,
        status=status,
        rule_set_version="2026.12.30",
        findings_count=0,
        created_at=created_at or BASE,
    )
    session.add(review)
    await session.flush()
    return review


async def _add_finding(
    session,
    review: Review,
    *,
    snapshot: dict,
    law_code: str = "PIPL",
    rule_id: str = "CN-TEST-45-001",
    rule_name: str = "测试规则",
    severity: str = "high",
    law: str = "中华人民共和国个人信息保护法",
    article: str = "第四十五条",
    status: str = "pending",
    decision_note: str = "",
    finding_id: str | None = None,
) -> Finding:
    finding = Finding(
        id=finding_id or _uuid("finding"),
        tenant_id=review.tenant_id,
        review_id=review.id,
        rule_id=rule_id,
        rule_name=rule_name,
        category="测试",
        severity=severity,
        law=law,
        article=article,
        law_code=law_code,
        citation_snapshot=snapshot,
        source="rule",
        confidence=0.99,
        suggestion="整改",
        status=status,
        decision_note=decision_note,
    )
    session.add(finding)
    await session.flush()
    return finding


async def _add_task(
    session,
    *,
    finding_id: str,
    tenant_id: str = TENANT_A,
    title: str = "整改任务",
    status: str = "open",
    due_at: datetime | None = None,
    owner_email: str = "owner@idca.local",
    source: str = "review",
    source_id: str = "",
    task_id: str | None = None,
) -> RemediationTask:
    task = RemediationTask(
        id=task_id or _uuid("task"),
        tenant_id=tenant_id,
        title=title,
        source=source,
        source_id=source_id,
        finding_id=finding_id,
        severity="high",
        owner_email=owner_email,
        due_at=due_at,
        status=status,
    )
    session.add(task)
    await session.flush()
    return task


async def _custom_role_token(
    client,
    session,
    *,
    permissions: list[str],
    email: str,
    password: str = "Impact#12345",
) -> str:
    """落一个只带指定权限的自建角色用户，用于验证三权限必须同时具备。"""
    code = "impact_" + uuid.uuid4().hex[:10]
    role = Role(tenant_id=TENANT_A, code=code, name=code, permissions=permissions)
    session.add(role)
    await session.flush()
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


def _impact_url(update_id: str) -> str:
    return IMPACT_PATH.format(update_id=update_id)


# ---------------------------------------------------------------------------
# 1) 精确条号匹配（单条 / 顿号 / 范围）与多 finding、多 review 分组排序
# ---------------------------------------------------------------------------


async def test_impact_matches_single_list_range_and_groups(client, tokens, session):
    law_code = "IMPACTMATCH"
    update = await _seed_update(
        session,
        law_code,
        _diff(updated=["第四十五条"], removed=["第三十条"], added=["第九十九条"]),
    )

    newer = await _seed_review(
        session,
        filename="新审查.txt",
        status="completed",
        created_at=datetime(2026, 12, 22, 10, 0, tzinfo=UTC),
    )
    f_high_single = await _add_finding(
        session,
        newer,
        snapshot=_snapshot(law_code, "第四十五条"),
        law_code=law_code,
        rule_id="R-001",
        rule_name="单条引用规则",
        severity="high",
        status="accepted",
        decision_note="已采纳，需整改",
    )
    f_high_list = await _add_finding(
        session,
        newer,
        snapshot=_snapshot(law_code, "第十七条、第四十五条"),
        law_code=law_code,
        rule_id="R-002",
        rule_name="顿号列举规则",
        severity="high",
        status="pending",
    )
    f_med_single = await _add_finding(
        session,
        newer,
        snapshot=_snapshot(law_code, "第四十五条"),
        law_code=law_code,
        rule_id="R-001",
        rule_name="中危规则",
        severity="medium",
        status="pending",
    )
    f_low_range = await _add_finding(
        session,
        newer,
        snapshot=_snapshot(law_code, "第四十四条至第四十七条"),
        law_code=law_code,
        rule_id="R-003",
        rule_name="范围引用规则",
        severity="low",
        status="rejected",
        decision_note="误报",
        # 规则展示字段与快照条号不同：接口分别返回 finding 的 law/article 与快照条号
        law="规则展示法规名",
        article="规则展示条号",
    )
    # 同租户但不同条文 / 仅新增条文：都不列入
    await _add_finding(
        session,
        newer,
        snapshot=_snapshot(law_code, "第十七条"),
        law_code=law_code,
        rule_id="R-000",
        rule_name="不同条文规则",
    )
    await _add_finding(
        session,
        newer,
        snapshot=_snapshot(law_code, "第九十九条"),
        law_code=law_code,
        rule_id="R-999",
        rule_name="仅新增条文规则",
    )

    older = await _seed_review(
        session,
        filename="旧审查.txt",
        status="completed",
        created_at=datetime(2026, 12, 21, 10, 0, tzinfo=UTC),
    )
    f_removed = await _add_finding(
        session,
        older,
        snapshot=_snapshot(law_code, "第三十条"),
        law_code=law_code,
        rule_id="R-010",
        rule_name="被删除条文规则",
        severity="high",
    )
    # 快照法规代码不同：即使条号相同也不命中
    await _add_finding(
        session,
        older,
        snapshot=_snapshot("OTHERLAW", "第四十五条"),
        law_code=law_code,
        rule_id="R-011",
        rule_name="快照为其他法规",
    )

    # 只有其他法规命中的审查：整组不应出现
    other_only = await _seed_review(
        session,
        filename="其他法规审查.txt",
        created_at=datetime(2026, 12, 23, 10, 0, tzinfo=UTC),
    )
    await _add_finding(
        session,
        other_only,
        snapshot=_snapshot("OTHERLAW", "第四十五条"),
        law_code="OTHERLAW",
        rule_id="R-020",
    )
    await session.commit()

    response = await client.get(
        _impact_url(update.id), headers=auth_header(tokens["reviewer"])
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]

    assert set(data) == {
        "update_id",
        "law_code",
        "law_name",
        "update_status",
        "summary",
        "reviews",
        "tasks",
        "possible_related",
        "notes",
    }
    assert data["update_id"] == update.id
    assert data["law_code"] == law_code
    assert data["law_name"] == f"影响测试法（{law_code}）"
    assert data["update_status"] == "pending"
    assert data["summary"] == {
        "changed_articles": ["第四十五条", "第三十条"],
        "affected_review_count": 2,
        "affected_finding_count": 5,
        "affected_task_count": 0,
        "active_task_count": 0,
    }

    # review 按 created_at 倒序；组内 findings：high > medium > low，再按 rule_id / id
    assert [r["review_id"] for r in data["reviews"]] == [newer.id, older.id]
    assert set(data["reviews"][0]) == {
        "review_id",
        "document_filename",
        "review_status",
        "created_at",
        "matched_finding_count",
        "matched_findings",
    }
    assert data["reviews"][0]["matched_finding_count"] == 4
    assert data["reviews"][1]["matched_finding_count"] == 1
    assert data["reviews"][0]["document_filename"] == "新审查.txt"
    assert data["reviews"][0]["review_status"] == "completed"
    assert _dt(data["reviews"][0]["created_at"]) == datetime(
        2026, 12, 22, 10, 0, tzinfo=UTC
    )
    matched_new = data["reviews"][0]["matched_findings"]
    assert [f["finding_id"] for f in matched_new] == [
        f_high_single.id,
        f_high_list.id,
        f_med_single.id,
        f_low_range.id,
    ]
    assert [f["rule_id"] for f in matched_new] == ["R-001", "R-002", "R-001", "R-003"]
    assert set(matched_new[0]) == {
        "finding_id",
        "rule_id",
        "rule_name",
        "severity",
        "law",
        "article",
        "decision_status",
        "decision_note",
        "snapshot_article_no",
        "snapshot_status",
    }
    assert matched_new[0] == {
        "finding_id": f_high_single.id,
        "rule_id": "R-001",
        "rule_name": "单条引用规则",
        "severity": "high",
        "law": "中华人民共和国个人信息保护法",
        "article": "第四十五条",
        "decision_status": "accepted",
        "decision_note": "已采纳，需整改",
        "snapshot_article_no": "第四十五条",
        "snapshot_status": "captured",
    }
    # 顿号列举与范围引用均命中同一变更条号
    assert matched_new[1]["snapshot_article_no"] == "第十七条、第四十五条"
    assert matched_new[3]["snapshot_article_no"] == "第四十四条至第四十七条"
    assert matched_new[3]["decision_status"] == "rejected"
    assert matched_new[3]["decision_note"] == "误报"
    assert matched_new[3]["law"] == "规则展示法规名"
    assert matched_new[3]["article"] == "规则展示条号"

    assert [f["finding_id"] for f in data["reviews"][1]["matched_findings"]] == [
        f_removed.id
    ]
    assert data["reviews"][1]["document_filename"] == "旧审查.txt"

    # notes 固定且按顺序；第二条明确否定关键词“可能相关”并说明预览只读
    assert data["notes"] == list(IMPACT_NOTES)
    assert len(data["notes"]) >= 2
    assert "已保存的审查时法条引用快照" in data["notes"][0]
    assert "未保存快照" in data["notes"][0]
    assert "不包含仅凭关键词或法规名称判定为‘可能相关’的项目" in data["notes"][1]
    assert "不会自动创建待办或通知" in data["notes"][1]
    assert data["tasks"] == []


async def test_impact_treats_suffixed_articles_as_distinct(client, tokens, session):
    """「第四十五条」与「第四十五条之一/之二」互不命中（CR-20261230-023）。"""
    law_code = "IMPACTSUFFIX"
    update = await _seed_update(
        session,
        law_code,
        _diff(updated=["第四十五条之一"], removed=["第三十条之一"]),
    )
    review = await _seed_review(session, filename="后缀条号.txt")
    base_45 = await _add_finding(
        session,
        review,
        snapshot=_snapshot(law_code, "第四十五条"),
        law_code=law_code,
        rule_id="BASE-45",
    )
    suffix_45_1 = await _add_finding(
        session,
        review,
        snapshot=_snapshot(law_code, "第四十五条之一"),
        law_code=law_code,
        rule_id="SUFFIX-45-1",
    )
    suffix_45_2 = await _add_finding(
        session,
        review,
        snapshot=_snapshot(law_code, "第四十五条之二"),
        law_code=law_code,
        rule_id="SUFFIX-45-2",
    )
    base_30 = await _add_finding(
        session,
        review,
        snapshot=_snapshot(law_code, "第三十条"),
        law_code=law_code,
        rule_id="BASE-30",
    )
    suffix_30_1 = await _add_finding(
        session,
        review,
        snapshot=_snapshot(law_code, "第三十条之一"),
        law_code=law_code,
        rule_id="SUFFIX-30-1",
    )
    await session.commit()

    response = await client.get(
        _impact_url(update.id), headers=auth_header(tokens["reviewer"])
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]

    matched = data["reviews"][0]["matched_findings"]
    assert {item["finding_id"] for item in matched} == {
        suffix_45_1.id,
        suffix_30_1.id,
    }
    # 基本条与「之二」都不应因同条号数字被串进来
    matched_ids = {item["finding_id"] for item in matched}
    assert base_45.id not in matched_ids
    assert suffix_45_2.id not in matched_ids
    assert base_30.id not in matched_ids
    assert data["summary"]["affected_finding_count"] == 2
    assert data["summary"]["affected_review_count"] == 1
    assert data["summary"]["changed_articles"] == ["第四十五条之一", "第三十条之一"]
    assert {item["snapshot_article_no"] for item in matched} == {
        "第四十五条之一",
        "第三十条之一",
    }


# ---------------------------------------------------------------------------
# 2) changed_articles 仅 updated + removed（去重保序）；added-only 返回 200 空清单
# ---------------------------------------------------------------------------


def test_changed_articles_uses_updated_removed_only_order_and_tolerates_bad_diff():
    item = SimpleNamespace(
        diff={
            "added": [{"article_no": "第九十九条"}],
            "updated": [
                {"article_no": "第二十条"},
                {"article_no": "第十条"},
                {"article_no": "第二十条"},
                {"article_no": "  "},
                {"article_no": 5},
                "not-a-dict",
                None,
            ],
            "removed": [
                {"article_no": "第二十条"},
                {"article_no": "第五条"},
                {"topic": "缺条号"},
            ],
        }
    )
    assert changed_articles(item) == ["第二十条", "第十条", "第五条"]

    for diff in (
        None,
        [],
        {},
        {"updated": "oops", "removed": None},
        {"updated": [None, {"article_no": 12}, {"no": "x"}], "removed": [{"article_no": None}]},
        {"added": [{"article_no": "第一条"}]},
    ):
        assert changed_articles(SimpleNamespace(diff=diff)) == []


async def test_impact_changed_articles_and_added_only_empty(client, tokens, session):
    law_code = "IMPACTOPT"
    update = await _seed_update(
        session,
        law_code,
        _diff(
            added=["第三十三条"],
            updated=["第二十条", "第十条"],
            removed=["第二十条", "第五条"],
        ),
    )
    review = await _seed_review(session, filename="口径测试.txt")
    f_20 = await _add_finding(
        session, review, snapshot=_snapshot(law_code, "第二十条"), law_code=law_code,
        rule_id="R-20",
    )
    f_10 = await _add_finding(
        session, review, snapshot=_snapshot(law_code, "第十条"), law_code=law_code,
        rule_id="R-10",
    )
    f_5 = await _add_finding(
        session, review, snapshot=_snapshot(law_code, "第五条"), law_code=law_code,
        rule_id="R-5",
    )
    # 只引用 added 条文的历史结论不列入
    await _add_finding(
        session, review, snapshot=_snapshot(law_code, "第三十三条"), law_code=law_code,
        rule_id="R-33",
    )
    await session.commit()

    response = await client.get(
        _impact_url(update.id), headers=auth_header(tokens["reviewer"])
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    # 只取 updated + removed，按出现顺序去重：updated 的「第二十条」保留一次，removed 的重复项跳过
    assert data["summary"]["changed_articles"] == ["第二十条", "第十条", "第五条"]
    assert data["summary"]["affected_review_count"] == 1
    assert data["summary"]["affected_finding_count"] == 3
    assert data["summary"]["affected_task_count"] == 0
    assert data["summary"]["active_task_count"] == 0
    # 三条 finding 同为 high：组内按 rule_id 字典序（R-10 < R-20 < R-5）
    assert [f["finding_id"] for f in data["reviews"][0]["matched_findings"]] == [
        f_10.id,
        f_20.id,
        f_5.id,
    ]
    assert [f["rule_id"] for f in data["reviews"][0]["matched_findings"]] == [
        "R-10",
        "R-20",
        "R-5",
    ]
    assert "R-33" not in response.text

    # added-only：正常 200，空清单、计数 0、changed_articles=[]，notes 照常
    added_only = await _seed_update(
        session, law_code, _diff(added=["第三十三条"])
    )
    empty = await client.get(
        _impact_url(added_only.id), headers=auth_header(tokens["reviewer"])
    )
    assert empty.status_code == 200, empty.text
    empty_data = empty.json()["data"]
    assert empty_data["summary"] == {
        "changed_articles": [],
        "affected_review_count": 0,
        "affected_finding_count": 0,
        "affected_task_count": 0,
        "active_task_count": 0,
    }
    assert empty_data["reviews"] == []
    assert empty_data["tasks"] == []
    assert empty_data["notes"] == list(IMPACT_NOTES)
    assert empty_data["update_id"] == added_only.id

    # 条号无法解析：changed_articles 照实返回，但不产生匹配
    unparseable = await _seed_update(
        session, law_code, _diff(updated=["附件一"])
    )
    none_matched = await client.get(
        _impact_url(unparseable.id), headers=auth_header(tokens["reviewer"])
    )
    assert none_matched.status_code == 200, none_matched.text
    none_data = none_matched.json()["data"]
    assert none_data["summary"]["changed_articles"] == ["附件一"]
    assert none_data["summary"]["affected_finding_count"] == 0
    assert none_data["reviews"] == []


async def test_impact_empty_or_malformed_diff_returns_empty_shape(session):
    """diff 缺失/字段异常按空处理：200 语义的空清单、notes 照常，且不查询业务表。

    这类异常行不落库（生产更新单 diff 结构固定；落库会干扰既有的更新单列表校验），
    直接调用领域函数验证空 diff 分支。
    """
    for bad_diff in (
        None,
        {},
        {"updated": None, "removed": [{"article_no": 5}, None]},
        {"added": [{"article_no": "第四十五条"}]},
    ):
        item = SimpleNamespace(
            id="update-x",
            law_code="PIPL",
            law_name="测试法",
            status="pending",
            diff=bad_diff,
        )
        result = await build_impact(session, item, TENANT_A)
        assert result["update_id"] == "update-x"
        assert result["law_code"] == "PIPL"
        assert result["update_status"] == "pending"
        assert result["summary"] == {
            "changed_articles": [],
            "affected_review_count": 0,
            "affected_finding_count": 0,
            "affected_task_count": 0,
            "active_task_count": 0,
        }
        assert result["reviews"] == []
        assert result["tasks"] == []
        assert result["notes"] == list(IMPACT_NOTES)


# ---------------------------------------------------------------------------
# 3) 不匹配：旧 finding 无快照 / 不同 law_code / 不同条文 / 未保存快照的 law/article
# ---------------------------------------------------------------------------


def test_match_snapshot_unit_edge_cases():
    changed = {(45, 0)}
    assert match_snapshot(None, "PIPL", changed) is None
    assert match_snapshot([], "PIPL", changed) is None
    assert match_snapshot({}, "PIPL", changed) is None
    assert match_snapshot({"law": {}}, "PIPL", changed) is None
    assert match_snapshot({"law": "PIPL"}, "PIPL", changed) is None
    # 快照 law_code 归一（去空白/大小写）后比较
    assert match_snapshot(_snapshot(" pipl ", "第四十五条"), "PIPL", changed) == {
        "snapshot_article_no": "第四十五条",
        "snapshot_status": "captured",
    }
    # 非字符串条号 / 无条号 / 无法解析 / 不同条号 / 不同法规
    assert match_snapshot(
        {"law": {"law_code": "PIPL", "article_no": 45}}, "PIPL", changed
    ) is None
    assert match_snapshot(
        {"law": {"law_code": "PIPL", "article_no": "第四十五条"}}, "PIPL", set()
    ) is None
    assert match_snapshot(_snapshot("PIPL", "第四十六条"), "PIPL", changed) is None
    assert match_snapshot(_snapshot("PIPL", "附件一"), "PIPL", changed) is None
    assert match_snapshot(_snapshot("DSL", "第四十五条"), "PIPL", changed) is None
    # 基本条与「之一/之二」是不同条文，互不命中（CR-20261230-023）
    assert match_snapshot(_snapshot("PIPL", "第四十五条之一"), "PIPL", changed) is None
    assert match_snapshot(
        _snapshot("PIPL", "第四十五条"),
        "PIPL",
        {(45, 1)},
    ) is None
    assert match_snapshot(
        _snapshot("PIPL", "第四十五条之一"),
        "PIPL",
        {(45, 1)},
    ) == {"snapshot_article_no": "第四十五条之一", "snapshot_status": "captured"}
    # 快照未写 snapshot_status 时如实返回空串
    assert match_snapshot(_snapshot("PIPL", "第四十五条", status=_UNSET), "PIPL", changed) == {
        "snapshot_article_no": "第四十五条",
        "snapshot_status": "",
    }


async def test_impact_excludes_findings_without_matching_snapshot(client, tokens, session):
    law_code = "IMPACTMISS"
    update = await _seed_update(session, law_code, _diff(updated=["第四十五条"]))
    review = await _seed_review(session, filename="快照边界.txt")

    # 旧 finding：未保存快照，仅规则上的 law/article 指向第四十五条 → 不得回填猜测
    await _add_finding(
        session,
        review,
        snapshot={},
        law_code=law_code,
        rule_id="OLD-1",
        law="中华人民共和国个人信息保护法",
        article="第四十五条",
    )
    # 快照存在但 law 段为空 / 缺失
    await _add_finding(
        session, review, snapshot={"law": {}}, law_code=law_code, rule_id="EMPTY-LAW"
    )
    await _add_finding(
        session, review, snapshot={"schema": "x"}, law_code=law_code, rule_id="NO-LAW"
    )
    # 不同法规（finding.law_code 与快照 law_code 都是其他法规）
    await _add_finding(
        session,
        review,
        snapshot=_snapshot("DSL", "第四十五条"),
        law_code="DSL",
        rule_id="OTHER-1",
    )
    # finding 列法规代码相同但快照法规代码不同：以快照为准，排除
    await _add_finding(
        session,
        review,
        snapshot=_snapshot("DSL", "第四十五条"),
        law_code=law_code,
        rule_id="OTHER-2",
    )
    # 不同条文 / 无法解析 / 缺条号 / 非字符串条号
    await _add_finding(
        session, review, snapshot=_snapshot(law_code, "第四十六条"), law_code=law_code,
        rule_id="DIFF-ARTICLE",
    )
    await _add_finding(
        session, review, snapshot=_snapshot(law_code, "附件一"), law_code=law_code,
        rule_id="UNPARSEABLE",
    )
    await _add_finding(
        session,
        review,
        snapshot={"law": {"law_code": law_code, "snapshot_status": "captured"}},
        law_code=law_code,
        rule_id="NO-ARTICLE",
    )
    await _add_finding(
        session,
        review,
        snapshot={"law": {"law_code": law_code, "article_no": 45}},
        law_code=law_code,
        rule_id="NON-STR-ARTICLE",
    )

    # article_not_indexed 但条号匹配：仍列入并在 snapshot_status 如实体现
    f_not_indexed = await _add_finding(
        session,
        review,
        snapshot=_snapshot(law_code, "第四十五条", status="article_not_indexed"),
        law_code=law_code,
        rule_id="R-SAME",
        rule_name="未收录但仍引用",
        severity="high",
        finding_id="finding-b-not-indexed",
    )
    # 快照未写 snapshot_status：返回空串；与上一条同 severity / rule_id，按 id 升序排前
    f_legacy = await _add_finding(
        session,
        review,
        snapshot=_snapshot(law_code, "第四十五条", status=_UNSET),
        law_code=law_code,
        rule_id="R-SAME",
        rule_name="旧快照无状态",
        severity="high",
        finding_id="finding-a-legacy",
    )
    # Finding.law_code 为空的历史行：最终以快照 law_code 判定，匹配则列入
    f_empty_law_col = await _add_finding(
        session,
        review,
        snapshot=_snapshot(law_code, "第四十五条"),
        law_code="",
        rule_id="R-EMPTYCOL",
        rule_name="列为空但快照命中",
        severity="medium",
    )
    await session.commit()

    response = await client.get(
        _impact_url(update.id), headers=auth_header(tokens["reviewer"])
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["summary"]["changed_articles"] == ["第四十五条"]
    assert data["summary"]["affected_review_count"] == 1
    assert data["summary"]["affected_finding_count"] == 3
    assert data["summary"]["affected_task_count"] == 0
    matched = data["reviews"][0]["matched_findings"]
    assert [f["finding_id"] for f in matched] == [
        f_legacy.id,
        f_not_indexed.id,
        f_empty_law_col.id,
    ]
    assert matched[0]["snapshot_status"] == ""
    assert matched[1]["snapshot_status"] == "article_not_indexed"
    assert matched[1]["finding_id"] == f_not_indexed.id
    assert matched[2]["snapshot_status"] == "captured"
    # 无快照 / 其他法规 / 其他条文的规则都没有混入精确清单
    exact_rule_ids = {
        item["rule_id"]
        for review_payload in data["reviews"]
        for item in review_payload["matched_findings"]
    }
    for rule_id in (
        "OLD-1",
        "EMPTY-LAW",
        "NO-LAW",
        "OTHER-1",
        "OTHER-2",
        "DIFF-ARTICLE",
        "UNPARSEABLE",
        "NO-ARTICLE",
        "NON-STR-ARTICLE",
    ):
        assert rule_id not in exact_rule_ids

    # 无有效快照但展示字段指向同一法规+条号的旧 finding 只进入「可能相关」折叠区，
    # 有权威快照（快照记录了法规代码或条号）的 finding 不参与猜测（CR-20261230-024）
    possible = data["possible_related"]
    possible_rule_ids = {
        candidate["rule_id"]
        for review_payload in possible["reviews"]
        for candidate in review_payload["candidates"]
    }
    assert possible_rule_ids == {"OLD-1", "EMPTY-LAW", "NO-LAW"}
    assert all(
        candidate["match_reason"] == "law_article"
        for review_payload in possible["reviews"]
        for candidate in review_payload["candidates"]
    )
    # 「可能相关」不进入精确计数
    assert data["summary"]["affected_review_count"] == 1
    assert data["summary"]["affected_finding_count"] == 3
    assert data["summary"]["affected_task_count"] == 0


# ---------------------------------------------------------------------------
# 4) 租户隔离：另一租户的同 law/article finding、task 不出现
# ---------------------------------------------------------------------------


async def test_impact_tenant_isolation(client, tokens, session):
    law_code = "IMPACTTENANT"
    update = await _seed_update(session, law_code, _diff(updated=["第四十五条"]))

    review_a = await _seed_review(session, filename="A租户审查.txt", tenant_id=TENANT_A)
    finding_a = await _add_finding(
        session,
        review_a,
        snapshot=_snapshot(law_code, "第四十五条"),
        law_code=law_code,
        rule_id="R-A",
    )
    task_a = await _add_task(
        session, finding_id=finding_a.id, title="A租户整改任务", source_id=review_a.id
    )

    review_b = await _seed_review(session, filename="B租户审查.txt", tenant_id=TENANT_B)
    finding_b = await _add_finding(
        session,
        review_b,
        snapshot=_snapshot(law_code, "第四十五条"),
        law_code=law_code,
        rule_id="R-B",
    )
    task_b = await _add_task(
        session,
        finding_id=finding_b.id,
        tenant_id=TENANT_B,
        title="B租户整改任务",
        source_id=review_b.id,
    )
    # B 租户任务错误地指向 A 租户 finding：对 A 因租户过滤不出现，对 B 因 finding 不匹配不出现
    task_b_cross = await _add_task(
        session,
        finding_id=finding_a.id,
        tenant_id=TENANT_B,
        title="B租户跨租户关联任务",
        source_id=review_a.id,
    )
    await session.commit()

    # A 租户视角
    response_a = await client.get(
        _impact_url(update.id), headers=auth_header(tokens["reviewer"])
    )
    assert response_a.status_code == 200, response_a.text
    data_a = response_a.json()["data"]
    assert data_a["summary"] == {
        "changed_articles": ["第四十五条"],
        "affected_review_count": 1,
        "affected_finding_count": 1,
        "affected_task_count": 1,
        "active_task_count": 1,
    }
    assert [r["review_id"] for r in data_a["reviews"]] == [review_a.id]
    assert [f["finding_id"] for f in data_a["reviews"][0]["matched_findings"]] == [
        finding_a.id
    ]
    assert [t["task_id"] for t in data_a["tasks"]] == [task_a.id]
    for leaked in (review_b.id, finding_b.id, task_b.id, task_b_cross.id, "B租户"):
        assert leaked not in response_a.text

    # B 租户视角：只有 B 自己的审查/结论/任务
    response_b = await client.get(
        _impact_url(update.id), headers=auth_header(tokens["outsider"])
    )
    assert response_b.status_code == 200, response_b.text
    data_b = response_b.json()["data"]
    assert data_b["summary"] == {
        "changed_articles": ["第四十五条"],
        "affected_review_count": 1,
        "affected_finding_count": 1,
        "affected_task_count": 1,
        "active_task_count": 1,
    }
    assert [r["review_id"] for r in data_b["reviews"]] == [review_b.id]
    assert [f["finding_id"] for f in data_b["reviews"][0]["matched_findings"]] == [
        finding_b.id
    ]
    assert [t["task_id"] for t in data_b["tasks"]] == [task_b.id]
    for leaked in (review_a.id, finding_a.id, task_a.id, task_b_cross.id, "A租户"):
        assert leaked not in response_b.text


# ---------------------------------------------------------------------------
# 5) 整改任务：关联、已复验/已关闭计数、排序稳定
# ---------------------------------------------------------------------------


async def test_impact_tasks_sorting_and_active_count(client, tokens, session):
    law_code = "IMPACTTASK"
    update = await _seed_update(session, law_code, _diff(updated=["第四十五条"]))
    review = await _seed_review(session, filename="整改任务审查.txt")
    f1 = await _add_finding(
        session,
        review,
        snapshot=_snapshot(law_code, "第四十五条"),
        law_code=law_code,
        rule_id="R-1",
        rule_name="规则一",
        severity="high",
    )
    f2 = await _add_finding(
        session,
        review,
        snapshot=_snapshot(law_code, "第四十五条"),
        law_code=law_code,
        rule_id="R-2",
        rule_name="规则二",
        severity="medium",
    )
    f3 = await _add_finding(
        session,
        review,
        snapshot=_snapshot(law_code, "第四十六条"),
        law_code=law_code,
        rule_id="R-3",
        rule_name="未匹配规则",
        severity="low",
    )

    # 未关闭：due 升序 → 空置后 → 同 due/title 按 id
    t_open_early = await _add_task(
        session,
        finding_id=f1.id,
        title="A任务",
        status="open",
        due_at=BASE + timedelta(days=1),
        owner_email="owner1@idca.local",
        source_id=review.id,
    )
    t_open_late = await _add_task(
        session,
        finding_id=f1.id,
        title="B任务",
        status="in_progress",
        due_at=BASE + timedelta(days=3),
        owner_email="owner2@idca.local",
    )
    t_open_nodue = await _add_task(
        session,
        finding_id=f2.id,
        title="C任务",
        status="pending_review",
        due_at=None,
    )
    t_tie_b = await _add_task(
        session,
        finding_id=f2.id,
        title="D任务",
        status="open",
        due_at=BASE + timedelta(days=5),
        task_id="task-tie-b",
    )
    t_tie_a = await _add_task(
        session,
        finding_id=f2.id,
        title="D任务",
        status="open",
        due_at=BASE + timedelta(days=5),
        task_id="task-tie-a",
    )
    # 已复验 / 已关闭：列出并计入 affected_task_count，但不计入 active_task_count
    t_verified = await _add_task(
        session,
        finding_id=f1.id,
        title="已复验任务",
        status="verified",
        due_at=BASE + timedelta(hours=1),
    )
    t_closed = await _add_task(
        session,
        finding_id=f2.id,
        title="已关闭任务",
        status="closed",
        due_at=BASE + timedelta(days=2),
    )
    # 以下都不应出现：手工任务无 finding_id、关联未匹配 finding、另一租户任务
    t_manual = await _add_task(
        session, finding_id="", title="手工任务", source="manual", source_id=""
    )
    t_nonmatch = await _add_task(
        session, finding_id=f3.id, title="未匹配结论的任务", source_id=review.id
    )
    t_other_tenant = await _add_task(
        session,
        finding_id=f1.id,
        tenant_id=TENANT_B,
        title="B租户任务",
        source_id=review.id,
    )
    await session.commit()

    expected_order = [
        t_open_early.id,
        t_open_late.id,
        t_tie_a.id,
        t_tie_b.id,
        t_open_nodue.id,
        t_verified.id,
        t_closed.id,
    ]

    response = await client.get(
        _impact_url(update.id), headers=auth_header(tokens["reviewer"])
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["summary"]["affected_review_count"] == 1
    assert data["summary"]["affected_finding_count"] == 2
    assert data["summary"]["affected_task_count"] == 7
    assert data["summary"]["active_task_count"] == 5
    assert [t["task_id"] for t in data["tasks"]] == expected_order
    assert CLOSED_TASK_STATUSES == {"verified", "closed"}

    first = data["tasks"][0]
    assert set(first) == {
        "task_id",
        "title",
        "status",
        "owner_email",
        "due_at",
        "finding_id",
        "review_id",
        "rule_id",
        "rule_name",
    }
    assert first == {
        "task_id": t_open_early.id,
        "title": "A任务",
        "status": "open",
        "owner_email": "owner1@idca.local",
        "due_at": first["due_at"],
        "finding_id": f1.id,
        "review_id": review.id,
        "rule_id": "R-1",
        "rule_name": "规则一",
    }
    assert _dt(first["due_at"]) == BASE + timedelta(days=1)
    # 任务信息由关联 finding 反查：t_open_nodue 关联 f2，规则信息来自 f2
    nodue = next(t for t in data["tasks"] if t["task_id"] == t_open_nodue.id)
    assert nodue["due_at"] is None
    assert nodue["finding_id"] == f2.id
    assert nodue["review_id"] == review.id
    assert nodue["rule_id"] == "R-2"
    assert nodue["rule_name"] == "规则二"
    # 已复验/已关闭仍出现
    assert {t["status"] for t in data["tasks"][-2:]} == {"verified", "closed"}
    for excluded_id in (t_manual.id, t_nonmatch.id, t_other_tenant.id):
        assert excluded_id not in response.text

    # 稳定排序：重复调用顺序一致
    again = await client.get(
        _impact_url(update.id), headers=auth_header(tokens["auditor"])
    )
    assert again.status_code == 200, again.text
    assert [t["task_id"] for t in again.json()["data"]["tasks"]] == expected_order


# ---------------------------------------------------------------------------
# 6) 更新单不存在 404；未认证 401；缺 law/review/workflow 任一 403
# ---------------------------------------------------------------------------


async def test_impact_not_found_unauthenticated_and_permissions(
    client, tokens, session
):
    law_code = "IMPACTPERM"
    update = await _seed_update(session, law_code, _diff(updated=["第四十五条"]))

    missing = await client.get(
        _impact_url("update-not-exists"), headers=auth_header(tokens["reviewer"])
    )
    assert missing.status_code == 404, missing.text
    assert "更新单不存在" in missing.json()["message"]

    # 约三权限齐全的内置角色可读
    for token in (tokens["reviewer"], tokens["auditor"]):
        ok = await client.get(_impact_url(update.id), headers=auth_header(token))
        assert ok.status_code == 200, ok.text

    # 未认证：清掉登录 Cookie 后无凭证 401；无效 Bearer 覆盖 Cookie 也是 401
    client.cookies.clear()
    anonymous = await client.get(_impact_url(update.id))
    assert anonymous.status_code == 401, anonymous.text
    bogus = await client.get(
        _impact_url(update.id), headers=auth_header("not-a-valid-token")
    )
    assert bogus.status_code == 401, bogus.text

    # 缺任一权限 → 403，且提示缺的是哪个权限码
    cases = [
        (["law:read", "review:read"], "workflow:read"),
        (["law:read", "workflow:read"], "review:read"),
        (["review:read", "workflow:read"], "law:read"),
    ]
    for index, (permissions, missing_perm) in enumerate(cases):
        token = await _custom_role_token(
            client,
            session,
            permissions=permissions,
            email=f"impact-perm-{index}-{uuid.uuid4().hex[:6]}@idca.local",
        )
        denied = await client.get(_impact_url(update.id), headers=auth_header(token))
        assert denied.status_code == 403, denied.text
        assert missing_perm in denied.json()["message"]

    # 缺权限优先于资源存在性检查：不存在更新单同样 403，不泄露单号是否存在
    token = await _custom_role_token(
        client,
        session,
        permissions=["law:read"],
        email=f"impact-perm-only-law-{uuid.uuid4().hex[:6]}@idca.local",
    )
    denied_missing = await client.get(
        _impact_url("update-not-exists"), headers=auth_header(token)
    )
    assert denied_missing.status_code == 403, denied_missing.text


# ---------------------------------------------------------------------------
# 7) 只读性：调用前后 update/finding/task 行与审计/通知等表无变化
# ---------------------------------------------------------------------------


def _row_dict(obj) -> dict:
    return {column.name: getattr(obj, column.name) for column in obj.__table__.columns}


async def _table_snapshot(session) -> dict[str, list[dict]]:
    """读取相关表全部行（按 id 排序），用于比较调用前后是否发生任何写入。"""
    snapshot: dict[str, list[dict]] = {}
    for model in (
        LawCorpusUpdate,
        Review,
        Finding,
        RemediationTask,
        RemediationEvent,
        AuditLog,
        AlertDelivery,
    ):
        rows = list(
            (
                await session.scalars(
                    select(model)
                    .execution_options(populate_existing=True)
                    .order_by(model.id)
                )
            ).all()
        )
        snapshot[model.__tablename__] = [_row_dict(row) for row in rows]
    return snapshot


async def test_impact_is_read_only(client, tokens, session):
    law_code = "IMPACTRO"
    update = await _seed_update(session, law_code, _diff(updated=["第四十五条"]))
    review = await _seed_review(
        session, filename="只读性审查.txt", created_at=datetime(2026, 12, 22, 10, 0, tzinfo=UTC)
    )
    finding = await _add_finding(
        session,
        review,
        snapshot=_snapshot(law_code, "第四十五条"),
        law_code=law_code,
        rule_id="R-RO",
        rule_name="只读规则",
        status="accepted",
        decision_note="已采纳",
    )
    task = await _add_task(
        session,
        finding_id=finding.id,
        title="只读性整改任务",
        status="open",
        due_at=BASE + timedelta(days=2),
        source_id=review.id,
    )
    # 预置几行审计 / 通知投递 / 整改流转记录，确认调用不会追加或改动。
    # 审计与通知基线行放独立租户标识，避免影响其他用例按租户统计的口径。
    baseline_tenant = "tenant-impact-ro-baseline"
    session.add(
        AuditLog(
            tenant_id=baseline_tenant,
            event="impact_test_baseline",
            actor_id="",
            actor_email="seed@idca.local",
            ip="127.0.0.1",
            user_agent="pytest",
            trace_id="",
            detail={"baseline": True},
        )
    )
    session.add(
        AlertDelivery(
            tenant_id=baseline_tenant,
            channel="webhook",
            event="impact_test_baseline",
            target="https://example.invalid/hook",
            payload="{}",
            payload_digest="baseline",
            status="sent",
            attempts=1,
            related_id=task.id,
        )
    )
    session.add(
        RemediationEvent(
            tenant_id=TENANT_A,
            task_id=task.id,
            action="created",
            from_status="",
            to_status="open",
            actor_email="seed@idca.local",
            note="基线",
        )
    )
    await session.commit()
    # 先记下主键，后续快照/结束事务后不依赖 ORM 实例属性
    update_id, finding_id, task_id = update.id, finding.id, task.id

    before = await _table_snapshot(session)
    assert before["audit_logs"], "应至少有一条基线审计"
    assert before["alert_deliveries"], "应至少有一条基线通知投递"
    assert before["remediation_events"], "应至少有一条基线整改流转"
    assert len(before["law_corpus_updates"]) >= 1
    assert before["findings"] and before["remediation_tasks"]

    update_before = next(r for r in before["law_corpus_updates"] if r["id"] == update_id)
    finding_before = next(r for r in before["findings"] if r["id"] == finding_id)
    task_before = next(r for r in before["remediation_tasks"] if r["id"] == task_id)
    assert update_before["status"] == "pending"
    assert finding_before["status"] == "accepted"
    assert task_before["status"] == "open"

    # 结束测试会话的读事务（expire_on_commit=False，不会使已加载对象过期），
    # 确保接口在独立会话中执行
    await session.commit()
    response = await client.get(
        _impact_url(update_id), headers=auth_header(tokens["reviewer"])
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["summary"]["affected_finding_count"] == 1
    assert data["summary"]["affected_task_count"] == 1
    assert data["summary"]["active_task_count"] == 1

    # 再调一次，确认幂等且仍无写入
    second = await client.get(
        _impact_url(update_id), headers=auth_header(tokens["auditor"])
    )
    assert second.status_code == 200, second.text
    assert second.json()["data"] == data

    await session.commit()
    after = await _table_snapshot(session)
    assert after == before

    # 目标行逐字段未变
    assert (
        next(r for r in after["law_corpus_updates"] if r["id"] == update_id)
        == update_before
    )
    assert next(r for r in after["findings"] if r["id"] == finding_id) == finding_before
    assert (
        next(r for r in after["remediation_tasks"] if r["id"] == task_id) == task_before
    )


# ---------------------------------------------------------------------------
# 10) 「可能相关」只读折叠线索（CR-20261230-024）：不进入精确清单/计数/提示
# ---------------------------------------------------------------------------


def test_possible_related_match_unit_edge_cases():
    from idca.domains.law.impact import possible_related_match

    def finding(**overrides):
        base = {
            "rule_id": "R-1",
            "law": "中华人民共和国个人信息保护法",
            "law_code": "PIPL",
            "article": "第四十五条",
            "citation_snapshot": {},
        }
        base.update(overrides)
        return SimpleNamespace(**base)

    kwargs = {
        "law_code": "PIPL",
        "update_law_name": "中华人民共和国个人信息保护法",
        "changed_articles": ["第四十五条"],
        "changed_keys": {(45, 0)},
        "affected_rule_ids": {"CN-PIPL-45-001"},
    }
    # 无快照 + 法规/条号一致 → law_article
    matched = possible_related_match(finding(), **kwargs)
    assert matched is not None
    assert matched["match_reason"] == "law_article"
    assert matched["matched_articles"] == ["第四十五条"]
    assert "第四十五条" in matched["match_detail"]

    # law_code 列为空时按法规名称反查（去「中华人民共和国」前缀）/ 或与更新单名称一致
    by_alias = possible_related_match(finding(law_code=""), **kwargs)
    assert by_alias is not None and by_alias["match_reason"] == "law_article"
    unknown_name = possible_related_match(
        finding(law_code="", law="测试法"),
        **{**kwargs, "update_law_name": "测试法"},
    )
    assert unknown_name is not None and unknown_name["match_reason"] == "law_article"

    # 有权威快照（记录了法规代码或条号）不参与推断
    assert (
        possible_related_match(
            finding(citation_snapshot=_snapshot("PIPL", "第四十五条")), **kwargs
        )
        is None
    )
    assert (
        possible_related_match(
            finding(
                citation_snapshot={"law": {"law_code": "PIPL", "snapshot_status": "captured"}}
            ),
            **kwargs,
        )
        is None
    )
    # 快照存在但 law 段为空 / 无 law 字段 → 仍按展示字段判断
    for empty_snapshot in (None, {}, {"law": {}}, {"schema": "x"}):
        assert (
            possible_related_match(finding(citation_snapshot=empty_snapshot), **kwargs)
            is not None
        )

    # 其他法规 / 条号无交集 → 无线索
    assert possible_related_match(finding(law_code="DSL"), **kwargs) is None
    assert possible_related_match(finding(article="第四十六条"), **kwargs) is None
    # 规则映射线索：条号无交集但 rule_id 命中本次影响规则（且法规为空或一致）
    rule_only = possible_related_match(
        finding(article="第四十六条", rule_id="CN-PIPL-45-001"), **kwargs
    )
    assert rule_only is not None
    assert rule_only["match_reason"] == "rule_mapping"
    assert rule_only["matched_articles"] == []
    assert "CN-PIPL-45-001" in rule_only["match_detail"]
    # 法规为空但规则命中 → 也允许规则映射线索
    assert (
        possible_related_match(
            finding(law_code="", law="未知法规", article="第四十六条", rule_id="CN-PIPL-45-001"),
            **kwargs,
        )["match_reason"]
        == "rule_mapping"
    )
    # 其他法规即使 rule_id 相同也不进入
    assert (
        possible_related_match(
            finding(law_code="DSL", article="第四十六条", rule_id="CN-PIPL-45-001"),
            **kwargs,
        )
        is None
    )
    # 规则未命中影响规则映射 → 无线索
    assert (
        possible_related_match(
            finding(article="第四十六条", rule_id="R-UNRELATED"), **kwargs
        )
        is None
    )


async def test_impact_possible_related_mixed_sources_and_tenant_scope(
    client, session
):
    from idca.domains.auth.service import AuthService
    from idca.domains.law.impact_notices import generate_notices
    from idca.platform.models import LawImpactNotice

    # 影响清单按「租户 + 法规代码」全量扫描引用快照。与 conftest 的公共租户共用时，
    # 其它用例由真实审查链路留下的 PIPL 第四十五条 结论会被算进精确清单，断言随
    # 文件执行顺序漂移（单跑本文件通过、全量跑失败）。这里为本用例单建租户与管理员，
    # 让「精确清单只含本用例结论」的断言只受本用例数据影响。
    tenant_id = f"impact-scope-{uuid.uuid4().hex[:12]}"
    email = f"{tenant_id}@idca.local"
    password = "ImpactScope#12345"
    await AuthService(session).create_user(
        tenant_id=tenant_id,
        email=email,
        password=password,
        display_name="impact-scope",
        role_codes=("tenant_admin",),
    )
    await session.commit()
    login = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}
    )
    assert login.status_code == 200, login.text
    token = login.json()["data"]["access_token"]

    law_code = "PIPL"
    update = await _seed_update(
        session,
        law_code,
        _diff(updated=["第四十五条"]),
    )
    review_a = await _seed_review(
        session,
        tenant_id=tenant_id,
        filename="可能相关A.txt",
        created_at=datetime(2026, 12, 22, 10, 0, tzinfo=UTC),
    )
    # 精确命中：有完整快照
    exact = await _add_finding(
        session,
        review_a,
        snapshot=_snapshot(law_code, "第四十五条"),
        law_code=law_code,
        rule_id="EXACT-R",
        article="第四十五条",
    )
    # 只命中规则映射（条号不同，但 rule_id 属于本次变更影响规则）
    rule_only = await _add_finding(
        session,
        review_a,
        snapshot={},
        law_code=law_code,
        rule_id="CN-PIPL-45-001",
        article="第四十六条",
    )
    # 无快照但法规列空、名称反查为 PIPL，条号一致 → law_article
    no_code = await _add_finding(
        session,
        review_a,
        snapshot={},
        law_code="",
        rule_id="OLD-BY-NAME",
        law="中华人民共和国个人信息保护法",
        article="第四十五条",
    )
    # 只有「可能相关」线索的第二个审查：不得因此生成复查提示
    review_possible_only = await _seed_review(
        session,
        tenant_id=tenant_id,
        filename="只有线索B.txt",
        created_at=datetime(2026, 12, 21, 10, 0, tzinfo=UTC),
    )
    old_only = await _add_finding(
        session,
        review_possible_only,
        snapshot={},
        law_code=law_code,
        rule_id="OLD-ONLY",
        article="第四十五条",
    )
    # 其他租户的同线索旧 finding：不得出现在当前租户响应
    review_b = await _seed_review(
        session,
        tenant_id=TENANT_B,
        filename="其他租户.txt",
    )
    tenant_b_old = await _add_finding(
        session,
        review_b,
        snapshot={},
        law_code=law_code,
        rule_id="TENANT-B-OLD",
        article="第四十五条",
    )
    await session.commit()
    update_id, exact_id, rule_only_id, no_code_id, old_only_id, tenant_b_old_id = (
        update.id,
        exact.id,
        rule_only.id,
        no_code.id,
        old_only.id,
        tenant_b_old.id,
    )

    response = await client.get(_impact_url(update_id), headers=auth_header(token))
    assert response.status_code == 200, response.text
    data = response.json()["data"]

    # 精确清单只含快照命中的结论
    exact_ids = [
        item["finding_id"]
        for review_payload in data["reviews"]
        for item in review_payload["matched_findings"]
    ]
    assert exact_ids == [exact_id]
    assert data["summary"]["affected_review_count"] == 1
    assert data["summary"]["affected_finding_count"] == 1
    assert data["summary"]["affected_task_count"] == 0

    # 可能相关：不重复精确结论，按审查分组，含两种线索
    possible = data["possible_related"]
    assert possible["finding_count"] == 3
    assert possible["review_count"] == 2
    assert possible["truncated"] is False
    assert possible["note"]
    candidate_ids = {
        candidate["finding_id"]
        for review_payload in possible["reviews"]
        for candidate in review_payload["candidates"]
    }
    assert candidate_ids == {rule_only_id, no_code_id, old_only_id}
    assert exact_id not in candidate_ids
    assert tenant_b_old_id not in candidate_ids
    assert tenant_b_old_id not in response.text
    assert "TENANT-B-OLD" not in response.text
    by_review = {
        review_payload["review_id"]: review_payload
        for review_payload in possible["reviews"]
    }
    assert set(by_review) == {review_a.id, review_possible_only.id}
    reasons = {
        candidate["finding_id"]: candidate["match_reason"]
        for review_payload in possible["reviews"]
        for candidate in review_payload["candidates"]
    }
    assert reasons[rule_only_id] == "rule_mapping"
    assert reasons[no_code_id] == "law_article"
    assert reasons[old_only_id] == "law_article"
    # 精确匹配的 finding 不因展示字段再次出现在可能相关
    assert "EXACT-R" not in {
        candidate["rule_id"]
        for review_payload in possible["reviews"]
        for candidate in review_payload["candidates"]
    }

    # 只有「可能相关」的审查不会生成复查提示：仅精确命中的 review_a 有提示
    result = await generate_notices(
        session, update, tenant_id=tenant_id, actor_email="reviewer@idca.local"
    )
    assert result["created"] == 1
    notice_review_ids = set(
        await session.scalars(
            select(LawImpactNotice.review_id).where(
                LawImpactNotice.update_id == update_id
            )
        )
    )
    assert notice_review_ids == {review_a.id}


async def test_impact_possible_related_truncated_limits(session, monkeypatch):
    import idca.domains.law.impact as impact_module
    from idca.domains.law.impact import build_impact

    law_code = "IMPACTPOSSIBLELIMIT"
    update = await _seed_update(session, law_code, _diff(updated=["第四十五条"]))
    review_old = await _seed_review(
        session,
        filename="旧审查.txt",
        created_at=datetime(2026, 12, 21, 10, 0, tzinfo=UTC),
    )
    review_new = await _seed_review(
        session,
        filename="新审查.txt",
        created_at=datetime(2026, 12, 22, 10, 0, tzinfo=UTC),
    )
    for review, rule_id in (
        (review_old, "P-OLD-1"),
        (review_old, "P-OLD-2"),
        (review_new, "P-NEW-1"),
    ):
        await _add_finding(
            session,
            review,
            snapshot={},
            law_code=law_code,
            rule_id=rule_id,
            article="第四十五条",
        )
    await session.commit()

    # 默认每页 20 个审查：2 个审查 / 3 条候选全部返回
    full = await build_impact(session, update, TENANT_A)
    assert full["possible_related"]["finding_count"] == 3
    assert full["possible_related"]["review_count"] == 2
    assert full["possible_related"]["truncated"] is False
    assert [r["review_id"] for r in full["possible_related"]["reviews"]] == [
        review_new.id,
        review_old.id,
    ]

    # 收紧每页审查数并分页：第 1 页只含最新审查，第 2 页为旧审查（2 条候选）
    monkeypatch.setattr(impact_module, "POSSIBLE_RELATED_REVIEW_LIMIT", 1)
    page1 = (await build_impact(session, update, TENANT_A))["possible_related"]
    assert page1["finding_count"] == 3
    assert page1["review_count"] == 2
    assert page1["truncated"] is True
    assert len(page1["reviews"]) == 1
    assert page1["reviews"][0]["review_id"] == review_new.id
    assert [c["rule_id"] for c in page1["reviews"][0]["candidates"]] == ["P-NEW-1"]

    page2 = (
        await build_impact(session, update, TENANT_A, possible_offset=1)
    )["possible_related"]
    assert page2["truncated"] is False
    assert [r["review_id"] for r in page2["reviews"]] == [review_old.id]
    assert [c["rule_id"] for c in page2["reviews"][0]["candidates"]] == [
        "P-OLD-1",
        "P-OLD-2",
    ]

    beyond = (
        await build_impact(session, update, TENANT_A, possible_offset=9)
    )["possible_related"]
    assert beyond["reviews"] == []
    assert beyond["truncated"] is False
    assert beyond["review_count"] == 2
    assert beyond["finding_count"] == 3

    # 空 diff / added-only 仍返回稳定的空结构
    empty_item = SimpleNamespace(
        id="update-empty",
        law_code=law_code,
        law_name="测试法",
        status="pending",
        diff={"added": [{"article_no": "第四十五条"}]},
    )
    empty = await build_impact(session, empty_item, TENANT_A)
    assert empty["possible_related"] == {
        "note": impact_module.POSSIBLE_RELATED_NOTE,
        "review_count": 0,
        "finding_count": 0,
        "truncated": False,
        "reviews": [],
    }


async def test_impact_api_truncates_lists_but_summary_full_and_notices_unaffected(
    client, tokens, session, monkeypatch
):
    """API 列表上限只截断展示，summary 全量且提示生成不受影响（CR-20261230-028）。"""
    import idca.domains.law.impact as impact_module
    from idca.domains.law.impact_notices import generate_notices
    from idca.platform.models import LawImpactNotice

    law_code = "IMPACTLIMIT"
    update = await _seed_update(session, law_code, _diff(updated=["第四十五条"]))
    newer = await _seed_review(
        session,
        filename="限制新.txt",
        created_at=datetime(2026, 12, 22, 10, 0, tzinfo=UTC),
    )
    older = await _seed_review(
        session,
        filename="限制旧.txt",
        created_at=datetime(2026, 12, 21, 10, 0, tzinfo=UTC),
    )
    f_new = await _add_finding(
        session,
        newer,
        snapshot=_snapshot(law_code, "第四十五条"),
        law_code=law_code,
        rule_id="LIM-NEW",
    )
    f_old = await _add_finding(
        session,
        older,
        snapshot=_snapshot(law_code, "第四十五条"),
        law_code=law_code,
        rule_id="LIM-OLD",
    )
    t_new = await _add_task(
        session,
        finding_id=f_new.id,
        title="任务新",
        status="open",
        due_at=datetime(2026, 12, 25, 10, 0, tzinfo=UTC),
    )
    await _add_task(
        session,
        finding_id=f_old.id,
        title="任务旧",
        status="verified",
        due_at=datetime(2026, 12, 26, 10, 0, tzinfo=UTC),
    )
    await session.commit()
    update_id = update.id

    # 收紧 API 上限：只展示最新审查与未关闭优先的第一个任务
    monkeypatch.setattr(impact_module, "IMPACT_REVIEW_LIST_LIMIT", 1)
    monkeypatch.setattr(impact_module, "IMPACT_TASK_LIST_LIMIT", 1)
    response = await client.get(
        _impact_url(update_id), headers=auth_header(tokens["reviewer"])
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert [r["review_id"] for r in data["reviews"]] == [newer.id]
    assert [t["task_id"] for t in data["tasks"]] == [t_new.id]
    # 被截断的审查/任务仍计入全量 summary
    assert data["summary"]["affected_review_count"] == 2
    assert data["summary"]["affected_finding_count"] == 2
    assert data["summary"]["affected_task_count"] == 2
    assert data["summary"]["active_task_count"] == 1
    # 截断审查下的任务仍携带完整 review/rule 信息（来自全量命中 finding）
    assert data["tasks"][0]["review_id"] == newer.id
    assert data["tasks"][0]["rule_id"] == "LIM-NEW"

    # 领域层不传上限仍返回全量（复查提示生成依赖全量 reviews）
    full = await impact_module.build_impact(session, update, TENANT_A)
    assert len(full["reviews"]) == 2
    assert len(full["tasks"]) == 2
    assert full["summary"]["affected_review_count"] == 2
    assert full["summary"]["affected_task_count"] == 2

    # 提示生成不受 API 列表截断影响：两个受影响审查都能生成提示
    result = await generate_notices(
        session, update, tenant_id=TENANT_A, actor_email="reviewer@idca.local"
    )
    assert result["created"] == 2
    notice_review_ids = set(
        await session.scalars(
            select(LawImpactNotice.review_id).where(
                LawImpactNotice.update_id == update_id
            )
        )
    )
    assert notice_review_ids == {newer.id, older.id}


async def test_impact_api_paginates_reviews_and_tasks_with_offsets(client, tokens, session):
    """影响清单 API 支持审查/任务 limit 与 offset 分页（CR-20261231-001）。"""
    law_code = "IMPACTPAGE"
    update = await _seed_update(session, law_code, _diff(updated=["第四十五条"]))
    seeded_reviews = []
    seeded_tasks = []
    for index in range(3):
        review = await _seed_review(
            session,
            filename=f"分页{index}.txt",
            created_at=datetime(2026, 12, 20 + index, 10, 0, tzinfo=UTC),
        )
        finding = await _add_finding(
            session,
            review,
            snapshot=_snapshot(law_code, "第四十五条"),
            law_code=law_code,
            rule_id=f"PAGE-{index}",
        )
        task = await _add_task(
            session,
            finding_id=finding.id,
            title=f"任务{index}",
            status="open",
            due_at=datetime(2026, 12, 25 + index, 10, 0, tzinfo=UTC),
        )
        seeded_reviews.append(review)
        seeded_tasks.append(task)
    await session.commit()
    update_id = update.id

    # 审查按 created_at 倒序（2,1,0），任务按 due_at 升序（0,1,2）
    response = await client.get(
        _impact_url(update_id),
        params={
            "review_limit": 1,
            "review_offset": 1,
            "task_limit": 1,
            "task_offset": 1,
        },
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert [r["review_id"] for r in data["reviews"]] == [seeded_reviews[1].id]
    assert [t["task_id"] for t in data["tasks"]] == [seeded_tasks[1].id]
    assert data["summary"]["affected_review_count"] == 3
    assert data["summary"]["affected_finding_count"] == 3
    assert data["summary"]["affected_task_count"] == 3
    assert data["summary"]["active_task_count"] == 3

    # 越界 offset：列表为空、summary 仍全量
    beyond = await client.get(
        _impact_url(update_id),
        params={"review_offset": 99, "task_offset": 99},
        headers=auth_header(tokens["reviewer"]),
    )
    assert beyond.status_code == 200, beyond.text
    beyond_data = beyond.json()["data"]
    assert beyond_data["reviews"] == []
    assert beyond_data["tasks"] == []
    assert beyond_data["summary"]["affected_review_count"] == 3
    assert beyond_data["summary"]["affected_task_count"] == 3

    # 分页参数校验：limit <= 0 / 超上限 / 负 offset 一律 422
    for bad_params in (
        {"review_limit": 0},
        {"review_limit": 101},
        {"task_limit": 0},
        {"task_limit": 501},
        {"review_offset": -1},
        {"task_offset": -1},
    ):
        invalid = await client.get(
            _impact_url(update_id),
            params=bad_params,
            headers=auth_header(tokens["reviewer"]),
        )
        assert invalid.status_code == 422, (bad_params, invalid.status_code, invalid.text)

    # 领域层 offset + limit 也生效，且不传时仍全量
    import idca.domains.law.impact as impact_module

    page = await impact_module.build_impact(
        session, update, TENANT_A, max_reviews=1, max_tasks=2, review_offset=2, task_offset=1
    )
    assert [r["review_id"] for r in page["reviews"]] == [seeded_reviews[0].id]
    assert [t["task_id"] for t in page["tasks"]] == [
        seeded_tasks[1].id,
        seeded_tasks[2].id,
    ]
    assert page["summary"]["affected_review_count"] == 3
    assert page["summary"]["affected_task_count"] == 3


async def test_impact_api_paginates_possible_related(client, tokens, session):
    """「可能相关」折叠区支持 possible_limit/possible_offset 分页（CR-20261231-002）。"""
    law_code = "IMPACTPOSPAGE"
    update = await _seed_update(session, law_code, _diff(updated=["第四十五条"]))
    seeded_reviews = []
    for index in range(3):
        review = await _seed_review(
            session,
            filename=f"可能分页{index}.txt",
            created_at=datetime(2026, 12, 20 + index, 10, 0, tzinfo=UTC),
        )
        await _add_finding(
            session,
            review,
            snapshot={},
            law_code=law_code,
            rule_id=f"POS-{index}",
            article="第四十五条",
        )
        seeded_reviews.append(review)
    await session.commit()
    update_id = update.id

    # 默认每页 20 个审查：3 个审查全部返回，truncated=false
    default = await client.get(
        _impact_url(update_id), headers=auth_header(tokens["reviewer"])
    )
    assert default.status_code == 200, default.text
    full = default.json()["data"]["possible_related"]
    assert full["review_count"] == 3
    assert full["finding_count"] == 3
    assert full["truncated"] is False
    assert [r["review_id"] for r in full["reviews"]] == [
        seeded_reviews[2].id,
        seeded_reviews[1].id,
        seeded_reviews[0].id,
    ]

    # 第 2 页（offset=1, limit=1）：按 created_at 倒序取中间一个，后面还有 → truncated=true
    middle = await client.get(
        _impact_url(update_id),
        params={"possible_limit": 1, "possible_offset": 1},
        headers=auth_header(tokens["reviewer"]),
    )
    assert middle.status_code == 200, middle.text
    middle_data = middle.json()["data"]["possible_related"]
    assert middle_data["review_count"] == 3
    assert middle_data["finding_count"] == 3
    assert middle_data["truncated"] is True
    assert [r["review_id"] for r in middle_data["reviews"]] == [seeded_reviews[1].id]

    # 最后一页 truncated=false
    last = await client.get(
        _impact_url(update_id),
        params={"possible_limit": 1, "possible_offset": 2},
        headers=auth_header(tokens["reviewer"]),
    )
    assert last.status_code == 200, last.text
    last_data = last.json()["data"]["possible_related"]
    assert last_data["truncated"] is False
    assert [r["review_id"] for r in last_data["reviews"]] == [seeded_reviews[0].id]

    # 参数校验：limit <= 0 / 超上限 / 负 offset 一律 422
    for bad_params in (
        {"possible_limit": 0},
        {"possible_limit": 51},
        {"possible_offset": -1},
    ):
        invalid = await client.get(
            _impact_url(update_id),
            params=bad_params,
            headers=auth_header(tokens["reviewer"]),
        )
        assert invalid.status_code == 422, (bad_params, invalid.status_code, invalid.text)


async def test_impact_api_limits_findings_per_review_but_counts_full(
    client, tokens, session, monkeypatch
):
    """每审查 matched_findings 展示上限 + 全量 matched_finding_count（CR-20261231-003）。"""
    import idca.domains.law.impact as impact_module

    law_code = "IMPACTFINDING"
    update = await _seed_update(session, law_code, _diff(updated=["第四十五条"]))
    review = await _seed_review(session, filename="多条结论.txt")
    await _add_finding(
        session,
        review,
        snapshot=_snapshot(law_code, "第四十五条"),
        law_code=law_code,
        rule_id="F-1",
        severity="high",
    )
    await _add_finding(
        session,
        review,
        snapshot=_snapshot(law_code, "第四十五条"),
        law_code=law_code,
        rule_id="F-2",
        severity="medium",
    )
    await session.commit()
    update_id = update.id

    # 默认每审查 100 条：两条结论都返回，matched_finding_count=2
    default = await client.get(
        _impact_url(update_id), headers=auth_header(tokens["reviewer"])
    )
    assert default.status_code == 200, default.text
    review_data = default.json()["data"]["reviews"][0]
    assert review_data["matched_finding_count"] == 2
    assert [f["rule_id"] for f in review_data["matched_findings"]] == ["F-1", "F-2"]

    # finding_limit=1：列表只展示排序最高的 1 条，计数与 summary 仍为全量
    limited = await client.get(
        _impact_url(update_id),
        params={"finding_limit": 1},
        headers=auth_header(tokens["reviewer"]),
    )
    assert limited.status_code == 200, limited.text
    limited_data = limited.json()["data"]
    limited_review = limited_data["reviews"][0]
    assert limited_review["matched_finding_count"] == 2
    assert [f["rule_id"] for f in limited_review["matched_findings"]] == ["F-1"]
    assert limited_data["summary"]["affected_finding_count"] == 2

    # 常量为默认上限（monkeypatch 后不传参数也生效），且领域层默认不截断（提示生成安全）
    monkeypatch.setattr(impact_module, "IMPACT_FINDINGS_PER_REVIEW_LIMIT", 1)
    by_constant = await client.get(
        _impact_url(update_id), headers=auth_header(tokens["reviewer"])
    )
    assert by_constant.status_code == 200, by_constant.text
    assert by_constant.json()["data"]["reviews"][0]["matched_finding_count"] == 2
    assert len(by_constant.json()["data"]["reviews"][0]["matched_findings"]) == 1

    full = await impact_module.build_impact(session, update, TENANT_A)
    assert len(full["reviews"][0]["matched_findings"]) == 2
    assert full["reviews"][0]["matched_finding_count"] == 2

    # 参数校验：finding_limit 为 0 或超过 500 一律 422
    for bad_params in ({"finding_limit": 0}, {"finding_limit": 501}):
        invalid = await client.get(
            _impact_url(update_id),
            params=bad_params,
            headers=auth_header(tokens["reviewer"]),
        )
        assert invalid.status_code == 422, (bad_params, invalid.status_code, invalid.text)
