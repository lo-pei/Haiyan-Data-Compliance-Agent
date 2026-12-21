"""提示词优化按钮接口：元提示改写 + 模板兜底（CR-353）。

边界（写死）：
- 请求只带「当前输入框文本 + 当前对话摘录 + 当前项目名」；上下文只来自请求体，
  服务端不查询任何历史对话 / 审查记录 / 其它项目数据；
- 账号偏好按登录用户本人（user.id）读取，请求体里的身份字段一律忽略；
- 不持久化草稿、上下文、偏好与结果正文，只写一条元数据审计 `prompt.optimize`。
"""

from time import perf_counter

import httpx
from fastapi import APIRouter, Request

from idca.api.deps import CurrentUser, SessionDep, audit_context
from idca.api.schemas import ApiResponse, PromptOptimizeRead, PromptOptimizeRequest
from idca.domains.prompts import service
from idca.domains.prompts.quota import consume_daily_quota
from idca.domains.prompts.ratelimit import check_user_rate_limit
from idca.llm import LLMError, build_prompt_optimizer
from idca.platform.audit import record_audit
from idca.platform.config import get_settings
from idca.platform.errors import InvalidPayloadError

router = APIRouter(prefix="/prompts", tags=["prompts"])


def _degrade_reason(exc: Exception) -> str:
    """模型失败归类：输出结构/解析问题记 invalid_output，其余（HTTP/超时/网络）记 model_error。"""
    if isinstance(exc, LLMError) and "模型调用失败" not in str(exc):
        return "invalid_output"
    return "model_error"


@router.post("/optimize", response_model=ApiResponse[PromptOptimizeRead])
async def optimize_prompt(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    payload: PromptOptimizeRequest,
) -> ApiResponse[PromptOptimizeRead]:
    """优化输入框草稿：LLM 元提示改写（主）→ 未启用 / 模型失败时模板扩写兜底。"""
    trace_id = getattr(request.state, "trace_id", "")
    settings = get_settings()
    content = payload.content.strip()
    if not content:
        raise InvalidPayloadError("请输入要优化的内容")
    max_input = settings.prompt_optimize_max_input_chars
    if len(content) > max_input:
        raise InvalidPayloadError(f"草稿过长（上限 {max_input} 字），请精简后再试")

    # 按用户限流：放行即计数，失败也计数，避免对故障模型的连续敲击
    check_user_rate_limit(user.id, settings.prompt_optimize_rate_limit_per_minute)
    # 每日额度（CR-356）：超限 429（Retry-After 到 UTC 日界）；放行即自增
    await consume_daily_quota(
        session,
        tenant_id=user.tenant_id,
        user_id=user.id,
        quota=settings.prompt_optimize_daily_quota,
    )

    started = perf_counter()
    channel = build_prompt_optimizer() if settings.prompt_optimize_enabled else None
    result = None
    engine = "template"
    model = ""
    prompt_version = service.TEMPLATE_VERSION
    degraded_reason = ""
    context_turns = 0
    context_chars = 0
    preferences_used = False

    if channel is not None:
        # 受限上下文：只来自本次请求体（前端只送当前对话与当前项目名），服务端再截断
        context = payload.context
        context_text, context_turns, context_chars = service.build_context_text(
            project=context.project if context else "",
            conversation=[(turn.role, turn.text) for turn in context.conversation]
            if context
            else [],
            max_turns=settings.prompt_optimize_context_max_turns,
            max_chars=settings.prompt_optimize_context_max_chars,
        )
        # 账号偏好：只读登录用户本人（user.id）的一行，不读他人
        prefs_text, preferences_used = service.format_preferences(
            await service.load_user_preferences(session, user.id)
        )
        try:
            result = await channel.optimize(
                content, context=context_text, preferences=prefs_text
            )
            engine = "llm"
            model = channel.model
            prompt_version = channel.prompt_version
        except (LLMError, httpx.HTTPError) as exc:
            # 模型侧任何失败都降级到模板引擎：不返回 5xx，按钮永远有结果
            degraded_reason = _degrade_reason(exc)
            result = None

    if result is None:
        optimized = service.optimize_fallback(content)
        changes: list[str] = []
        questions: list[str] = []
        intent = "other"
    else:
        optimized = result.optimized
        changes = result.changes
        questions = result.questions
        intent = result.intent

    duration_ms = int((perf_counter() - started) * 1000)
    await record_audit(
        session,
        event="prompt.optimize",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            # 只记元数据：不记草稿、上下文、偏好与结果正文
            "engine": engine,
            "chars_in": len(content),
            "chars_out": len(optimized),
            "duration_ms": duration_ms,
            "model": model,
            "prompt_version": prompt_version,
            "context_turns": context_turns,
            "context_chars": context_chars,
            "preferences_used": preferences_used,
            "degraded": bool(degraded_reason),
        },
    )
    return ApiResponse(
        data=PromptOptimizeRead(
            optimized=optimized,
            engine=engine,
            changes=changes,
            questions=questions,
            intent=intent,
            model=model,
            prompt_version=prompt_version,
            duration_ms=duration_ms,
            degraded_reason=degraded_reason,
            context_turns=context_turns,
            context_chars=context_chars,
            preferences_used=preferences_used,
        ),
        trace_id=trace_id,
    )