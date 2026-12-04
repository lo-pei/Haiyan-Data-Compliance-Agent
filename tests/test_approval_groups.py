"""审批组成员管理：租户级命名会签人模板，创建更新单/整改任务时可整体带出。"""

import pytest
import pytest_asyncio
from conftest import TENANT_A, auth_header

from idca.domains.law.service import import_corpus
from idca.domains.settings.service import (
    SettingsService,
    normalize_approval_groups,
)

UPDATES_PATH = "/api/v1/law/updates"
TASKS_PATH = "/api/v1/remediation/tasks"
GROUPS_PATH = "/api/v1/settings/approval-groups"


@pytest_asyncio.fixture(autouse=True)
async def _schema_ready():
    from idca.platform.db import init_db

    await init_db()


def _corpus(code: str, version: str, articles: list[tuple[str, str, str]]) -> dict:
    return {
        "law_code": code,
        "law_name": f"测试法（{code}）",
        "effective_date": "2026-01-01",
        "source_url": "https://example.gov.cn/law",
        "corpus_version": version,
        "articles": [
            {"article_no": no, "topic": topic, "text": text} for no, topic, text in articles
        ],
    }


async def _save_groups(client, token: str, groups: list[dict]):
    return await client.put(
        GROUPS_PATH, json={"groups": groups}, headers=auth_header(token)
    )


def test_normalize_approval_groups_rules():
    groups = normalize_approval_groups(
        [
            {
                "name": " 法务组 ",
                "members": [" X@Example.com ", "x@example.com", "y@example.com"],
            }
        ]
    )
    assert groups == [
        {"name": "法务组", "members": ["x@example.com", "y@example.com"]}
    ]

    with pytest.raises(ValueError, match="重复"):
        normalize_approval_groups(
            [
                {"name": "法务组", "members": ["a@example.com"]},
                {"name": "法务组", "members": ["b@example.com"]},
            ]
        )
    with pytest.raises(ValueError, match="至少"):
        normalize_approval_groups([{"name": "空组", "members": []}])
    with pytest.raises(ValueError, match="最多"):
        normalize_approval_groups(
            [
                {"name": f"组{i}", "members": ["a@example.com"]}
                for i in range(21)
            ]
        )
    with pytest.raises(ValueError, match="名称不能为空"):
        normalize_approval_groups([{"name": "  ", "members": ["a@example.com"]}])


