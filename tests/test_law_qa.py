from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from conftest import TENANT_A, TENANT_B, auth_header
from sqlalchemy import update

from idca.domains.auth.service import AuthService
from idca.domains.law.qa_retention import purge_records
from idca.domains.law.service import import_corpus
from idca.platform.audit import list_audit_logs
from idca.platform.models import LawQaRecord

ASK_PATH = "/api/v1/law/ask"
HISTORY_PATH = "/api/v1/law/qa-records"

CORPUS = {
    "law_code": "TESTQA",
    "law_name": "测试个人信息保护法",
    "effective_date": "2026-01-01",
    "source_url": "https://example.gov.cn/law",
    "corpus_version": "2026.12.1",
    "articles": [
        {
            "article_no": "第四十五条",
            "topic": "查阅、复制与可携带权",
            "text": "个人有权向个人信息处理者查阅、复制其个人信息。"
            "个人请求将个人信息转移至其指定的个人信息处理者，符合条件的，应当提供转移的途径。",
        },
        {
            "article_no": "第三十九条",
            "topic": "出境场景的告知与单独同意",
            "text": "向境外提供个人信息的，应当告知境外接收方的名称、联系方式与处理目的，"
            "并取得个人的单独同意。",
        },
    ],
}


class _FakeClient:
    """替身模型：记录调用次数，按预设 payload 返回。"""

    def __init__(self, payload: dict) -> None:
        self.payload = payload
        self.calls = 0

    async def complete_json(self, system: str, user: str) -> dict:
        self.calls += 1
        assert "第四十五条" in user or "第三十九条" in user
        return self.payload


def _payload(**overrides) -> dict:
    base = {
        "refused": False,
        "refuse_reason": "",
        "conclusion": "应在设置页提供查阅与复制入口。",
        "basis": [
            {
                "article_no": "第四十五条",
                "quote": "个人有权向个人信息处理者查阅、复制其个人信息。",
                "reason": "该条直接赋予查阅、复制权。",
            }
        ],
        "conditions": "适用于已收集个人信息的处理者。",
        "exceptions": "第十八条第一款、第十九条情形除外。",
        "advice": "在隐私中心增加查阅与复制入口，并保留十五个工作日答复时限。",
        "confidence": 0.9,
    }
    base.update(overrides)
    return base


@pytest_asyncio.fixture(autouse=True)
async def _seed_corpus():
    from idca.platform.db import get_session_factory, init_db

    await init_db()
    async with get_session_factory()() as db:
        await import_corpus(db, CORPUS)


def _use_client(monkeypatch, payload: dict) -> _FakeClient:
    fake = _FakeClient(payload)
    monkeypatch.setattr("idca.api.routers.law.build_llm_client", lambda: fake)
    return fake


