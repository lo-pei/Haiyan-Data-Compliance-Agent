import pytest
import pytest_asyncio
from conftest import TENANT_A, TENANT_B, auth_header

from idca.domains.law import updates as updates_module
from idca.domains.law.service import import_corpus
from idca.domains.law.updates import (
    RULE_IMPACT_MATCHED,
    RULE_IMPACT_NO_MATCH,
    RULE_IMPACT_UNMAPPED,
    NotUpdateApproverError,
    affected_rules,
    affected_rules_report,
    apply_update,
    article_keys,
    article_number,
    chinese_number,
    create_update,
    decide_approval,
    diff_corpus,
    discard_update,
    law_code_from_name,
    preview_update,
    qa_reference_check,
    referenced_numbers,
    removed_rule_refs,
    rollback_update,
)
from idca.platform.models import LawArticle
from idca.rules.dsl import Rule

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


def _rule_ids(entries: list[dict]) -> list[str]:
    return [entry["rule_id"] for entry in entries]


def _test_rule(
    rule_id: str,
    *,
    law: str = "中华人民共和国个人信息保护法",
    article: str = "第二十九条",
    law_code: str | None = None,
    references: list[dict] | None = None,
) -> Rule:
    """构造测试规则；不传 law_code/references 时模拟未迁移的旧引用。"""
    data: dict = {
        "id": rule_id,
        "name": f"测试规则 {rule_id}",
        "severity": "high",
        "law": law,
        "article": article,
        "suggestion": "无",
        "detect": {"any_match": ["测试"]},
    }
    if law_code is not None:
        data["law_code"] = law_code
    if references is not None:
        data["references"] = references
    return Rule.model_validate(data)


def _use_rules(monkeypatch, rules: list[Rule]) -> None:
    monkeypatch.setattr(updates_module, "load_rules", lambda: ("test", rules))


async def _snapshot_law(session, law_code: str) -> list[dict]:
    """删除某法规的全部条文并返回快照，供用例结束恢复共享测试库。"""
    from sqlalchemy import delete, select

    fields = (
        "law_code",
        "law_name",
        "article_no",
        "topic",
        "content",
        "effective_date",
        "source_url",
        "corpus_version",
    )
    rows = list(
        await session.scalars(select(LawArticle).where(LawArticle.law_code == law_code))
    )
    snapshot = [{field: getattr(row, field) for field in fields} for row in rows]
    await session.execute(delete(LawArticle).where(LawArticle.law_code == law_code))
    await session.commit()
    return snapshot


async def _restore_law(session, law_code: str, snapshot: list[dict]) -> None:
    from sqlalchemy import delete

    await session.execute(delete(LawArticle).where(LawArticle.law_code == law_code))
    for row in snapshot:
        session.add(LawArticle(**row))
    await session.commit()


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


def test_article_keys_separates_base_and_suffix_articles():
    """基本条与「之一/之二」是不同条文；区间只展开基本条（CR-20261230-023）。"""
    assert article_keys("第四十五条") == {(45, 0)}
    assert article_keys("第四十五条之一") == {(45, 1)}
    assert article_keys("第四十五条之二") == {(45, 2)}
    assert article_keys("第四十五条之十") == {(45, 10)}
    assert article_keys("第四十五条、第四十五条之一") == {(45, 0), (45, 1)}
    assert article_keys("第四十四条至第四十七条") == {
        (44, 0),
        (45, 0),
        (46, 0),
        (47, 0),
    }
    assert article_keys("附件一") == set()
    assert article_keys("") == set()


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
    # 已映射法规但未被任何规则引用：旧接口回空列表；未知法规旧接口也回空，但报告标记未映射
    assert affected_rules(["第九十九条"]) == []
    assert affected_rules(["第四十五条"], "OTHER") == []
    assert affected_rules_report(["第四十五条"], "OTHER")["status"] == RULE_IMPACT_UNMAPPED


def test_affected_rules_matches_law_before_article_number():
    """建议书二.1 三组复现：同条号跨法不串联，DSL 不再恒为空。"""
    pipl_29 = affected_rules(["第二十九条"], "PIPL")
    assert _rule_ids(pipl_29) == ["CN-PIPL-29-001"]
    assert pipl_29[0]["law_code"] == "PIPL"
    assert pipl_29[0]["law"] == "中华人民共和国个人信息保护法"
    assert pipl_29[0]["name"] == "处理敏感个人信息未取得单独同意"
    assert pipl_29[0]["article"] == "第二十九条"
    assert pipl_29[0]["changed_articles"] == ["第二十九条"]

    dsl_29 = affected_rules(["第二十九条"], "DSL")
    assert _rule_ids(dsl_29) == ["CN-DSL-29-001"]
    assert dsl_29[0]["law_code"] == "DSL"
    assert dsl_29[0]["law"] == "中华人民共和国数据安全法"
    assert dsl_29[0]["article"] == "第二十九条"
    assert dsl_29[0]["changed_articles"] == ["第二十九条"]

    pipl_24 = affected_rules(["第二十四条"], "PIPL")
    assert _rule_ids(pipl_24) == [
        "CN-PIPL-24-001",
        "CN-PIPL-24-002",
        "CN-PIPL-24-003",
        "CN-PIPL-24-004",
    ]
    assert {entry["law_code"] for entry in pipl_24} == {"PIPL"}
    # 每条命中结果都能展开看到法规、条号与规则名称
    assert all(entry["name"] and entry["article"] == "第二十四条" for entry in pipl_24)
    assert all(entry["changed_articles"] == ["第二十四条"] for entry in pipl_24)
    assert all(
        entry["matched_references"]
        == [
            {
                "law_code": "PIPL",
                "law": "中华人民共和国个人信息保护法",
                "article": "第二十四条",
                "changed_articles": ["第二十四条"],
            }
        ]
        for entry in pipl_24
    )


