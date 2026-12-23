"""对话助手技能（CR-382）：内置启停、自定义云端技能、运行时自动匹配。"""

from conftest import TENANT_A, auth_header

from idca.domains.assistant import runtime as assistant_runtime
from idca.domains.assistant.contracts import AssistantMessageIn, AssistantRunRequest
from idca.domains.assistant.skills import BUILTIN_SKILLS, select_skill
from idca.platform.audit import AuditContext

SKILLS = "/api/v1/assistant/skills"


def test_select_skill_uses_triggers_and_returns_none_without_match():
    enabled = [
        {
            "id": "builtin-doc-review",
            "name": "文档审查",
            "description": "审查文档",
            "prompt": "请审查：",
            "triggers": ["审查", "隐私政策"],
        },
        {
            "id": "custom-cross",
            "name": "出口审查",
            "description": "跨境",
            "prompt": "出口要求：",
            "triggers": ["出境", "跨境"],
        },
    ]
    assert select_skill("请帮我审查这份隐私政策", enabled)["name"] == "文档审查"
    # 两个 trigger 命中「出境」「跨境」的 skill 优先于只命中一个的
    assert select_skill("我们准备跨境出境", enabled)["name"] == "出口审查"
    assert select_skill("今天天气怎么样", enabled) is None
    assert select_skill("随便", []) is None


async def test_skill_crud_builtin_toggle_and_custom_cloud(client, tokens):
    reviewer = auth_header(tokens["reviewer"])

    listed = await client.get(SKILLS, headers=reviewer)
    assert listed.status_code == 200, listed.text
    data = listed.json()["data"]
    assert len(data) == len(BUILTIN_SKILLS) == 12
    keys = {item["key"] for item in data}
    assert {
        "skill_installer",
        "create_statusline",
        "imagegen",
        "match_settings",
        "openai_docs",
        "review_agent",
        "skill_creator",
    } <= keys
    assert all(item["builtin"] is True for item in data)
    assert all(item["enabled"] is False for item in data)

    # 内置技能可启停；重复请求幂等
    patched = await client.patch(
        f"{SKILLS}/builtin-doc-review", json={"enabled": True}, headers=reviewer
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["data"]["enabled"] is True
    listed = await client.get(SKILLS, headers=reviewer)
    doc = next(item for item in listed.json()["data"] if item["id"] == "builtin-doc-review")
    assert doc["enabled"] is True

    # 内置技能不可改文本 / 不可删除
    blocked = await client.patch(
        f"{SKILLS}/builtin-doc-review", json={"name": "改名"}, headers=reviewer
    )
    assert blocked.status_code == 422
    blocked_delete = await client.delete(f"{SKILLS}/builtin-doc-review", headers=reviewer)
    assert blocked_delete.status_code == 422

    # 自定义技能上传云端
    created = await client.post(
        SKILLS,
        json={
            "name": "我的出口审查",
            "description": "自建跨境技能",
            "prompt": "请逐项检查数据出境路径与标准合同义务：",
            "triggers": ["出境", "标准合同"],
            "enabled": True,
        },
        headers=reviewer,
    )
    assert created.status_code == 200, created.text
    custom = created.json()["data"]
    assert custom["builtin"] is False
    assert custom["cloud"] is True
    assert custom["enabled"] is True
    assert custom["triggers"] == ["出境", "标准合同"]
    custom_id = custom["id"]

    # 更新自定义技能
    updated = await client.patch(
        f"{SKILLS}/{custom_id}",
        json={"enabled": False, "triggers": ["出境"]},
        headers=reviewer,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["data"]["enabled"] is False
    assert updated.json()["data"]["triggers"] == ["出境"]

    # 列表包含自定义技能
    listed = await client.get(SKILLS, headers=reviewer)
    ids = [item["id"] for item in listed.json()["data"]]
    assert custom_id in ids

    # 删除自定义技能
    deleted = await client.delete(f"{SKILLS}/{custom_id}", headers=reviewer)
    assert deleted.status_code == 200, deleted.text
    listed = await client.get(SKILLS, headers=reviewer)
    assert all(item["id"] != custom_id for item in listed.json()["data"])


async def test_skill_validation_rejects_empty_and_limits_triggers(client, tokens):
    reviewer = auth_header(tokens["reviewer"])
    blank = await client.post(
        SKILLS,
        json={"name": "  ", "description": "", "prompt": "x", "triggers": []},
        headers=reviewer,
    )
    assert blank.status_code == 422
    too_many = await client.post(
        SKILLS,
        json={
            "name": "too many",
            "description": "",
            "prompt": "x",
            "triggers": [f"t{i}" for i in range(30)],
        },
        headers=reviewer,
    )
    assert too_many.status_code == 422


async def test_local_runtime_auto_selects_enabled_skill(client):
    """启用技能后，运行时会按任务自动选择并输出可见的思考事件。"""
    payload = AssistantRunRequest(
        messages=[AssistantMessageIn(role="user", text="请帮我审查这份隐私政策")],
        session_id="s-skill-auto",
    )
    principal = assistant_runtime.AgentPrincipal(
        tenant_id=TENANT_A,
        user_id="u-skill-auto",
        user_email="skill@x",
        permissions=frozenset({"law:read"}),
    )
    skill = {
        "id": "builtin-doc-review",
        "name": "文档审查",
        "description": "隐私政策审查",
        "prompt": "请逐条审查：",
        "triggers": ["隐私政策", "审查"],
        "builtin": True,
    }
    events = [
        event
        async for event in assistant_runtime.stream_assistant_run(
            payload,
            principal,
            AuditContext(),
            context=assistant_runtime.RunContext(
                run_id="run-skill-auto",
                session_id="s-skill-auto",
                permission_profile="view",
                model_id="local",
                skills=(skill,),
            ),
        )
    ]
    thoughts = [
        block.get("thinking", "")
        for block in (
            (event.get("message") or {}).get("content") or []
            for event in events
            if event.get("type") == "assistant"
        )
        for block in block
        if isinstance(block, dict) and block.get("type") == "thinking"
    ]
    assert any("已根据任务自动选择技能「文档审查」" in text for text in thoughts)
    assert events[-1]["type"] == "result"
    assert events[-1]["is_error"] is False
