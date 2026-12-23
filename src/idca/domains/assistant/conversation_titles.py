"""未选择项目的新对话：用模型根据整段对话生成简短标题（CR-417 / CR-433）。

标题会写入会话并作为「最近」对话文件夹名称的一部分；当用户尚未手动改名时，
后续消息会继续根据完整对话刷新标题，避免长期停留在「助手介绍」这类模板标题。
模型不可用、超时或未开启自动标题时返回空字符串，由调用方回退到首条消息标题。
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

from idca.llm import build_llm_client
from idca.platform.config import get_settings

logger = logging.getLogger(__name__)

MAX_TITLE_CHARS = 20

# 没有信息量的模板标题：下次对话时允许被完整对话重新总结替换。
_GENERIC_TITLE_RE = re.compile(
    r"^(?:"
    r"新对话|未命名对话|对话|聊天|咨询|你好|您好|"
    r"助手.*(?:介绍|能力|技能|功能|清单|概览)|"
    r"自我介绍|功能介绍|能力介绍|技能介绍|能力与技能|能力与技能介绍"
    r")$"
)


def clean_conversation_title(raw: str) -> str:
    """清理模型返回的标题：限一行、去引号/前后缀，限制长度。"""
    text = (raw or "").strip()
    if not text:
        return ""
    first_line = next((line.strip() for line in text.splitlines() if line.strip()), "")
    first_line = re.sub(r"^(标题|对话名称|对话标题)\s*[:：]\s*", "", first_line)
    first_line = first_line.strip(" \t\"'“”‘’#*`-")
    first_line = re.sub(r"\s+", " ", first_line)
    first_line = re.sub(r"[。.!！?？；;，,]+$", "", first_line).strip()
    first_line = first_line.strip(" \t\"'“”‘’#*`-")
    return first_line[:MAX_TITLE_CHARS].strip()


def looks_generic_conversation_title(title: str) -> bool:
    """标题是否缺少具体主题（可被新一轮完整对话总结替换）。"""
    clean = re.sub(r"\s+", "", str(title or ""))
    if not clean:
        return True
    return bool(_GENERIC_TITLE_RE.match(clean))


async def summarize_conversation_title(
    user_text: str,
    assistant_text: str,
    settings: Any | None = None,
    *,
    transcript: str | None = None,
) -> str:
    """根据对话内容生成简短中文标题。

    `transcript` 可选：传入完整/多轮对话摘要，优先于单轮 user/assistant 文本。
    """
    settings = settings or get_settings()
    client = build_llm_client()
    conversation = (transcript or "").strip()
    if not conversation:
        if not str(user_text or "").strip():
            return ""
        conversation = (
            "用户：\n"
            f"{str(user_text).strip()[:1200]}\n\n"
            "助手：\n"
            f"{str(assistant_text or '').strip()[:1200]}"
        )
    prompt = (
        "以下是一段用户与助手的对话（可能为多轮）：\n\n"
        f"{conversation[:6000]}\n\n"
        "请为这段对话拟一个用于侧边栏的简短标题。"
    )
    try:
        message = await asyncio.wait_for(
            client.complete_chat(
                [
                    {
                        "role": "system",
                        "content": (
                            "你是对话命名助手。请根据整段对话，用不超过 12 个汉字概括用户真正关注的具体主题或任务。\n"
                            "要求：\n"
                            "1. 体现具体对象/问题（如「告知同意规则分析」「数据出境评估」「隐私政策审查要点」「调研报告提纲」）；\n"
                            "2. 不要使用「助手介绍」「能力与技能介绍」「功能介绍」「友好交流」等泛化模板，也不要照搬首句问候；\n"
                            "3. 只输出标题本身，不要引号、标点、解释或换行。"
                        ),
                    },
                    {"role": "user", "content": prompt},
                ]
            ),
            timeout=min(8.0, float(getattr(settings, "llm_timeout_seconds", 60.0))),
        )
        return clean_conversation_title(str(message.get("content") or ""))
    except Exception as exc:  # 失败不应影响对话主流程
        logger.warning("conversation title summary failed: %s", exc)
        return ""