async def test_ask_answered_with_valid_citation(client, tokens, monkeypatch):
    _use_client(monkeypatch, _payload())
    response = await client.post(
        ASK_PATH,
        json={"question": "个人信息的查阅权如何行使", "law": "TESTQA"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["status"] == "answered"
    assert data["conclusion"]
    assert data["basis"][0]["article_no"] == "第四十五条"
    assert data["basis"][0]["quote"]
    assert data["prompt_version"] == "law-qa-v2"
    assert data["retrieved"]
    assert data["confidence"] == pytest.approx(0.9)


async def test_ask_refuses_when_no_article_retrieved(client, tokens, monkeypatch):
    def _explode():  # 未检索到条文时不应调用模型
        raise AssertionError("模型不应被调用")

    monkeypatch.setattr("idca.api.routers.law.build_llm_client", _explode)
    response = await client.post(
        ASK_PATH,
        json={"question": "火星基地的氧气供应如何安排", "law": "TESTQA"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["status"] == "refused"
    assert "未检索到" in data["refusal_reason"]
    assert data["retrieved"] == []


async def test_ask_drops_citation_outside_retrieval(client, tokens, monkeypatch):
    _use_client(
        monkeypatch,
        _payload(
            basis=[{"article_no": "第九十九条", "quote": "虚构条文", "reason": "编造"}],
        ),
    )
    response = await client.post(
        ASK_PATH,
        json={"question": "个人信息可以随便提供给第三方吗", "law": "TESTQA"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 200
    data = response.json()["data"]
    # 引用了检索结果以外的条号，全部过滤后按拒答处理
    assert data["status"] == "refused"
    assert "可核验的条文引用" in data["refusal_reason"]


async def test_ask_clears_quote_not_in_article_text(client, tokens, monkeypatch):
    _use_client(
        monkeypatch,
        _payload(
            basis=[
                {
                    "article_no": "第四十五条",
                    "quote": "这段原文并不存在于条文中",
                    "reason": "支撑查阅权",
                }
            ],
        ),
    )
    response = await client.post(
        ASK_PATH,
        json={"question": "查阅个人信息需要多久答复", "law": "TESTQA"},
        headers=auth_header(tokens["reviewer"]),
    )
    data = response.json()["data"]
    assert data["status"] == "answered"
    assert data["basis"][0]["article_no"] == "第四十五条"
    assert data["basis"][0]["quote"] == ""


async def test_ask_respects_model_refusal(client, tokens, monkeypatch):
    _use_client(
        monkeypatch,
        _payload(
            refused=True,
            refuse_reason="问题涉及境外司法辖区，现有条文不足",
            basis=[],
        ),
    )
    response = await client.post(
        ASK_PATH,
        json={"question": "向境外提供个人信息需要哪些手续", "law": "TESTQA"},
        headers=auth_header(tokens["reviewer"]),
    )
    data = response.json()["data"]
    assert data["status"] == "refused"
    assert data["refusal_reason"] == "问题涉及境外司法辖区，现有条文不足"


async def test_ask_requires_model(client, tokens, monkeypatch):
    monkeypatch.setattr("idca.api.routers.law.build_llm_client", lambda: None)
    response = await client.post(
        ASK_PATH,
        json={"question": "查阅个人信息需要多久答复", "law": "TESTQA"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 503
    assert response.json()["code"] == 1006


async def test_ask_requires_law_read(client, session):
    email = "submitter-ask@idca.local"
    password = "Submitter#12345"
    await AuthService(session).create_user(
        tenant_id=TENANT_A,
        email=email,
        password=password,
        role_codes=("submitter",),
    )
    login = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    token = login.json()["data"]["access_token"]
    response = await client.post(
        ASK_PATH,
        json={"question": "查阅个人信息需要多久答复", "law": "TESTQA"},
        headers=auth_header(token),
    )
    assert response.status_code == 403


async def test_ask_writes_audit(client, tokens, session, monkeypatch):
    _use_client(monkeypatch, _payload())
    response = await client.post(
        ASK_PATH,
        json={"question": "个人信息的查阅权如何行使", "law": "TESTQA"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 200

    rows, total = await list_audit_logs(
        session, TENANT_A, event="law_question_answered", limit=5
    )
    assert total >= 1
    detail = rows[0].detail
    assert detail["status"] == "answered"
    assert detail["citations"] == ["第四十五条"]
    assert detail["question_chars"] == len("个人信息的查阅权如何行使")


async def test_qa_history_persists_and_exports(client, tokens, session, monkeypatch):
    _use_client(monkeypatch, _payload())
    answered = await client.post(
        ASK_PATH,
        json={"question": "个人信息的查阅权如何行使", "law": "TESTQA"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert answered.status_code == 200
    record_id = answered.json()["data"]["record_id"]
    assert record_id

    listing = await client.get(
        f"{HISTORY_PATH}?limit=5", headers=auth_header(tokens["reviewer"])
    )
    assert listing.status_code == 200
    items = listing.json()["data"]["items"]
    assert any(item["id"] == record_id for item in items)
    assert "result" not in items[0]

    detail = await client.get(
        f"{HISTORY_PATH}/{record_id}", headers=auth_header(tokens["reviewer"])
    )
    assert detail.status_code == 200
    assert detail.json()["data"]["result"]["conclusion"]

    report = await client.get(
        f"{HISTORY_PATH}/{record_id}/report",
        headers=auth_header(tokens["reviewer"]),
    )
    assert report.status_code == 200
    assert "法规问答记录" in report.text
    assert "个人信息的查阅权如何行使" in report.text
    assert "第四十五条" in report.text

    rows, total = await list_audit_logs(
        session, TENANT_A, event="law_qa_report_exported", limit=5
    )
    assert total >= 1
    assert rows[0].detail["record_id"] == record_id


async def test_qa_refusal_is_persisted(client, tokens):
    refused = await client.post(
        ASK_PATH,
        json={"question": "火星基地的氧气供应如何安排", "law": "TESTQA"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert refused.status_code == 200
    data = refused.json()["data"]
    assert data["status"] == "refused"
    assert data["record_id"]

    detail = await client.get(
        f"{HISTORY_PATH}/{data['record_id']}",
        headers=auth_header(tokens["reviewer"]),
    )
    assert detail.status_code == 200
    assert detail.json()["data"]["status"] == "refused"
    assert detail.json()["data"]["refusal_reason"]


async def test_qa_history_filters(client, tokens, monkeypatch):
    _use_client(monkeypatch, _payload())
    answered = await client.post(
        ASK_PATH,
        json={"question": "个人信息的查阅权如何行使", "law": "TESTQA"},
        headers=auth_header(tokens["reviewer"]),
    )
    answered_id = answered.json()["data"]["record_id"]
    refused = await client.post(
        ASK_PATH,
        json={"question": "火星基地的氧气供应如何安排", "law": "TESTQA"},
        headers=auth_header(tokens["reviewer"]),
    )
    refused_id = refused.json()["data"]["record_id"]
    assert answered_id and refused_id

    async def _ids(query: str) -> list[str]:
        response = await client.get(
            f"{HISTORY_PATH}?limit=100&{query}", headers=auth_header(tokens["reviewer"])
        )
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        assert data["total"] == len(data["items"])
        return [item["id"] for item in data["items"]]

    refused_ids = await _ids("status=refused")
    assert refused_id in refused_ids
    assert answered_id not in refused_ids

    answered_ids = await _ids("status=answered")
    assert answered_id in answered_ids
    assert refused_id not in answered_ids

    keyword_ids = await _ids("keyword=火星")
    assert refused_id in keyword_ids
    assert answered_id not in keyword_ids

    law_ids = await _ids("law_code=TESTQA")
    assert answered_id in law_ids
    assert refused_id in law_ids

    assert await _ids("law_code=OTHERLAW") == []
    combined = await _ids("status=refused&keyword=火星")
    assert refused_id in combined
    assert answered_id not in combined

    bad = await client.get(
        f"{HISTORY_PATH}?status=bogus", headers=auth_header(tokens["reviewer"])
    )
    assert bad.status_code == 422


async def test_qa_history_filters_by_time_window(client, tokens, session, monkeypatch):
    """按提问时间过滤：窗口外不含、窗口内含，倒置区间 422。"""
    _use_client(monkeypatch, _payload())
    created = await client.post(
        ASK_PATH,
        json={"question": "个人信息的查阅权如何行使", "law": "TESTQA"},
        headers=auth_header(tokens["reviewer"]),
    )
    record_id = created.json()["data"]["record_id"]
    assert record_id

    old = datetime.now(UTC) - timedelta(days=10)
    await session.execute(
        update(LawQaRecord).where(LawQaRecord.id == record_id).values(created_at=old)
    )
    await session.commit()

    def _iso(value: datetime) -> str:
        return value.isoformat().replace("+00:00", "Z")

    async def _ids(query: str) -> list[str]:
        response = await client.get(
            f"{HISTORY_PATH}?limit=100&{query}",
            headers=auth_header(tokens["reviewer"]),
        )
        assert response.status_code == 200, response.text
        return [item["id"] for item in response.json()["data"]["items"]]

    recent_since = _iso(datetime.now(UTC) - timedelta(days=7))
    assert record_id not in await _ids(f"since={recent_since}")

    month_since = _iso(datetime.now(UTC) - timedelta(days=30))
    assert record_id in await _ids(f"since={month_since}")

    before_until = _iso(old - timedelta(days=1))
    assert record_id not in await _ids(f"until={before_until}")

    rejected = await client.get(
        f"{HISTORY_PATH}?since={_iso(datetime.now(UTC))}"
        f"&until={_iso(datetime.now(UTC) - timedelta(days=1))}",
        headers=auth_header(tokens["reviewer"]),
    )
    assert rejected.status_code == 422
    assert "开始时间不能晚于结束时间" in rejected.json()["message"]


async def test_purge_drops_expired_records(client, tokens, session, monkeypatch):
    _use_client(monkeypatch, _payload())
    answered = await client.post(
        ASK_PATH,
        json={"question": "个人信息的查阅权如何行使", "law": "TESTQA"},
        headers=auth_header(tokens["reviewer"]),
    )
    record_id = answered.json()["data"]["record_id"]
    assert record_id

    expired = datetime.now(UTC) - timedelta(days=400)
    await session.execute(
        update(LawQaRecord)
        .where(LawQaRecord.tenant_id == TENANT_A)
        .values(created_at=expired)
    )
    await session.commit()

    preview = await purge_records(session, days=180, dry_run=True)
    assert preview.deleted >= 1
    detail = await client.get(
        f"{HISTORY_PATH}/{record_id}", headers=auth_header(tokens["reviewer"])
    )
    assert detail.status_code == 200

    # 不传 archive_dir 为显式直接删除（仅供人工确认的路径），本用例只验证清理范围
    report = await purge_records(session, days=180)
    assert report.deleted == preview.deleted
    assert report.archived == 0
    listing = await client.get(
        f"{HISTORY_PATH}?limit=100", headers=auth_header(tokens["reviewer"])
    )
    assert listing.json()["data"]["total"] == 0

    with pytest.raises(ValueError):
        await purge_records(session, days=0)


async def test_qa_record_delete_scoped_and_audited(client, tokens, session, monkeypatch):
    """单条删除：仅 law:write、租户内生效、写审计且不记原文，删除后详情 404。"""
    _use_client(monkeypatch, _payload())
    answered = await client.post(
        ASK_PATH,
        json={"question": "个人信息的查阅权如何行使", "law": "TESTQA"},
        headers=auth_header(tokens["reviewer"]),
    )
    record_id = answered.json()["data"]["record_id"]
    assert record_id

    # 无 law:write 的角色不能删除
    denied = await client.delete(
        f"{HISTORY_PATH}/{record_id}", headers=auth_header(tokens["reviewer"])
    )
    assert denied.status_code == 403

    # 跨租户记录对管理员也不可见（404 且记录保留）
    from idca.domains.law.qa_history import save_record

    foreign = await save_record(
        session,
        tenant_id=TENANT_B,
        created_by="outsider@idca.local",
        question="其他租户的问题",
        law_code="TESTQA",
        result={"status": "answered"},
    )
    cross = await client.delete(
        f"{HISTORY_PATH}/{foreign.id}", headers=auth_header(tokens["admin"])
    )
    assert cross.status_code == 404
    still_there = await client.get(
        f"{HISTORY_PATH}?limit=100", headers=auth_header(tokens["outsider"])
    )
    assert any(item["id"] == foreign.id for item in still_there.json()["data"]["items"])
    # 清理该记录：后续用例假设 TENANT_B 没有问答记录
    await session.delete(foreign)
    await session.commit()

    deleted = await client.delete(
        f"{HISTORY_PATH}/{record_id}", headers=auth_header(tokens["admin"])
    )
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["data"] == {"deleted": True, "record_id": record_id}

    detail = await client.get(
        f"{HISTORY_PATH}/{record_id}", headers=auth_header(tokens["reviewer"])
    )
    assert detail.status_code == 404
    missing = await client.delete(
        f"{HISTORY_PATH}/{record_id}", headers=auth_header(tokens["admin"])
    )
    assert missing.status_code == 404

    rows, total = await list_audit_logs(
        session, TENANT_A, event="law_qa_record_deleted", limit=5
    )
    assert total >= 1
    assert rows[0].detail["record_id"] == record_id
    assert rows[0].detail["status"] == "answered"
    assert rows[0].detail["had_feedback"] is False
    # 审计不保存问题与结论原文
    assert "question" not in rows[0].detail
    assert "conclusion" not in rows[0].detail


async def test_qa_feedback_overwrites_and_audits(client, tokens, session, monkeypatch):
    _use_client(monkeypatch, _payload())
    answered = await client.post(
        ASK_PATH,
        json={"question": "个人信息的查阅权如何行使", "law": "TESTQA"},
        headers=auth_header(tokens["reviewer"]),
    )
    record_id = answered.json()["data"]["record_id"]
    feedback_path = f"{HISTORY_PATH}/{record_id}/feedback"

    first = await client.post(
        feedback_path,
        json={"useful": False, "note": "没有引用第四十六条"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert first.status_code == 200, first.text
    data = first.json()["data"]
    assert data["feedback"] == "unhelpful"
    assert data["feedback_note"] == "没有引用第四十六条"
    assert data["feedback_by"] == "reviewer@idca.local"
    assert data["feedback_at"]

    again = await client.post(
        feedback_path,
        json={"useful": True, "note": ""},
        headers=auth_header(tokens["reviewer"]),
    )
    assert again.status_code == 200
    assert again.json()["data"]["feedback"] == "helpful"
    assert again.json()["data"]["feedback_note"] == ""

    detail = await client.get(
        f"{HISTORY_PATH}/{record_id}", headers=auth_header(tokens["reviewer"])
    )
    assert detail.json()["data"]["feedback"] == "helpful"

    listing = await client.get(
        f"{HISTORY_PATH}?limit=100", headers=auth_header(tokens["reviewer"])
    )
    item = next(row for row in listing.json()["data"]["items"] if row["id"] == record_id)
    assert item["feedback"] == "helpful"

    rows, total = await list_audit_logs(
        session, TENANT_A, event="law_qa_feedback_recorded", limit=5
    )
    assert total >= 2
    assert rows[0].detail["record_id"] == record_id
    assert rows[0].detail["feedback"] == "helpful"
    assert rows[0].detail["note_chars"] == 0

    missing = await client.post(
        f"{HISTORY_PATH}/not-exists/feedback",
        json={"useful": True},
        headers=auth_header(tokens["reviewer"]),
    )
    assert missing.status_code == 404

    denied = await client.post(
        feedback_path,
        json={"useful": True},
        headers=auth_header(tokens["outsider"]),
    )
    assert denied.status_code == 404


async def test_qa_feedback_stats_groups_by_law(client, tokens, monkeypatch):
    _use_client(monkeypatch, _payload())
    before = (
        await client.get(
            f"{HISTORY_PATH}/feedback-stats", headers=auth_header(tokens["reviewer"])
        )
    ).json()["data"]
    before_group = next(
        (item for item in before["by_law"] if item["law_code"] == "TESTQA"),
        {"total": 0, "helpful": 0, "unhelpful": 0},
    )
    answered = await client.post(
        ASK_PATH,
        json={"question": "个人信息的查阅权如何行使", "law": "TESTQA"},
        headers=auth_header(tokens["reviewer"]),
    )
    helpful_id = answered.json()["data"]["record_id"]
    second = await client.post(
        ASK_PATH,
        json={"question": "个人信息能否转移到其他处理者", "law": "TESTQA"},
        headers=auth_header(tokens["reviewer"]),
    )
    unhelpful_id = second.json()["data"]["record_id"]
    refused = await client.post(
        ASK_PATH,
        json={"question": "火星基地的氧气供应如何安排", "law": "TESTQA"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert refused.json()["data"]["status"] == "refused"

    for record_id, useful in ((helpful_id, True), (unhelpful_id, False)):
        response = await client.post(
            f"{HISTORY_PATH}/{record_id}/feedback",
            json={"useful": useful},
            headers=auth_header(tokens["reviewer"]),
        )
        assert response.status_code == 200, response.text

    stats = await client.get(
        f"{HISTORY_PATH}/feedback-stats", headers=auth_header(tokens["reviewer"])
    )
    assert stats.status_code == 200, stats.text
    data = stats.json()["data"]
    assert data["total"] == before["total"] + 3
    assert data["helpful"] == before["helpful"] + 1
    assert data["unhelpful"] == before["unhelpful"] + 1
    assert data["unrated"] == before["unrated"] + 1
    rated = data["helpful"] + data["unhelpful"]
    assert data["helpful_ratio"] == round(data["helpful"] / rated, 3)

    group = next(item for item in data["by_law"] if item["law_code"] == "TESTQA")
    assert group["total"] == before_group["total"] + 3
    assert group["helpful"] == before_group["helpful"] + 1
    assert group["unhelpful"] == before_group["unhelpful"] + 1
    group_rated = group["helpful"] + group["unhelpful"]
    assert group["helpful_ratio"] == round(group["helpful"] / group_rated, 3)

    empty = await client.get(
        f"{HISTORY_PATH}/feedback-stats", headers=auth_header(tokens["outsider"])
    )
    assert empty.status_code == 200
    assert empty.json()["data"]["total"] == 0
    assert empty.json()["data"]["by_law"] == []


async def test_qa_history_is_tenant_scoped(client, tokens, monkeypatch):
    _use_client(monkeypatch, _payload())
    answered = await client.post(
        ASK_PATH,
        json={"question": "个人信息的查阅权如何行使", "law": "TESTQA"},
        headers=auth_header(tokens["reviewer"]),
    )
    record_id = answered.json()["data"]["record_id"]

    listing = await client.get(
        f"{HISTORY_PATH}?limit=100", headers=auth_header(tokens["outsider"])
    )
    assert listing.status_code == 200
    assert all(item["id"] != record_id for item in listing.json()["data"]["items"])

    detail = await client.get(
        f"{HISTORY_PATH}/{record_id}", headers=auth_header(tokens["outsider"])
    )
    assert detail.status_code == 404

    report = await client.get(
        f"{HISTORY_PATH}/{record_id}/report",
        headers=auth_header(tokens["outsider"]),
    )
    assert report.status_code == 404


def _iso(value: datetime) -> str:
    """查询串用 Z 表示 UTC，避免 `+00:00` 里的加号被解码成空格。"""
    return value.isoformat().replace("+00:00", "Z")


async def test_feedback_stats_group_by_prompt_and_filter_time(
    client, tokens, session, monkeypatch
):
    """统计按 Prompt 版本分组；时间范围按提问时间过滤，历史版本可比。"""
    from idca.domains.law.qa_history import save_record

    _use_client(monkeypatch, _payload())
    before = (
        await client.get(
            f"{HISTORY_PATH}/feedback-stats", headers=auth_header(tokens["reviewer"])
        )
    ).json()["data"]

    answered = await client.post(
        ASK_PATH,
        json={"question": "个人信息的查阅权如何行使", "law": "TESTQA"},
        headers=auth_header(tokens["reviewer"]),
    )
    current_id = answered.json()["data"]["record_id"]
    await client.post(
        f"{HISTORY_PATH}/{current_id}/feedback",
        json={"useful": True},
        headers=auth_header(tokens["reviewer"]),
    )

    legacy = await save_record(
        session,
        tenant_id=TENANT_A,
        created_by="legacy@idca.local",
        question="迁移前的旧问答",
        law_code="TESTQA",
        result={"status": "answered", "prompt_version": "law-qa-v0"},
    )
    recent = await save_record(
        session,
        tenant_id=TENANT_A,
        created_by="legacy@idca.local",
        question="新 Prompt 版本的问答",
        law_code="TESTQA",
        result={"status": "answered", "prompt_version": "law-qa-v2"},
    )
    await session.execute(
        update(LawQaRecord)
        .where(LawQaRecord.id == legacy.id)
        .values(created_at=datetime.now(UTC) - timedelta(days=30))
    )
    await session.commit()
    await client.post(
        f"{HISTORY_PATH}/{recent.id}/feedback",
        json={"useful": False, "note": "答非所问"},
        headers=auth_header(tokens["reviewer"]),
    )

    stats = (
        await client.get(
            f"{HISTORY_PATH}/feedback-stats", headers=auth_header(tokens["reviewer"])
        )
    ).json()["data"]
    assert stats["total"] == before["total"] + 3
    prompts = {item["prompt_version"]: item for item in stats["by_prompt"]}
    assert prompts["law-qa-v2"]["helpful"] >= 1
    assert prompts["law-qa-v2"]["unhelpful"] >= 1
    assert prompts["law-qa-v0"]["total"] >= 1

    listing = await client.get(
        f"{HISTORY_PATH}?limit=100", headers=auth_header(tokens["reviewer"])
    )
    item = next(
        row for row in listing.json()["data"]["items"] if row["id"] == current_id
    )
    assert item["prompt_version"] == "law-qa-v2"

    since = _iso(datetime.now(UTC) - timedelta(days=7))
    window = (
        await client.get(
            f"{HISTORY_PATH}/feedback-stats?since={since}",
            headers=auth_header(tokens["reviewer"]),
        )
    ).json()["data"]
    assert window["total"] == before["total"] + 2
    assert "law-qa-v0" not in {row["prompt_version"] for row in window["by_prompt"]}

    until = _iso(datetime.now(UTC) - timedelta(days=7))
    old_only = (
        await client.get(
            f"{HISTORY_PATH}/feedback-stats?until={until}",
            headers=auth_header(tokens["reviewer"]),
        )
    ).json()["data"]
    assert old_only["total"] == 1
    assert [row["prompt_version"] for row in old_only["by_prompt"]] == ["law-qa-v0"]

    reversed_range = await client.get(
        f"{HISTORY_PATH}/feedback-stats?since={until}&until={since}",
        headers=auth_header(tokens["reviewer"]),
    )
    assert reversed_range.status_code == 422
    assert "开始时间不能晚于结束时间" in reversed_range.json()["message"]


async def test_qa_feedback_reason_categorized_in_stats(client, tokens, session, monkeypatch):
    """差评原因落库、好评清空、非法代码 422，统计按原因分组且带中文标签。"""
    _use_client(monkeypatch, _payload())
    before = (
        await client.get(
            f"{HISTORY_PATH}/feedback-stats", headers=auth_header(tokens["reviewer"])
        )
    ).json()["data"]

    async def ask(question: str) -> str:
        response = await client.post(
            ASK_PATH,
            json={"question": question, "law": "TESTQA"},
            headers=auth_header(tokens["reviewer"]),
        )
        assert response.status_code == 200, response.text
        return response.json()["data"]["record_id"]

    cited_id = await ask("个人信息的查阅权如何行使")
    vague_id = await ask("个人信息能否转移到其他处理者")
    other_id = await ask("个人信息的复制权如何实现")

    first = await client.post(
        f"{HISTORY_PATH}/{cited_id}/feedback",
        json={"useful": False, "reason": "citation_issue", "note": "引用条号不对"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert first.status_code == 200, first.text
    assert first.json()["data"]["feedback_reason"] == "citation_issue"

    no_reason = await client.post(
        f"{HISTORY_PATH}/{vague_id}/feedback",
        json={"useful": False},
        headers=auth_header(tokens["reviewer"]),
    )
    assert no_reason.status_code == 200
    assert no_reason.json()["data"]["feedback_reason"] == ""

    other = await client.post(
        f"{HISTORY_PATH}/{other_id}/feedback",
        json={"useful": False, "reason": "other"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert other.status_code == 200

    invalid = await client.post(
        f"{HISTORY_PATH}/{vague_id}/feedback",
        json={"useful": False, "reason": "made-up"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert invalid.status_code == 422
    assert "反馈原因不在可选范围" in invalid.json()["message"]

    cleared = await client.post(
        f"{HISTORY_PATH}/{cited_id}/feedback",
        json={"useful": True, "reason": "citation_issue"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert cleared.status_code == 200
    assert cleared.json()["data"]["feedback_reason"] == ""

    detail = await client.get(
        f"{HISTORY_PATH}/{cited_id}", headers=auth_header(tokens["reviewer"])
    )
    assert detail.json()["data"]["feedback_reason"] == ""

    stats = (
        await client.get(
            f"{HISTORY_PATH}/feedback-stats", headers=auth_header(tokens["reviewer"])
        )
    ).json()["data"]

    def reason_count(data: dict, reason: str) -> int:
        return next(
            (row["count"] for row in data["by_reason"] if row["reason"] == reason),
            0,
        )

    assert stats["unhelpful"] == before["unhelpful"] + 2
    assert stats["helpful"] == before["helpful"] + 1
    assert reason_count(stats, "other") == reason_count(before, "other") + 1
    assert reason_count(stats, "") == reason_count(before, "") + 1
    # citation_issue 已由差评改为好评：原因随之清空、不计入差评原因分布
    assert reason_count(stats, "citation_issue") == reason_count(before, "citation_issue")
    labels = {row["reason"]: row["label"] for row in stats["by_reason"]}
    assert labels["other"] == "其他原因"
    assert labels[""] == "未注明原因"

    rows, _ = await list_audit_logs(
        session, TENANT_A, event="law_qa_feedback_recorded", limit=10
    )
    assert any(
        row.detail.get("record_id") == other_id and row.detail.get("reason") == "other"
        for row in rows
    )
    assert any(
        row.detail.get("record_id") == cited_id and row.detail.get("reason") == ""
        for row in rows
    )


async def test_feedback_by_reason_respects_time_window(client, tokens, session, monkeypatch):
    """按原因分组同样受提问时间窗约束：窗外差评不计入。"""
    _use_client(monkeypatch, _payload())
    answered = await client.post(
        ASK_PATH,
        json={"question": "个人信息的查阅权如何行使", "law": "TESTQA"},
        headers=auth_header(tokens["reviewer"]),
    )
    record_id = answered.json()["data"]["record_id"]
    await client.post(
        f"{HISTORY_PATH}/{record_id}/feedback",
        json={"useful": False, "reason": "outdated"},
        headers=auth_header(tokens["reviewer"]),
    )
    await session.execute(
        update(LawQaRecord)
        .where(LawQaRecord.id == record_id)
        .values(created_at=datetime.now(UTC) - timedelta(days=30))
    )
    await session.commit()

    since = _iso(datetime.now(UTC) - timedelta(days=7))
    window = (
        await client.get(
            f"{HISTORY_PATH}/feedback-stats?since={since}",
            headers=auth_header(tokens["reviewer"]),
        )
    ).json()["data"]
    assert "outdated" not in {row["reason"] for row in window["by_reason"]}

    full = (
        await client.get(
            f"{HISTORY_PATH}/feedback-stats", headers=auth_header(tokens["reviewer"])
        )
    ).json()["data"]
    assert "outdated" in {row["reason"] for row in full["by_reason"]}


class _RecordingClient:
    """记录每次用户消息的替身模型，用于断言多轮上下文确实带上了历史。"""

    def __init__(self, payload: dict) -> None:
        self.payload = payload
        self.user_messages: list[str] = []

    async def complete_json(self, system: str, user: str) -> dict:
        self.user_messages.append(user)
        return self.payload


async def test_multi_turn_session_context_and_restore(client, tokens, monkeypatch):
    """同一会话追问携带上一轮问答；会话按租户恢复，跨租户 404。"""
    fake = _RecordingClient(_payload())
    monkeypatch.setattr("idca.api.routers.law.build_llm_client", lambda: fake)

    first = await client.post(
        ASK_PATH,
        json={"question": "个人信息查阅权包含哪些内容", "law": "TESTQA"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert first.status_code == 200, first.text
    first_data = first.json()["data"]
    session_id = first_data["session_id"]
    assert session_id
    assert "对话历史" not in fake.user_messages[0]

    second = await client.post(
        ASK_PATH,
        json={
            "question": "向境外提供个人信息需要单独同意吗",
            "law": "TESTQA",
            "session_id": session_id,
        },
        headers=auth_header(tokens["reviewer"]),
    )
    assert second.status_code == 200, second.text
    second_data = second.json()["data"]
    assert second_data["session_id"] == session_id
    assert second_data["prompt_version"] == "law-qa-v2"
    assert "对话历史" in fake.user_messages[1]
    assert "个人信息查阅权包含哪些内容" in fake.user_messages[1]
    assert "应在设置页提供查阅与复制入口。" in fake.user_messages[1]

    restored = await client.get(
        f"/api/v1/law/qa-sessions/{session_id}",
        headers=auth_header(tokens["reviewer"]),
    )
    assert restored.status_code == 200, restored.text
    data = restored.json()["data"]
    assert data["session_id"] == session_id
    assert data["total"] == 2
    assert [item["question"] for item in data["items"]] == [
        "个人信息查阅权包含哪些内容",
        "向境外提供个人信息需要单独同意吗",
    ]
    assert all(item["session_id"] == session_id for item in data["items"])
    assert data["items"][0]["result"]["conclusion"]

    outsider = await client.get(
        f"/api/v1/law/qa-sessions/{session_id}",
        headers=auth_header(tokens["outsider"]),
    )
    assert outsider.status_code == 404

    bad = await client.post(
        ASK_PATH,
        json={"question": "个人信息的复制权如何实现", "law": "TESTQA", "session_id": "bad id!"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert bad.status_code == 422


async def test_export_qa_session_report(client, tokens, session, monkeypatch):
    """整段会话导出：会话信息与逐轮问答；审计只记编号与轮次；跨租户 404。"""
    _use_client(monkeypatch, _payload())
    first = await client.post(
        ASK_PATH,
        json={"question": "个人信息的查阅权如何行使", "law": "TESTQA"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert first.status_code == 200, first.text
    session_id = first.json()["data"]["session_id"]
    assert session_id
    second = await client.post(
        ASK_PATH,
        json={
            "question": "向境外提供个人信息需要单独同意吗",
            "law": "TESTQA",
            "session_id": session_id,
        },
        headers=auth_header(tokens["reviewer"]),
    )
    assert second.status_code == 200, second.text

    report = await client.get(
        f"/api/v1/law/qa-sessions/{session_id}/report",
        headers=auth_header(tokens["reviewer"]),
    )
    assert report.status_code == 200, report.text
    text = report.text
    assert text.startswith("# 法规问答会话")
    assert f"会话编号：{session_id}" in text
    assert "轮次：2" in text
    assert "## 第 1 轮" in text and "## 第 2 轮" in text
    assert "个人信息的查阅权如何行使" in text
    assert "应在设置页提供查阅与复制入口。" in text
    assert "第四十五条" in text

    rows, total = await list_audit_logs(
        session, TENANT_A, event="law_qa_session_exported", limit=5
    )
    assert total >= 1
    assert rows[0].detail["session_id"] == session_id
    assert rows[0].detail["records"] == 2
    # 审计不保存问题与结论原文
    assert "question" not in rows[0].detail
    assert "conclusion" not in rows[0].detail

    outsider = await client.get(
        f"/api/v1/law/qa-sessions/{session_id}/report",
        headers=auth_header(tokens["outsider"]),
    )
    assert outsider.status_code == 404
    missing = await client.get(
        "/api/v1/law/qa-sessions/not-exist/report",
        headers=auth_header(tokens["reviewer"]),
    )
    assert missing.status_code == 404


async def test_delete_qa_session_scoped_and_audited(client, tokens, session, monkeypatch):
    """整段删除：仅 law:write、租户内生效、返回条数与审计；其他会话保留。"""
    from idca.domains.law.qa_history import save_record

    _use_client(monkeypatch, _payload())
    first = await client.post(
        ASK_PATH,
        json={"question": "个人信息的查阅权如何行使", "law": "TESTQA"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert first.status_code == 200, first.text
    session_a = first.json()["data"]["session_id"]
    assert session_a
    second = await client.post(
        ASK_PATH,
        json={
            "question": "向境外提供个人信息需要单独同意吗",
            "law": "TESTQA",
            "session_id": session_a,
        },
        headers=auth_header(tokens["reviewer"]),
    )
    assert second.status_code == 200, second.text
    other = await client.post(
        ASK_PATH,
        json={"question": "个人信息的复制权如何实现", "law": "TESTQA"},
        headers=auth_header(tokens["reviewer"]),
    )
    session_b = other.json()["data"]["session_id"]
    assert session_b and session_b != session_a

    # 无 law:write 的角色不能删除
    denied = await client.delete(
        f"/api/v1/law/qa-sessions/{session_a}", headers=auth_header(tokens["reviewer"])
    )
    assert denied.status_code == 403

    # 跨租户会话对管理员不可见（404 且记录保留）
    foreign = await save_record(
        session,
        tenant_id=TENANT_B,
        created_by="outsider@idca.local",
        question="其他租户的会话",
        law_code="TESTQA",
        result={"status": "answered"},
        session_id="foreign-session",
    )
    cross = await client.delete(
        "/api/v1/law/qa-sessions/foreign-session", headers=auth_header(tokens["admin"])
    )
    assert cross.status_code == 404
    assert foreign.id  # 仍在库中（跨租户未删）

    deleted = await client.delete(
        f"/api/v1/law/qa-sessions/{session_a}", headers=auth_header(tokens["admin"])
    )
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["data"] == {
        "deleted": True,
        "session_id": session_a,
        "records": 2,
    }

    gone = await client.get(
        f"/api/v1/law/qa-sessions/{session_a}",
        headers=auth_header(tokens["reviewer"]),
    )
    assert gone.status_code == 404
    kept = await client.get(
        f"/api/v1/law/qa-sessions/{session_b}",
        headers=auth_header(tokens["reviewer"]),
    )
    assert kept.status_code == 200
    assert kept.json()["data"]["total"] == 1
    missing = await client.delete(
        f"/api/v1/law/qa-sessions/{session_a}", headers=auth_header(tokens["admin"])
    )
    assert missing.status_code == 404

    rows, total = await list_audit_logs(
        session, TENANT_A, event="law_qa_session_deleted", limit=5
    )
    assert total >= 1
    assert rows[0].detail["session_id"] == session_a
    assert rows[0].detail["records"] == 2
    assert "question" not in rows[0].detail
    assert "conclusion" not in rows[0].detail

    # 清理跨租户种子记录，避免影响其他用例的租户隔离断言
    await session.delete(foreign)
    await session.commit()


async def test_rename_qa_session(client, tokens, session, monkeypatch):
    """重命名会话：覆盖首问标题、可清除回退、删除会话连带清理；权限/校验/审计。"""
    from sqlalchemy import select as sa_select

    from idca.platform.models import LawQaSessionTitle

    _use_client(monkeypatch, _payload())
    first = await client.post(
        ASK_PATH,
        json={"question": "个人信息的查阅权如何行使", "law": "TESTQA"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert first.status_code == 200, first.text
    session_id = first.json()["data"]["session_id"]
    assert session_id
    second = await client.post(
        ASK_PATH,
        json={
            "question": "向境外提供个人信息需要单独同意吗",
            "law": "TESTQA",
            "session_id": session_id,
        },
        headers=auth_header(tokens["reviewer"]),
    )
    assert second.status_code == 200, second.text

    title_url = f"/api/v1/law/qa-sessions/{session_id}/title"
    # 无 law:write 的角色不能重命名
    denied = await client.put(
        title_url, json={"title": "查阅权专题"}, headers=auth_header(tokens["reviewer"])
    )
    assert denied.status_code == 403

    renamed = await client.put(
        title_url,
        json={"title": "  查阅权专题  "},
        headers=auth_header(tokens["admin"]),
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["data"] == {
        "session_id": session_id,
        "title": "查阅权专题",
    }

    listing = await client.get(
        "/api/v1/law/qa-sessions?limit=50",
        headers=auth_header(tokens["reviewer"]),
    )
    row = next(
        item
        for item in listing.json()["data"]["items"]
        if item["session_id"] == session_id
    )
    assert row["title"] == "查阅权专题"
    assert row["custom_title"] is True

    # 空白标题 422；超长 422；未知会话 404
    blank = await client.put(
        title_url, json={"title": "   "}, headers=auth_header(tokens["admin"])
    )
    assert blank.status_code == 422
    too_long = await client.put(
        title_url, json={"title": "长" * 61}, headers=auth_header(tokens["admin"])
    )
    assert too_long.status_code == 422
    missing = await client.put(
        "/api/v1/law/qa-sessions/not-exist/title",
        json={"title": "x"},
        headers=auth_header(tokens["admin"]),
    )
    assert missing.status_code == 404

    # 清除覆盖 → 回退首问标题；再次清除幂等
    cleared = await client.delete(title_url, headers=auth_header(tokens["admin"]))
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["data"]["cleared"] is True
    again = await client.delete(title_url, headers=auth_header(tokens["admin"]))
    assert again.status_code == 200
    assert again.json()["data"]["cleared"] is False
    listing = await client.get(
        "/api/v1/law/qa-sessions?limit=50",
        headers=auth_header(tokens["reviewer"]),
    )
    row = next(
        item
        for item in listing.json()["data"]["items"]
        if item["session_id"] == session_id
    )
    assert row["title"].startswith("个人信息的查阅权如何行使")
    assert row["custom_title"] is False

    # 审计只记长度不记原文；清除留痕
    rows, total = await list_audit_logs(
        session, TENANT_A, event="law_qa_session_renamed", limit=5
    )
    assert total >= 1
    assert rows[0].detail["session_id"] == session_id
    assert rows[0].detail["title_chars"] == len("查阅权专题")
    assert "title" not in rows[0].detail
    cleared_rows, cleared_total = await list_audit_logs(
        session, TENANT_A, event="law_qa_session_title_cleared", limit=5
    )
    assert cleared_total >= 2

    # 租户隔离：其他租户的会话列表不含该会话
    outsider_list = await client.get(
        "/api/v1/law/qa-sessions?limit=50",
        headers=auth_header(tokens["outsider"]),
    )
    assert all(
        item["session_id"] != session_id
        for item in outsider_list.json()["data"]["items"]
    )

    # 删除会话时连带清理标题覆盖：重建同名会话不会「复活」旧标题
    await client.put(
        title_url, json={"title": "复活检查"}, headers=auth_header(tokens["admin"])
    )
    await client.delete(
        f"/api/v1/law/qa-sessions/{session_id}", headers=auth_header(tokens["admin"])
    )
    leftover = await session.scalar(
        sa_select(LawQaSessionTitle.id).where(
            LawQaSessionTitle.session_id == session_id
        )
    )
    assert leftover is None


async def test_list_qa_sessions(client, tokens, monkeypatch):
    """会话列表按最近更新倒序：首条问题作标题、轮次与状态取最后一条。"""
    _use_client(monkeypatch, _payload())

    first = await client.post(
        ASK_PATH,
        json={"question": "个人信息查阅权包含哪些内容", "law": "TESTQA"},
        headers=auth_header(tokens["reviewer"]),
    )
    session_a = first.json()["data"]["session_id"]
    await client.post(
        ASK_PATH,
        json={
            "question": "向境外提供个人信息需要单独同意吗",
            "law": "TESTQA",
            "session_id": session_a,
        },
        headers=auth_header(tokens["reviewer"]),
    )
    latest = await client.post(
        ASK_PATH,
        json={"question": "个人信息的复制权如何实现", "law": "TESTQA"},
        headers=auth_header(tokens["reviewer"]),
    )
    session_b = latest.json()["data"]["session_id"]
    assert session_a and session_b and session_a != session_b

    response = await client.get(
        "/api/v1/law/qa-sessions?limit=50",
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["total"] >= 2
    ids = [item["session_id"] for item in data["items"]]
    assert ids.index(session_b) < ids.index(session_a)
    assert all(item["session_id"] for item in data["items"])

    by_id = {item["session_id"]: item for item in data["items"]}
    assert by_id[session_a]["title"] == "个人信息查阅权包含哪些内容"
    assert by_id[session_a]["law_code"] == "TESTQA"
    assert by_id[session_a]["turns"] == 2
    assert by_id[session_a]["last_status"] == "answered"
    assert by_id[session_b]["turns"] == 1

    # 分页按会话数：最新两个会话分别落在前两页
    page_one = await client.get(
        "/api/v1/law/qa-sessions?limit=1&offset=0",
        headers=auth_header(tokens["reviewer"]),
    )
    page_two = await client.get(
        "/api/v1/law/qa-sessions?limit=1&offset=1",
        headers=auth_header(tokens["reviewer"]),
    )
    assert page_one.json()["data"]["items"][0]["session_id"] == session_b
    assert page_two.json()["data"]["items"][0]["session_id"] == session_a

    outsider = await client.get(
        "/api/v1/law/qa-sessions", headers=auth_header(tokens["outsider"])
    )
    assert outsider.status_code == 200
    assert outsider.json()["data"]["total"] == 0
    assert outsider.json()["data"]["items"] == []

    bad_limit = await client.get(
        "/api/v1/law/qa-sessions?limit=0",
        headers=auth_header(tokens["reviewer"]),
    )
    assert bad_limit.status_code == 422
    bad_offset = await client.get(
        "/api/v1/law/qa-sessions?offset=-1",
        headers=auth_header(tokens["reviewer"]),
    )
    assert bad_offset.status_code == 422