def test_same_article_number_is_scoped_to_each_law():
    assert _rule_ids(affected_rules(["第二十四条"], "CSL")) == ["CN-CSL-24-001"]
    assert _rule_ids(affected_rules(["第二十四条"], "NDSR")) == ["CN-NDSR-24-001"]
    # DSL 没有引用第二十四条的规则：已核对无关联，不能把 CSL/NDSR 的同条号规则带进来
    assert affected_rules(["第二十四条"], "DSL") == []
    assert affected_rules_report(["第二十四条"], "DSL")["status"] == RULE_IMPACT_NO_MATCH
    # 法规代码大小写与首尾空白归一
    assert _rule_ids(affected_rules(["第二十四条"], " ndsr ")) == ["CN-NDSR-24-001"]
    assert _rule_ids(affected_rules(["第二十九条"], "dsl")) == ["CN-DSL-29-001"]


def test_affected_rules_respects_article_ranges_within_same_law():
    assert _rule_ids(affected_rules(["第四十四条"], "PIPL")) == ["CN-PIPL-44-001"]
    assert _rule_ids(affected_rules(["第四十五条"], "PIPL")) == [
        "CN-PIPL-44-001",
        "CN-PIPL-45-001",
    ]
    assert _rule_ids(affected_rules(["第四十六条"], "PIPL")) == ["CN-PIPL-44-001"]
    assert _rule_ids(affected_rules(["第四十七条"], "PIPL")) == ["CN-PIPL-44-001"]
    assert _rule_ids(affected_rules(["第四十八条"], "PIPL")) == ["CN-PIPL-48-001"]
    # 范围规则属于 PIPL，不能带到 DSL 的同条号上
    assert affected_rules(["第四十五条"], "DSL") == []
    assert affected_rules_report(["第四十五条"], "DSL")["status"] == RULE_IMPACT_NO_MATCH


def test_affected_rules_does_not_mix_suffixed_articles():
    """「第X条之一」与基本条是不同条文，规则关联不能混匹配（CR-20261230-023）。"""
    assert affected_rules(["第二十九条之一"], "PIPL") == []
    assert (
        affected_rules_report(["第二十九条之一"], "PIPL")["status"]
        == RULE_IMPACT_NO_MATCH
    )
    removed = affected_rules_report(
        ["第二十九条之一"], "PIPL", removed_nos=["第二十九条之一"]
    )
    assert removed["removed_rules"] == []
    assert removed["removed_status"] == RULE_IMPACT_NO_MATCH
    # 基本条变更仍正常命中，不因新增后缀解析而漏报
    assert _rule_ids(affected_rules(["第二十九条"], "PIPL")) == ["CN-PIPL-29-001"]


def test_returns_every_rule_on_same_article():
    assert _rule_ids(affected_rules(["第十七条"], "PIPL")) == [
        "CN-PIPL-17-001",
        "CN-PIPL-17-002",
        "CN-PIPL-17-003",
        "CN-PIPL-17-004",
    ]
    assert _rule_ids(affected_rules(["第二十三条"], "PIPL")) == [
        "CN-PIPL-23-001",
        "CN-PIPL-23-002",
    ]
    assert _rule_ids(affected_rules(["第三十一条"], "PIPL")) == [
        "CN-PIPL-31-001",
        "CN-PIPL-31-002",
    ]


