from conftest import TENANT_A, auth_header

from idca.domains.reviews.service import ReviewService, merge_channels
from idca.llm.semantic import SemanticChannel, SemanticVerdict
from idca.rules.engine import load_rules

POLICY = """一、我们收集的信息
我们会收集您的姓名与手机号，并与第三方共享。

二、您的权利
您可以通过客服查阅、复制您的个人信息。
""".encode()


class FakeClient:
    model = "fake-model"

    def __init__(self, responses: list[dict]) -> None:
        self.responses = list(responses)
        self.calls = 0

    async def complete_json(self, system: str, user: str) -> dict:
        self.calls += 1
        return self.responses.pop(0) if self.responses else {"verdicts": []}


class BrokenClient:
    async def complete_json(self, system: str, user: str) -> dict:
        raise RuntimeError("model down")


async def _upload(client, token: str) -> str:
    response = await client.post(
        "/api/v1/documents",
        files={"file": ("semantic.txt", POLICY, "text/plain")},
        headers=auth_header(token),
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]["id"]


def test_parse_drops_invented_quote():
    client = FakeClient([])
    channel = SemanticChannel(client)
    verdicts = channel._parse(
        {
            "verdicts": [
                {
                    "rule_id": "CN-PIPL-23-001",
                    "violated": True,
                    "confidence": 0.9,
                    "reason": "编造引用",
                    "quote": "这句话不在原文中",
                }
            ]
        },
        {"CN-PIPL-23-001"},
        "原文并不包含那句话。",
    )
    assert len(verdicts) == 1
    assert verdicts[0].quote == ""


def test_parse_ignores_unknown_rule_and_clamps_confidence():
    channel = SemanticChannel(FakeClient([]))
    verdicts = channel._parse(
        {
            "verdicts": [
                {"rule_id": "UNKNOWN", "violated": True, "confidence": 0.5},
                {"rule_id": "CN-PIPL-17-001", "violated": True, "confidence": 3.2},
            ]
        },
        {"CN-PIPL-17-001"},
        "文本",
    )
    assert [item.rule_id for item in verdicts] == ["CN-PIPL-17-001"]
    assert verdicts[0].confidence == 1.0


def test_merge_conflict_marks_finding():
    _, rules = load_rules()
    rule = next(item for item in rules if item.id == "CN-PIPL-17-001")

    class Segment:
        index = 0
        char_start = 0
        char_end = 4
        text = "文本内容"

    hits = [
        type(
            "Hit",
            (),
            {
                "rule": rule,
                "segment_index": 0,
                "char_start": 0,
                "char_end": 4,
                "quote": "文本内容",
                "matched_terms": [],
            },
        )()
    ]
    verdicts = [
        SemanticVerdict(
            rule_id="CN-PIPL-17-001",
            violated=False,
            confidence=0.7,
            reason="已通过同义表述说明",
            quote="",
        )
    ]

    merged = merge_channels(hits, verdicts, rules, [Segment()])
    assert len(merged) == 1
    assert merged[0].source == "rule"
    assert merged[0].conflict is True
    assert merged[0].semantic_reason


async def test_semantic_both_channels_agree(client, session, tokens):
    document_id = await _upload(client, tokens["reviewer"])
    fake = FakeClient(
        [
            {
                "verdicts": [
                    {
                        "rule_id": "CN-PIPL-17-001",
                        "violated": True,
                        "confidence": 0.88,
                        "reason": "未说明处理目的",
                        "quote": "",
                    }
                ]
            }
        ]
    )
    service = ReviewService(session, semantic=SemanticChannel(fake, max_rules=1))
    review = await service.create(TENANT_A, document_id, "tester", enqueue=False)
    review = await service.execute(TENANT_A, review.id)

    finding = next(item for item in review.findings if item.rule_id == "CN-PIPL-17-001")
    assert review.semantic_status == "ok"
    # 语义通道快照：实际使用的模型与 Prompt 版本随审查记录持久化
    assert review.semantic_model == "fake-model"
    assert review.semantic_prompt_version == "semantic-v4"
    assert finding.source == "both"
    assert finding.conflict is False
    assert finding.confidence >= 0.88


async def test_semantic_only_finding_added(client, session, tokens):
    document_id = await _upload(client, tokens["reviewer"])
    fake = FakeClient(
        [
            {
                "verdicts": [
                    {
                        "rule_id": "CN-PIPL-17-001",
                        "violated": False,
                        "confidence": 0.6,
                        "reason": "已说明处理目的",
                        "quote": "",
                    },
                    {
                        "rule_id": "CN-PIPL-44-001",
                        "violated": True,
                        "confidence": 0.75,
                        "reason": "未提供删除途径",
                        "quote": "您可以通过客服查阅",
                    },
                ]
            }
        ]
    )
    service = ReviewService(session, semantic=SemanticChannel(fake, max_rules=2))
    review = await service.create(TENANT_A, document_id, "tester", enqueue=False)
    review = await service.execute(TENANT_A, review.id)

    assert review.semantic_status == "ok"
    finding = next(item for item in review.findings if item.rule_id == "CN-PIPL-44-001")
    # 规则未命中但语义判违反：新增风险项并标记冲突，等待人工确认
    assert finding.source == "llm"
    assert finding.conflict is True
    assert finding.semantic_reason == "未提供删除途径"


async def test_semantic_failure_degrades(client, session, tokens):
    document_id = await _upload(client, tokens["reviewer"])
    service = ReviewService(session, semantic=SemanticChannel(BrokenClient(), max_rules=1))
    review = await service.create(TENANT_A, document_id, "tester", enqueue=False)
    review = await service.execute(TENANT_A, review.id)

    assert review.semantic_status == "failed"
    # 调用失败也保留「尝试了什么」：Prompt 版本仍写入快照
    assert review.semantic_prompt_version == "semantic-v4"
    assert review.findings
    assert all(item.source == "rule" for item in review.findings)
