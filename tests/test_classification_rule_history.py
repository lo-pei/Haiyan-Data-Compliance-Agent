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


async def test_disabled_rule_is_skipped_by_classification(client, tokens):
    disabled = {
        "id": "ui-disabled",
        "name": "手机号按内部处理",
        "category": "联系方式",
        "level": "internal",
        "regex": "^138",
        "enabled": False,
    }
    await _save(client, tokens["admin"], [disabled])

    payload = {"name": "手机号", "comment": "", "sample": "13800138000"}
    first = await client.post(
        "/api/v1/settings/classification/test",
        json=payload,
        headers=auth_header(tokens["admin"]),
    )
    assert first.status_code == 200, first.text
    # 停用规则不参与识别，回落到内置矩阵
    assert first.json()["data"]["source"] == "builtin"

    await _save(client, tokens["admin"], [{**disabled, "enabled": True}])
    second = await client.post(
        "/api/v1/settings/classification/test",
        json=payload,
        headers=auth_header(tokens["admin"]),
    )
    assert second.status_code == 200, second.text
    data = second.json()["data"]
    assert data["source"] == "custom"
    assert data["rule_id"] == "custom:ui-disabled"
    assert data["level"] == "internal"
    assert data["rule_name"] == "手机号按内部处理"

    await _save(client, tokens["admin"], [])


async def test_restore_rule_version_applies_snapshot_and_audits(client, tokens):
    await _save(client, tokens["admin"], [RULE_A])
    first = await _history(client, tokens["admin"], limit=1)
    target_version = first["items"][0]["version"]

    await _save(
        client,
        tokens["admin"],
        [{**RULE_A, "name": "规则 A2", "level": "sensitive"}],
    )

    restored = await client.post(
        f"/api/v1/settings/classification/history/{target_version}/restore",
        headers=auth_header(tokens["admin"]),
    )
    assert restored.status_code == 200, restored.text
    rules = restored.json()["data"]["custom_rules"]
    assert rules[0]["id"] == "rule-a"
    assert rules[0]["name"] == "规则 A"
    assert rules[0]["level"] == "internal"
    assert rules[0]["enabled"] is True

    latest = (await _history(client, tokens["admin"], limit=1))["items"][0]
    assert latest["changes"] == [
        {"action": "changed", "id": "rule-a", "name": "规则 A"}
    ]

    audit = await client.get(
        "/api/v1/audit-logs",
        params={"event": "classification_rules_restored"},
        headers=auth_header(tokens["admin"]),
    )
    assert audit.status_code == 200, audit.text
    items = audit.json()["data"]["items"]
    assert items
    assert items[0]["detail"]["restored_version"] == target_version

    missing = await client.post(
        "/api/v1/settings/classification/history/9999/restore",
        headers=auth_header(tokens["admin"]),
    )
    assert missing.status_code == 404

    await _save(client, tokens["admin"], [])


async def test_restore_preview_compares_current_with_snapshot(client, tokens):
    await _save(client, tokens["admin"], [RULE_A])
    target_version = (await _history(client, tokens["admin"], limit=1))["items"][0][
        "version"
    ]

    await _save(
        client,
        tokens["admin"],
        [{**RULE_A, "name": "规则 A2", "level": "sensitive"}, RULE_B],
    )

    preview = await client.get(
        f"/api/v1/settings/classification/history/{target_version}/preview",
        headers=auth_header(tokens["admin"]),
    )
    assert preview.status_code == 200, preview.text
    data = preview.json()["data"]
    assert data["version"] == target_version
    assert data["current_rule_count"] == 2
    assert data["target_rule_count"] == 1
    assert data["matrix_changed"] is False
    assert {(item["action"], item["id"]) for item in data["changes"]} == {
        ("changed", "rule-a"),
        ("removed", "rule-b"),
    }

    # 预览不写数据：当前规则与历史版本数都不变
    settings = await client.get(
        "/api/v1/settings/classification", headers=auth_header(tokens["admin"])
    )
    assert settings.status_code == 200, settings.text
    assert len(settings.json()["data"]["custom_rules"]) == 2
    history = await _history(client, tokens["admin"], limit=50)
    assert history["items"][0]["rule_count"] == 2

    missing = await client.get(
        "/api/v1/settings/classification/history/9999/preview",
        headers=auth_header(tokens["admin"]),
    )
    assert missing.status_code == 404

    await _save(client, tokens["admin"], [])


async def test_rule_test_rejects_empty_name(client, tokens):
    response = await client.post(
        "/api/v1/settings/classification/test",
        json={"name": ""},
        headers=auth_header(tokens["admin"]),
    )
    assert response.status_code == 422