def test_affected_rules_report_distinguishes_checked_no_rules_from_unmapped_law():
    matched = affected_rules_report(["第二十九条"], "PIPL")
    assert matched["law_code"] == "PIPL"
    assert matched["mapped"] is True
    assert matched["status"] == RULE_IMPACT_MATCHED
    assert _rule_ids(matched["rules"]) == ["CN-PIPL-29-001"]
    assert matched["removed_rules"] == []
    assert matched["removed_status"] == RULE_IMPACT_NO_MATCH
    assert matched["unresolved_rules"] == []

    checked = affected_rules_report(["第九十九条"], "PIPL")
    assert checked["mapped"] is True
    assert checked["status"] == RULE_IMPACT_NO_MATCH
    assert checked["rules"] == []

    checked_dsl = affected_rules_report(["第二十四条"], "DSL")
    assert checked_dsl["mapped"] is True
    assert checked_dsl["status"] == RULE_IMPACT_NO_MATCH
    assert checked_dsl["rules"] == []

    unmapped = affected_rules_report(["第二十九条"], "UNKNOWNLAW")
    assert unmapped["law_code"] == "UNKNOWNLAW"
    assert unmapped["mapped"] is False
    assert unmapped["status"] == RULE_IMPACT_UNMAPPED
    assert unmapped["rules"] == []
    assert unmapped["removed_status"] == RULE_IMPACT_UNMAPPED
    assert unmapped["removed_rules"] == []
    # 旧调用方仍拿到空列表，但新报告不再把未知法规伪装成「已核对零影响」
    assert affected_rules(["第二十九条"], "UNKNOWNLAW") == []
    assert affected_rules(["第九十九条"], "PIPL") == []
    assert affected_rules_report(["第二十九条"], "")["status"] == RULE_IMPACT_UNMAPPED


def test_affected_rules_empty_changes_and_unparseable_numbers():
    assert affected_rules([]) == []
    assert affected_rules([], "DSL") == []
    report = affected_rules_report([], "PIPL")
    assert report["mapped"] is True
    assert report["status"] == RULE_IMPACT_NO_MATCH
    assert report["rules"] == []
    assert report["removed_rules"] == []
    assert report["removed_status"] == RULE_IMPACT_NO_MATCH
    # 无可解析条号：已映射法规是「已核对无规则」；未知法规仍如实标记未映射
    assert affected_rules(["附件一"], "PIPL") == []
    assert affected_rules_report(["附件一"], "PIPL")["status"] == RULE_IMPACT_NO_MATCH
    assert affected_rules_report([], "UNKNOWNLAW")["status"] == RULE_IMPACT_UNMAPPED


def test_report_derives_removed_rules_from_same_match():
    report = affected_rules_report(
        ["第二十四条", "第二十九条"],
        "PIPL",
        removed_nos=["第二十九条"],
    )
    assert _rule_ids(report["rules"]) == [
        "CN-PIPL-29-001",
        "CN-PIPL-24-001",
        "CN-PIPL-24-002",
        "CN-PIPL-24-003",
        "CN-PIPL-24-004",
    ]
    assert report["status"] == RULE_IMPACT_MATCHED
    assert _rule_ids(report["removed_rules"]) == ["CN-PIPL-29-001"]
    assert report["removed_status"] == RULE_IMPACT_MATCHED
    assert report["removed_rules"][0]["changed_articles"] == ["第二十九条"]
    by_id = {entry["rule_id"]: entry for entry in report["rules"]}
    assert report["removed_rules"][0] == by_id["CN-PIPL-29-001"]

    # 删除的条号没有命中、但其他变更条号命中：删除提示仍是「已核对无关联规则」
    report = affected_rules_report(
        ["第二十四条", "第九十九条"], "PIPL", removed_nos=["第九十九条"]
    )
    assert report["status"] == RULE_IMPACT_MATCHED
    assert report["removed_rules"] == []
    assert report["removed_status"] == RULE_IMPACT_NO_MATCH

    unmapped = affected_rules_report(
        ["第二十九条"], "UNKNOWNLAW", removed_nos=["第二十九条"]
    )
    assert unmapped["removed_rules"] == []
    assert unmapped["removed_status"] == RULE_IMPACT_UNMAPPED


def test_builtin_rules_declare_explicit_law_codes():
    from idca.rules.engine import load_rules

    _, rules = load_rules()
    assert len(rules) >= 45
    assert {rule.law_code for rule in rules} == {"PIPL", "DSL", "CSL", "NDSR"}
    for rule in rules:
        assert rule.law_code, rule.id
        # 展示名称与显式代码一致；匹配以代码为准，名称只用于展示与旧规则反查
        assert law_code_from_name(rule.law) == rule.law_code, rule.id
    assert affected_rules_report(["第二十四条"], "PIPL")["unresolved_rules"] == []


