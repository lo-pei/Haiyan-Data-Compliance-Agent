"""对话助手运行请求的数据契约（CR-368）。

只接收文本消息与客户端会话标识；不接收身份、租户或权限字段——这些只能
从登录态推导。限制消息条数、单条长度与总长度，避免无限历史拖垮服务。
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_HISTORY_MESSAGES = 30
MAX_MESSAGE_CHARS = 4000
MAX_TOTAL_CHARS = 16000


class AssistantMessageIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    text: str = Field(default="", max_length=MAX_MESSAGE_CHARS)


class AssistantRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    messages: list[AssistantMessageIn] = Field(
        min_length=1, max_length=MAX_HISTORY_MESSAGES
    )
    session_id: str | None = Field(
        default=None, max_length=64, pattern=r"^[A-Za-z0-9_.:-]+$"
    )
    project: str = Field(default="", max_length=120)

    @field_validator("messages")
    @classmethod
    def _validate_messages(cls, value: list[AssistantMessageIn]) -> list[AssistantMessageIn]:
        if not value or value[-1].role != "user" or not value[-1].text.strip():
            raise ValueError("最后一条消息必须是非空的用户消息")
        if sum(len(item.text) for item in value) > MAX_TOTAL_CHARS:
            raise ValueError("对话内容过长，请精简后重试")
        return value
