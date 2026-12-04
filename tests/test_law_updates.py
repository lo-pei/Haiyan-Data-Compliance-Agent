import pytest
import pytest_asyncio
from conftest import TENANT_A, TENANT_B, auth_header

from idca.domains.law.service import import_corpus
from idca.domains.law.updates import (
    NotUpdateApproverError,
    affected_rules,
    apply_update,
    article_number,
    chinese_number,
    create_update,
    decide_approval,
    diff_corpus,
    discard_update,
    preview_update,
    qa_reference_check,
    referenced_numbers,
    removed_rule_refs,
    rollback_update,
)
from idca.platform.models import LawArticle

UPDATES_PATH = "/api/v1/law/updates"


@pytest_asyncio.fixture(autouse=True)
async def _schema_ready():
    from idca.platform.db import init_db

    await init_db()


def _corpus(code: str, version: str, articles: list[tuple[str, str, str]]) -> dict:
    return {
        "law_code": code,
        "law_name": f"测试法（{code}）",
        "effective_date": "2026-01-01",
        "source_url": "https://example.gov.cn/law",
        "corpus_version": version,
        "articles": [
            {"article_no": no, "topic": topic, "text": text} for no, topic, text in articles
        ],
    }


def test_chinese_number_and_article_parsing():
    assert chinese_number("四十四") == 44
    assert chinese_number("十七") == 17
    assert chinese_number("一百零五") == 105
    assert article_number("第四十五条") == 45
    assert article_number("附件一") is None
    # 区间展开与顿号列举都要认
    assert referenced_numbers("第四十四条至第四十七条") == {44, 45, 46, 47}
    assert referenced_numbers("第十七条、第二十三条") == {17, 23}
    assert referenced_numbers("第四十五条") == {45}


async def test_diff_corpus_reports_three_states(session):
    from sqlalchemy import select

    from idca.domains.law.service import normalize_corpus

    await import_corpus(
        session,
        _corpus(
            "TESTDIFF",
            "2026.12.1",
            [("第一条", "甲", "条文甲。"), ("第二条", "乙", "条文乙。")],
        ),
    )
    current = list(
        await session.scalars(select(LawArticle).where(LawArticle.law_code == "TESTDIFF"))
    )
    rows = normalize_corpus(
        _corpus(
            "TESTDIFF",
            "2026.12.2",
            [("第一条", "甲", "条文甲（修订）。"), ("第三条", "丙", "条文丙。")],
        )
    )
    diff = diff_corpus(rows, current)
    assert [item["article_no"] for item in diff["added"]] == ["第三条"]
    assert [item["article_no"] for item in diff["updated"]] == ["第一条"]
    assert "content" in diff["updated"][0]["fields"]
    assert [item["article_no"] for item in diff["removed"]] == ["第二条"]
    assert diff["unchanged"] == 0


def test_affected_rules_matches_single_and_range():
    """第四十五条同时命中「第四十四条至第四十七条」的区间规则与单条规则。"""
    rules = {item["rule_id"]: item for item in affected_rules(["第四十五条"])}
    assert "CN-PIPL-44-001" in rules
    assert "CN-PIPL-45-001" in rules
    assert "第四十五条" in rules["CN-PIPL-44-001"]["changed_articles"]

    notice = {item["rule_id"] for item in affected_rules(["第十七条"])}
    assert "CN-PIPL-17-001" in notice
    # 非《个人信息保护法》或未引用的条文不做提示
    assert affected_rules(["第九十九条"]) == []
    assert affected_rules(["第四十五条"], "OTHER") == []


async def test_create_update_rejects_unchanged_corpus(session):
    payload = _corpus("TESTNOOP", "2026.12.1", [("第一条", "甲", "条文甲。")])
    await import_corpus(session, payload)
    with pytest.raises(ValueError, match="一致"):
        await create_update(session, payload)


async def test_create_update_requires_corpus_version(session):
    payload = _corpus("TESTNOVER", "2026.12.1", [("第一条", "甲", "条文甲。")])
    payload["corpus_version"] = ""
    with pytest.raises(ValueError, match="corpus_version"):
        await create_update(session, payload)