def test_multi_law_rule_matches_each_law_separately(monkeypatch):
    multi = _test_rule(
        "CN-MULTI-24-001",
        law="中华人民共和国个人信息保护法、中华人民共和国数据安全法",
        article="第二十四条",
        references=[
            {"law_code": "PIPL", "article": "第二十四条"},
            {"law_code": "DSL", "article": "第二十四条"},
            {"law_code": "DSL", "article": "第二十七条"},
        ],
    )
    dsl_only = _test_rule(
        "CN-DSL-24-001",
        law="中华人民共和国数据安全法",
        article="第二十四条",
        law_code="DSL",
    )
    # 展示字段是 PIPL 第二十四条，但显式 references 只引 DSL 第二十七条：
    # 显式引用优先，不得按展示字段串到 PIPL
    display_only = _test_rule(
        "CN-DISPLAY-24-001",
        law="中华人民共和国个人信息保护法",
        article="第二十四条",
        references=[{"law_code": "DSL", "article": "第二十七条"}],
    )
    _use_rules(monkeypatch, [multi, dsl_only, display_only])

    pipl = affected_rules_report(["第二十四条"], "PIPL")
    assert _rule_ids(pipl["rules"]) == ["CN-MULTI-24-001"]
    assert pipl["rules"][0]["law_code"] == "PIPL"
    assert pipl["rules"][0]["matched_references"] == [
        {
            "law_code": "PIPL",
            "law": "中华人民共和国个人信息保护法",
            "article": "第二十四条",
            "changed_articles": ["第二十四条"],
        }
    ]

    dsl = affected_rules_report(["第二十四条"], "DSL")
    assert _rule_ids(dsl["rules"]) == ["CN-MULTI-24-001", "CN-DSL-24-001"]
    assert dsl["rules"][0]["law_code"] == "DSL"
    # 同一条规则在 DSL 下只展开 DSL 的引用，PIPL 的引用不串入
    assert dsl["rules"][0]["matched_references"] == [
        {
            "law_code": "DSL",
            "law": "中华人民共和国数据安全法",
            "article": "第二十四条",
            "changed_articles": ["第二十四条"],
        }
    ]

    dsl_27 = affected_rules_report(["第二十七条"], "DSL")
    assert _rule_ids(dsl_27["rules"]) == ["CN-MULTI-24-001", "CN-DISPLAY-24-001"]
    assert dsl_27["rules"][0]["changed_articles"] == ["第二十七条"]

    csl = affected_rules_report(["第二十四条"], "CSL")
    assert csl["status"] == RULE_IMPACT_NO_MATCH
    assert csl["rules"] == []
    assert "CN-DISPLAY-24-001" not in _rule_ids(affected_rules(["第二十四条"], "PIPL"))


def test_legacy_name_fallback_and_unresolved_references_are_listed(monkeypatch):
    legacy_pipl = _test_rule("CN-LEGACY-29-001", article="第二十九条")
    legacy_dsl = _test_rule(
        "CN-LEGACY-DSL-29-001",
        law="《中华人民共和国数据安全法》",
        article="第二十九条",
    )
    legacy_ndsr = _test_rule(
        "CN-LEGACY-NDSR-24-001",
        law="网络数据安全管理条例",
        article="第二十四条",
    )
    unknown = _test_rule(
        "CN-UNKNOWN-1-001",
        law="中华人民共和国某未知法",
        article="第一条",
    )
    # 显式 law_code 优先于展示名称
    code_wins = _test_rule(
        "CN-CODEWINS-29-001",
        law="中华人民共和国数据安全法",
        article="第二十九条",
        law_code="PIPL",
    )
    # 引用项没写 law_code 时按该项的法规主体名称反查
    ref_by_name = _test_rule(
        "CN-REF-BY-NAME-30-001",
        article="第三十条",
        references=[{"law": "中华人民共和国数据安全法", "article": "第三十条"}],
    )
    _use_rules(
        monkeypatch,
        [legacy_pipl, legacy_dsl, legacy_ndsr, unknown, code_wins, ref_by_name],
    )

    assert _rule_ids(affected_rules(["第二十九条"], "PIPL")) == [
        "CN-LEGACY-29-001",
        "CN-CODEWINS-29-001",
    ]
    assert _rule_ids(affected_rules(["第二十九条"], "DSL")) == ["CN-LEGACY-DSL-29-001"]
    assert _rule_ids(affected_rules(["第二十四条"], "NDSR")) == [
        "CN-LEGACY-NDSR-24-001"
    ]
    assert _rule_ids(affected_rules(["第三十条"], "DSL")) == ["CN-REF-BY-NAME-30-001"]

    # 未知法的规则不得归到任何已知法规，并列入待核对清单
    pipl_report = affected_rules_report(["第一条", "第二十九条"], "PIPL")
    assert "CN-UNKNOWN-1-001" not in _rule_ids(pipl_report["rules"])
    assert [item["rule_id"] for item in pipl_report["unresolved_rules"]] == [
        "CN-UNKNOWN-1-001"
    ]
    unresolved = pipl_report["unresolved_rules"][0]
    assert unresolved["name"] == "测试规则 CN-UNKNOWN-1-001"
    assert unresolved["article"] == "第一条"
    assert unresolved["unresolved_references"] == [
        {
            "law_code": "",
            "law": "中华人民共和国某未知法",
            "article": "第一条",
        }
    ]
    # 只有未知引用时无法建立映射，不能返回「已核对无关联规则」
    unknown_report = affected_rules_report(["第一条"], "某未知法")
    assert unknown_report["mapped"] is False
    assert unknown_report["status"] == RULE_IMPACT_UNMAPPED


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
    # API 必须透出核对状态，不能把未建立映射的法规显示成「影响规则：无」
    assert data["diff"]["affected_rules_status"] == RULE_IMPACT_UNMAPPED
    assert data["affected_rules"] == []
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


