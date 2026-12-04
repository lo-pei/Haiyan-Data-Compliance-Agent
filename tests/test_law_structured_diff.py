"""结构化款/项 diff：正文按款/项拆分对齐，更新单返回并排视图数据。"""

import pytest_asyncio
from conftest import TENANT_A, auth_header

from idca.domains.law.service import import_corpus
from idca.domains.law.updates import (
    STRUCTURED_DIFF_CHANGES,
    STRUCTURED_DIFF_UNITS,
    STRUCTURED_UNIT_CHARS,
    _content_units,
    structured_content_diff,
)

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


def test_content_units_split_paragraphs_and_items():
    units = _content_units("第一段。\n（一）甲；\n（二）乙；\n\n第二段。\n（一）丙。")
    assert [(unit["kind"], unit["label"]) for unit in units] == [
        ("paragraph", "第1款"),
        ("item", "（一）"),
        ("item", "（二）"),
        ("paragraph", "第2款"),
        ("item", "（一）"),
    ]
    assert units[0]["text"] == "第一段。"


def test_structured_diff_pairs_same_kind_and_flags_kind_switches():
    old = "第一段。\n（一）甲；\n（二）乙。\n第三段。"
    new = "第一段（修订）。\n（一）甲；\n（二）乙（修订）。\n（三）丙。"
    diff = structured_content_diff(old, new)
    assert diff["truncated"] is False
    assert diff["summary"] == {
        "paragraphs_old": 2,
        "paragraphs_new": 1,
        "items_old": 2,
        "items_new": 3,
        "added": 1,
        "removed": 1,
        "updated": 2,
    }
    # 并排视图两侧单元：段落按款编号、项保留行首标记
    assert [(unit["kind"], unit["label"]) for unit in diff["old_units"]] == [
        ("paragraph", "第1款"),
        ("item", "（一）"),
        ("item", "（二）"),
        ("paragraph", "第2款"),
    ]
    assert [(unit["kind"], unit["label"]) for unit in diff["new_units"]] == [
        ("paragraph", "第1款"),
        ("item", "（一）"),
        ("item", "（二）"),
        ("item", "（三）"),
    ]
    changes = diff["changes"]
    assert [(change["type"], change["kind"]) for change in changes] == [
        ("updated", "paragraph"),
        ("updated", "item"),
        ("removed", "paragraph"),
        ("added", "item"),
    ]
    # 配对的变化用下标指回两侧单元，页面据此高亮
    first = changes[0]
    assert diff["old_units"][first["old_index"]]["text"] == "第一段。"
    assert diff["new_units"][first["new_index"]]["text"] == "第一段（修订）。"
    assert changes[1]["old_label"] == "（二）" and changes[1]["new_label"] == "（二）"
    # 款与项类型不同时不强行配对：老段落记为删除、新项记为新增
    assert changes[2]["old"] == "第三段。"
    assert changes[2]["new"] == ""
    assert changes[3]["new"] == "（三）丙。"
    assert changes[3]["old"] == ""


def test_structured_diff_truncates_units_text_and_changes():
    # 单元数超限：70 段只保留前 60 段，新增的变化照常给出
    old = "\n".join(f"第{index}段内容。" for index in range(5))
    new = "\n".join(f"第{index}段内容。" for index in range(70))
    unit_diff = structured_content_diff(old, new)
    assert unit_diff["truncated"] is True
    assert len(unit_diff["new_units"]) == STRUCTURED_DIFF_UNITS
    assert unit_diff["changes"] and all(
        change["type"] == "added" for change in unit_diff["changes"]
    )

    # 单条正文超长：截断并标记
    long_line = "长" * (STRUCTURED_UNIT_CHARS + 50)
    long_diff = structured_content_diff("短段。", long_line)
    assert long_diff["truncated"] is True
    assert long_diff["changes"][0]["type"] == "updated"
    clipped = long_diff["new_units"][0]["text"]
    assert clipped.endswith("…（已截断）")
    assert len(clipped) == STRUCTURED_UNIT_CHARS + len("…（已截断）")

    # 变化数超限：款↔项类型不同不配对，60 删 + 60 增共 120 条，截断后保留前 60 条
    old_paragraphs = "\n".join(
        f"旧段落 {index}。" for index in range(STRUCTURED_DIFF_UNITS)
    )
    new_items = "\n".join(f"（一）新项 {index}。" for index in range(STRUCTURED_DIFF_UNITS))
    change_diff = structured_content_diff(old_paragraphs, new_items)
    assert change_diff["truncated"] is True
    assert len(change_diff["changes"]) == STRUCTURED_DIFF_CHANGES
    assert {change["type"] for change in change_diff["changes"]} == {"removed"}


