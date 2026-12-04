"""报告封面附加文案按租户配置：报送对象与附加说明，导出时写入 Word 封面。"""

from io import BytesIO

import pytest
import pytest_asyncio
from conftest import TENANT_A, auth_header, wait_review
from docx import Document as DocxDocument

from idca.domains.settings.service import (
    MAX_COVER_NOTE,
    MAX_COVER_RECIPIENT,
    SettingsService,
    normalize_report_cover,
)

COVER_PATH = "/api/v1/settings/report-cover"

POLICY = """一、我们收集的信息
我们会收集您的姓名与手机号，并与第三方共享。

二、其他
本政策自发布之日起生效。
""".encode()


@pytest_asyncio.fixture(autouse=True)
async def _schema_ready():
    from idca.platform.db import init_db

    await init_db()


def test_normalize_report_cover_rules():
    assert normalize_report_cover(None) is None
    # 两项都为空视为未配置
    assert normalize_report_cover({"recipient": "  ", "note": "\n \n"}) is None
    cleaned = normalize_report_cover(
        {"recipient": " 报送：合规委员会 ", "note": " 第一行 \n\n 第二行  "}
    )
    assert cleaned == {"recipient": "报送：合规委员会", "note": "第一行\n第二行"}
    with pytest.raises(ValueError, match="报送对象最多"):
        normalize_report_cover({"recipient": "x" * (MAX_COVER_RECIPIENT + 1)})
    with pytest.raises(ValueError, match="附加说明最多"):
        normalize_report_cover({"note": "x" * (MAX_COVER_NOTE + 1)})
    with pytest.raises(ValueError, match="需为对象"):
        normalize_report_cover(["junk"])


async def test_report_cover_settings_roundtrip(client, tokens):
    empty = await client.get(COVER_PATH, headers=auth_header(tokens["admin"]))
    assert empty.status_code == 200, empty.text
    data = empty.json()["data"]
    assert data["cover"] is None
    assert data["effective_cover"] == {"recipient": "", "note": ""}
    assert data["max_recipient"] == MAX_COVER_RECIPIENT
    assert data["max_note"] == MAX_COVER_NOTE

    saved = await client.put(
        COVER_PATH,
        json={
            "cover": {
                "recipient": " 报送：集团合规委员会 ",
                "note": "第一行\n第二行",
            }
        },
        headers=auth_header(tokens["admin"]),
    )
    assert saved.status_code == 200, saved.text
    data = saved.json()["data"]
    assert data["cover"] == {
        "recipient": "报送：集团合规委员会",
        "note": "第一行\n第二行",
    }
    assert data["effective_cover"] == data["cover"]
    assert data["updated_by"] == "admin@idca.local"

    # 只读角色可读取，写入被拒
    read_only = await client.get(COVER_PATH, headers=auth_header(tokens["auditor"]))
    assert read_only.status_code == 200
    denied = await client.put(
        COVER_PATH, json={"cover": None}, headers=auth_header(tokens["auditor"])
    )
    assert denied.status_code == 403

    too_long = await client.put(
        COVER_PATH,
        json={"cover": {"recipient": "x" * (MAX_COVER_RECIPIENT + 1)}},
        headers=auth_header(tokens["admin"]),
    )
    assert too_long.status_code == 422, too_long.text
    assert "报送对象最多" in too_long.json()["message"]

    # 两项空串与 null 都表示清除
    cleared = await client.put(
        COVER_PATH,
        json={"cover": {"recipient": "", "note": ""}},
        headers=auth_header(tokens["admin"]),
    )
    assert cleared.status_code == 200
    assert cleared.json()["data"]["cover"] is None
    assert cleared.json()["data"]["effective_cover"] == {
        "recipient": "",
        "note": "",
    }

    nulled = await client.put(
        COVER_PATH, json={"cover": None}, headers=auth_header(tokens["admin"])
    )
    assert nulled.status_code == 200
    assert nulled.json()["data"]["cover"] is None


async def test_report_cover_flows_into_branding(session):
    service = SettingsService(session)
    await service.update_report_cover(
        TENANT_A,
        "admin@idca.local",
        cover={"recipient": "报送：合规委员会", "note": "仅限内部使用"},
    )
    brand = await service.branding(TENANT_A)
    assert brand.recipient == "报送：合规委员会"
    assert brand.note == "仅限内部使用"

    # 分模板抬头覆盖不影响封面文案
    executive = await service.branding(TENANT_A, "executive")
    assert executive.recipient == "报送：合规委员会"

    # 脏数据不阻断导出：按未配置处理
    row = await service.get_report(TENANT_A)
    row.report_cover = "junk"
    await session.commit()
    brand = await service.branding(TENANT_A)
    assert brand.recipient == "" and brand.note == ""


async def test_review_docx_cover_uses_tenant_copy(client, tokens):
    saved = await client.put(
        COVER_PATH,
        json={
            "cover": {
                "recipient": "报送：董事会审计委员会",
                "note": "编号 GW-2026-001\n仅限内部使用",
            }
        },
        headers=auth_header(tokens["admin"]),
    )
    assert saved.status_code == 200, saved.text

    uploaded = await client.post(
        "/api/v1/documents",
        files={"file": ("cover.txt", POLICY, "text/plain")},
        headers=auth_header(tokens["reviewer"]),
    )
    assert uploaded.status_code == 201, uploaded.text
    review = await client.post(
        "/api/v1/reviews",
        json={"document_id": uploaded.json()["data"]["id"]},
        headers=auth_header(tokens["reviewer"]),
    )
    review_id = review.json()["data"]["id"]
    await wait_review(client, tokens["reviewer"], review_id)

    response = await client.get(
        f"/api/v1/reviews/{review_id}/report?format=docx",
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 200, response.text
    document = DocxDocument(BytesIO(response.content))
    cover_text = "\n".join(paragraph.text for paragraph in document.paragraphs[:14])
    # 报送对象在日期之前、附加说明在保密声明之前，均写入封面
    assert "报送：董事会审计委员会" in cover_text
    assert "编号 GW-2026-001" in cover_text
    assert "仅限内部使用" in cover_text
    assert f"审查编号：{review_id}" in cover_text