def test_removed_rule_refs_are_scoped_by_law():
    # 同条号在不同法规下各归各的规则
    diff = {"removed": [{"article_no": "第二十九条"}]}
    assert _rule_ids(removed_rule_refs(diff, "PIPL")) == ["CN-PIPL-29-001"]
    assert _rule_ids(removed_rule_refs(diff, "DSL")) == ["CN-DSL-29-001"]

    # DSL 第二十四条没有规则，同条号的 NDSR 规则不得串入
    dsl_24 = {"removed": [{"article_no": "第二十四条"}]}
    assert removed_rule_refs(dsl_24, "DSL") == []
    assert _rule_ids(removed_rule_refs(dsl_24, "NDSR")) == ["CN-NDSR-24-001"]
    assert _rule_ids(removed_rule_refs(dsl_24, "PIPL")) == [
        "CN-PIPL-24-001",
        "CN-PIPL-24-002",
        "CN-PIPL-24-003",
        "CN-PIPL-24-004",
    ]

    # 未知法规旧接口仍回空列表，但报告标记未映射；无删除条文时为空
    assert removed_rule_refs(diff, "TESTLAW") == []
    assert affected_rules_report(["第二十九条"], "TESTLAW")["status"] == RULE_IMPACT_UNMAPPED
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
    assert rule_ids == {"CN-PIPL-44-001", "CN-PIPL-45-001"}
    assert {item["rule_id"] for item in preview["affected_rules"]} == rule_ids
    # 删除提示与更新预览来自同一次核对结果
    assert preview["diff"]["removed_references"] == preview["affected_rules"]
    assert preview["affected_rules_status"] == RULE_IMPACT_MATCHED
    assert preview["diff"]["affected_rules_status"] == RULE_IMPACT_MATCHED
    assert preview["diff"]["removed_references_status"] == RULE_IMPACT_MATCHED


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
        # 删除「第四十五条之一」不应命中引用基本条「第四十五条」的记录（CR-20261230-023）
        suffix_check = await qa_reference_check(
            session, TENANT_A, "PIPL", ["第四十五条之一"]
        )
        assert suffix_check["qa_records"] == 0
        assert suffix_check["article_nos"] == []

        # 引用后缀条的记录：删除同一后缀条能命中，删除基本条不命中
        record_suffix = await save_record(
            session,
            tenant_id=TENANT_A,
            created_by="reviewer@idca.local",
            question="增补条文如何适用",
            law_code="PIPL",
            result={"status": "answered", "basis": [{"article_no": "第四十五条之一"}]},
        )
        try:
            suffix_hit = await qa_reference_check(
                session, TENANT_A, "PIPL", ["第四十五条之一"]
            )
            assert suffix_hit["qa_records"] == 1
            assert suffix_hit["article_nos"] == ["第四十五条之一"]
            base_check = await qa_reference_check(session, TENANT_A, "PIPL", ["第四十五条"])
            assert "第四十五条之一" not in base_check["article_nos"]
        finally:
            await session.delete(record_suffix)
            await session.commit()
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


