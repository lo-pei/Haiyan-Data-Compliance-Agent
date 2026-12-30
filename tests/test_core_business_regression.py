"""核心业务回归：用真实 API 固定坏附件拦截与「审查→证据→整改→复查→报告」全链路。

仅基于本测试通过 API 创建的文档、审查、整改任务、复查与快照断言，不做全局计数，
也不直接写库造审查或任务；测试库由 conftest 提供。
"""

import hashlib

import pytest
from conftest import auth_header, wait_review

ORIGINAL_POLICY = """一、我们收集的信息
我们会收集您的姓名与手机号，并与第三方共享。

二、其他
本政策自发布之日起生效。
"""

REVISED_POLICY = """一、我们收集的信息
我们会收集您的姓名、手机号、设备信息，用于账号注册、订单配送与客服支持；收集前会告知处理目的、方式与信息种类。

二、共享与委托
我们不会向第三方共享您的个人信息，除非取得您的单独同意或法律法规另有规定；共享时会告知接收方名称、联系方式、处理目的、方式和个人信息种类。

三、您的权利
您可以通过客服查阅、复制、更正、补充或删除您的个人信息，也可以撤回同意。

四、信息安全
我们采用加密传输、访问控制等措施保障个人信息安全，并在发生泄露时启动应急处理。

五、保存期限
我们仅在实现处理目的所必要的最短期限内保存您的个人信息，到期后删除或匿名化。
"""

CORE_RULES = {"CN-PIPL-17-001", "CN-PIPL-23-001", "CN-PIPL-44-001"}
TARGET_RULE = "CN-PIPL-23-001"
BAD_ATTACHMENTS = [
    pytest.param(
        "bad-attachment.bin",
        b"\x00\x01",
        "application/octet-stream",
        id="unsupported-bin",
    ),
    pytest.param(
        "坏附件.pdf",
        b"%PDF-1.4 broken bytes",
        "application/pdf",
        id="corrupt-pdf",
    ),
]


def _finding(review: dict, finding_id: str) -> dict:
    for item in review["findings"]:
        if item["id"] == finding_id:
            return item
    raise AssertionError(f"审查中不存在风险项：{finding_id}")


async def _upload_text(client, token: str, filename: str, text: str) -> dict:
    response = await client.post(
        "/api/v1/documents",
        files={"file": (filename, text.encode("utf-8"), "text/plain")},
        headers=auth_header(token),
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]


async def _start_review(client, token: str, document_id: str) -> str:
    response = await client.post(
        "/api/v1/reviews",
        json={"document_id": document_id},
        headers=auth_header(token),
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]["id"]


async def _wait_completed_review(client, token: str, review_id: str) -> dict:
    finished = await wait_review(client, token, review_id)
    assert finished["status"] == "completed", finished
    return finished