async def test_apply_update_rewrites_corpus_and_is_guarded(session):
    from sqlalchemy import select

    await import_corpus(
        session,
        _corpus(
            "TESTAPPLY",
            "2026.12.1",
            [("第一条", "甲", "条文甲。"), ("第二条", "乙", "条文乙。")],
        ),
    )
    item = await create_update(
        session,
        _corpus(
            "TESTAPPLY",
            "2026.12.2",
            [("第一条", "甲", "条文甲（修订）。"), ("第三条", "丙", "条文丙。")],
        ),
        note="法规修订",
        created_by="tester@idca.local",
    )
    assert item.status == "pending"
    assert item.previous_version == "2026.12.1"
    assert len(item.diff["added"]) == 1
    assert len(item.diff["updated"]) == 1
    assert len(item.diff["removed"]) == 1

    index = await apply_update(session, item, actor_email="reviewer@idca.local")
    assert index["articles"] == 2
    assert index["corpus_version"] == "2026.12.2"

    rows = {
        row.article_no: row
        for row in await session.scalars(
            select(LawArticle).where(LawArticle.law_code == "TESTAPPLY")
        )
    }
    assert set(rows) == {"第一条", "第三条"}
    assert rows["第一条"].content == "条文甲（修订）。"
    assert rows["第一条"].corpus_version == "2026.12.2"
    assert item.status == "applied"
    assert item.applied_by == "reviewer@idca.local"
    assert item.applied_at is not None

    # 同一更新单不能应用两次
    with pytest.raises(ValueError, match="不能应用"):
        await apply_update(session, item)


async def test_discard_update_blocks_apply(session):
    await import_corpus(session, _corpus("TESTDISC", "2026.12.1", [("第一条", "甲", "条文甲。")]))
    item = await create_update(
        session,
        _corpus("TESTDISC", "2026.12.2", [("第一条", "甲", "条文甲（新）。")]),
    )
    item = await discard_update(session, item, note="来源存疑")
    assert item.status == "discarded"
    assert "来源存疑" in item.note
    with pytest.raises(ValueError, match="不能应用"):
        await apply_update(session, item)


async def test_corpus_update_api_permissions_and_flow(client, tokens):
    payload = _corpus("TESTUAPI", "2026.12.1", [("第一条", "甲", "条文甲。")])

    denied = await client.post(
        UPDATES_PATH, json={"payload": payload}, headers=auth_header(tokens["reviewer"])
    )
    assert denied.status_code == 403
    assert "law:write" in denied.json()["message"]

    created = await client.post(
        UPDATES_PATH,
        json={"payload": payload, "note": "新增测试法规"},
        headers=auth_header(tokens["admin"]),
    )
    assert created.status_code == 201, created.text
    data = created.json()["data"]
    assert data["status"] == "pending"
    assert data["law_code"] == "TESTUAPI"
    update_id = data["id"]

    listed = await client.get(UPDATES_PATH, headers=auth_header(tokens["reviewer"]))
    assert listed.status_code == 200
    assert any(item["id"] == update_id for item in listed.json()["data"]["items"])

    detail = await client.get(
        f"{UPDATES_PATH}/{update_id}", headers=auth_header(tokens["auditor"])
    )
    assert detail.status_code == 200
    assert detail.json()["data"]["diff"]["added"][0]["article_no"] == "第一条"

    applied = await client.post(
        f"{UPDATES_PATH}/{update_id}/apply", headers=auth_header(tokens["admin"])
    )
    assert applied.status_code == 200, applied.text
    assert applied.json()["data"]["index"]["articles"] == 1
    assert applied.json()["data"]["update"]["status"] == "applied"

    again = await client.post(
        f"{UPDATES_PATH}/{update_id}/apply", headers=auth_header(tokens["admin"])
    )
    assert again.status_code == 422

    missing = await client.get(f"{UPDATES_PATH}/not-exists", headers=auth_header(tokens["admin"]))
    assert missing.status_code == 404


async def test_corpus_update_accepts_yaml_and_discard(client, tokens):
    yaml_text = (
        "law_code: TESTYAML\n"
        "law_name: 测试法（TESTYAML）\n"
        # 日期不写引号，YAML 会解析成 date 对象，入库前必须能安全序列化
        "effective_date: 2026-02-01\n"
        "source_url: https://example.gov.cn/yaml\n"
        "corpus_version: '2026.12.3'\n"
        "articles:\n"
        "  - article_no: 第一条\n"
        "    topic: 目的\n"
        "    text: 为了测试 YAML 提交。\n"
    )
    created = await client.post(
        UPDATES_PATH,
        json={"yaml": yaml_text},
        headers=auth_header(tokens["admin"]),
    )
    assert created.status_code == 201, created.text
    update_id = created.json()["data"]["id"]

    bad = await client.post(
        UPDATES_PATH,
        json={"yaml": "- 不是对象"},
        headers=auth_header(tokens["admin"]),
    )
    assert bad.status_code == 422

    discarded = await client.post(
        f"{UPDATES_PATH}/{update_id}/discard",
        json={"note": "语料需复核"},
        headers=auth_header(tokens["admin"]),
    )
    assert discarded.status_code == 200, discarded.text
    assert discarded.json()["data"]["status"] == "discarded"