async def test_preview_and_apply_share_law_scoped_rules_for_delete_renumber_and_rewrite(
    session,
):
    from sqlalchemy import delete, select

    from idca.platform.models import LawCorpusUpdate

    snapshot = await _snapshot_law(session, "PIPL")
    update_id = ""
    try:
        await import_corpus(
            session,
            _corpus(
                "PIPL",
                "test-rules-1",
                [
                    ("第二十四条", "自动化决策", "第二十四条原文。"),
                    ("第二十九条", "敏感信息", "第二十九条原文。"),
                ],
            ),
        )
        # 改号（第二十九条 → 第三十一条，原文随条号迁移）+ 内容改写（第二十四条）
        incoming = _corpus(
            "PIPL",
            "test-rules-2",
            [
                ("第二十四条", "自动化决策", "第二十四条修订后的内容。"),
                ("第三十一条", "敏感信息", "第二十九条原文。"),
            ],
        )
        preview = await preview_update(session, incoming)
        assert preview["changed"] is True
        assert [item["article_no"] for item in preview["diff"]["added"]] == ["第三十一条"]
        assert [item["article_no"] for item in preview["diff"]["updated"]] == ["第二十四条"]
        assert [item["article_no"] for item in preview["diff"]["removed"]] == ["第二十九条"]
        assert "content" in preview["diff"]["updated"][0]["fields"]

        affected = {item["rule_id"]: item for item in preview["affected_rules"]}
        assert set(affected) == {
            "CN-PIPL-24-001",
            "CN-PIPL-24-002",
            "CN-PIPL-24-003",
            "CN-PIPL-24-004",
            "CN-PIPL-29-001",
            "CN-PIPL-31-001",
            "CN-PIPL-31-002",
        }
        assert {item["law_code"] for item in affected.values()} == {"PIPL"}
        assert affected["CN-PIPL-24-001"]["changed_articles"] == ["第二十四条"]
        assert affected["CN-PIPL-29-001"]["changed_articles"] == ["第二十九条"]
        assert affected["CN-PIPL-31-001"]["changed_articles"] == ["第三十一条"]
        assert preview["affected_rules_status"] == RULE_IMPACT_MATCHED
        assert preview["diff"]["affected_rules_status"] == RULE_IMPACT_MATCHED
        assert preview["unresolved_rules"] == []

        # 删除提示仅包含被删除的旧条号，且与整体命中结果一致
        assert _rule_ids(preview["diff"]["removed_references"]) == ["CN-PIPL-29-001"]
        assert preview["diff"]["removed_references"][0]["changed_articles"] == ["第二十九条"]
        assert preview["diff"]["removed_references"][0] == affected["CN-PIPL-29-001"]
        assert preview["diff"]["removed_references_status"] == RULE_IMPACT_MATCHED

        item = await create_update(session, incoming, note="改号与改写")
        update_id = item.id
        assert item.affected_rules == preview["affected_rules"]
        assert item.diff["removed_references"] == preview["diff"]["removed_references"]
        assert item.diff["affected_rules_status"] == RULE_IMPACT_MATCHED
        assert item.diff["removed_references_status"] == RULE_IMPACT_MATCHED

        index = await apply_update(session, item)
        assert index["added"] == 1
        assert index["updated"] == 1
        assert index["removed"] == 1
        # 应用时按最新库状态重算，仍与预览同一口径
        assert item.affected_rules == preview["affected_rules"]
        assert item.diff["removed_references"] == preview["diff"]["removed_references"]
        assert item.diff["affected_rules_status"] == RULE_IMPACT_MATCHED
        assert item.diff["removed_references_status"] == RULE_IMPACT_MATCHED
        rows = {
            row.article_no
            for row in await session.scalars(
                select(LawArticle).where(LawArticle.law_code == "PIPL")
            )
        }
        assert rows == {"第二十四条", "第三十一条"}
    finally:
        if update_id:
            await session.execute(
                delete(LawCorpusUpdate).where(LawCorpusUpdate.id == update_id)
            )
            await session.commit()
        await _restore_law(session, "PIPL", snapshot)


async def test_preview_empty_deletion_and_no_rule_rewrite_for_dsl_are_law_scoped(session):
    from sqlalchemy import delete

    from idca.platform.models import LawCorpusUpdate

    snapshot = await _snapshot_law(session, "DSL")
    update_id = ""
    try:
        baseline = _corpus(
            "DSL",
            "test-dsl-1",
            [
                ("第二十四条", "自动化决策", "第二十四条原文。"),
                ("第二十九条", "事件处置", "第二十九条原文。"),
                ("第三十条", "风险评估", "第三十条原文。"),
            ],
        )
        await import_corpus(session, baseline)

        # 空变更：只有语料版本变化，条文无差异
        unchanged = _corpus(
            "DSL",
            "test-dsl-2",
            [
                ("第二十四条", "自动化决策", "第二十四条原文。"),
                ("第二十九条", "事件处置", "第二十九条原文。"),
                ("第三十条", "风险评估", "第三十条原文。"),
            ],
        )
        preview = await preview_update(session, unchanged)
        assert preview["changed"] is False
        assert preview["affected_rules"] == []
        assert preview["affected_rules_status"] == RULE_IMPACT_NO_MATCH
        assert preview["diff"]["affected_rules_status"] == RULE_IMPACT_NO_MATCH
        assert preview["diff"]["removed_references"] == []
        assert preview["diff"]["removed_references_status"] == RULE_IMPACT_NO_MATCH

        # 内容改写发生在 DSL 未引用的条号：已核对无关联规则，而非未映射
        rewritten = _corpus(
            "DSL",
            "test-dsl-3",
            [
                ("第二十四条", "自动化决策", "第二十四条修订后的内容。"),
                ("第二十九条", "事件处置", "第二十九条原文。"),
                ("第三十条", "风险评估", "第三十条原文。"),
            ],
        )
        preview = await preview_update(session, rewritten)
        assert preview["changed"] is True
        assert [item["article_no"] for item in preview["diff"]["updated"]] == ["第二十四条"]
        assert preview["affected_rules"] == []
        assert preview["affected_rules_status"] == RULE_IMPACT_NO_MATCH
        assert preview["diff"]["affected_rules_status"] == RULE_IMPACT_NO_MATCH
        assert preview["diff"]["removed_references"] == []
        assert preview["diff"]["removed_references_status"] == RULE_IMPACT_NO_MATCH

        # 删除 DSL 第二十九条：只命中 DSL 规则，不串到 PIPL 的同条号规则
        deleted = _corpus(
            "DSL",
            "test-dsl-4",
            [
                ("第二十四条", "自动化决策", "第二十四条原文。"),
                ("第三十条", "风险评估", "第三十条原文。"),
            ],
        )
        preview = await preview_update(session, deleted)
        assert [item["article_no"] for item in preview["diff"]["removed"]] == ["第二十九条"]
        assert _rule_ids(preview["affected_rules"]) == ["CN-DSL-29-001"]
        assert preview["affected_rules"][0]["law_code"] == "DSL"
        assert _rule_ids(preview["diff"]["removed_references"]) == ["CN-DSL-29-001"]
        assert preview["diff"]["removed_references"][0] == preview["affected_rules"][0]
        assert preview["affected_rules_status"] == RULE_IMPACT_MATCHED
        assert preview["diff"]["affected_rules_status"] == RULE_IMPACT_MATCHED
        assert preview["diff"]["removed_references_status"] == RULE_IMPACT_MATCHED

        item = await create_update(session, deleted)
        update_id = item.id
        assert _rule_ids(item.affected_rules) == ["CN-DSL-29-001"]
        assert item.diff["affected_rules_status"] == RULE_IMPACT_MATCHED
        assert item.diff["removed_references_status"] == RULE_IMPACT_MATCHED
    finally:
        if update_id:
            await session.execute(
                delete(LawCorpusUpdate).where(LawCorpusUpdate.id == update_id)
            )
            await session.commit()
        await _restore_law(session, "DSL", snapshot)


