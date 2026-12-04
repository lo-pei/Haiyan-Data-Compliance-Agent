"""法规来源段落级指纹：切段、受影响条号与接口回显。"""

import pytest_asyncio
from conftest import auth_header

from idca.domains.law import watch as watch_service
from idca.domains.law.watch import (
    article_number,
    changed_articles,
    segment_fingerprints,
    split_articles,
)
from idca.platform.db import init_db

SOURCES_PATH = "/api/v1/law/sources"

FIRST = (
    "第一条 处理目的\n我们收集个人信息。\n"
    "第二条 收集范围\n我们收集姓名与手机号。"
)
SECOND = (
    "第一条 处理目的\n我们收集个人信息。\n"
    "第二条 收集范围\n我们收集姓名、手机号与设备信息。\n"
    "第三条 共享\n不会向第三方共享。"
)


@pytest_asyncio.fixture(autouse=True)
async def _schema_ready():
    await init_db()


def test_split_articles_ignores_inline_reference():
    segments = split_articles("第一条 依据第四十五条规定处理\n第二条 范围")
    assert list(segments) == ["第一条", "第二条"]
    assert "依据第四十五条规定" in segments["第一条"]


def test_article_number_and_sorting():
    assert article_number("第十条") == 10
    assert article_number("第二十一条") == 21
    assert article_number("第七十四条") == 74
    assert article_number("附则") == 10**6
    keys = ["第二十一条", "第十条", "第二条"]
    assert sorted(keys, key=article_number) == ["第二条", "第十条", "第二十一条"]


def test_segment_fingerprints_and_changed_articles():
    fingerprints = segment_fingerprints(FIRST)
    assert set(fingerprints) == {"第一条", "第二条"}
    assert fingerprints["第一条"] != fingerprints["第二条"]

    current = segment_fingerprints(SECOND)
    assert changed_articles(fingerprints, current) == ["第二条", "第三条"]
    assert changed_articles({}, current) == ["第一条", "第二条", "第三条"]
    assert changed_articles(fingerprints, {}) == ["第一条", "第二条"]


async def _create_source(session, code: str):
    return await watch_service.create_source(
        session,
        law_code=code,
        law_name=f"测试法（{code}）",
        url=f"https://example.gov.cn/{code.lower()}",
        check_interval_minutes=60,
    )


async def test_check_source_reports_and_persists_sections(session):
    source = await _create_source(session, "TESTSEG1")

    async def first_fetcher(_: str) -> str:
        return FIRST

    baseline = await watch_service.check_source(session, source, fetcher=first_fetcher)
    assert baseline["first_baseline"] is True
    assert baseline["changed_sections"] == []
    assert baseline["segment_count"] == 2
    assert source.segment_fingerprints

    async def second_fetcher(_: str) -> str:
        return SECOND

    changed = await watch_service.check_source(session, source, fetcher=second_fetcher)
    assert changed["changed"] is True
    assert changed["changed_sections"] == ["第二条", "第三条"]
    assert source.changed_sections == ["第二条", "第三条"]
    assert source.status == "changed"

    read = watch_service.source_read(source)
    assert read["segment_count"] == 3
    assert read["changed_sections"] == ["第二条", "第三条"]

    await watch_service.acknowledge_source(session, source)
    assert source.changed_sections == []
    assert source.status == "ok"


async def test_error_keeps_previous_sections(session):
    source = await _create_source(session, "TESTSEG2")

    async def text_fetcher(_: str) -> str:
        return FIRST

    await watch_service.check_source(session, source, fetcher=text_fetcher)
    fingerprints = dict(source.segment_fingerprints)

    async def failing_fetcher(_: str) -> str:
        raise RuntimeError("连接超时")

    result = await watch_service.check_source(
        session, source, fetcher=failing_fetcher
    )
    assert result["status"] == "error"
    assert result["changed"] is False
    assert source.segment_fingerprints == fingerprints
    assert source.changed_sections == []


async def test_api_exposes_changed_sections(client, tokens, monkeypatch):
    created = await client.post(
        SOURCES_PATH,
        json={
            "law_code": "TESTSEGAPI",
            "url": "https://example.gov.cn/segapi",
            "check_interval_minutes": 15,
        },
        headers=auth_header(tokens["admin"]),
    )
    assert created.status_code == 201, created.text
    source_id = created.json()["data"]["id"]
    assert created.json()["data"]["segment_count"] == 0
    assert created.json()["data"]["changed_sections"] == []

    texts = iter([FIRST, SECOND])

    async def fake_fetch(_: str) -> str:
        return next(texts)

    monkeypatch.setattr(watch_service, "fetch_source", fake_fetch)
    for _ in range(2):
        checked = await client.post(
            f"{SOURCES_PATH}/{source_id}/check",
            headers=auth_header(tokens["admin"]),
        )
        assert checked.status_code == 200, checked.text

    body = checked.json()["data"]
    assert body["changed"] is True
    assert body["source"]["changed_sections"] == ["第二条", "第三条"]

    # 按法规代号过滤，避免共享测试库里其它来源把这一条挤出首页
    listed = await client.get(
        SOURCES_PATH, params={"law": "TESTSEGAPI"}, headers=auth_header(tokens["reviewer"])
    )
    item = {
        row["id"]: row for row in listed.json()["data"]["items"]
    }[source_id]
    assert item["segment_count"] == 3
    assert item["changed_sections"] == ["第二条", "第三条"]