async def test_diff_reports_field_changes_and_text_diff(session):
    from sqlalchemy import select

    from idca.domains.law.service import normalize_corpus

    await import_corpus(
        session,
        _corpus("TESTTEXT", "2026.12.1", [("第一条", "目的", "条文甲。")]),
    )
    current = list(
        await session.scalars(select(LawArticle).where(LawArticle.law_code == "TESTTEXT"))
    )
    rows = normalize_corpus(
        _corpus("TESTTEXT", "2026.12.2", [("第一条", "目的", "条文甲（修订）。")])
    )
    entry = diff_corpus(rows, current)["updated"][0]
    assert entry["changes"]["content"]["old"].startswith("条文甲。")
    assert entry["changes"]["content"]["new"].startswith("条文甲（修订）。")
    assert "+条文甲（修订）。" in entry["content_diff"]
    assert "-条文甲。" in entry["content_diff"]


async def test_countersign_requires_threshold_before_apply(session):
    await import_corpus(
        session, _corpus("TESTAPPROVE", "2026.12.1", [("第一条", "甲", "条文甲。")])
    )
    item = await create_update(
        session,
        _corpus("TESTAPPROVE", "2026.12.2", [("第一条", "甲", "条文甲（新）。")]),
        approvers=["a@example.com", "b@example.com"],
        approval_threshold=2,
    )
    assert item.approval_threshold == 2
    assert item.snapshot == {}

    with pytest.raises(ValueError, match="会签"):
        await apply_update(session, item)

    item = await decide_approval(
        session, item, action="approve", actor_email="a@example.com", note="材料齐全"
    )
    with pytest.raises(ValueError, match="会签"):
        await apply_update(session, item)

    with pytest.raises(NotUpdateApproverError):
        await decide_approval(session, item, action="approve", actor_email="c@example.com")
    with pytest.raises(ValueError, match="已通过"):
        await decide_approval(session, item, action="approve", actor_email="a@example.com")

    item = await decide_approval(session, item, action="approve", actor_email="b@example.com")
    result = await apply_update(session, item, actor_email="b@example.com")
    assert result["corpus_version"] == "2026.12.2"
    assert item.status == "applied"


async def test_reject_discards_update_with_reason(session):
    await import_corpus(
        session, _corpus("TESTREJECT", "2026.12.1", [("第一条", "甲", "条文甲。")])
    )
    item = await create_update(
        session,
        _corpus("TESTREJECT", "2026.12.2", [("第一条", "甲", "条文甲（新）。")]),
        approvers=["a@example.com"],
    )
    item = await decide_approval(
        session, item, action="reject", actor_email="a@example.com", note="来源不明"
    )
    assert item.status == "discarded"
    assert "会签驳回：来源不明" in item.note
    with pytest.raises(ValueError, match="不能应用"):
        await apply_update(session, item)


async def test_rollback_restores_previous_corpus(session):
    from sqlalchemy import select

    await import_corpus(
        session,
        _corpus(
            "TESTROLLBACK",
            "2026.12.1",
            [("第一条", "甲", "条文甲。"), ("第二条", "乙", "条文乙。")],
        ),
    )
    item = await create_update(
        session,
        _corpus(
            "TESTROLLBACK",
            "2026.12.2",
            [("第一条", "甲", "条文甲（修订）。"), ("第三条", "丙", "条文丙。")],
        ),
    )
    await apply_update(session, item, actor_email="admin@idca.local")
    result = await rollback_update(session, item, actor_email="admin@idca.local")
    assert result["restored"] == 2
    assert result["deleted"] == 1
    assert result["corpus_version"] == "2026.12.1"
    assert item.status == "rolled_back"

    rows = {
        row.article_no: row
        for row in await session.scalars(
            select(LawArticle).where(LawArticle.law_code == "TESTROLLBACK")
        )
    }
    assert set(rows) == {"第一条", "第二条"}
    assert rows["第一条"].content == "条文甲。"
    assert rows["第二条"].content == "条文乙。"
    assert rows["第一条"].corpus_version == "2026.12.1"

    with pytest.raises(ValueError, match="不能回滚"):
        await rollback_update(session, item)


