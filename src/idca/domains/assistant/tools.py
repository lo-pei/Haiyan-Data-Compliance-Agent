"""对话助手只读工具注册表与调用闸门（CR-368）。

对齐 Claude Agent SDK 的 tool 概念：工具声明名称、用途、输入 schema，调用前
统一经过「允许清单 → 参数校验 → 权限校验 → 超时」闸门，失败以 is_error 的
工具结果返回给 agent loop，而不是把错误抛给前端连接。v1 只注册只读工具，
不向模型或本地规划器开放任何写入能力。
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.domains.law.service import retrieve_for_question, search_articles
from idca.platform.models import Document, Review

logger = logging.getLogger(__name__)

WorkspaceHandler = Callable[
    [AsyncSession, "ToolContext", BaseModel], Awaitable["ToolOutcome"]
]


@dataclass(frozen=True)
class ToolContext:
    """一次运行的工具调用上下文：租户/用户均来自登录态，不接受请求体覆盖。"""

    tenant_id: str
    user_id: str
    user_email: str
    permissions: frozenset[str] = field(default_factory=frozenset)
    is_superuser: bool = False

    def allows(self, permission: str | None) -> bool:
        if not permission or self.is_superuser:
            return True
        return permission in self.permissions


@dataclass(frozen=True)
class ToolOutcome:
    ok: bool
    summary: str
    data: dict[str, Any] = field(default_factory=dict)
    code: str = ""


@dataclass(frozen=True)
class ToolSpec:
    name: str
    title: str
    description: str
    args_model: type[BaseModel]
    handler: WorkspaceHandler
    permission: str | None = None
    read_only: bool = True
    timeout_seconds: float = 10.0

    def input_schema(self) -> dict[str, Any]:
        return self.args_model.model_json_schema()


class WorkspaceOverviewArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SearchLawArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=500)
    limit: int = Field(default=3, ge=1, le=5)


_STATUS_LABELS = {
    "completed": "已完成",
    "running": "审查中",
    "failed": "失败",
    "pending": "排队中",
}


async def _workspace_overview(
    session: AsyncSession, ctx: ToolContext, _args: BaseModel
) -> ToolOutcome:
    documents = await session.scalar(
        select(func.count()).select_from(Document).where(Document.tenant_id == ctx.tenant_id)
    )
    rows = await session.execute(
        select(Review.status, func.count())
        .where(Review.tenant_id == ctx.tenant_id)
        .group_by(Review.status)
    )
    counts = {str(status): int(count) for status, count in rows}
    total = sum(counts.values())
    recent_rows = await session.execute(
        select(
            Review.id,
            Review.document_filename,
            Review.status,
            Review.findings_count,
        )
        .where(Review.tenant_id == ctx.tenant_id)
        .order_by(Review.created_at.desc())
        .limit(3)
    )
    recent = [
        {
            "id": review_id,
            "document_filename": filename,
            "status": status,
            "status_label": _STATUS_LABELS.get(status, status),
            "findings_count": int(findings_count or 0),
        }
        for review_id, filename, status, findings_count in recent_rows
    ]
    active = counts.get("running", 0) + counts.get("pending", 0)
    parts = [
        f"已完成 {counts.get('completed', 0)} 条",
        f"进行中 {active} 条",
        f"失败 {counts.get('failed', 0)} 条",
    ]
    summary = (
        f"文档 {int(documents or 0)} 份 · 审查 {total} 条"
        f"（{'，'.join(parts)}）"
    )
    if recent:
        top = recent[0]
        summary += f" · 最近：{top['document_filename'] or '未命名文档'}（{top['status_label']}）"
    return ToolOutcome(
        ok=True,
        summary=summary,
        data={
            "document_count": int(documents or 0),
            "review_total": total,
            "review_status_counts": counts,
            "recent_reviews": recent,
        },
    )


_CN_DIGITS = "零一二三四五六七八九"


def _int_to_chinese(value: int) -> str:
    if value < 10:
        return _CN_DIGITS[value]
    if value < 20:
        return "十" + (_CN_DIGITS[value - 10] if value > 10 else "")
    if value < 100:
        tail = _CN_DIGITS[value % 10] if value % 10 else ""
        return f"{_CN_DIGITS[value // 10]}十{tail}"
    if value < 1000:
        tail = ""
        rest = value % 100
        if rest:
            if rest < 10:
                tail = f"零{_CN_DIGITS[rest]}"
            elif rest < 20:
                tail = f"一{_int_to_chinese(rest)}"
            else:
                tail = _int_to_chinese(rest)
        return f"{_CN_DIGITS[value // 100]}百{tail}"
    return str(value)


def _article_no_from_text(text: str) -> str:
    match = re.search(r"第\s*([0-9０-９]+|[零一二三四五六七八九十百两]+)\s*条", text)
    if not match:
        return ""
    raw = match.group(1).translate(str.maketrans("０１２３４５６７８９", "0123456789"))
    if raw.isdigit():
        return f"第{_int_to_chinese(int(raw))}条"
    return f"第{raw.replace('两', '二')}条"


def _law_code_from_text(text: str) -> str:
    if "个人信息保护法" in text or "个保法" in text:
        return "PIPL"
    if "数据安全法" in text:
        return "DSL"
    if "网络安全法" in text:
        return "CSL"
    return ""


async def _search_law_articles(
    session: AsyncSession, _ctx: ToolContext, args: BaseModel
) -> ToolOutcome:
    assert isinstance(args, SearchLawArgs)
    law_code = _law_code_from_text(args.query)
    article_no = _article_no_from_text(args.query)
    if article_no:
        # 明确问「第 X 条」时先按条号精确命中，避免常见二元组把候选扩到上百条。
        hits, total = await search_articles(
            session, law_code=law_code, article_no=article_no, limit=args.limit
        )
    else:
        hits, total = await retrieve_for_question(
            session, question=args.query, law_code=law_code, limit=args.limit
        )
    items = [
        {
            "id": hit.id,
            "law_code": hit.law_code,
            "law_name": hit.law_name,
            "article_no": hit.article_no,
            "topic": hit.topic,
            "snippet": re.sub(r"\s+", " ", hit.content).strip()[:180],
        }
        for hit in hits
    ]
    if items:
        top = items[0]
        summary = (
            f"命中候选 {total} 条 · 最相关：{top['law_name']}{top['article_no']}"
            f"（{top['topic']}）"
        )
    else:
        summary = "未检索到直接相关的条文"
    return ToolOutcome(
        ok=True,
        summary=summary,
        data={"total": total, "hits": items},
    )


TOOL_SPECS: dict[str, ToolSpec] = {
    spec.name: spec
    for spec in (
        ToolSpec(
            name="workspace_overview",
            title="查看合规工作区概览",
            description="读取当前租户的文档数、审查状态分布和最近三条审查记录（只读聚合）。",
            args_model=WorkspaceOverviewArgs,
            handler=_workspace_overview,
            permission="review:read",
        ),
        ToolSpec(
            name="search_law_articles",
            title="检索相关法规条文",
            description="按问题检索内置的三部法律条文，返回最相关的若干条（只读）。",
            args_model=SearchLawArgs,
            handler=_search_law_articles,
            permission="law:read",
        ),
    )
}


async def execute_tool(
    session: AsyncSession, ctx: ToolContext, name: str, raw_args: dict[str, Any] | None = None
) -> ToolOutcome:
    """调用闸门：未知工具 / 参数非法 / 缺权限 / 超时 / 异常都转成 is_error 结果。"""
    spec = TOOL_SPECS.get(name)
    if spec is None:
        return ToolOutcome(ok=False, code="unknown_tool", summary="工具不在允许清单中")
    try:
        args = spec.args_model.model_validate(raw_args or {})
    except ValidationError:
        return ToolOutcome(ok=False, code="invalid_arguments", summary="工具参数校验失败")
    if not ctx.allows(spec.permission):
        return ToolOutcome(
            ok=False,
            code="permission_denied",
            summary=f"当前账号无权调用此工具（缺少 {spec.permission}）",
        )
    try:
        return await asyncio.wait_for(
            spec.handler(session, ctx, args), timeout=spec.timeout_seconds
        )
    except TimeoutError:
        logger.warning("assistant tool timed out: %s", name)
        return ToolOutcome(ok=False, code="timeout", summary="工具执行超时")
    except Exception:
        logger.exception("assistant tool failed: %s", name)
        return ToolOutcome(ok=False, code="execution_failed", summary="工具执行失败")
