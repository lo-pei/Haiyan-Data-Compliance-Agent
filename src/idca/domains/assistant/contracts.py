"""对话助手请求契约（CR-368 / CR-369）。

只接收文本消息与客户端会话标识；不接收身份、租户或权限字段——这些只能
从登录态推导。限制消息条数、单条长度与总长度，避免无限历史拖垮服务。
CR-369 起：新对话可只发 `text`（历史由服务端会话提供）；旧客户端仍可发送
完整 `messages`（兼容），但两者不能同时给出。
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MAX_HISTORY_MESSAGES = 30
MAX_MESSAGE_CHARS = 4000
MAX_TOTAL_CHARS = 16000


class AssistantMessageIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    text: str = Field(default="", max_length=MAX_MESSAGE_CHARS)


class AssistantRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    messages: list[AssistantMessageIn] | None = Field(
        default=None, min_length=1, max_length=MAX_HISTORY_MESSAGES
    )
    # 新的用户消息：服务端用已持久化的会话历史 + 这条消息组装上下文
    text: str | None = Field(default=None, max_length=MAX_MESSAGE_CHARS)
    session_id: str | None = Field(
        default=None, max_length=64, pattern=r"^[A-Za-z0-9_.:-]+$"
    )
    project: str = Field(default="", max_length=120)

    @model_validator(mode="after")
    def _validate_input(self) -> "AssistantRunRequest":
        if self.messages is None and self.text is None:
            raise ValueError("必须提供 text 或 messages")
        if self.messages is not None and self.text is not None:
            raise ValueError("text 与 messages 只能提供一个")
        if self.text is not None:
            if not self.text.strip():
                raise ValueError("消息不能为空")
        if self.messages is not None:
            value = self.messages
            if not value or value[-1].role != "user" or not value[-1].text.strip():
                raise ValueError("最后一条消息必须是非空的用户消息")
            if sum(len(item.text) for item in value) > MAX_TOTAL_CHARS:
                raise ValueError("对话内容过长，请精简后重试")
        return self


class AssistantPreferencesUpdate(BaseModel):
    """PUT /assistant/preferences：服务端枚举 / 模型目录 / MCP 可用清单校验。"""

    model_config = ConfigDict(extra="forbid")

    permission_mode: Literal["view", "workspace", "full", "auto_review"]
    model_id: str = Field(min_length=1, max_length=120)
    mcp_connectors: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("mcp_connectors")
    @classmethod
    def _validate_connector_shape(cls, value: list[str]) -> list[str]:
        for item in value:
            if (
                not item
                or len(item) > 64
                or not all(ch.isalnum() or ch in "_-" for ch in item)
            ):
                raise ValueError("MCP 连接器标识不合法")
        return value


class AssistantSessionForkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, max_length=120)


class AssistantSessionCompressRequest(BaseModel):
    """POST /assistant/sessions/{id}/compress：保留最近 keep_last 轮，其余进摘要。"""

    model_config = ConfigDict(extra="forbid")

    keep_last: int = Field(default=6, ge=2, le=20)
