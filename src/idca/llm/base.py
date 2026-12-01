from typing import Protocol


class LLMClient(Protocol):
    """最小可用契约：给系统提示与用户输入，返回解析后的 JSON 对象。"""

    async def complete_json(self, system: str, user: str) -> dict: ...
