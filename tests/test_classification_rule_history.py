"""自定义分级规则变更历史：每次内容变化记一版，含变更摘要与租户隔离。"""

from conftest import auth_header

from idca.knowledge.classification import DEFAULT_MATRIX_ID

RULE_A = {
    "id": "rule-a",
    "name": "规则 A",
    "category": "员工信息",
    "level": "internal",
    "keywords": ["工号"],
}

RULE_B = {
    "id": "rule-b",
    "name": "规则 B",
    "category": "联系方式",
    "level": "internal",
    "regex": "^138",
}


async def _save(client, token, rules):
    response = await client.put(
        "/api/v1/settings/classification",
        json={"matrix": DEFAULT_MATRIX_ID, "custom_rules": rules},
        headers=auth_header(token),
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _history(client, token, **params):
    response = await client.get(
        "/api/v1/settings/classification/history",
        params=params,
        headers=auth_header(token),
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def test_rule_history_records_version_and_changes(client, tokens):
    baseline = await _history(client, tokens["admin"], limit=50)

    await _save(client, tokens["admin"], [RULE_A, RULE_B])
    first = await _history(client, tokens["admin"], limit=50)
    assert first["total"] == baseline["total"] + 1
    latest = first["items"][0]
    assert latest["rule_count"] == 2
    assert latest["actor_email"] == "admin@idca.local"
    assert latest["matrix_id"] == DEFAULT_MATRIX_ID
    assert {(item["action"], item["id"]) for item in latest["changes"]} == {
        ("added", "rule-a"),
        ("added", "rule-b"),
    }

    # 规则内容没变时不追加版本
    await _save(client, tokens["admin"], [RULE_A, RULE_B])
    unchanged = await _history(client, tokens["admin"], limit=50)
    assert unchanged["total"] == first["total"]

    # 改 A 的级别、删 B、加 C：一条变更摘要里应同时出现三种动作
    changed_a = {**RULE_A, "level": "sensitive", "keywords": ["工号", "员工编号"]}
    rule_c = {
        "id": "rule-c",
        "name": "规则 C",
        "category": "账户信息",
        "level": "personal",
        "keywords": ["账号"],
    }
    await _save(client, tokens["admin"], [changed_a, rule_c])
    second = await _history(client, tokens["admin"], limit=50)
    assert second["total"] == unchanged["total"] + 1
    assert second["items"][0]["version"] == latest["version"] + 1
    actions = {item["id"]: item["action"] for item in second["items"][0]["changes"]}
    assert actions == {"rule-a": "changed", "rule-b": "removed", "rule-c": "added"}
    assert second["items"][0]["rule_count"] == 2

    # 分页：limit/offset 生效，总数不变
    page = await _history(client, tokens["admin"], limit=1, offset=0)
    assert page["total"] == second["total"]
    assert len(page["items"]) == 1
    assert page["items"][0]["version"] == second["items"][0]["version"]

    # 还原，避免影响后续用例
    await _save(client, tokens["admin"], [])


async def test_rule_history_is_tenant_scoped(client, tokens):
    await _save(client, tokens["admin"], [RULE_A])
    admin_history = await _history(client, tokens["admin"])
    assert admin_history["total"] > 0

    # 另一个租户的合规专员可读设置，但看不到 A 租户的规则历史
    foreign = await _history(client, tokens["outsider"])
    assert foreign["total"] == 0
    assert foreign["items"] == []

    await _save(client, tokens["admin"], [])
