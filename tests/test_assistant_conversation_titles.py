"""最近对话标题概括（CR-417）：清理模型输出、失败回退。"""

from types import SimpleNamespace

from idca.domains.assistant import conversation_titles


class _FakeClient:
    async def complete_chat(self, messages, *, tools=None):
        assert "隐私政策" in messages[-1]["content"]
        return {"content": "标题：隐私政策咨询。", "reasoning_content": ""}


def test_clean_conversation_title():
    assert conversation_titles.clean_conversation_title('标题：“隐私政策咨询”。') == "隐私政策咨询"
    assert conversation_titles.clean_conversation_title("\n\n 数据合规  \n第二行") == "数据合规"
    long_title = "这是一段很长很长的标题" * 4
    assert len(conversation_titles.clean_conversation_title(long_title)) <= 20


async def test_summarize_conversation_title_uses_llm(monkeypatch):
    monkeypatch.setattr(
        conversation_titles, "build_llm_client", lambda: _FakeClient()
    )
    title = await conversation_titles.summarize_conversation_title(
        "隐私政策需要包含哪些内容？",
        "建议包含处理目的、方式和范围。",
        SimpleNamespace(llm_timeout_seconds=5),
    )
    assert title == "隐私政策咨询"


async def test_summarize_conversation_title_falls_back_without_client(monkeypatch):
    monkeypatch.setattr(conversation_titles, "build_llm_client", lambda: None)
    title = await conversation_titles.summarize_conversation_title(
        "你好", "你好", SimpleNamespace(llm_timeout_seconds=5)
    )
    assert title == ""


def test_generic_title_detection():
    assert conversation_titles.looks_generic_conversation_title("助手能力与技能介绍")
    assert conversation_titles.looks_generic_conversation_title("助手自我介绍与功能介绍")
    assert conversation_titles.looks_generic_conversation_title("你好")
    assert not conversation_titles.looks_generic_conversation_title("告知同意规则分析")
    assert not conversation_titles.looks_generic_conversation_title("数据出境评估要点")


async def test_summarize_conversation_title_uses_full_transcript(monkeypatch):
    seen: list[str] = []

    class _TranscriptClient:
        async def complete_chat(self, messages, *, tools=None):
            seen.append(messages[-1]["content"])
            assert "多轮" in messages[-1]["content"]
            assert "数据出境" in messages[-1]["content"]
            return {"content": "数据出境评估要点", "reasoning_content": ""}

    monkeypatch.setattr(
        conversation_titles, "build_llm_client", lambda: _TranscriptClient()
    )
    title = await conversation_titles.summarize_conversation_title(
        "第二步问题",
        "第二步回答",
        SimpleNamespace(llm_timeout_seconds=5),
        transcript="用户：你好\n助手：你好\n用户：请分析数据出境评估",
    )
    assert title == "数据出境评估要点"
    assert seen and "多轮" in seen[0]