async def test_preview_and_create_mark_unmapped_law_instead_of_zero_impact(session):
    from sqlalchemy import delete

    from idca.platform.models import LawCorpusUpdate

    await import_corpus(
        session, _corpus("TESTUNMAPPED", "v1", [("第一条", "甲", "原文。")])
    )
    update_id = ""
    try:
        changed = _corpus("TESTUNMAPPED", "v2", [("第一条", "甲", "修订。")])
        preview = await preview_update(session, changed)
        assert preview["changed"] is True
        assert preview["affected_rules"] == []
        assert preview["affected_rules_status"] == RULE_IMPACT_UNMAPPED
        assert preview["diff"]["affected_rules_status"] == RULE_IMPACT_UNMAPPED
        assert preview["diff"]["removed_references"] == []
        assert preview["diff"]["removed_references_status"] == RULE_IMPACT_UNMAPPED

        item = await create_update(session, changed)
        update_id = item.id
        # 命中列表保持旧结构（空数组），状态随 diff 持久化，调用方可区分未映射
        assert item.affected_rules == []
        assert item.diff["affected_rules_status"] == RULE_IMPACT_UNMAPPED
        assert item.diff["removed_references_status"] == RULE_IMPACT_UNMAPPED
    finally:
        if update_id:
            await session.execute(
                delete(LawCorpusUpdate).where(LawCorpusUpdate.id == update_id)
            )
        await session.execute(
            delete(LawArticle).where(LawArticle.law_code == "TESTUNMAPPED")
        )
        await session.commit()