def test_structured_diff_identical_content_has_no_changes():
    diff = structured_content_diff("同一段。\n（一）甲。", "同一段。\n（一）甲。")
    assert diff["changes"] == []
    assert diff["truncated"] is False
    assert diff["summary"]["updated"] == 0


async def test_update_detail_includes_structured_diff(client, session, tokens):
    await import_corpus(
        session,
        _corpus(
            "TESTSTR1",
            "2026.12.1",
            [
                (
                    "第一条",
                    "同意与合同必需",
                    "处理个人信息应当取得同意。\n（一）取得个人的同意；\n（二）为订立合同所必需。",
                ),
                ("第二条", "定义", "个人信息的定义。"),
            ],
        ),
    )
    payload = _corpus(
        "TESTSTR1",
        "2026.12.2",
        [
            (
                "第一条",
                "同意与合同必需",
                "处理个人信息应当取得同意。\n（一）取得个人的同意；\n（二）为订立合同所必需。\n（三）为履行法定职责所必需。",
            ),
            ("第二条", "定义", "个人信息的定义。"),
        ],
    )
    created = await client.post(
        UPDATES_PATH,
        json={"payload": payload, "note": "新增第三项"},
        headers=auth_header(tokens["admin"]),
    )
    assert created.status_code == 201, created.text
    item = created.json()["data"]
    entry = item["diff"]["updated"][0]
    structured = entry["structured_diff"]
    assert structured["summary"]["items_old"] == 2
    assert structured["summary"]["items_new"] == 3
    assert structured["summary"]["added"] == 1
    assert [(change["type"], change["kind"]) for change in structured["changes"]] == [
        ("added", "item")
    ]
    assert structured["changes"][0]["new_label"] == "（三）"
    assert "履行法定职责" in structured["changes"][0]["new"]
    assert len(structured["old_units"]) == 3
    assert len(structured["new_units"]) == 4

    detail = await client.get(
        f"{UPDATES_PATH}/{item['id']}", headers=auth_header(tokens["admin"])
    )
    assert detail.status_code == 200, detail.text
    again = detail.json()["data"]["diff"]["updated"][0]["structured_diff"]
    assert again == structured


async def test_update_without_structured_diff_reads_empty_object(
    client, session, tokens
):
    """历史更新单（库中 diff 无 structured_diff）读取时回落到空对象，不报错。"""
    from idca.platform.models import LawCorpusUpdate

    row = LawCorpusUpdate(
        law_code="TESTSTR2",
        law_name="测试法（TESTSTR2）",
        corpus_version="2026.12.1",
        status="discarded",
        note="历史数据",
        diff={
            "added": [],
            "updated": [
                {
                    "article_no": "第一条",
                    "topic": "甲",
                    "fields": ["content"],
                    "changes": {"content": {"old": "旧文。", "new": "新文。"}},
                    "content_diff": ["-旧文。", "+新文。"],
                }
            ],
            "removed": [],
            "unchanged": 0,
        },
        payload=_corpus("TESTSTR2", "2026.12.1", [("第一条", "甲", "条文甲。")]),
        created_by=TENANT_A,
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)

    detail = await client.get(
        f"{UPDATES_PATH}/{row.id}", headers=auth_header(tokens["admin"])
    )
    assert detail.status_code == 200, detail.text
    data = detail.json()["data"]
    assert data["diff"]["updated"][0]["structured_diff"] == {}