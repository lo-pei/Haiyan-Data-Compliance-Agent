import pytest
import pytest_asyncio
from conftest import TENANT_A, auth_header

from idca.domains.auth.service import AuthService
from idca.domains.law.service import (
    builtin_corpus_files,
    ensure_builtin_corpus,
    import_corpus,
    list_laws,
    retrieve_for_question,
    search_articles,
)
from idca.platform.models import LawArticle

LAW_PATH = "/api/v1/law/articles"


@pytest_asyncio.fixture(autouse=True)
async def _schema_ready():
    """服务层用例不经过 client fixture，这里保证表已建好（create_all 幂等）。"""
    from idca.platform.db import init_db

    await init_db()


def _corpus(code: str, articles: list[tuple[str, str, str]]) -> dict:
    return {
        "law_code": code,
        "law_name": f"测试法（{code}）",
        "effective_date": "2026-01-01",
        "source_url": "https://example.gov.cn/law",
        "corpus_version": "2026.12.1",
        "articles": [
            {"article_no": no, "topic": topic, "text": text} for no, topic, text in articles
        ],
    }


async def test_builtin_corpus_is_well_formed():
    """内置语料齐全：三部法规（个保法 74 / 数安法 55 / 网安法 81），编号与字段完整。"""
    from idca.domains.law.service import load_corpus_file

    expected = {"PIPL": (74, "第七十四条"), "DSL": (55, "第五十五条"), "CSL": (81, "第八十一条")}
    payloads = {}
    for path in builtin_corpus_files():
        payload = load_corpus_file(path)
        payloads[payload["law_code"]] = payload
    assert set(payloads) == set(expected)

    for code, (count, last_no) in expected.items():
        payload = payloads[code]
        assert payload["corpus_version"]
        assert payload["source_url"].startswith(("https://", "http://"))
        numbers = [item["article_no"] for item in payload["articles"]]
        assert len(numbers) == count
        assert numbers[0] == "第一条"
        assert numbers[-1] == last_no
        assert len(numbers) == len(set(numbers))
        assert all(item["text"].strip() and item["topic"].strip() for item in payload["articles"])

    pipl_numbers = {item["article_no"] for item in payloads["PIPL"]["articles"]}
    assert {"第四十四条", "第四十五条", "第二十九条", "第五十七条"} <= pipl_numbers
    # 修正后的网安法含 2025 年新增条文：第三条（党的领导）与第二十条（人工智能）
    csl_topics = {item["article_no"]: item["topic"] for item in payloads["CSL"]["articles"]}
    assert "党的领导" in csl_topics["第三条"]
    assert "人工智能" in csl_topics["第二十条"]


async def test_import_corpus_is_idempotent(session):
    payload = _corpus(
        "TESTIDEM",
        [
            ("第一条", "目的与适用范围", "为了规范个人信息处理活动，制定本法。"),
            ("第二条", "处理原则", "处理个人信息应当遵循合法、正当、必要原则。"),
        ],
    )
    first = await import_corpus(session, payload)
    assert first == {"inserted": 2, "updated": 0, "unchanged": 0}

    second = await import_corpus(session, payload)
    assert second == {"inserted": 0, "updated": 0, "unchanged": 2}

    payload["articles"][1]["text"] = "处理个人信息应当遵循合法、正当、必要和诚信原则。"
    third = await import_corpus(session, payload)
    assert third == {"inserted": 0, "updated": 1, "unchanged": 1}


async def test_import_corpus_dry_run_does_not_write(session):
    from sqlalchemy import select

    payload = _corpus("TESTDRY", [("第一条", "试运行", "不应落库的条文。")])
    counts = await import_corpus(session, payload, dry_run=True)
    assert counts == {"inserted": 1, "updated": 0, "unchanged": 0}
    assert await session.scalar(select(LawArticle).where(LawArticle.law_code == "TESTDRY")) is None


async def test_import_rejects_duplicate_article_no(session):
    payload = _corpus(
        "TESTDUP",
        [("第一条", "甲", "条文甲。"), ("第一条", "乙", "条文乙。")],
    )
    with pytest.raises(ValueError, match="条文号重复"):
        await import_corpus(session, payload)


async def test_search_scores_article_no_and_topic(session):
    await import_corpus(
        session,
        _corpus(
            "TESTRANK",
            [
                ("第十条", "一般规定", "处理个人信息应当遵循公开透明原则。"),
                ("第二十条", "敏感个人信息", "敏感个人信息包括医疗健康、金融账户等信息。"),
                ("第三十条", "敏感信息单独同意", "处理敏感个人信息应当取得单独同意。"),
            ],
        ),
    )
    rows, total = await search_articles(session, q="敏感个人信息", law_code="TESTRANK")
    assert total == 2
    # 要点与正文双命中排在前；只正文命中的排后
    assert [item.article_no for item in rows] == ["第二十条", "第三十条"]

    rows, total = await search_articles(session, q="单独同意", law_code="TESTRANK")
    assert total == 1
    assert rows[0].article_no == "第三十条"

    rows, total = await search_articles(session, article_no="第二十条", law_code="TESTRANK")
    assert total == 1
    assert rows[0].topic == "敏感个人信息"


