"""对话页合规助手：POST /api/v1/assistant/runs（SSE 流式，CR-368）。

登录用户可用（沿用现有对话页对所有登录用户的开放口径）。本路由不接受
tenant_id / 权限等客户端字段，工具权限与租户上下文全部从登录态推导。
"""

from collections.abc import AsyncIterator

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from idca.api.deps import CurrentUser, audit_context
from idca.domains.assistant.contracts import AssistantRunRequest
from idca.domains.assistant.runtime import (
    principal_from_user,
    stream_assistant_run,
)

router = APIRouter(prefix="/assistant", tags=["assistant"])


@router.post("/runs")
async def create_assistant_run(
    request: Request,
    payload: AssistantRunRequest,
    user: CurrentUser,
) -> StreamingResponse:
    """返回 SSE：每行 `data: {json}`，形状对齐 Agent SDK 的核心消息类型。"""
    principal = principal_from_user(user)
    ctx = audit_context(request)

    async def events() -> AsyncIterator[str]:
        async for chunk in stream_assistant_run(payload, principal, ctx):
            yield chunk

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