async def test_approval_groups_settings_roundtrip(client, tokens):
    empty = await client.get(GROUPS_PATH, headers=auth_header(tokens["admin"]))
    assert empty.status_code == 200, empty.text
    data = empty.json()["data"]
    assert data["groups"] is None
    assert data["effective_groups"] == []
    assert data["max_groups"] == 20
    assert data["max_members"] == 10

    saved = await _save_groups(
        client,
        tokens["admin"],
        [
            {"name": " 法务组 ", "members": ["Legal@Example.com", "b@example.com"]},
            {"name": "安全组", "members": ["sec@example.com"]},
        ],
    )
    assert saved.status_code == 200, saved.text
    data = saved.json()["data"]
    assert data["groups"] == [
        {"name": "法务组", "members": ["legal@example.com", "b@example.com"]},
        {"name": "安全组", "members": ["sec@example.com"]},
    ]
    assert data["effective_groups"] == data["groups"]
    assert data["updated_by"] == "admin@idca.local"

    # 只读角色可读取，写入被拒
    read_only = await client.get(GROUPS_PATH, headers=auth_header(tokens["auditor"]))
    assert read_only.status_code == 200
    denied = await _save_groups(client, tokens["auditor"], [])
    assert denied.status_code == 403

    # 重名（忽略大小写）与空成员都被拒绝
    duplicated = await _save_groups(
        client,
        tokens["admin"],
        [
            {"name": "法务组", "members": ["a@example.com"]},
            {"name": "法务组", "members": ["b@example.com"]},
        ],
    )
    assert duplicated.status_code == 422, duplicated.text
    assert "重复" in duplicated.json()["message"]

    missing_members = await _save_groups(
        client, tokens["admin"], [{"name": "空组", "members": []}]
    )
    assert missing_members.status_code == 422

    too_many = await _save_groups(
        client,
        tokens["admin"],
        [{"name": "大组", "members": [f"a{i}@example.com" for i in range(11)]}],
    )
    assert too_many.status_code == 422

    # 清空后不再有审批组
    cleared = await client.put(
        GROUPS_PATH, json={"groups": None}, headers=auth_header(tokens["admin"])
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["data"]["groups"] is None
    assert cleared.json()["data"]["effective_groups"] == []


async def test_approval_groups_dirty_data_is_skipped(session):
    service = SettingsService(session)
    row = await service.update_approval_groups(
        TENANT_A,
        "admin@idca.local",
        groups=[{"name": "法务组", "members": ["a@example.com"]}],
    )
    # 直接写入脏数据：读取时逐组跳过，不影响其余配置
    row.approval_groups = [
        {"name": "法务组", "members": ["a@example.com"]},
        {"name": "", "members": []},
        "junk",
        {"name": "安全组", "members": ["b@example.com"]},
    ]
    await session.commit()
    override, effective = await service.approval_groups(TENANT_A)
    assert [group["name"] for group in override or []] == ["法务组", "安全组"]
    assert effective == override


async def test_law_update_with_approver_group(client, tokens, session):
    await _save_groups(
        client,
        tokens["admin"],
        [{"name": "法务组", "members": ["a@example.com", "B@example.com"]}],
    )
    await import_corpus(
        session, _corpus("TESTAG1", "2026.12.1", [("第一条", "甲", "条文甲。")])
    )
    created = await client.post(
        UPDATES_PATH,
        json={
            "payload": _corpus(
                "TESTAG1", "2026.12.2", [("第一条", "甲", "条文甲（修订）。")]
            ),
            "approver_group": " 法务组 ",
        },
        headers=auth_header(tokens["admin"]),
    )
    assert created.status_code == 201, created.text
    data = created.json()["data"]
    assert data["approvers"] == ["a@example.com", "b@example.com"]
    assert data["approval_threshold"] == 2
    assert [row["approver_email"] for row in data["approvals"]] == [
        "a@example.com",
        "b@example.com",
    ]

    conflicted = await client.post(
        UPDATES_PATH,
        json={
            "payload": _corpus(
                "TESTAG2", "2026.12.2", [("第一条", "甲", "条文甲（修订）。")]
            ),
            "approver_group": "法务组",
            "approvers": ["x@example.com"],
        },
        headers=auth_header(tokens["admin"]),
    )
    assert conflicted.status_code == 422, conflicted.text
    assert "审批组" in conflicted.json()["message"]

    unknown = await client.post(
        UPDATES_PATH,
        json={
            "payload": _corpus(
                "TESTAG3", "2026.12.2", [("第一条", "甲", "条文甲（修订）。")]
            ),
            "approver_group": "不存在的组",
        },
        headers=auth_header(tokens["admin"]),
    )
    assert unknown.status_code == 422, unknown.text
    assert "不存在" in unknown.json()["message"]


async def test_remediation_task_with_approver_group(client, tokens):
    await _save_groups(
        client,
        tokens["admin"],
        [{"name": "法务组", "members": ["a@example.com", "b@example.com"]}],
    )
    created = await client.post(
        TASKS_PATH,
        json={"title": "按审批组带入会签", "severity": "high", "approver_group": "法务组"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert created.status_code == 201, created.text
    data = created.json()["data"]
    assert data["approvers"] == ["a@example.com", "b@example.com"]
    assert data["approval_threshold"] == 2
    assert all(row["decision"] == "pending" for row in data["approvals"])

    conflicted = await client.post(
        TASKS_PATH,
        json={
            "title": "冲突",
            "approver_group": "法务组",
            "approvers": ["x@example.com"],
        },
        headers=auth_header(tokens["reviewer"]),
    )
    assert conflicted.status_code == 422, conflicted.text

    unknown = await client.post(
        TASKS_PATH,
        json={"title": "未知组", "approver_group": "不存在的组"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert unknown.status_code == 422, unknown.text


async def test_approval_groups_tenant_isolation(client, tokens):
    await _save_groups(
        client,
        tokens["admin"],
        [{"name": "法务组", "members": ["a@example.com"]}],
    )
    # TENANT_B 的账号看不到 TENANT_A 的审批组，也不能按名称带入
    other = await client.get(GROUPS_PATH, headers=auth_header(tokens["outsider"]))
    assert other.status_code == 200, other.text
    assert other.json()["data"]["groups"] is None
    assert other.json()["data"]["effective_groups"] == []

    created = await client.post(
        TASKS_PATH,
        json={"title": "跨租户审批组", "approver_group": "法务组"},
        headers=auth_header(tokens["outsider"]),
    )
    assert created.status_code == 422, created.text
    assert "不存在" in created.json()["message"]