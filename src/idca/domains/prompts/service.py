"""提示词优化：模板兜底引擎、上下文截断与账号偏好读取（CR-353）。

- 模板引擎 `template-v1`：把 CR-342 的前端本地扩写迁到服务端，LLM 未启用或失败时兜底；
- 上下文：只来自请求体中的当前对话摘录与当前项目名，服务端再次按预算截断，
  不查询任何历史对话、审查记录或其它项目数据；
- 账号偏好：按登录用户本人（user_id）读取 `user_assistant_prefs`，不读他人。
"""

from sqlalchemy.ext.asyncio import AsyncSession

from idca.domains.auth.preferences import get_preferences
from idca.platform.models import UserAssistantPrefs

TEMPLATE_VERSION = "template-v1"
FALLBACK_PREFIX = "请以合规专员的视角处理以下任务："
FALLBACK_SUFFIX = "。要求：先说明所属合规流程，再列出需要准备的材料与下一步操作。"
PROJECT_MAX_CHARS = 100
EMPTY_BLOCK = "（无）"


def optimize_fallback(content: str) -> str:
    """模板扩写（与 CR-342 文案一致）；已带前缀时原样返回（幂等）。"""
    text = content.strip()
    if not text or text.startswith(FALLBACK_PREFIX):
        return text
    body = text.rstrip("。.,，;；")
    return f"{FALLBACK_PREFIX}{body}{FALLBACK_SUFFIX}"


def build_context_text(
    *,
    project: str = "",
    conversation: list[tuple[str, str]] | None = None,
    max_turns: int,
    max_chars: int,
) -> tuple[str, int, int]:
    """把请求里的当前对话摘录与项目名压到预算内，返回 (注入文本, 条数, 字符数)。

    从最新消息往旧累加：条数不超过 max_turns、总长不超过 max_chars；
    放不下整条的更早消息整条丢弃；只有最新一条本身超限时才截断（以「…」结尾）。
    """
    max_turns = max(0, max_turns)
    max_chars = max(0, max_chars)

    clean_project = (project or "").strip()[:PROJECT_MAX_CHARS]
    prefix = f"当前项目：{clean_project}" if clean_project else ""
    lines: list[str] = []
    used = len(prefix) + (1 if prefix else 0)

    for role, raw_text in reversed(conversation or []):
        if len(lines) >= max_turns:
            break
        text = str(raw_text or "").strip()
        if not text or role not in ("user", "assistant"):
            continue
        label = "用户" if role == "user" else "助手"
        line = f"{label}：{text}"
        remaining = max_chars - used - (1 if lines else 0)
        if remaining <= 1:
            break
        if len(line) > remaining:
            if lines:
                # 预算不够放整条更早消息：整条丢弃，不截半条旧消息
                break
            line = f"{line[: remaining - 1].rstrip()}…"
            lines.append(line)
            used += len(line)
            break
        lines.append(line)
        used += len(line) + (1 if len(lines) > 1 else 0)

    lines.reverse()
    parts = [prefix] if prefix else []
    parts.extend(lines)
    text = "\n".join(parts)
    return text, len(lines), len(text)


async def load_user_preferences(
    session: AsyncSession, user_id: str
) -> UserAssistantPrefs | None:
    """读取登录用户本人的助手偏好（按 user_id 唯一行；未设置返回 None）。"""
    return await get_preferences(session, user_id)


def format_preferences(prefs: UserAssistantPrefs | None) -> tuple[str, bool]:
    """把偏好行格式化为元提示里的「用户账号偏好」块；全空返回 ('', False)。"""
    if prefs is None:
        return "", False
    parts: list[str] = []
    persona = (prefs.persona_prompt or "").strip()
    if persona:
        parts.append(f"通用人设：{persona}")
    personality = (prefs.personality or "").strip()
    if personality:
        parts.append(f"个性：{personality}")
    style = (prefs.behavior_style or "").strip()
    if style:
        parts.append(f"常用行为风格：{style}")
    return "\n".join(parts), bool(parts)