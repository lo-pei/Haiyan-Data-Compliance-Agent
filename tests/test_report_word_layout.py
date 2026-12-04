"""Word 导出报告版式按租户配置：经典 / 公文 / 商务三套内置版式，导出 DOCX 时生效。"""

from io import BytesIO

import pytest_asyncio
from conftest import TENANT_A, auth_header, wait_review
from docx import Document as DocxDocument
from docx.oxml.ns import qn
from docx.shared import Cm, Pt

from idca.domains.reviews.report import WORD_LAYOUTS, apply_docx_layout, word_layout
from idca.domains.settings.service import SettingsService

LAYOUT_PATH = "/api/v1/settings/report-word-layout"

POLICY = """一、我们收集的信息
我们会收集您的姓名与手机号，并与第三方共享。

二、其他
本政策自发布之日起生效。
""".encode()


@pytest_asyncio.fixture(autouse=True)
async def _schema_ready():
    from idca.platform.db import init_db

    await init_db()


def test_word_layout_registry():
    assert list(WORD_LAYOUTS) == ["classic", "formal", "business"]
    assert WORD_LAYOUTS["classic"].body_font is None
    # 未知 key 与空值回落经典版式
    assert word_layout("junk").key == "classic"
    assert word_layout(None).key == "classic"
    assert word_layout("formal").key == "formal"


def test_classic_layout_keeps_defaults():
    document = DocxDocument()
    width = document.sections[0].page_width
    apply_docx_layout(document, WORD_LAYOUTS["classic"])
    # 经典版式不改动任何样式与页面设置，与历史导出外观一致
    assert document.sections[0].page_width == width
    assert document.styles["Normal"].font.name is None


async def test_word_layout_settings_roundtrip(client, tokens):
    empty = await client.get(LAYOUT_PATH, headers=auth_header(tokens["admin"]))
    assert empty.status_code == 200, empty.text
    data = empty.json()["data"]
    assert data["layout"] is None
    assert data["effective_layout"] == "classic"
    assert [option["key"] for option in data["options"]] == [
        "classic",
        "formal",
        "business",
    ]
    assert data["options"][1]["label"] == "公文版"

    saved = await client.put(
        LAYOUT_PATH, json={"layout": "formal"}, headers=auth_header(tokens["admin"])
    )
    assert saved.status_code == 200, saved.text
    data = saved.json()["data"]
    assert data["layout"] == "formal"
    assert data["effective_layout"] == "formal"
    assert data["updated_by"] == "admin@idca.local"

    # 只读角色可读取，写入被拒
    read_only = await client.get(LAYOUT_PATH, headers=auth_header(tokens["auditor"]))
    assert read_only.status_code == 200
    assert read_only.json()["data"]["effective_layout"] == "formal"
    denied = await client.put(
        LAYOUT_PATH, json={"layout": "business"}, headers=auth_header(tokens["auditor"])
    )
    assert denied.status_code == 403

    invalid = await client.put(
        LAYOUT_PATH, json={"layout": "fancy"}, headers=auth_header(tokens["admin"])
    )
    assert invalid.status_code == 422, invalid.text
    assert "classic / formal / business" in invalid.json()["message"]

    # null 与空串均表示清除，回落经典版式
    cleared = await client.put(
        LAYOUT_PATH, json={"layout": None}, headers=auth_header(tokens["admin"])
    )
    assert cleared.status_code == 200
    assert cleared.json()["data"]["layout"] is None
    assert cleared.json()["data"]["effective_layout"] == "classic"

    blank = await client.put(
        LAYOUT_PATH, json={"layout": "  "}, headers=auth_header(tokens["admin"])
    )
    assert blank.status_code == 200
    assert blank.json()["data"]["layout"] is None


async def test_word_layout_service_fallback(session):
    service = SettingsService(session)
    await service.update_report_word_layout(
        TENANT_A, "admin@idca.local", layout="business"
    )
    assert await service.report_word_layout(TENANT_A) == ("business", "business")

    # 脏数据不阻断读取与导出：按未配置处理，回落经典版式
    row = await service.get_report(TENANT_A)
    row.report_word_layout = "junk"
    await session.commit()
    assert await service.report_word_layout(TENANT_A) == (None, "classic")


async def test_review_docx_uses_tenant_word_layout(client, tokens):
    saved = await client.put(
        LAYOUT_PATH, json={"layout": "formal"}, headers=auth_header(tokens["admin"])
    )
    assert saved.status_code == 200, saved.text

    uploaded = await client.post(
        "/api/v1/documents",
        files={"file": ("layout.txt", POLICY, "text/plain")},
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
    normal = document.styles["Normal"]
    assert normal.font.size == Pt(16)
    assert normal.element.rPr.rFonts.get(qn("w:eastAsia")) == "仿宋"
    # 主题字体属性已清除，避免 Word 按主题字体渲染
    assert normal.element.rPr.rFonts.get(qn("w:asciiTheme")) is None
    heading = document.styles["Heading 1"]
    assert heading.element.rPr.rFonts.get(qn("w:eastAsia")) == "黑体"
    assert heading.element.rPr.color.get(qn("w:val")) == "000000"
    assert normal.paragraph_format.line_spacing == 1.5
    section = document.sections[0]
    # DOCX 以 twips 存页面尺寸，比较时留 1/100 毫米级容差
    assert abs(section.page_width - Cm(21.0)) < 1000
    assert abs(section.page_height - Cm(29.7)) < 1000
    assert abs(section.top_margin - Cm(3.7)) < 1000
    assert abs(section.left_margin - Cm(2.8)) < 1000


async def test_dpia_docx_uses_tenant_word_layout(client, tokens):
    saved = await client.put(
        LAYOUT_PATH, json={"layout": "business"}, headers=auth_header(tokens["admin"])
    )
    assert saved.status_code == 200, saved.text

    created = await client.post(
        "/api/v1/dpia",
        json={
            "title": "版式回归评估",
            "scenario": "sensitive",
            "answers": {
                "q-purpose": "specific",
                "q-necessity": "documented",
                "q-retention": "explicit",
                "q-rights": "channel",
                "q-security": "partial",
                "q-thirdparty": "none",
                "q-impact": "draft",
                "q-sensitive": "partial",
            },
        },
        headers=auth_header(tokens["reviewer"]),
    )
    assert created.status_code == 201, created.text
    assessment_id = created.json()["data"]["id"]

    response = await client.get(
        f"/api/v1/dpia/{assessment_id}/report?format=docx",
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 200, response.text
    document = DocxDocument(BytesIO(response.content))
    normal = document.styles["Normal"]
    assert normal.font.size == Pt(11)
    assert normal.element.rPr.rFonts.get(qn("w:eastAsia")) == "微软雅黑"
    assert normal.paragraph_format.line_spacing == 1.25
    title_style = document.styles["Title"]
    assert title_style.element.rPr.rFonts.get(qn("w:eastAsia")) == "微软雅黑"
    assert title_style.element.rPr.color.get(qn("w:val")) == "1F3864"
    section = document.sections[0]
    assert abs(section.page_width - Cm(21.0)) < 1000
    assert abs(section.top_margin - Cm(2.54)) < 1000