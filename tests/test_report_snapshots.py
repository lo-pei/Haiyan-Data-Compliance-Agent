"""审查报告冻结：不可变字节快照、版本列表、下载、权限/租户隔离与迁移链。"""

import asyncio
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import zipfile
from datetime import datetime
from io import BytesIO
from pathlib import Path
from urllib.parse import unquote

import pytest
from conftest import TENANT_A, auth_header, wait_review
from docx import Document as DocxDocument
from docx.oxml.ns import qn
from docx.shared import Pt
from pypdf import PdfReader
from sqlalchemy import func, select

from idca.domains.reviews import report as report_module
from idca.domains.reviews import report_snapshots as snapshot_module
from idca.domains.reviews.report_render import TEMPLATE_LABELS
from idca.domains.reviews.report_snapshots import (
    ReportSnapshotConflictError,
    ReportSnapshotService,
)
from idca.platform import pdf as pdf_service
from idca.platform.errors import PdfRenderUnavailableError
from idca.platform.models import RemediationTask, ReportSnapshot

POLICY = """一、我们收集的信息
我们会收集您的姓名与手机号，并与第三方共享。

二、其他
本政策自发布之日起生效。
""".encode()

SNAPSHOT_KEYS = {
    "id",
    "review_id",
    "version",
    "format",
    "template",
    "template_label",
    "filename",
    "media_type",
    "sha256",
    "size_bytes",
    "created_by",
    "created_at",
}

MEDIA_TYPES = {
    "md": "text/markdown; charset=utf-8",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf": "application/pdf",
}


class _FrozenDateTime(datetime):
    """冻结报告内的「生成时间」，让实时下载与冻结快照可精确比对字节。"""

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


def _report_path(review_id: str) -> str:
    return f"/api/v1/reviews/{review_id}/report-snapshots"


async def _completed_review(
    client, token: str, filename: str = "snapshot.txt"
) -> tuple[str, dict]:
    uploaded = await client.post(
        "/api/v1/documents",
        files={"file": (filename, POLICY, "text/plain")},
        headers=auth_header(token),
    )
    assert uploaded.status_code == 201, uploaded.text
    created = await client.post(
        "/api/v1/reviews",
        json={"document_id": uploaded.json()["data"]["id"]},
        headers=auth_header(token),
    )
    assert created.status_code == 201, created.text
    review_id = created.json()["data"]["id"]
    detail = await wait_review(client, token, review_id)
    assert detail["status"] == "completed", detail
    return review_id, detail


async def _freeze(
    client,
    token: str,
    review_id: str,
    payload: dict | None = None,
    *,
    omit_body: bool = False,
):
    if omit_body:
        return await client.post(
            _report_path(review_id), headers=auth_header(token)
        )
    return await client.post(
        _report_path(review_id),
        json=payload if payload is not None else {},
        headers=auth_header(token),
    )


async def _freeze_ok(client, token: str, review_id: str, payload: dict | None = None):
    response = await _freeze(client, token, review_id, payload)
    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert set(data) == SNAPSHOT_KEYS
    assert "content" not in data
    return data


async def _download(client, token: str, review_id: str, snapshot_id: str):
    response = await client.get(
        f"{_report_path(review_id)}/{snapshot_id}/download",
        headers=auth_header(token),
    )
    assert response.status_code == 200, response.text
    return response


async def _list(client, token: str, review_id: str, **params):
    response = await client.get(
        _report_path(review_id), params=params, headers=auth_header(token)
    )
    return response


async def _report_settings(client, token: str, **overrides) -> None:
    payload = {
        "report_org_name": "",
        "report_title": "",
        "report_confidential": "",
        "default_template": "standard",
        "template_branding": {},
    }
    payload.update(overrides)
    response = await client.put(
        "/api/v1/settings/report", json=payload, headers=auth_header(token)
    )
    assert response.status_code == 200, response.text


def _assert_download_meta(response, meta: dict) -> bytes:
    content = response.content
    assert hashlib.sha256(content).hexdigest() == meta["sha256"]
    assert len(content) == meta["size_bytes"]
    assert response.headers["content-type"] == meta["media_type"]
    disposition = response.headers["content-disposition"]
    assert disposition.startswith("attachment; filename*=UTF-8''")
    assert unquote(disposition.split("UTF-8''", 1)[1]) == meta["filename"]
    return content


