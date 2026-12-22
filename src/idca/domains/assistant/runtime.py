"""对话助手运行时：本地 / 模型规划器 + 只读工具 + SDK 形状的流事件（CR-368）。

事件形状参考 Claude Agent SDK 的五类核心消息（system / assistant / user /
stream_event / result），并附带前端需要的 reply / title / actions 扩展字段。
默认决策者是确定性 `match_intent`（本地规划器）；`IDCA_ASSISTANT_LLM_ENABLED`
打开且 LLM 已配置时，改用 OpenAI 兼容 Chat Completions 的 tool-calling loop
（模型可多次请求只读工具，直到给出最终文本），失败自动回落本地规划器。
工具调用、权限拒绝、审计与流式输出都是真实的服务端行为。
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from idca.domains.assistant.contracts import AssistantRunRequest
from idca.domains.assistant.planner import Intent, match_intent
from idca.domains.assistant.tools import (
    TOOL_SPECS,
    ToolContext,
    ToolOutcome,
    execute_tool,
)
from idca.llm import LLMError, build_llm_client
from idca.platform.audit import AuditContext, record_audit
from idca.platform.config import get_settings
from idca.platform.db import get_session_factory, set_tenant_context
from idca.platform.models import User

logger = logging.getLogger(__name__)

# 本地规划器没有模型推理耗时；给很小的停顿让「思考 → 工具 → 文本」阶段在
# 浏览器 render 周期中可见。真实 LLM planner 将有真实网络流式延迟。
_PHASE_PAUSE_SECONDS = 0.16
_CHUNK_PAUSE_SECONDS = 0.012
_TEXT_CHUNK_CHARS = 24


@dataclass(frozen=True)
class AgentPrincipal:
    """在请求依赖会话关闭前冻结出来的身份快照。"""

    tenant_id: str
    user_id: str
    user_email: str
    permissions: frozenset[str] = frozenset()
    is_superuser: bool = False

    def tool_context(self) -> ToolContext:
        return ToolContext(
            tenant_id=self.tenant_id,
            user_id=self.user_id,
            user_email=self.user_email,
            permissions=self.permissions,
            is_superuser=self.is_superuser,
        )


def principal_from_user(user: User) -> AgentPrincipal:
    permissions = frozenset(
        permission
        for role in user.roles
        for permission in (role.permissions or [])
    )
    return AgentPrincipal(
        tenant_id=user.tenant_id,
        user_id=user.id,
        user_email=user.email,
        permissions=permissions,
        is_superuser=bool(user.is_superuser),
    )


def _sse(payload: dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False, separators=(',', ':'))}\n\n"


def _assistant_block(block: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "assistant",
        "message": {"role": "assistant", "content": [block]},
    }


def _user_tool_result(
    spec_name: str, title: str, tool_use_id: str, outcome: ToolOutcome
) -> dict[str, Any]:
    return {
        "type": "user",
        "message": {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": tool_use_id,
                    "name": spec_name,
                    "title": title,
                    "content": outcome.summary,
                    "is_error": not outcome.ok,
                    "code": outcome.code,
                    "data": outcome.data,
                }
            ],
        },
    }


def _chunks(text: str, size: int = _TEXT_CHUNK_CHARS) -> list[str]:
    return [text[index : index + size] for index in range(0, len(text), size)]


def build_reply(intent: Intent, outcome: ToolOutcome) -> dict[str, Any]:
    """把流程入口与真实工具结果拼成最终回复（不含模型生成内容）。"""
    body = intent.body
    if outcome.ok and intent.tool == "workspace_overview":
        data = outcome.data
        documents = int(data.get("document_count", 0))
        total = int(data.get("review_total", 0))
        counts = data.get("review_status_counts") or {}
        completed = int(counts.get("completed", 0))
        active = int(counts.get("running", 0)) + int(counts.get("pending", 0))
        failed = int(counts.get("failed", 0))
        if documents or total:
            body += (
                f"\n\n当前工作区：文档 {documents} 份，审查 {total} 条"
                f"（已完成 {completed}，进行中 {active}，失败 {failed}）。"
            )
            recent = data.get("recent_reviews") or []
            if recent:
                lines = [
                    f"· {item.get('document_filename') or '未命名文档'} — "
                    f"{item.get('status_label') or item.get('status')}，"
                    f"风险项 {int(item.get('findings_count', 0))} 条"
                    for item in recent
                ]
                body += "\n最近审查：\n" + "\n".join(lines)
        else:
            body += "\n\n当前工作区还没有文档或审查记录，可从下方入口开始。"
    elif outcome.ok and intent.tool == "search_law_articles":
        data = outcome.data
        hits = data.get("hits") or []
        total = int(data.get("total", 0))
        if hits:
            body += (
                f"\n\n共命中 {total} 条候选条文"
                f"（按相关度展示前 {len(hits)} 条）："
            )
            for hit in hits:
                body += (
                    f"\n· 《{hit.get('law_name', '')}》{hit.get('article_no', '')}"
                    f" · {hit.get('topic', '')}\n  {hit.get('snippet', '')}"
                )
            body += "\n\n以上为检索线索，正式引用请以官方发布文本为准。"
        else:
            body += "\n\n未检索到直接相关的条文；可以换用更具体的关键词再试。"
    if not outcome.ok:
        body += f"\n\n未能读取数据：{outcome.summary}。"
    return {
        "title": intent.title,
        "body": body,
        "actions": [{"label": label, "href": href} for label, href in intent.actions],
    }


async def _write_audit(
    principal: AgentPrincipal,
    context: AuditContext,
    *,
    event: str,
    detail: dict[str, Any],
) -> None:
    try:
        async with get_session_factory()() as session:
            await set_tenant_context(session, principal.tenant_id)
            await record_audit(
                session,
                event=event,
                context=context,
                tenant_id=principal.tenant_id,
                actor_id=principal.user_id,
                actor_email=principal.user_email,
                detail=detail,
            )
    except Exception:
        logger.warning("assistant audit write failed: %s", event, exc_info=True)


async def stream_local_assistant_run(
    payload: AssistantRunRequest,
    principal: AgentPrincipal,
    audit_ctx: AuditContext,
) -> AsyncIterator[str]:
    """SSE 事件流：init → thinking → tool_use → tool_result → text → result。"""
    run_id = f"run_{uuid.uuid4().hex[:16]}"
    session_id = payload.session_id or f"asst_{uuid.uuid4().hex[:16]}"
    started = time.perf_counter()
    text = payload.messages[-1].text.strip()
    intent = match_intent(text)
    spec = TOOL_SPECS[intent.tool]
    tool_use_id = f"toolu_{uuid.uuid4().hex[:16]}"
    tool_input: dict[str, Any] = {}
    if intent.tool == "search_law_articles":
        tool_input = {"query": text[:500], "limit": 3}

    init_event: dict[str, Any] = {
        "type": "system",
        "subtype": "init",
        "run_id": run_id,
        "session_id": session_id,
        "model": "idca-local-planner",
        "provider": "local",
        "permission_mode": "read_only",
        "tools": list(TOOL_SPECS),
    }
    first_thought = (
        "已识别为法规检索任务，正在检索相关法律条文…"
        if intent.tool == "search_law_articles"
        else "正在理解你的合规任务，查看当前工作区概览…"
    )
    audit_detail: dict[str, Any] = {
        "run_id": run_id,
        "engine": "local",
        "intent": intent.key,
        "tool": spec.name,
        "chars_in": len(text),
        "message_count": len(payload.messages),
    }
    result_written = False
    try:
        yield _sse(init_event)
        yield _sse(_assistant_block({"type": "thinking", "thinking": first_thought}))
        await asyncio.sleep(_PHASE_PAUSE_SECONDS)
        yield _sse(
            _assistant_block(
                {
                    "type": "tool_use",
                    "id": tool_use_id,
                    "name": spec.name,
                    "title": spec.title,
                    "input": tool_input,
                }
            )
        )
        async with get_session_factory()() as session:
            await set_tenant_context(session, principal.tenant_id)
            outcome = await execute_tool(
                session, principal.tool_context(), spec.name, tool_input
            )
        yield _sse(_user_tool_result(spec.name, spec.title, tool_use_id, outcome))
        await asyncio.sleep(_PHASE_PAUSE_SECONDS / 2)
        if outcome.ok:
            second_thought = (
                "已取得相关条文，正在整理引用与下一步入口。"
                if intent.tool == "search_law_articles"
                else "已取得工作区概览，正在整理结论与入口建议。"
            )
        else:
            second_thought = "工具调用未成功，正在整理可用的入口建议。"
        yield _sse(_assistant_block({"type": "thinking", "thinking": second_thought}))
        await asyncio.sleep(_PHASE_PAUSE_SECONDS / 2)

        reply = build_reply(intent, outcome)
        for chunk in _chunks(reply["body"]):
            yield _sse(
                {
                    "type": "stream_event",
                    "event": {
                        "type": "content_block_delta",
                        "index": 0,
                        "delta": {"type": "text_delta", "text": chunk},
                    },
                }
            )
            await asyncio.sleep(_CHUNK_PAUSE_SECONDS)
        yield _sse(_assistant_block({"type": "text", "text": reply["body"]}))
        duration_ms = int((time.perf_counter() - started) * 1000)
        audit_detail.update(
            {
                "duration_ms": duration_ms,
                "tool_ok": outcome.ok,
                "tool_code": outcome.code,
                "reply_chars": len(reply["body"]),
            }
        )
        await _write_audit(
            principal, audit_ctx, event="assistant_run_completed", detail=audit_detail
        )
        result_written = True
        yield _sse(
            {
                "type": "result",
                "subtype": "success",
                "is_error": False,
                "run_id": run_id,
                "session_id": session_id,
                "duration_ms": duration_ms,
                "num_turns": 2,
                "result": reply["body"],
                "reply": reply,
                "engine": "local",
                "intent": intent.key,
                "tool_calls": [
                    {"name": spec.name, "ok": outcome.ok, "code": outcome.code}
                ],
                "usage": None,
            }
        )
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception("assistant run failed: run_id=%s", run_id)
        if not result_written:
            await _write_audit(
                principal,
                audit_ctx,
                event="assistant_run_failed",
                detail={**audit_detail, "error": "runtime_error"},
            )
        yield _sse(
            {
                "type": "result",
                "subtype": "error_during_execution",
                "is_error": True,
                "run_id": run_id,
                "session_id": session_id,
                "duration_ms": int((time.perf_counter() - started) * 1000),
                "num_turns": 2,
                "errors": ["助手服务暂时不可用，请稍后重试"],
                "reply": None,
                "engine": "local",
            }
        )


_MODEL_SYSTEM_PROMPT = (
    "你是 IDCA 智能数据合规助手。你只能使用提供的只读工具查看当前租户的数据，"
    "不得编造法条、数字或工具没有返回的信息。\n"
    "需要了解当前工作区（文档、审查数量与最近审查）时调用 workspace_overview；"
    "需要检索法律条文时调用 search_law_articles。\n"
    "工具结果已经以 tool 消息返回。请用简洁中文直接回答用户并给出可操作的下一步；"
    "若工具返回权限不足或失败，如实说明，不要假设数据存在。"
    "你不具备写入、删除、修改或对外发送数据的能力，不要声称执行过这些动作。"
)


def _model_tool_definitions() -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": spec.name,
                "description": spec.description,
                "parameters": spec.input_schema(),
            },
        }
        for spec in TOOL_SPECS.values()
    ]


async def stream_model_assistant_run(
    payload: AssistantRunRequest,
    principal: AgentPrincipal,
    audit_ctx: AuditContext,
    client: Any,
) -> AsyncIterator[str]:
    """模型 tool-calling loop：模型可多次请求工具，执行结果回填后继续规划。

    模型通道不可用、调用失败或超过 max_turns 仍未给出最终文本时，发一条
    「切换本地流程规划」的思考事件后整体回落本地规划器（只读，无副作用）。
    """
    run_id = f"run_{uuid.uuid4().hex[:16]}"
    session_id = payload.session_id or f"asst_{uuid.uuid4().hex[:16]}"
    started = time.perf_counter()
    text = payload.messages[-1].text.strip()
    intent = match_intent(text)
    model_name = str(getattr(client, "model", "") or "")
    settings = get_settings()
    max_turns = int(settings.assistant_max_turns)
    tools = _model_tool_definitions()
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": _MODEL_SYSTEM_PROMPT},
        *[{"role": item.role, "content": item.text} for item in payload.messages],
    ]
    tool_logs: list[dict[str, Any]] = []
    final_text = ""
    turns = 0

    yield _sse(
        {
            "type": "system",
            "subtype": "init",
            "run_id": run_id,
            "session_id": session_id,
            "model": model_name or "llm",
            "provider": "model-tool-loop",
            "permission_mode": "read_only",
            "tools": list(TOOL_SPECS),
        }
    )
    try:
        for turns in range(1, max_turns + 1):
            yield _sse(
                _assistant_block(
                    {
                        "type": "thinking",
                        "thinking": f"正在让模型规划第 {turns} 步…",
                    }
                )
            )
            message = await client.complete_chat(messages, tools=tools)
            if not isinstance(message, dict):
                raise LLMError("模型返回的 message 不是对象")
            raw_content = message.get("content")
            content = raw_content.strip() if isinstance(raw_content, str) else ""
            tool_calls = message.get("tool_calls")
            if not isinstance(tool_calls, list):
                tool_calls = []
            if content and tool_calls:
                # 模型在调用工具前给出的简短说明，可作为过程摘要展示。
                yield _sse(
                    _assistant_block({"type": "thinking", "thinking": content[:600]})
                )
            if not tool_calls:
                final_text = content
                break
            messages.append(
                {
                    "role": "assistant",
                    "content": content or None,
                    "tool_calls": tool_calls,
                }
            )
            for call in tool_calls:
                if not isinstance(call, dict):
                    continue
                function = call.get("function") or {}
                name = str(function.get("name") or "")
                raw_args = function.get("arguments") or "{}"
                try:
                    parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                except (json.JSONDecodeError, TypeError):
                    parsed_args = {}
                args = parsed_args if isinstance(parsed_args, dict) else {}
                call_id = str(call.get("id") or f"toolu_{uuid.uuid4().hex[:16]}")
                spec = TOOL_SPECS.get(name)
                title = spec.title if spec else name
                yield _sse(
                    _assistant_block(
                        {
                            "type": "tool_use",
                            "id": call_id,
                            "name": name,
                            "title": title,
                            "input": args,
                        }
                    )
                )
                async with get_session_factory()() as session:
                    await set_tenant_context(session, principal.tenant_id)
                    outcome = await execute_tool(
                        session, principal.tool_context(), name, args
                    )
                yield _sse(_user_tool_result(name, title, call_id, outcome))
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call_id,
                        "content": json.dumps(
                            {
                                "ok": outcome.ok,
                                "summary": outcome.summary,
                                "data": outcome.data,
                            },
                            ensure_ascii=False,
                        ),
                    }
                )
                tool_logs.append(
                    {"name": name, "ok": outcome.ok, "code": outcome.code}
                )
        if not final_text:
            raise LLMError("模型未返回最终文本")
    except Exception as exc:
        logger.warning("assistant model planner fallback: %s", exc)
        yield _sse(
            _assistant_block(
                {
                    "type": "thinking",
                    "thinking": "模型规划暂不可用或未完成，切换为本地流程规划。",
                }
            )
        )
        async for chunk in stream_local_assistant_run(payload, principal, audit_ctx):
            yield chunk
        return

    title = intent.title if intent.key != "fallback" else "合规助手答复"
    reply = {
        "title": title,
        "body": final_text,
        "actions": [{"label": label, "href": href} for label, href in intent.actions]
        if intent.key != "fallback"
        else [],
    }
    for chunk in _chunks(final_text):
        yield _sse(
            {
                "type": "stream_event",
                "event": {
                    "type": "content_block_delta",
                    "index": 0,
                    "delta": {"type": "text_delta", "text": chunk},
                },
            }
        )
        await asyncio.sleep(_CHUNK_PAUSE_SECONDS)
    yield _sse(_assistant_block({"type": "text", "text": final_text}))
    duration_ms = int((time.perf_counter() - started) * 1000)
    await _write_audit(
        principal,
        audit_ctx,
        event="assistant_run_completed",
        detail={
            "run_id": run_id,
            "engine": "llm",
            "model": model_name,
            "intent": intent.key,
            "turns": turns,
            "tools": tool_logs,
            "tool_calls": len(tool_logs),
            "duration_ms": duration_ms,
            "chars_in": len(text),
            "reply_chars": len(final_text),
        },
    )
    yield _sse(
        {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "run_id": run_id,
            "session_id": session_id,
            "duration_ms": duration_ms,
            "num_turns": turns,
            "result": final_text,
            "reply": reply,
            "engine": "llm",
            "model": model_name,
            "intent": intent.key,
            "tool_calls": tool_logs,
            "usage": None,
        }
    )


async def stream_assistant_run(
    payload: AssistantRunRequest,
    principal: AgentPrincipal,
    audit_ctx: AuditContext,
) -> AsyncIterator[str]:
    """按配置选择模型规划器或本地规划器（默认本地；模型失败在内部回落）。"""
    settings = get_settings()
    client = build_llm_client() if settings.assistant_llm_enabled else None
    if client is not None:
        async for chunk in stream_model_assistant_run(
            payload, principal, audit_ctx, client
        ):
            yield chunk
        return
    async for chunk in stream_local_assistant_run(payload, principal, audit_ctx):
        yield chunk