async def test_rollback_rejects_when_later_update_applied(session):
    await import_corpus(
        session, _corpus("TESTGUARD", "2026.12.1", [("第一条", "甲", "条文甲。")])
    )
    first = await create_update(
        session,
        _corpus("TESTGUARD", "2026.12.2", [("第一条", "甲", "条文甲（二版）。")]),
    )
    await apply_update(session, first)
    second = await create_update(
        session,
        _corpus("TESTGUARD", "2026.12.3", [("第一条", "甲", "条文甲（三版）。")]),
    )
    await apply_update(session, second)

    with pytest.raises(ValueError, match="更晚"):
        await rollback_update(session, first)
    await rollback_update(session, second)


async def test_corpus_update_countersign_and_rollback_api(client, tokens):
    payload = _corpus("TESTAPI2", "2026.12.1", [("第一条", "甲", "条文甲。")])
    created = await client.post(
        UPDATES_PATH,
        json={
            "payload": payload,
            "approvers": ["admin@idca.local"],
            "approval_threshold": 1,
        },
        headers=auth_header(tokens["admin"]),
    )
    assert created.status_code == 201, created.text
    data = created.json()["data"]
    update_id = data["id"]
    assert data["approvers"] == ["admin@idca.local"]
    assert data["approvals"][0]["decision"] == "pending"

    blocked = await client.post(
        f"{UPDATES_PATH}/{update_id}/apply", headers=auth_header(tokens["admin"])
    )
    assert blocked.status_code == 422
    assert "会签" in blocked.json()["message"]

    approved = await client.post(
        f"{UPDATES_PATH}/{update_id}/approve",
        json={"action": "approve", "note": "同意"},
        headers=auth_header(tokens["admin"]),
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["data"]["approvals"][0]["decision"] == "approved"

    applied = await client.post(
        f"{UPDATES_PATH}/{update_id}/apply", headers=auth_header(tokens["admin"])
    )
    assert applied.status_code == 200, applied.text
    assert applied.json()["data"]["update"]["status"] == "applied"

    # 配置了会签人的更新单：回滚先登记申请，会签达到阈值后自动执行
    requested = await client.post(
        f"{UPDATES_PATH}/{update_id}/rollback", headers=auth_header(tokens["admin"])
    )
    assert requested.status_code == 200, requested.text
    assert requested.json()["data"]["pending"] is True
    assert requested.json()["data"]["update"]["status"] == "applied"
    assert requested.json()["data"]["update"]["rollback_requested_at"] is not None
    assert requested.json()["data"]["update"]["rollback_approvals"][0]["decision"] == "pending"

    rolled = await client.post(
        f"{UPDATES_PATH}/{update_id}/rollback/approve",
        json={"action": "approve", "note": "同意回滚"},
        headers=auth_header(tokens["admin"]),
    )
    assert rolled.status_code == 200, rolled.text
    assert rolled.json()["data"]["pending"] is False
    assert rolled.json()["data"]["update"]["status"] == "rolled_back"
    assert rolled.json()["data"]["update"]["rollback_requested_at"] is None
    assert rolled.json()["data"]["result"]["corpus_version"] == ""


async def test_corpus_update_approval_rejects_non_approver(client, tokens):
    payload = _corpus("TESTAPI3", "2026.12.1", [("第一条", "甲", "条文甲。")])
    created = await client.post(
        UPDATES_PATH,
        json={"payload": payload, "approvers": ["other@example.com"]},
        headers=auth_header(tokens["admin"]),
    )
    assert created.status_code == 201, created.text
    update_id = created.json()["data"]["id"]

    forbidden = await client.post(
        f"{UPDATES_PATH}/{update_id}/approve",
        json={"action": "approve"},
        headers=auth_header(tokens["admin"]),
    )
    assert forbidden.status_code == 403


def test_removed_rule_refs_only_for_pipl():
    diff = {"removed": [{"article_no": "第四十五条"}]}
    rule_ids = {item["rule_id"] for item in removed_rule_refs(diff, "PIPL")}
    assert {"CN-PIPL-44-001", "CN-PIPL-45-001"} <= rule_ids
    # 非 PIPL 与无删除条文时不做提示
    assert removed_rule_refs(diff, "TESTLAW") == []
    assert removed_rule_refs({"removed": []}, "PIPL") == []


async def test_preview_reports_removed_references_for_pipl(session):
    from idca.domains.law.service import (
        builtin_corpus_file,
        load_corpus_file,
    )

    # 直接导入内置语料：ensure_builtin_corpus 只在条文表为空时生效，本文件里其他用例已写入条文
    await import_corpus(session, load_corpus_file(builtin_corpus_file("PIPL")))
    payload = load_corpus_file(builtin_corpus_file("PIPL"))
    payload["corpus_version"] = "test-removal"
    payload["articles"] = [
        article
        for article in payload["articles"]
        if article["article_no"] != "第四十五条"
    ]
    preview = await preview_update(session, payload)
    removed = {item["article_no"] for item in preview["diff"]["removed"]}
    assert removed == {"第四十五条"}
    rule_ids = {item["rule_id"] for item in preview["diff"]["removed_references"]}
    assert {"CN-PIPL-44-001", "CN-PIPL-45-001"} <= rule_ids


async def test_qa_reference_check_is_tenant_scoped(session):
    from idca.domains.law.qa_history import save_record

    record_a = await save_record(
        session,
        tenant_id=TENANT_A,
        created_by="reviewer@idca.local",
        question="查阅权如何行使",
        law_code="PIPL",
        result={
            "status": "answered",
            "basis": [{"article_no": "第四十五条"}],
            "retrieved": [{"article_no": "第四十五条"}],
        },
    )
    record_b = await save_record(
        session,
        tenant_id=TENANT_B,
        created_by="outsider@idca.local",
        question="告知义务",
        law_code="PIPL",
        result={"status": "answered", "basis": [{"article_no": "第四十四条"}]},
    )
    try:
        check_a = await qa_reference_check(session, TENANT_A, "PIPL", ["第四十五条"])
        assert check_a["qa_records"] >= 1
        assert "第四十五条" in check_a["article_nos"]

        # 同一批删除条文，B 租户没有引用 → 计数为 0，证明检查按租户隔离
        check_b = await qa_reference_check(session, TENANT_B, "PIPL", ["第四十五条"])
        assert check_b["qa_records"] == 0
        assert check_b["article_nos"] == []

        assert await qa_reference_check(session, TENANT_A, "PIPL", []) == {
            "article_nos": [],
            "qa_records": 0,
            "scanned": 0,
            "truncated": False,
        }
    finally:
        await session.delete(record_a)
        await session.delete(record_b)
        await session.commit()


async def test_update_detail_reports_qa_references(client, tokens, session):
    from sqlalchemy import delete

    from idca.domains.law.qa_history import save_record
    from idca.domains.law.service import (
        builtin_corpus_file,
        load_corpus_file,
    )
    from idca.platform.models import LawCorpusUpdate, LawQaRecord

    await import_corpus(session, load_corpus_file(builtin_corpus_file("PIPL")))
    record_a = await save_record(
        session,
        tenant_id=TENANT_A,
        created_by="reviewer@idca.local",
        question="查阅权如何行使",
        law_code="PIPL",
        result={"status": "answered", "basis": [{"article_no": "第四十五条"}]},
    )
    record_b = await save_record(
        session,
        tenant_id=TENANT_B,
        created_by="outsider@idca.local",
        question="告知义务",
        law_code="PIPL",
        result={"status": "answered", "basis": [{"article_no": "第四十六条"}]},
    )
    update_id = ""
    try:
        payload = load_corpus_file(builtin_corpus_file("PIPL"))
        payload["corpus_version"] = "test-qa-refs"
        payload["articles"] = [
            article
            for article in payload["articles"]
            if article["article_no"] != "第四十五条"
        ]
        created = await client.post(
            UPDATES_PATH,
            json={"payload": payload, "note": "删除第四十五条"},
            headers=auth_header(tokens["admin"]),
        )
        assert created.status_code == 201, created.text
        data = created.json()["data"]
        update_id = data["id"]
        assert data["diff"]["removed"][0]["article_no"] == "第四十五条"
        assert data["diff"]["removed_references"]
        assert data["qa_references"]["qa_records"] >= 1
        assert "第四十五条" in data["qa_references"]["article_nos"]

        detail = await client.get(
            f"{UPDATES_PATH}/{update_id}", headers=auth_header(tokens["reviewer"])
        )
        assert detail.status_code == 200
        assert detail.json()["data"]["qa_references"]["qa_records"] >= 1

        other = await client.get(
            f"{UPDATES_PATH}/{update_id}", headers=auth_header(tokens["outsider"])
        )
        assert other.status_code == 200
        assert other.json()["data"]["qa_references"]["qa_records"] == 0
    finally:
        if update_id:
            await session.execute(
                delete(LawCorpusUpdate).where(LawCorpusUpdate.id == update_id)
            )
        await session.execute(
            delete(LawQaRecord).where(LawQaRecord.id.in_([record_a.id, record_b.id]))
        )
        await session.commit()