def _docx_text(content: bytes) -> str:
    document = DocxDocument(BytesIO(content))
    parts = [paragraph.text for paragraph in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            parts.extend(cell.text for cell in row.cells)
    return "\n".join(parts)


def _docx_member_digests(content: bytes) -> dict[str, str]:
    """ZIP 成员内容摘要：忽略 zip 条目时间戳，只比较文档实际内容。"""
    with zipfile.ZipFile(BytesIO(content)) as archive:
        return {
            name: hashlib.sha256(archive.read(name)).hexdigest()
            for name in sorted(archive.namelist())
        }


def _pdf_text(content: bytes) -> str:
    return "\n".join(page.extract_text() for page in PdfReader(BytesIO(content)).pages)


async def test_create_snapshots_all_formats_and_download_saved_bytes(
    client, tokens, monkeypatch
):
    _freeze_report_clock(monkeypatch)
    review_id, _ = await _completed_review(client, tokens["reviewer"])

    created: dict[str, dict] = {}
    for index, fmt in enumerate(("md", "docx", "pdf"), start=1):
        if fmt == "pdf":
            _require_font()
        data = await _freeze_ok(
            client,
            tokens["reviewer"],
            review_id,
            {"format": fmt, "template": "standard"},
        )
        created[fmt] = data
        assert data["review_id"] == review_id
        assert data["version"] == index
        assert data["format"] == fmt
        assert data["template"] == "standard"
        assert data["template_label"] == "标准报告"
        assert data["template_label"] == TEMPLATE_LABELS[data["template"]]
        assert data["media_type"] == MEDIA_TYPES[fmt]
        assert data["filename"] == f"snapshot-标准报告.{fmt}"
        assert data["created_by"] == "reviewer@idca.local"
        assert data["created_at"].endswith("Z") or "+00:00" in data["created_at"]
        assert len(data["sha256"]) == 64
        assert data["size_bytes"] > 0

    # 列表：version 降序、分页字段、不返回 content
    listed = await _list(client, tokens["reviewer"], review_id)
    assert listed.status_code == 200, listed.text
    page = listed.json()["data"]
    assert page["total"] == 3
    assert page["limit"] == 20
    assert page["offset"] == 0
    assert [item["version"] for item in page["items"]] == [3, 2, 1]
    assert [item["format"] for item in page["items"]] == ["pdf", "docx", "md"]
    assert all(set(item) == SNAPSHOT_KEYS for item in page["items"])
    assert all("content" not in item for item in page["items"])

    paged = await _list(client, tokens["reviewer"], review_id, limit=2, offset=1)
    assert paged.status_code == 200, paged.text
    paged_data = paged.json()["data"]
    assert paged_data["total"] == 3
    assert paged_data["limit"] == 2
    assert paged_data["offset"] == 1
    assert [item["version"] for item in paged_data["items"]] == [2, 1]

    # 下载：原始字节、sha256、大小、media_type、文件名与冻结元数据一致
    for fmt, meta in created.items():
        response = await _download(client, tokens["reviewer"], review_id, meta["id"])
        content = _assert_download_meta(response, meta)
        if fmt == "md":
            text = content.decode("utf-8")
            assert "合规审查报告" in text
            assert "CN-PIPL-17-001" in text
            assert "整改建议" in text
        elif fmt == "docx":
            assert content[:2] == b"PK"
            text = _docx_text(content)
            assert "CN-PIPL-17-001" in text
            assert "判定来源：" in text
        else:
            assert content[:5] == b"%PDF-"
            text = _pdf_text(content)
            assert "CN-PIPL-17-001" in text
            assert "整改建议" in text

    # 同一状态下 MD 实时导出与冻结快照精确同源（冻结生成时间后比对）
    for fmt in ("md", "docx", "pdf"):
        meta = created[fmt]
        snapshot_bytes = (
            await _download(client, tokens["reviewer"], review_id, meta["id"])
        ).content
        live = await client.get(
            f"/api/v1/reviews/{review_id}/report",
            params={"format": fmt, "template": "standard"},
            headers=auth_header(tokens["reviewer"]),
        )
        assert live.status_code == 200, live.text
        if fmt == "md":
            assert live.content == snapshot_bytes
            assert unquote(live.headers["content-disposition"].split("UTF-8''", 1)[1]) == (
                meta["filename"]
            )
        elif fmt == "docx":
            # ZIP 条目时间戳会让两次生成的字节不同；比较解压后的成员内容
            assert _docx_member_digests(live.content) == _docx_member_digests(
                snapshot_bytes
            )
        else:
            assert _pdf_text(live.content) == _pdf_text(snapshot_bytes)


async def test_md_live_download_equals_frozen_snapshot_with_frozen_clock(
    client, tokens, monkeypatch
):
    """同一状态下 MD 字节精确一致：实时导出与冻结共用 render_report。"""
    _freeze_report_clock(monkeypatch)
    review_id, _ = await _completed_review(client, tokens["reviewer"])

    live = await client.get(
        f"/api/v1/reviews/{review_id}/report",
        params={"format": "md", "template": "standard"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert live.status_code == 200, live.text
    meta = await _freeze_ok(
        client,
        tokens["reviewer"],
        review_id,
        {"format": "md", "template": "standard"},
    )
    downloaded = await _download(client, tokens["reviewer"], review_id, meta["id"])
    content = _assert_download_meta(downloaded, meta)
    assert content == live.content
    assert hashlib.sha256(live.content).hexdigest() == meta["sha256"]
    assert live.headers["content-disposition"] == downloaded.headers["content-disposition"]


async def test_default_template_and_explicit_template(client, tokens):
    await _report_settings(client, tokens["admin"], default_template="executive")
    try:
        review_id, _ = await _completed_review(client, tokens["reviewer"])

        # 空请求体 / {} / template=null / template="" 均取租户默认模板
        omitted = await _freeze(client, tokens["reviewer"], review_id, omit_body=True)
        assert omitted.status_code == 201, omitted.text
        default_meta = omitted.json()["data"]
        assert default_meta["format"] == "md"
        assert default_meta["template"] == "executive"
        assert default_meta["template_label"] == "管理层摘要"
        assert default_meta["filename"] == "snapshot-管理层摘要.md"
        default_bytes = (
            await _download(client, tokens["reviewer"], review_id, default_meta["id"])
        ).content
        default_text = default_bytes.decode("utf-8")
        assert "（管理层摘要）" in default_text

        for payload in (
            {"format": "md"},
            {"format": "md", "template": None},
            {"format": "md", "template": ""},
        ):
            meta = await _freeze_ok(client, tokens["reviewer"], review_id, payload)
            assert meta["template"] == "executive"
            assert meta["template_label"] == "管理层摘要"
            assert meta["filename"] == "snapshot-管理层摘要.md"

        explicit = await _freeze_ok(
            client,
            tokens["reviewer"],
            review_id,
            {"format": "md", "template": "audit"},
        )
        assert explicit["template"] == "audit"
        assert explicit["template_label"] == "监管举证"
        assert explicit["filename"] == "snapshot-监管举证报告.md"
        explicit_bytes = (
            await _download(client, tokens["reviewer"], review_id, explicit["id"])
        ).content
        explicit_text = explicit_bytes.decode("utf-8")
        assert "监管举证" in explicit_text
        assert "逐条证据" in explicit_text

        # 改回默认模板后，已冻结版本的元数据与字节保持不变
        await _report_settings(client, tokens["admin"], default_template="standard")
        again = await _download(
            client, tokens["reviewer"], review_id, default_meta["id"]
        )
        assert again.content == default_bytes
        page = (await _list(client, tokens["reviewer"], review_id)).json()["data"]
        first = next(
            item for item in page["items"] if item["id"] == default_meta["id"]
        )
        assert first["template"] == "executive"
        assert first["template_label"] == "管理层摘要"
        assert first["sha256"] == default_meta["sha256"]
    finally:
        await _report_settings(client, tokens["admin"])


async def test_snapshot_is_immutable_and_v2_reflects_new_state(
    client, tokens, session, monkeypatch
):
    _freeze_report_clock(monkeypatch)
    review_id, detail = await _completed_review(client, tokens["reviewer"])
    finding_id = detail["findings"][0]["id"]

    v1 = await _freeze_ok(
        client, tokens["reviewer"], review_id, {"format": "md", "template": "standard"}
    )
    v1_download = await _download(client, tokens["reviewer"], review_id, v1["id"])
    v1_bytes = _assert_download_meta(v1_download, v1)
    v1_text = v1_bytes.decode("utf-8")
    assert "补充人工复核意见-冻结测试" not in v1_text
    assert "冻结后新标题" not in v1_text

    try:
        # 修改 finding 决策/人工意见
        decided = await client.post(
            f"/api/v1/reviews/{review_id}/decisions",
            json={
                "finding_ids": [finding_id],
                "decision": "accepted",
                "note": "补充人工复核意见-冻结测试",
            },
            headers=auth_header(tokens["reviewer"]),
        )
        assert decided.status_code == 200, decided.text
        # 生成整改任务（报告「整改跟踪」随状态变化）。这里直接落库模拟整改数据变化，
        # 避免额外写入 remediation_task_created_from_review 审计流水影响共享测试库中
        # 其它用例对同一事件总数的严格断言（真实 API 转整改路径已有专门测试覆盖）。
        finding = detail["findings"][0]
        session.add(
            RemediationTask(
                tenant_id=TENANT_A,
                title=f"{finding['rule_id']} 整改任务",
                source="review",
                source_id=review_id,
                finding_id=finding_id,
                severity=finding["severity"],
                status="open",
                created_by="reviewer@idca.local",
            )
        )
        await session.commit()
        # 修改租户报告标题/默认模板
        await _report_settings(
            client,
            tokens["admin"],
            report_title="冻结后新标题",
            default_template="audit",
        )

        # 旧版本字节与元数据不被改写
        v1_again = await _download(client, tokens["reviewer"], review_id, v1["id"])
        assert v1_again.content == v1_bytes
        assert v1_again.headers["content-type"] == v1_download.headers["content-type"]
        assert v1_again.headers["content-disposition"] == (
            v1_download.headers["content-disposition"]
        )
        listed = (await _list(client, tokens["reviewer"], review_id)).json()["data"]
        old = next(item for item in listed["items"] if item["id"] == v1["id"])
        assert old["sha256"] == v1["sha256"]
        assert old["size_bytes"] == v1["size_bytes"]
        assert old["version"] == 1

        # 实时导出（显式 standard）已反映新状态
        live = await client.get(
            f"/api/v1/reviews/{review_id}/report",
            params={"format": "md", "template": "standard"},
            headers=auth_header(tokens["reviewer"]),
        )
        assert live.status_code == 200, live.text
        assert "补充人工复核意见-冻结测试" in live.text
        assert live.content != v1_bytes

        # 新冻结 v2：反映决策、人工意见、整改任务与新标题
        v2 = await _freeze_ok(
            client,
            tokens["reviewer"],
            review_id,
            {"format": "md", "template": "standard"},
        )
        assert v2["version"] == 2
        assert v2["sha256"] != v1["sha256"]
        v2_bytes = _assert_download_meta(
            await _download(client, tokens["reviewer"], review_id, v2["id"]), v2
        )
        v2_text = v2_bytes.decode("utf-8")
        assert "冻结后新标题" in v2_text
        assert "补充人工复核意见-冻结测试" in v2_text
        assert "已采纳" in v2_text
        assert "整改跟踪" in v2_text
        assert "共转出整改任务 1 项" in v2_text
        # 冻结时间相同的情况下 v2 与 v1 的差异只能来自审查状态变化
        assert v2_text != v1_text
        assert v1_again.content == v1_bytes

        # 再次取 v1 仍是最初字节
        final_v1 = await _download(client, tokens["reviewer"], review_id, v1["id"])
        assert final_v1.content == v1_bytes
        page = (await _list(client, tokens["reviewer"], review_id)).json()["data"]
        assert [item["version"] for item in page["items"]] == [2, 1]
    finally:
        await _report_settings(client, tokens["admin"])


async def test_docx_snapshot_captures_word_layout_at_freeze_time(client, tokens):
    layout_path = "/api/v1/settings/report-word-layout"
    saved = await client.put(
        layout_path,
        json={"layout": "formal"},
        headers=auth_header(tokens["admin"]),
    )
    assert saved.status_code == 200, saved.text
    try:
        review_id, _ = await _completed_review(client, tokens["reviewer"])
        v1 = await _freeze_ok(
            client,
            tokens["reviewer"],
            review_id,
            {"format": "docx", "template": "standard"},
        )
        v1_bytes = (
            await _download(client, tokens["reviewer"], review_id, v1["id"])
        ).content
        v1_doc = DocxDocument(BytesIO(v1_bytes))
        assert v1_doc.styles["Normal"].font.size == Pt(16)
        assert v1_doc.styles["Normal"].element.rPr.rFonts.get(qn("w:eastAsia")) == "仿宋"

        # 冻结后把租户 Word 版式改为商务版：v1 原样保留，v2 使用新版式
        changed = await client.put(
            layout_path,
            json={"layout": "business"},
            headers=auth_header(tokens["admin"]),
        )
        assert changed.status_code == 200, changed.text
        v1_again = await _download(client, tokens["reviewer"], review_id, v1["id"])
        assert v1_again.content == v1_bytes

        v2 = await _freeze_ok(
            client,
            tokens["reviewer"],
            review_id,
            {"format": "docx", "template": "standard"},
        )
        assert v2["version"] == 2
        assert v2["sha256"] != v1["sha256"]
        assert v2["filename"] == v1["filename"]
        v2_response = await _download(
            client, tokens["reviewer"], review_id, v2["id"]
        )
        v2_bytes = v2_response.content
        v2_doc = DocxDocument(BytesIO(v2_bytes))
        assert v2_doc.styles["Normal"].font.size == Pt(11)
        assert (
            v2_doc.styles["Normal"].element.rPr.rFonts.get(qn("w:eastAsia"))
            == "微软雅黑"
        )
    finally:
        cleared = await client.put(
            layout_path,
            json={"layout": None},
            headers=auth_header(tokens["admin"]),
        )
        assert cleared.status_code == 200, cleared.text


async def test_version_increments_per_review(client, tokens):
    review_a, _ = await _completed_review(client, tokens["reviewer"], "a.txt")
    review_b, _ = await _completed_review(client, tokens["reviewer"], "b.txt")

    empty = await _list(client, tokens["reviewer"], review_a)
    assert empty.status_code == 200
    assert empty.json()["data"] == {"items": [], "total": 0, "limit": 20, "offset": 0}

    first_a = await _freeze_ok(
        client, tokens["reviewer"], review_a, {"format": "md"}
    )
    first_b = await _freeze_ok(
        client, tokens["reviewer"], review_b, {"format": "md"}
    )
    assert first_a["version"] == 1
    assert first_b["version"] == 1
    second_a = await _freeze_ok(
        client, tokens["reviewer"], review_a, {"format": "docx"}
    )
    assert second_a["version"] == 2

    page_a = (await _list(client, tokens["reviewer"], review_a)).json()["data"]
    page_b = (await _list(client, tokens["reviewer"], review_b)).json()["data"]
    assert [item["version"] for item in page_a["items"]] == [2, 1]
    assert page_a["total"] == 2
    assert [item["version"] for item in page_b["items"]] == [1]
    assert page_b["total"] == 1


async def test_invalid_format_template_and_pagination(client, tokens):
    review_id, _ = await _completed_review(client, tokens["reviewer"])
    token = tokens["reviewer"]

    for payload, keyword in (
        ({"format": "txt"}, "不支持的报告格式"),
        ({"format": "md", "template": "fancy"}, "不支持的报告模板"),
        ({"format": "csv", "template": "fancy"}, "不支持的报告格式"),
        ({"format": "", "template": "standard"}, "不支持的报告格式"),
    ):
        response = await _freeze(client, token, review_id, payload)
        assert response.status_code == 400, response.text
        body = response.json()
        assert body["code"] != 0
        assert body["data"] is None
        assert keyword in body["message"]

    # 失败请求不产生版本
    page = (await _list(client, token, review_id)).json()["data"]
    assert page["total"] == 0 and page["items"] == []

    for params in ({"limit": 0}, {"limit": 101}, {"offset": -1}):
        bad = await _list(client, token, review_id, **params)
        assert bad.status_code == 422, bad.text

    # 参数校验：limit 上下界可用
    assert (await _list(client, token, review_id, limit=1)).status_code == 200
    assert (await _list(client, token, review_id, limit=100)).status_code == 200


async def test_tenant_isolation_and_not_found(client, tokens):
    review_a, _ = await _completed_review(client, tokens["reviewer"])
    other_review, _ = await _completed_review(client, tokens["reviewer"], "other.txt")
    meta = await _freeze_ok(
        client, tokens["reviewer"], review_a, {"format": "md"}
    )
    other_meta = await _freeze_ok(
        client, tokens["reviewer"], other_review, {"format": "md"}
    )

    outsider = tokens["outsider"]
    # 跨租户：列表、创建、下载全部按不存在处理（不泄露其它租户数据）
    cross_list = await _list(client, outsider, review_a)
    assert cross_list.status_code == 404
    assert cross_list.json()["message"] == "审查任务不存在"
    cross_create = await _freeze(client, outsider, review_a, {"format": "md"})
    assert cross_create.status_code == 404
    assert cross_create.json()["message"] == "审查任务不存在"
    cross_download = await client.get(
        f"{_report_path(review_a)}/{meta['id']}/download",
        headers=auth_header(outsider),
    )
    assert cross_download.status_code == 404
    assert cross_download.json()["message"] == "报告快照不存在"

    # 不存在的 review：列表/创建 404
    missing_review = "00000000-0000-0000-0000-00000000dead"
    assert (await _list(client, tokens["reviewer"], missing_review)).status_code == 404
    missing_create = await _freeze(
        client, tokens["reviewer"], missing_review, {"format": "md"}
    )
    assert missing_create.status_code == 404

    # 快照不属于该 review：同租户下用另一个 review 的路径下载 404
    mismatched = await client.get(
        f"{_report_path(review_a)}/{other_meta['id']}/download",
        headers=auth_header(tokens["reviewer"]),
    )
    assert mismatched.status_code == 404
    assert mismatched.json()["message"] == "报告快照不存在"
    mismatched_list = await _list(client, tokens["reviewer"], review_a)
    items = mismatched_list.json()["data"]["items"]
    assert all(item["id"] != other_meta["id"] for item in items)

    # 不存在的 snapshot id
    missing_snapshot = await client.get(
        f"{_report_path(review_a)}/00000000-0000-0000-0000-00000000beef/download",
        headers=auth_header(tokens["reviewer"]),
    )
    assert missing_snapshot.status_code == 404
    assert missing_snapshot.json()["message"] == "报告快照不存在"

    # 未认证
    client.cookies.clear()  # tokens fixture 登录时写入了浏览器 Cookie，先清掉再验证无凭证
    unauthenticated = await client.get(_report_path(review_a))
    assert unauthenticated.status_code == 401
    unauthenticated_create = await client.post(
        _report_path(review_a), json={"format": "md"}
    )
    assert unauthenticated_create.status_code == 401


async def test_permissions_readonly_can_read_but_not_freeze(client, tokens):
    review_id, _ = await _completed_review(client, tokens["reviewer"])
    meta = await _freeze_ok(
        client, tokens["reviewer"], review_id, {"format": "md", "template": "audit"}
    )

    # 只读审计员（review:read，无 review:write）：创建 403，列表/下载可用
    denied = await _freeze(
        client, tokens["auditor"], review_id, {"format": "md", "template": "audit"}
    )
    assert denied.status_code == 403, denied.text
    assert "review:write" in denied.json()["message"]

    listed = await _list(client, tokens["auditor"], review_id)
    assert listed.status_code == 200, listed.text
    assert listed.json()["data"]["total"] == 1
    assert listed.json()["data"]["items"][0]["id"] == meta["id"]

    downloaded = await _download(client, tokens["auditor"], review_id, meta["id"])
    assert downloaded.content
    assert hashlib.sha256(downloaded.content).hexdigest() == meta["sha256"]

    # 只读用户尝试冻结不产生新版本
    after = (await _list(client, tokens["reviewer"], review_id)).json()["data"]
    assert after["total"] == 1


async def test_snapshot_audit_events_metadata_only(client, tokens):
    review_id, _ = await _completed_review(client, tokens["reviewer"])
    meta = await _freeze_ok(
        client, tokens["reviewer"], review_id, {"format": "md", "template": "audit"}
    )

    audit = await client.get(
        "/api/v1/audit-logs",
        params={"event": "report_snapshot_created", "limit": 50},
        headers=auth_header(tokens["admin"]),
    )
    assert audit.status_code == 200, audit.text
    items = audit.json()["data"]["items"]
    matched = [item for item in items if item["detail"].get("snapshot_id") == meta["id"]]
    assert matched
    detail = matched[0]["detail"]
    assert detail["review_id"] == review_id
    assert detail["version"] == 1
    assert detail["format"] == "md"
    assert detail["template"] == "audit"
    assert detail["sha256"] == meta["sha256"]
    assert detail["size"] == meta["size_bytes"]
    assert "content" not in detail
    assert matched[0]["actor_email"] == "reviewer@idca.local"

    # 审计里不得出现报告正文
    body = (
        await _download(client, tokens["reviewer"], review_id, meta["id"])
    ).content.decode("utf-8")
    assert body not in json.dumps(detail, ensure_ascii=False)
    assert "风险明细" not in json.dumps(detail, ensure_ascii=False)

    downloaded = await _download(client, tokens["reviewer"], review_id, meta["id"])
    assert downloaded.status_code == 200
    audit = await client.get(
        "/api/v1/audit-logs",
        params={"event": "report_snapshot_downloaded", "limit": 50},
        headers=auth_header(tokens["admin"]),
    )
    assert audit.status_code == 200, audit.text
    items = audit.json()["data"]["items"]
    matched = [item for item in items if item["detail"].get("snapshot_id") == meta["id"]]
    assert matched
    detail = matched[0]["detail"]
    assert detail["version"] == 1
    assert detail["sha256"] == meta["sha256"]
    assert detail["size"] == meta["size_bytes"]
    assert "content" not in detail
    assert "风险明细" not in json.dumps(detail, ensure_ascii=False)


async def test_concurrent_version_conflict_retries(session, client, tokens, monkeypatch):
    review_id, _ = await _completed_review(client, tokens["reviewer"])
    first = await _freeze_ok(client, tokens["reviewer"], review_id, {"format": "md"})
    assert first["version"] == 1

    service = ReportSnapshotService(session)
    real_next = service._next_version
    calls = {"count": 0}

    async def flaky_next_version(tenant_id: str, review_id: str) -> int:
        calls["count"] += 1
        if calls["count"] <= 2:
            # 模拟两个并发请求都读到旧的最大版本
            return 1
        return await real_next(tenant_id, review_id)

    monkeypatch.setattr(service, "_next_version", flaky_next_version)
    snapshot = await service.create(
        tenant_id=TENANT_A,
        review_id=review_id,
        created_by="retry-test@idca.local",
        format="md",
        template="standard",
    )
    assert snapshot.version == 2
    assert calls["count"] == 3
    count = await session.scalar(
        select(func.count())
        .select_from(ReportSnapshot)
        .where(ReportSnapshot.review_id == review_id)
    )
    assert count == 2


async def test_version_conflict_exhaustion_returns_readable_error(
    session, client, tokens, monkeypatch
):
    review_id, _ = await _completed_review(client, tokens["reviewer"])
    await _freeze_ok(client, tokens["reviewer"], review_id, {"format": "md"})

    service = ReportSnapshotService(session)

    async def always_conflict(tenant_id: str, review_id: str) -> int:
        return 1

    async def no_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr(service, "_next_version", always_conflict)
    monkeypatch.setattr(snapshot_module.asyncio, "sleep", no_sleep)
    with pytest.raises(ReportSnapshotConflictError) as excinfo:
        await service.create(
            tenant_id=TENANT_A,
            review_id=review_id,
            created_by="retry-test@idca.local",
            format="md",
            template="standard",
        )
    assert excinfo.value.status_code == 409
    assert "稍后重试" in excinfo.value.message
    count = await session.scalar(
        select(func.count())
        .select_from(ReportSnapshot)
        .where(ReportSnapshot.review_id == review_id)
    )
    assert count == 1


async def test_concurrent_freeze_requests_assign_unique_versions(client, tokens):
    review_id, _ = await _completed_review(client, tokens["reviewer"])
    responses = await asyncio.gather(
        *[
            _freeze(client, tokens["reviewer"], review_id, {"format": "md"})
            for _ in range(4)
        ]
    )
    assert [response.status_code for response in responses] == [201] * 4, [
        response.text for response in responses
    ]
    versions = sorted(response.json()["data"]["version"] for response in responses)
    assert versions == [1, 2, 3, 4]
    page = (await _list(client, tokens["reviewer"], review_id)).json()["data"]
    assert page["total"] == 4
    assert [item["version"] for item in page["items"]] == [4, 3, 2, 1]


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


def test_migration_head_and_0093_chain():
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
    qa_feature = script.get_revision("0098_knowledge_qa_records")
    assert qa_feature is not None
    assert qa_feature.down_revision == "0097_law_impact_notices"
    parent = script.get_revision("0097_law_impact_notices")
    assert parent is not None
    assert parent.down_revision == "0096_revision_confirmations"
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
        "0098_knowledge_qa_records",
        "0097_law_impact_notices",
        "0096_revision_confirmations",
        "0095_revision_checks",
        "0094_report_snapshots",
        "0093_review_citation_snapshot",
        "0092_data_integrity",
    ]


def test_migration_upgrade_and_downgrade_on_temp_sqlite(tmp_path):
    root = Path(__file__).resolve().parents[1]
    db_file = tmp_path / "migrate.db"
    url = f"sqlite+aiosqlite:///{db_file.as_posix()}"

    upgraded = _alembic(root, url, "upgrade", "head")
    assert upgraded.returncode == 0, upgraded.stderr + upgraded.stdout

    with sqlite3.connect(db_file) as conn:
        assert conn.execute("select version_num from alembic_version").fetchall() == [
            ("0102_revision_check_amendments",)
        ]
        columns = {
            row[1]: row[2] for row in conn.execute("pragma table_info(report_snapshots)")
        }
        assert columns["content"] == "BLOB"
        assert columns["version"] == "INTEGER"
        assert columns["sha256"] == "VARCHAR(64)"
        assert columns["created_at"] == "DATETIME"
        # 唯一约束 (tenant_id, review_id, version) 由库级唯一索引兜底
        unique_columns = []
        for index in conn.execute("pragma index_list(report_snapshots)").fetchall():
            if index[2]:
                cols = tuple(
                    info[2]
                    for info in conn.execute(f"pragma index_info('{index[1]}')")
                )
                unique_columns.append(cols)
        assert ("tenant_id", "review_id", "version") in unique_columns
        indexes = {
            row[0]
            for row in conn.execute(
                "select name from sqlite_master where type='index' "
                "and tbl_name='report_snapshots'"
            )
        }
        assert {
            "ix_report_snapshots_tenant_id",
            "ix_report_snapshots_review_id",
            "ix_report_snapshots_tenant_review_created",
        } <= indexes
        # 唯一约束真实生效：同一 (tenant, review, version) 第二次插入失败
        insert_sql = (
            "insert into report_snapshots "
            "(id, tenant_id, review_id, version, format, template, filename, "
            "media_type, sha256, size_bytes, content, created_by) "
            "values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
        )
        row = (
            "snap-1",
            "tenant-1",
            "review-1",
            1,
            "md",
            "standard",
            "a-标准报告.md",
            "text/markdown; charset=utf-8",
            "0" * 64,
            3,
            b"abc",
            "tester@example.test",
        )
        conn.execute(insert_sql, row)
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(insert_sql, ("snap-2", *row[1:]))
        conn.rollback()

    downgraded = _alembic(
        root, url, "downgrade", "0093_review_citation_snapshot"
    )
    assert downgraded.returncode == 0, downgraded.stderr + downgraded.stdout
    with sqlite3.connect(db_file) as conn:
        assert conn.execute("select version_num from alembic_version").fetchall() == [
            ("0093_review_citation_snapshot",)
        ]
        assert (
            conn.execute(
                "select name from sqlite_master where name='report_snapshots'"
            ).fetchone()
            is None
        )
        assert (
            conn.execute(
                "select name from sqlite_master where type='index' "
                "and name like 'ix_report_snapshots%'"
            ).fetchall()
            == []
        )
        # 只回退 0094：0093 的引用快照列仍在
        finding_columns = {
            row[1] for row in conn.execute("pragma table_info(findings)")
        }
        assert {"law_code", "citation_snapshot"} <= finding_columns

    # 重新升级到 0094，验证 downgrade 后可再次升级
    reupgraded = _alembic(root, url, "upgrade", "0094_report_snapshots")
    assert reupgraded.returncode == 0, reupgraded.stderr + reupgraded.stdout
    with sqlite3.connect(db_file) as conn:
        assert conn.execute("select version_num from alembic_version").fetchall() == [
            ("0094_report_snapshots",)
        ]
        assert (
            conn.execute(
                "select name from sqlite_master where name='report_snapshots'"
            ).fetchone()
            is not None
        )


def test_migration_renders_postgres_ddl_offline(tmp_path):
    """离线生成 PostgreSQL DDL（不连接数据库）：验证 BYTEA/唯一约束/索引兼容。"""
    root = Path(__file__).resolve().parents[1]
    postgres_url = "postgresql+asyncpg://idca:idca@127.0.0.1:5432/idca"
    upgraded = _alembic(
        root,
        postgres_url,
        "upgrade",
        "0093_review_citation_snapshot:0094_report_snapshots",
        "--sql",
    )
    if upgraded.returncode != 0 and "asyncpg" in (upgraded.stderr or ""):
        pytest.skip("未安装 asyncpg，跳过离线 PostgreSQL DDL 渲染")
    assert upgraded.returncode == 0, upgraded.stderr + upgraded.stdout
    ddl = upgraded.stdout
    assert "CREATE TABLE report_snapshots" in ddl
    assert "content BYTEA NOT NULL" in ddl
    assert "CONSTRAINT uq_report_snapshots_tenant_review_version UNIQUE" in ddl
    assert "CREATE INDEX ix_report_snapshots_tenant_id" in ddl
    assert "CREATE INDEX ix_report_snapshots_review_id" in ddl
    assert "CREATE INDEX ix_report_snapshots_tenant_review_created" in ddl

    downgraded = _alembic(
        root,
        postgres_url,
        "downgrade",
        "0094_report_snapshots:0093_review_citation_snapshot",
        "--sql",
    )
    assert downgraded.returncode == 0, downgraded.stderr + downgraded.stdout
    assert "DROP TABLE report_snapshots" in downgraded.stdout
