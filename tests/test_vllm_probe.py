import httpx
import pytest

from idca.llm.probe import fetch_models, first_semantic_rule, probe_semantic
from idca.rules.dsl import Rule


def _rule(**overrides) -> Rule:
    data = {
        "id": "01-001",
        "name": "告知处理目的",
        "severity": "medium",
        "law": "PIPL",
        "article": "第十七条",
        "suggestion": "补充处理目的",
        "detect": {"any_match": ["收集"]},
        "semantic": "文档是否告知收集个人信息的目的？",
    }
    data.update(overrides)
    return Rule.model_validate(data)


def test_fetch_models_returns_ids_and_sends_bearer():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("Authorization")
        return httpx.Response(200, json={"object": "list", "data": [{"id": "idca-14b"}]})

    models = fetch_models(
        "http://127.0.0.1:8001/v1/",
        "idca-local-dev",
        transport=httpx.MockTransport(handler),
    )
    assert models == ["idca-14b"]
    assert seen["url"] == "http://127.0.0.1:8001/v1/models"
    assert seen["auth"] == "Bearer idca-local-dev"


def test_fetch_models_rejects_malformed_payload():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"models": []})

    with pytest.raises(ValueError):
        fetch_models("http://127.0.0.1:8001/v1", transport=httpx.MockTransport(handler))


def test_fetch_models_raises_on_http_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    with pytest.raises(httpx.HTTPStatusError):
        fetch_models("http://127.0.0.1:8001/v1", transport=httpx.MockTransport(handler))


def test_first_semantic_rule_skips_rules_without_semantic():
    deterministic = _rule(id="01-000", semantic=None)
    semantic = _rule(id="01-001")
    assert first_semantic_rule([deterministic, semantic]) is semantic
    assert first_semantic_rule([deterministic]) is None


class FakeClient:
    def __init__(self, payload: dict) -> None:
        self.payload = payload
        self.prompts: list[tuple[str, str]] = []

    async def complete_json(self, system: str, user: str) -> dict:
        self.prompts.append((system, user))
        return self.payload


async def test_probe_semantic_uses_rule_and_text():
    rule = _rule()
    client = FakeClient(
        {
            "verdicts": [
                {
                    "rule_id": "01-001",
                    "violated": False,
                    "confidence": 0.8,
                    "reason": "已告知处理目的",
                    "quote": "用于完成订单配送",
                }
            ]
        }
    )
    text = "我们收集您的手机号，用于完成订单配送。"
    verdicts = await probe_semantic(client, rule, text)

    assert [verdict.rule_id for verdict in verdicts] == ["01-001"]
    assert verdicts[0].quote == "用于完成订单配送"
    system, user = client.prompts[0]
    assert system.strip()  # semantic-v4 Prompt 已加载
    assert "01-001" in user
    assert "用于完成订单配送" in user