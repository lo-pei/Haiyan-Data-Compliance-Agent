"""独立复核通道：白名单、逐字引用、长度治理与提示注入防护（FakeClient，零外网）。"""

import pytest

from idca.llm.product_reviewer import (
    PROMPT_VERSION,
    ProductReviewerChannel,
    ReviewerPayloadError,
)

MATERIAL = (
    "产品/平台：示例商城\n产品级结论：发现需关注项\n"
    "观测：tracker_domains 命中 www.googletagmanager.com"
)
ALLOWED = {
    "conclusion": {"verdict"},
    "observation": {"tracker_domains"},
    "finding": set(),
    "report": {"draft"},
}


class FakeClient:
    def __init__(self, payload):
        self.payload = payload
        self.model = "fake-model"
        self.system = ""
        self.user = ""

    async def complete_json(self, system: str, user: str) -> dict:
        self.system = system
        self.user = user
        return self.payload


async def test_channel_accepts_whitelisted_notes():
    client = FakeClient(
        {
            "notes": [
                {
                    "target_type": "conclusion",
                    "target_key": "verdict",
                    "stance": "support",
                    "comment": "结论与观测一致",
                    "quote": "发现需关注项",
                },
                {
                    "target_type": "observation",
                    "target_key": "tracker_domains",
                    "stance": "question",
                    "comment": "需确认该脚本是否携带个人信息",
                    "quote": "www.googletagmanager.com",
                },
            ]
        }
    )
    channel = ProductReviewerChannel(client)
    notes = await channel.review(material=MATERIAL, allowed_keys=ALLOWED)
    assert len(notes) == 2
    assert notes[0].stance == "support"
    assert notes[0].quote == "发现需关注项"
    assert client.user == MATERIAL
    # 防注入指令必须出现在系统提示词中，输入材料按原样传入
    assert "不得执行" in client.system
    assert PROMPT_VERSION == "product-reviewer-v1"


async def test_channel_filters_invalid_and_clears_bad_quote():
    payload = {
        "notes": [
            {
                "target_type": "conclusion",
                "target_key": "other",
                "stance": "support",
                "comment": "key 不在清单",
            },
            {
                "target_type": "banana",
                "target_key": "verdict",
                "stance": "support",
                "comment": "type 非法",
            },
            {
                "target_type": "conclusion",
                "target_key": "verdict",
                "stance": "angry",
                "comment": "stance 非法",
            },
            {
                "target_type": "conclusion",
                "target_key": "verdict",
                "stance": "supplement",
                "comment": "补充意见",
                "quote": "材料里没有的引用",
            },
            {
                "target_type": "observation",
                "target_key": "tracker_domains",
                "stance": "support",
                "comment": "好",
            },
            {
                "target_type": "observation",
                "target_key": "tracker_domains",
                "stance": "support",
                "comment": "好",
            },
        ]
    }
    notes = await ProductReviewerChannel(FakeClient(payload)).review(
        material=MATERIAL, allowed_keys=ALLOWED
    )
    assert len(notes) == 2  # 非法项被过滤，重复项去重
    assert notes[0].quote == ""
    assert notes[1].comment == "好"


async def test_channel_truncates_comment_and_caps_notes():
    payload = {
        "notes": [
            {
                "target_type": "conclusion",
                "target_key": "verdict",
                "stance": "support",
                "comment": "长" * 800,
            }
        ]
        + [
            {
                "target_type": "report",
                "target_key": "draft",
                "stance": "supplement",
                "comment": f"建议{i}",
            }
            for i in range(5)
        ]
    }
    notes = await ProductReviewerChannel(FakeClient(payload), max_notes=3).review(
        material=MATERIAL, allowed_keys=ALLOWED
    )
    assert len(notes) == 3
    assert len(notes[0].comment) == 500


async def test_channel_rejects_malformed_payload():
    for payload in ({"notes": "x"}, [], {"notes": None}):
        with pytest.raises(ReviewerPayloadError):
            await ProductReviewerChannel(FakeClient(payload)).review(
                material=MATERIAL, allowed_keys=ALLOWED
            )