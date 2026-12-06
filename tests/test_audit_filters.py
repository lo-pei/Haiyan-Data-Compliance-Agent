"""审计检索按 IP / trace_id 过滤（CR-181）。

历史口径：trace_id 只写在 detail JSON 里，「只存不查」（CR-048 / CR-050 遗留）。
本 CR 把它提升为 audit_logs 的一等列并开放过滤，导出同步带上追踪 ID 列。

测试库为同进程所有用例共享，种子数据的追踪号必须逐次唯一，否则跨用例会串。
"""

import csv
import io
import uuid

from conftest import TENANT_A, auth_header

from idca.platform.audit import AuditContext, record_audit

AUDIT_PATH = "/api/v1/audit-logs"
EXPORT_PATH = "/api/v1/audit-logs/export"

IP_MATCH = "203.0.113.9"
IP_OTHER = "203.0.113.10"


def _trace() -> str:
    return f"trace-181-{uuid.uuid4().hex}"[:36]


async def _seed(session) -> tuple[str, str]:
    """写入两条探针流水（事件名带随机后缀），返回 (命中追踪号, 另一追踪号)。"""
    tag = uuid.uuid4().hex[:8]
    trace_match = _trace()
    trace_other = _trace()
    for trace_id, ip in ((trace_match, IP_MATCH), (trace_other, IP_OTHER)):
        await record_audit(
            session,
            event=f"audit_filter_probe_{tag}",
            context=AuditContext(ip=ip, trace_id=trace_id),
            tenant_id=TENANT_A,
            actor_email="filter-181@idca.local",
        )
    return trace_match, trace_other


async def test_filter_by_ip(client, tokens, session):
    trace_match, trace_other = await _seed(session)
    response = await client.get(
        AUDIT_PATH, headers=auth_header(tokens["admin"]), params={"ip": IP_MATCH}
    )
    assert response.status_code == 200, response.text
    items = response.json()["data"]["items"]
    assert items
    assert all(item["ip"] == IP_MATCH for item in items)
    assert any(item["trace_id"] == trace_match for item in items)
    assert all(item["trace_id"] != trace_other for item in items)


async def test_filter_by_trace_id(client, tokens, session):
    trace_match, _ = await _seed(session)
    response = await client.get(
        AUDIT_PATH, headers=auth_header(tokens["admin"]), params={"trace_id": trace_match}
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["total"] == 1
    item = data["items"][0]
    assert item["trace_id"] == trace_match
    assert item["ip"] == IP_MATCH


async def test_filter_by_trace_id_and_event(client, tokens, session):
    trace_match, _ = await _seed(session)
    response = await client.get(
        AUDIT_PATH,
        headers=auth_header(tokens["admin"]),
        params={"trace_id": trace_match, "event": "login_success"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["total"] == 0


async def test_export_includes_trace_id_column(client, tokens, session):
    trace_match, _ = await _seed(session)
    exported = await client.get(
        EXPORT_PATH,
        headers=auth_header(tokens["admin"]),
        params={"trace_id": trace_match},
    )
    assert exported.status_code == 200, exported.text
    rows = list(csv.reader(io.StringIO(exported.content.decode("utf-8-sig"))))
    header, data_rows = rows[0], rows[1:]
    assert "追踪ID" in header
    trace_column = header.index("追踪ID")
    assert data_rows
    assert all(row[trace_column] == trace_match for row in data_rows)


async def test_read_audit_records_filters_without_overwriting_request_trace(
    client, tokens, session
):
    """查询自身的审计流水要记住过滤条件，但 detail.trace_id 仍是本次请求的追踪号。"""
    trace_match, _ = await _seed(session)
    listing = await client.get(
        AUDIT_PATH,
        headers=auth_header(tokens["admin"]),
        params={"ip": IP_MATCH, "trace_id": trace_match},
    )
    assert listing.status_code == 200, listing.text
    request_trace = listing.json()["trace_id"]
    assert request_trace

    response = await client.get(
        AUDIT_PATH,
        headers=auth_header(tokens["admin"]),
        params={"event": "audit_logs_read", "limit": 10},
    )
    assert response.status_code == 200, response.text
    items = response.json()["data"]["items"]
    assert items
    latest = items[0]
    assert latest["detail"]["filter_ip"] == IP_MATCH
    assert latest["detail"]["filter_trace_id"] == trace_match
    assert latest["detail"]["trace_id"] == request_trace
    assert latest["trace_id"] == request_trace