async def _get_task(client, headers: dict, task_id: str) -> dict:
    response = await client.get(
        f"/api/v1/remediation/tasks/{task_id}", headers=headers
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


@pytest.mark.parametrize(("filename", "content", "content_type"), BAD_ATTACHMENTS)
async def test_failed_parse_blocks_review(
    client, tokens, filename: str, content: bytes, content_type: str
):
    headers = auth_header(tokens["reviewer"])

    uploaded = await client.post(
        "/api/v1/documents",
        files={"file": (filename, content, content_type)},
        headers=headers,
    )
    assert uploaded.status_code == 201, uploaded.text
    document = uploaded.json()["data"]
    assert document["status"] == "failed"
    assert (document["error"] or "").strip(), "解析失败必须记录原因，不能静默吞掉"

    # 失败文档没有可回跳的条款：段列表为空。
    segments = await client.get(
        f"/api/v1/documents/{document['id']}/segments", headers=headers
    )
    assert segments.status_code == 200, segments.text
    assert segments.json()["data"] == []

    # 对未完成解析的文档发起审查必须被拒绝，且不能静默落一条审查记录。
    blocked = await client.post(
        "/api/v1/reviews",
        json={"document_id": document["id"]},
        headers=headers,
    )
    assert blocked.status_code == 400, blocked.text
    message = blocked.json()["message"]
    assert "未完成解析" in message and "无法发起审查" in message

    reviews = await client.get(
        "/api/v1/reviews",
        params={"document_id": document["id"]},
        headers=headers,
    )
    assert reviews.status_code == 200, reviews.text
    assert reviews.json()["data"]["total"] == 0


async def test_core_review_to_remediation_and_frozen_report(client, tokens):
    token = tokens["reviewer"]
    headers = auth_header(token)

    # 1) 原稿上传并完成真实规则审查（LLM 关闭，仅规则通道）。
    original_doc = await _upload_text(
        client, token, "核心回归-隐私政策.txt", ORIGINAL_POLICY
    )
    assert original_doc["status"] == "parsed"
    original_review_id = await _start_review(client, token, original_doc["id"])
    original_review = await _wait_completed_review(client, token, original_review_id)
    assert original_review["semantic_status"] == "disabled"
    assert original_review["rule_set_version"]
    original_findings = original_review["findings"]
    original_total = original_review["findings_count"]
    assert original_total == len(original_findings)
    assert original_total > 0
    assert CORE_RULES <= {item["rule_id"] for item in original_findings}

    # 2) 目标风险项及其证据定位：精确回跳到原稿对应条款文本。
    target = next(
        item for item in original_findings if item["rule_id"] == TARGET_RULE
    )
    finding_id = target["id"]
    assert target["status"] == "pending"
    assert target["evidences"], "风险项必须携带证据"
    evidence = target["evidences"][0]
    assert evidence["quote"]

    segments_response = await client.get(
        f"/api/v1/documents/{original_doc['id']}/segments", headers=headers
    )
    assert segments_response.status_code == 200, segments_response.text
    segments = segments_response.json()["data"]
    segment = next(
        item for item in segments if item["index"] == target["segment_index"]
    )
    assert evidence["char_start"] == segment["char_start"]
    assert evidence["char_end"] == segment["char_end"]
    assert evidence["quote"] == segment["text"][:200]
    assert target["law_code"] == "PIPL"
    assert target["citation_snapshot"], "审查时必须捕获法条引用快照"

    # 3) 人工复核采纳。
    decided = await client.post(
        f"/api/v1/findings/{finding_id}/decisions",
        json={"decision": "accepted", "note": "升级为整改任务（核心回归）"},
        headers=headers,
    )
    assert decided.status_code == 200, decided.text
    assert decided.json()["data"]["status"] == "accepted"

    # 4) 采纳结论转整改任务，并核对双向关联。
    remediation = await client.post(
        f"/api/v1/reviews/{original_review_id}/findings/{finding_id}/remediation",
        json={
            "owner_email": "owner@idca.local",
            "note": "补齐第三方共享的单独同意与接收方清单",
        },
        headers=headers,
    )
    assert remediation.status_code == 200, remediation.text
    remediation_data = remediation.json()["data"]
    assert remediation_data["created"] == 1
    task_id = remediation_data["items"][0]["task_id"]
    assert task_id

    task = await _get_task(client, headers, task_id)
    assert task["source"] == "review"
    assert task["source_id"] == original_review_id
    assert task["finding_id"] == finding_id
    assert task["status"] == "open"

    linked = await client.get(
        f"/api/v1/reviews/{original_review_id}", headers=headers
    )
    assert linked.status_code == 200, linked.text
    linked_finding = _finding(linked.json()["data"], finding_id)
    assert linked_finding["remediation_task_id"] == task_id
    assert linked_finding["remediation_status"] == "open"
    assert linked_finding["status"] == "accepted"

    # 5) 修订稿上传并完成新审查：目标规则不再命中。
    revised_doc = await _upload_text(
        client, token, "核心回归-隐私政策-修订稿.txt", REVISED_POLICY
    )
    assert revised_doc["status"] == "parsed"
    revised_review_id = await _start_review(client, token, revised_doc["id"])
    revised_review = await _wait_completed_review(client, token, revised_review_id)
    assert revised_review["semantic_status"] == "disabled"
    assert revised_review["findings_count"] > 0
    assert TARGET_RULE not in {
        item["rule_id"] for item in revised_review["findings"]
    }

    # 6) 修订稿复查：只给比对线索，目标旧问题「未再次命中」，不自动结案。
    check_created = await client.post(
        f"/api/v1/remediation/tasks/{task_id}/revision-checks",
        json={"new_review_id": revised_review_id},
        headers=headers,
    )
    assert check_created.status_code == 201, check_created.text
    check = check_created.json()["data"]
    check_id = check["id"]
    assert check["status"] == "ready"
    comparison = check["comparison"]
    assert comparison is not None
    summary = comparison["summary"]
    assert summary["rule_unavailable"] == 0
    assert summary["original_total"] == original_total
    assert summary["possibly_resolved"] >= 1
    target_old = next(
        item
        for item in comparison["old_findings"]
        if item["original"]["finding_id"] == finding_id
    )
    assert target_old["outcome"] == "possibly_resolved"
    assert target_old["matched"] is None

    # 7) 逐项处置：仅处置目标旧问题，其余仍为未处置。
    disposition_note = "修订稿已补充单独同意与接收方信息"
    disposition = await client.put(
        f"/api/v1/remediation/revision-checks/{check_id}"
        f"/dispositions/{finding_id}",
        json={"decision": "resolved", "note": disposition_note},
        headers=headers,
    )
    assert disposition.status_code == 200, disposition.text
    disposition_data = disposition.json()["data"]
    disposition_summary = disposition_data["disposition_summary"]
    assert disposition_summary["total"] == original_total
    assert disposition_summary["resolved"] == 1
    assert disposition_summary["undisposed"] == disposition_summary["total"] - 1
    saved_disposition = next(
        item
        for item in disposition_data["dispositions"]
        if item["finding_id"] == finding_id
    )
    assert saved_disposition["decision"] == "resolved"
    assert saved_disposition["note"] == disposition_note

    # 8) 整单确认：确认信息落库即可，不自动关任务、不改原 finding 决策。
    confirm_note = "复核确认：共享条款已补齐单独同意与接收方信息，可确认整改。"
    confirmed = await client.post(
        f"/api/v1/remediation/revision-checks/{check_id}/confirm",
        json={"decision": "resolved", "note": confirm_note},
        headers=headers,
    )
    assert confirmed.status_code == 200, confirmed.text
    confirmed_data = confirmed.json()["data"]
    assert confirmed_data["status"] == "ready"
    confirmation = confirmed_data["confirmation"]
    assert confirmation is not None
    assert confirmation["decision"] == "resolved"
    assert confirmation["note"] == confirm_note
    assert confirmation["confirmed_by"]
    assert confirmation["confirmed_at"]

    persisted = await client.get(
        f"/api/v1/remediation/revision-checks/{check_id}", headers=headers
    )
    assert persisted.status_code == 200, persisted.text
    persisted_data = persisted.json()["data"]
    assert persisted_data["status"] == "ready"
    assert persisted_data["confirmation"] == confirmation
    assert persisted_data["disposition_summary"] == disposition_summary

    task_after_confirm = await _get_task(client, headers, task_id)
    assert task_after_confirm["status"] == "open"
    review_after_confirm = await client.get(
        f"/api/v1/reviews/{original_review_id}", headers=headers
    )
    assert review_after_confirm.status_code == 200, review_after_confirm.text
    assert (
        _finding(review_after_confirm.json()["data"], finding_id)["status"]
        == "accepted"
    )

    # 9) 实时报告同步：已确认复查、逐项处置摘要、确认意见与免责声明。
    report = await client.get(
        f"/api/v1/reviews/{original_review_id}/report",
        params={"format": "md", "template": "standard"},
        headers=headers,
    )
    assert report.status_code == 200, report.text
    report_text = report.content.decode("utf-8")
    assert "修订稿复查" in report_text
    assert "逐项处置摘要" in report_text
    assert disposition_note in report_text
    assert confirm_note in report_text
    assert "免责声明" in report_text
    assert "不能自动结案" in report_text
    assert "| 待处理 |" in report_text

    # 10) 冻结快照回看：旧冻结字节不可变，实时报告随任务状态变化。
    frozen = await client.post(
        f"/api/v1/reviews/{original_review_id}/report-snapshots",
        json={"format": "md", "template": "standard"},
        headers=headers,
    )
    assert frozen.status_code == 201, frozen.text
    snapshot = frozen.json()["data"]
    snapshot_id = snapshot["id"]
    assert snapshot["version"] == 1
    assert snapshot["format"] == "md"
    assert snapshot["template"] == "standard"
    assert len(snapshot["sha256"]) == 64
    assert snapshot["size_bytes"] > 0

    download_path = (
        f"/api/v1/reviews/{original_review_id}"
        f"/report-snapshots/{snapshot_id}/download"
    )
    first_download = await client.get(download_path, headers=headers)
    assert first_download.status_code == 200, first_download.text
    frozen_bytes = first_download.content
    assert hashlib.sha256(frozen_bytes).hexdigest() == snapshot["sha256"]
    assert len(frozen_bytes) == snapshot["size_bytes"]
    frozen_text = frozen_bytes.decode("utf-8")
    assert "修订稿复查" in frozen_text
    assert "| 待处理 |" in frozen_text
    assert "| 处理中 |" not in frozen_text

    transitioned = await client.post(
        f"/api/v1/remediation/tasks/{task_id}/transition",
        json={"action": "start"},
        headers=headers,
    )
    assert transitioned.status_code == 200, transitioned.text
    assert transitioned.json()["data"]["status"] == "in_progress"

    second_download = await client.get(download_path, headers=headers)
    assert second_download.status_code == 200, second_download.text
    assert second_download.content == frozen_bytes
    assert (
        hashlib.sha256(second_download.content).hexdigest() == snapshot["sha256"]
    )
    frozen_again_text = second_download.content.decode("utf-8")
    assert "| 待处理 |" in frozen_again_text
    assert "| 处理中 |" not in frozen_again_text

    live = await client.get(
        f"/api/v1/reviews/{original_review_id}/report",
        params={"format": "md", "template": "standard"},
        headers=headers,
    )
    assert live.status_code == 200, live.text
    live_text = live.content.decode("utf-8")
    assert "| 处理中 |" in live_text
    assert "| 待处理 |" not in live_text

    task_final = await _get_task(client, headers, task_id)
    assert task_final["status"] == "in_progress"
    review_final = await client.get(
        f"/api/v1/reviews/{original_review_id}", headers=headers
    )
    assert review_final.status_code == 200, review_final.text
    final_finding = _finding(review_final.json()["data"], finding_id)
    assert final_finding["status"] == "accepted"
    assert final_finding["remediation_status"] == "in_progress"

    listed = await client.get(
        f"/api/v1/reviews/{original_review_id}/report-snapshots",
        headers=headers,
    )
    assert listed.status_code == 200, listed.text
    snapshot_page = listed.json()["data"]
    assert snapshot_page["total"] >= 1
    version_one = [
        item for item in snapshot_page["items"] if item["version"] == 1
    ]
    assert len(version_one) == 1
    assert version_one[0]["id"] == snapshot_id
    assert version_one[0]["sha256"] == snapshot["sha256"]