async def test_impact_notices_share_changed_articles_and_rule_scope_with_update(session):
    """跨一致性：更新单影响规则与影响清单/提示使用同一条号解析与变更集合。

    - 影响规则（规则库口径）核对「变化 + 删除 + 新增」条文；影响清单/提示
      （历史审查口径）只看「变化 + 删除」，新增条文不命中历史快照；
    - 用影响清单的 changed_articles 重算 affected_rules_report，结果应是更新单
      影响规则中「变化 + 删除」命中的子集且逐条 changed_articles 一致；
    - 提示的规则摘要只来自精确命中的审查结论，与更新单「影响规则」数量不一一对应。
    """
    import uuid

    from sqlalchemy import delete, select

    from idca.domains.law.impact import build_impact
    from idca.domains.law.impact_notices import generate_notices
    from idca.platform.models import (
        Finding,
        LawCorpusUpdate,
        LawImpactNotice,
        Review,
    )

    snapshot = await _snapshot_law(session, "PIPL")
    update_id = ""
    review_id = ""
    try:
        await import_corpus(
            session,
            _corpus(
                "PIPL",
                "test-consistency-1",
                [
                    ("第二十四条", "自动化决策", "第二十四条原文。"),
                    ("第二十九条", "敏感信息", "第二十九条原文。"),
                    ("第四十五条", "查阅复制", "第四十五条原文。"),
                ],
            ),
        )
        incoming = _corpus(
            "PIPL",
            "test-consistency-2",
            [
                ("第二十四条", "自动化决策", "第二十四条修订后的内容。"),
                ("第三十一条", "新增条文", "第三十一条新增原文。"),
                ("第四十五条", "查阅复制", "第四十五条原文。"),
            ],
        )
        preview = await preview_update(session, incoming)
        assert preview["changed"] is True
        assert [i["article_no"] for i in preview["diff"]["updated"]] == ["第二十四条"]
        assert [i["article_no"] for i in preview["diff"]["removed"]] == ["第二十九条"]
        assert [i["article_no"] for i in preview["diff"]["added"]] == ["第三十一条"]

        item = await create_update(session, incoming, note="口径一致性")
        update_id = item.id
        assert item.affected_rules == preview["affected_rules"]

        # 规则库口径：变化（第二十四条）、删除（第二十九条）与新增（第三十一条）均参与核对
        stored_rules = {entry["rule_id"]: entry for entry in item.affected_rules}
        assert "CN-PIPL-24-001" in stored_rules
        assert "CN-PIPL-29-001" in stored_rules
        assert "CN-PIPL-31-001" in stored_rules
        assert stored_rules["CN-PIPL-31-001"]["changed_articles"] == ["第三十一条"]

        review = Review(
            tenant_id=TENANT_A,
            document_id=f"doc-{uuid.uuid4().hex[:12]}",
            document_filename="口径一致性.txt",
            status="completed",
            rule_set_version="2026.12.30",
            findings_count=0,
        )
        session.add(review)
        await session.flush()
        review_id = review.id

        def snapshot_of(article_no: str) -> dict:
            return {
                "schema": "idca-review-citation-v1",
                "captured_at": "2026-12-20T08:00:00+00:00",
                "law": {
                    "law_code": "PIPL",
                    "law_name": "中华人民共和国个人信息保护法",
                    "article_no": article_no,
                    "article_text": "审查时条文",
                },
            }

        # 精确命中变化条文（第二十四条）与只引用新增条文（第三十一条）的结论
        finding_updated = Finding(
            tenant_id=TENANT_A,
            review_id=review.id,
            rule_id="CN-PIPL-24-001",
            rule_name="自动化决策告知规则",
            category="测试",
            severity="high",
            law="中华人民共和国个人信息保护法",
            article="第二十四条",
            law_code="PIPL",
            citation_snapshot=snapshot_of("第二十四条"),
            source="rule",
            confidence=0.99,
            suggestion="整改",
            status="pending",
        )
        finding_added = Finding(
            tenant_id=TENANT_A,
            review_id=review.id,
            rule_id="CN-PIPL-31-001",
            rule_name="新增条文规则",
            category="测试",
            severity="high",
            law="中华人民共和国个人信息保护法",
            article="第三十一条",
            law_code="PIPL",
            citation_snapshot=snapshot_of("第三十一条"),
            source="rule",
            confidence=0.99,
            suggestion="整改",
            status="pending",
        )
        session.add_all([finding_updated, finding_added])
        await session.commit()
        finding_updated_id = finding_updated.id

        impact = await build_impact(session, item, TENANT_A)
        impact_changed = impact["summary"]["changed_articles"]
        # 影响清单/提示口径：仅变化 + 删除（updated → removed 顺序），不含新增
        assert impact_changed == ["第二十四条", "第二十九条"]
        exact_ids = [
            f["finding_id"]
            for r in impact["reviews"]
            for f in r["matched_findings"]
        ]
        assert exact_ids == [finding_updated_id]
        assert impact["summary"]["affected_finding_count"] == 1

        # 用影响清单的变更条号重算规则映射：等于更新单影响规则中「变化+删除」命中的子集
        rule_scope = affected_rules_report(impact_changed, "PIPL")
        rule_scope_by_id = {entry["rule_id"]: entry for entry in rule_scope["rules"]}
        assert set(rule_scope_by_id) == {
            "CN-PIPL-24-001",
            "CN-PIPL-24-002",
            "CN-PIPL-24-003",
            "CN-PIPL-24-004",
            "CN-PIPL-29-001",
        }
        assert set(rule_scope_by_id) <= set(stored_rules)
        for rule_id, entry in rule_scope_by_id.items():
            assert entry["changed_articles"] == stored_rules[rule_id]["changed_articles"]
        # 仅由新增条文命中的规则不会出现在影响清单的规则范围里
        assert "CN-PIPL-31-001" not in rule_scope_by_id
        # 删除条文提示与规则清单同一结果
        assert _rule_ids(item.diff["removed_references"]) == ["CN-PIPL-29-001"]

        # 生成复查提示：仅精确命中（第二十四条）的审查生成提示，新增条文结论不生成
        result = await generate_notices(
            session, item, tenant_id=TENANT_A, actor_email="reviewer@idca.local"
        )
        assert result["created"] == 1
        notices = list(
            await session.scalars(
                select(LawImpactNotice).where(
                    LawImpactNotice.update_id == update_id,
                    LawImpactNotice.tenant_id == TENANT_A,
                )
            )
        )
        assert [notice.review_id for notice in notices] == [review.id]
        notice = notices[0]
        # 提示规则摘要只来自精确命中结论，不是更新单全部影响规则
        assert notice.finding_ids == [finding_updated_id]
        assert len(notice.rule_summaries) == 1
        assert notice.rule_summaries[0]["rule_id"] == "CN-PIPL-24-001"
        assert len(stored_rules) > len(notice.rule_summaries)
    finally:
        if update_id:
            await session.execute(
                delete(LawImpactNotice).where(LawImpactNotice.update_id == update_id)
            )
            await session.execute(
                delete(LawCorpusUpdate).where(LawCorpusUpdate.id == update_id)
            )
        if review_id:
            await session.execute(delete(Finding).where(Finding.review_id == review_id))
            await session.execute(delete(Review).where(Review.id == review_id))
        await session.commit()
        await _restore_law(session, "PIPL", snapshot)