async def test_search_returns_all_sorted_without_query(session):
    await import_corpus(
        session,
        _corpus("TESTSORT", [("第二条", "乙", "条文乙。"), ("第一条", "甲", "条文甲。")]),
    )
    rows, total = await search_articles(session, law_code="TESTSORT")
    assert total == 2
    assert [item.article_no for item in rows] == ["第一条", "第二条"]


async def test_retrieve_weights_rare_terms_over_generic(session):
    """问句召回：高频词「个人信息」不能压过稀有的「查阅」，否则会召不回权利条款。"""
    await import_corpus(
        session,
        _corpus(
            "TESTRET",
            [
                ("第一条", "处理原则", "处理个人信息应当遵循合法、正当、必要原则。"),
                ("第二条", "告知义务", "处理个人信息应当告知处理目的与处理方式。"),
                ("第三条", "共享规则", "向第三方提供个人信息应当取得单独同意。"),
                ("第四条", "查阅与复制", "个人有权查阅、复制其个人信息。"),
            ],
        ),
    )
    rows, total = await retrieve_for_question(
        session, question="个人信息的查阅权如何行使", law_code="TESTRET"
    )
    assert total == 4
    assert rows[0].article_no == "第四条"


async def test_list_laws_counts_articles(session):
    await import_corpus(
        session,
        _corpus("TESTCAT", [("第一条", "甲", "条文甲。"), ("第二条", "乙", "条文乙。")]),
    )
    catalog = {item["law_code"]: item for item in await list_laws(session)}
    assert catalog["TESTCAT"]["article_count"] == 2
    assert catalog["TESTCAT"]["corpus_version"] == "2026.12.1"


async def test_ensure_builtin_corpus_only_when_empty(session):
    from sqlalchemy import delete

    await session.execute(delete(LawArticle))
    await session.commit()

    from idca.domains.law.service import load_corpus_file

    expected = sum(
        len(load_corpus_file(path)["articles"]) for path in builtin_corpus_files()
    )
    imported = await ensure_builtin_corpus(session)
    assert imported == expected >= 200
    assert await ensure_builtin_corpus(session) == 0

    catalog = {item["law_code"]: item["article_count"] for item in await list_laws(session)}
    assert catalog["PIPL"] == 74
    assert catalog["DSL"] == 55
    assert catalog["CSL"] == 81

    rows, total = await search_articles(session, q="查阅、复制")
    assert total >= 1
    assert rows[0].law_code == "PIPL"


async def test_article_api_and_permissions(client, tokens):
    await _seed_api_corpus()

    response = await client.get(
        LAW_PATH,
        params={"q": "单独同意", "law": "TESTAPI"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["total"] == 1
    assert data["items"][0]["article_no"] == "第二十九条"

    article_id = data["items"][0]["id"]
    detail = await client.get(f"{LAW_PATH}/{article_id}", headers=auth_header(tokens["auditor"]))
    assert detail.status_code == 200
    assert detail.json()["data"]["source_url"] == "https://example.gov.cn/law"

    missing = await client.get(f"{LAW_PATH}/not-exists", headers=auth_header(tokens["reviewer"]))
    assert missing.status_code == 404

    laws = await client.get("/api/v1/law/laws", headers=auth_header(tokens["reviewer"]))
    assert laws.status_code == 200
    assert any(item["law_code"] == "TESTAPI" for item in laws.json()["data"])


async def test_law_read_requires_permission(client, session):
    email = "submitter-law@idca.local"
    password = "Submitter#12345"
    await AuthService(session).create_user(
        tenant_id=TENANT_A,
        email=email,
        password=password,
        role_codes=("submitter",),
    )
    login = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200, login.text
    token = login.json()["data"]["access_token"]

    response = await client.get(LAW_PATH, headers=auth_header(token))
    assert response.status_code == 403
    assert "law:read" in response.json()["message"]


async def _seed_api_corpus() -> None:
    """通过 API 侧同一数据库写入 TESTAPI 语料：直接复用服务层。"""
    from idca.platform.db import get_session_factory

    async with get_session_factory()() as db:
        await import_corpus(
            db,
            _corpus(
                "TESTAPI",
                [
                    ("第二条", "适用范围", "境内处理自然人个人信息的活动，适用本法。"),
                    ("第二十九条", "敏感信息单独同意", "处理敏感个人信息应当取得个人的单独同意。"),
                ],
            ),
        )
