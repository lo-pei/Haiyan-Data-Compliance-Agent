"""服务端上下文压缩（CR-373）。

把较早的 `assistant_runs` 折叠为 `assistant_sessions.history_summary`，并把
这些运行标记 `compacted`：它们仍保留在数据库里供审计/回溯，但
`load_history_messages()` 不再把它们送进模型上下文。

优先用已配置的模型生成摘要（不传 tools，不会触发工具）；模型不可用/失败时
退化为确定性的规则提取摘要。压缩前需要会话没有运行中的请求。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from idca.domains.assistant.sessions import _now, require_session, runs_for_session
from idca.platform.errors import AssistantRunConflictError, InvalidPayloadError
from idca.platform.models import AssistantRun

logger = logging.getLogger(__name__)

DEFAULT_KEEP_LAST = 6
MIN_KEEP_LAST = 2
MAX_KEEP_LAST = 20
MAX_SUMMARY_CHARS = 2000
_TRANSCRIPT_MAX_CHARS = 6000


@dataclass
class CompressionResult:
    compressed: bool
    summarized_runs: int = 0
    kept_runs: int = 0
    method: str = "none"
    summary: str = ""
    usage: dict[str, Any] | None = None
    summary_chars: int = 0


def _reply_body(run: AssistantRun) -> str:
    reply = run.reply if isinstance(run.reply, dict) else None
    return str(reply.get("body") or "").strip() if reply else ""


def build_transcript(runs: list[AssistantRun]) -> str:
    lines: list[str] = []
    for run in runs:
        user_text = (run.user_text or "").strip()
        if user_text:
            lines.append(f"用户：{user_text[:800]}")
        body = _reply_body(run)
        if body:
            lines.append(f"助手：{body[:800]}")
        if run.error_message:
            lines.append(f"（该轮未完成：{run.error_message[:120]}）")
    text = "\n".join(lines)
    if len(text) > _TRANSCRIPT_MAX_CHARS:
        return text[:_TRANSCRIPT_MAX_CHARS] + "\n…（更早内容已截断）"
    return text


def deterministic_summary(runs: list[AssistantRun]) -> str:
    lines = [f"此前 {len(runs)} 轮对话的压缩摘要（规则提取，未经模型改写）："]
    for run in runs:
        user_text = " ".join((run.user_text or "").split())
        if user_text:
            lines.append(f"· 用户：{user_text[:140]}")
        body = " ".join(_reply_body(run).split())
        if body:
            lines.append(f"  助手：{body[:180]}")
    text = "\n".join(lines)
    if len(text) > MAX_SUMMARY_CHARS:
        text = text[: MAX_SUMMARY_CHARS - 16] + "\n…（摘要已截断）"
    return text


def _combine_summary(previous: str, new_summary: str) -> str:
    previous = (previous or "").strip()
    new_summary = (new_summary or "").strip()[:MAX_SUMMARY_CHARS]
    if not previous:
        return new_summary[:MAX_SUMMARY_CHARS]
    if not new_summary:
        return previous[:MAX_SUMMARY_CHARS]
    budget = MAX_SUMMARY_CHARS - len(new_summary) - 2
    if budget <= 0:
        return new_summary[:MAX_SUMMARY_CHARS]
    old_part = previous[-budget:].strip() if len(previous) > budget else previous
    return (old_part + "\n\n" + new_summary).strip()[:MAX_SUMMARY_CHARS]


async def llm_summary(
    client: Any, transcript: str, previous: str
) -> tuple[str, dict[str, Any] | None]:
    """调用模型生成摘要；返回 (摘要文本, provider usage)。不用 tools。"""
    system = (
        "你是对话压缩器。把给出的多轮合规助手对话压缩为可继续对话的中文摘要。"
        "只保留：已确认的事实/数字/法条条号、用户偏好、未决问题、下一步；"
        "不要编造，不要输出寒暄或 Markdown 大标题，不要调用工具。"
        f"摘要不超过 {MAX_SUMMARY_CHARS} 字。"
    )
    user = (
        "已有摘要（如有请合并保留其中的未决事项）：\n"
        + (previous or "（无）")
        + "\n\n待压缩对话：\n"
        + transcript
    )
    message = await client.complete_chat(
        [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        tools=None,
    )
    if not isinstance(message, dict):
        raise ValueError("summary message is not an object")
    content = message.get("content")
    if not isinstance(content, str) or not content.strip():
        raise ValueError("summary model returned no content")
    usage = getattr(client, "last_usage", None)
    return content.strip()[:MAX_SUMMARY_CHARS], usage if isinstance(usage, dict) else None


async def compress_session(
    session: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    session_id: str,
    keep_last: int = DEFAULT_KEEP_LAST,
    client: Any = None,
) -> CompressionResult:
    """压缩会话中较早的轮次；保留最近 keep_last 条活跃运行。"""
    if keep_last < MIN_KEEP_LAST or keep_last > MAX_KEEP_LAST:
        raise InvalidPayloadError(f"keep_last 必须在 {MIN_KEEP_LAST}–{MAX_KEEP_LAST} 之间")
    row = await require_session(session, tenant_id, user_id, session_id)
    if row.active_run_id:
        raise AssistantRunConflictError("当前会话有运行中的请求，请先等待完成或停止")
    runs = await runs_for_session(session, session_id)
    active = [run for run in runs if not run.compacted]
    if len(active) <= keep_last:
        return CompressionResult(compressed=False, kept_runs=len(active))

    older = active[:-keep_last]
    kept = active[-keep_last:]
    transcript = build_transcript(older)
    previous = (row.history_summary or "").strip()
    method = "deterministic"
    usage: dict[str, Any] | None = None
    summary = ""
    if client is not None and transcript.strip():
        try:
            summary, usage = await llm_summary(client, transcript, previous)
            method = "llm"
        except Exception:
            logger.warning(
                "assistant context compression llm failed, fallback deterministic",
                exc_info=True,
            )
            summary = deterministic_summary(older)
    else:
        summary = deterministic_summary(older)

    for run in older:
        run.compacted = True
    row.history_summary = _combine_summary(previous, summary)
    row.updated_at = _now()
    await session.commit()
    return CompressionResult(
        compressed=True,
        summarized_runs=len(older),
        kept_runs=len(kept),
        method=method,
        summary=summary,
        usage=usage,
        summary_chars=len(row.history_summary),
    )
