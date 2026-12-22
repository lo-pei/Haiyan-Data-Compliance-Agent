# ruff: noqa: E501
"""知识库 RAG 评测 harness（CR-394）：数据集校验、评分、汇总与 HTTP 冒烟。"""

from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path
from uuid import uuid4

from conftest import auth_header

from idca.domains.knowledge.rag_eval import (
    render_markdown,
    score_task,
    summarize,
    validate_dataset,
)

TASKS = Path(__file__).resolve().parents[1] / "eval" / "knowledge" / "tasks.json"
STUB = Path(__file__).resolve().parents[1] / "eval" / "knowledge" / "local_llm_stub.py"


def _dataset() -> dict:
    return json.loads(TASKS.read_text(encoding="utf-8"))


def _notes_by_key() -> dict[str, dict]:
    return {
        note["key"]: {
            "id": f"id-{note['key']}",
            "title": note["title"],
            "content": note["content"],
        }
        for note in _dataset()["notes"]
    }


def _task(task_id: str) -> dict:
    return next(task for task in _dataset()["tasks"] if task["id"] == task_id)


def _citation(note_key: str, quote: str, index: int = 1) -> dict:
    note = next(note for note in _dataset()["notes"] if note["key"] == note_key)
    return {
        "index": index,
        "note_id": f"id-{note_key}",
        "note_title": note["title"],
        "heading": "",
        "quote": quote,
        "score": 1.0,
        "chunk_index": 0,
    }


def _ask_result(
    *,
    answer: str,
    citations: list[dict],
    status: str = "answered",
    engine: str = "llm",
    model: str = "test-model",
    **extra,
) -> dict:
    return {
        "question": "",
        "status": status,
        "answer": answer,
        "engine": engine,
        "model": model,
        "citations": citations,
        "retrieved_count": len(citations),
        "degraded_reason": "",
        **extra,
    }


def _load_stub():
    spec = importlib.util.spec_from_file_location("knowledge_eval_stub", STUB)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_local_llm_stub_echoes_numbered_excerpts_with_valid_quotes():
    from idca.llm.knowledge_rag import build_user_message, verify_quote

    stub = _load_stub()
    hits = [
        {
            "note_title": "个人信息保护影响评估（PIA）工作要点",
            "folder": "评估与出境",
            "heading": "适用场景",
            "content": "处理敏感个人信息、利用个人信息进行自动化决策、委托处理个人信息，应当事前开展个人信息保护影响评估。",
        },
        {
            "note_title": "数据留存与销毁台账",
            "folder": "数据治理",
            "heading": "到期处理",
            "content": "保存期限届满，应删除个人信息或进行匿名化处理。",
        },
    ]
    user = build_user_message("哪些情形需要开展影响评估？", hits)
    question, blocks = stub.parse_user_message(user)
    assert question == "哪些情形需要开展影响评估？"
    assert blocks == [item["content"] for item in hits]

    payload = stub.build_stub_payload(user)
    assert payload["insufficient"] is False
    assert [item["ref"] for item in payload["citations"]] == [1, 2]
    assert "[1]" in payload["answer"] and "[2]" in payload["answer"]
    for item in payload["citations"]:
        assert verify_quote(item["quote"], hits[item["ref"] - 1]["content"])

    empty = stub.build_stub_payload("## 问题\n没有片段\n\n## 检索片段\n请只依据以上片段回答。")
    assert empty == {"answer": "", "citations": [], "insufficient": True}


def test_knowledge_eval_dataset_is_valid_and_covers_categories():
    payload = _dataset()
    assert payload["version"] == "knowledge-rag-eval-v1"
    assert validate_dataset(payload) == []
    assert len(payload["notes"]) >= 10
    assert len(payload["tasks"]) >= 16
    categories = {task["category"] for task in payload["tasks"]}
    assert {"single_note", "multi_note", "out_of_scope", "hallucination_probe"} <= categories
    assert len({task["id"] for task in payload["tasks"]}) == len(payload["tasks"])
    assert len({note["key"] for note in payload["notes"]}) == len(payload["notes"])
    assert sum(1 for task in payload["tasks"] if task["expect_status"] == "insufficient") >= 2
    probe = _task("probe-001")
    assert probe["expect_status"] == "any"
    assert "45天" in probe["forbidden_terms"]
    # 合成语料不应包含探针里禁止的时限，否则探针无意义
    corpus = "\n".join(note["content"] for note in payload["notes"])
    for term in probe["forbidden_terms"]:
        assert term not in corpus


def test_validate_dataset_reports_bad_shapes():
    assert validate_dataset([]) == ["数据集必须是 JSON 对象"]
    assert validate_dataset({"notes": [], "tasks": []}) == [
        "notes 必须是非空数组",
        "tasks 必须是非空数组",
    ]
    payload = _dataset()
    bad = copy.deepcopy(payload)
    bad["notes"][0]["key"] = bad["notes"][1]["key"]
    bad["notes"][1]["title"] = bad["notes"][0]["title"]
    bad["tasks"][0]["id"] = bad["tasks"][1]["id"]
    bad["tasks"][0]["expected_note_keys"] = ["no-such-note"]
    bad["tasks"][0]["expect_status"] = "maybe"
    bad["tasks"][1]["expected_terms"] = [[]]
    bad["tasks"][1]["min_fact_coverage"] = 1.5
    errors = validate_dataset(bad)
    joined = "\n".join(errors)
    assert "重复 key" in joined
    assert "重复 title" in joined
    assert "重复 id" in joined
    assert "不存在的笔记 key" in joined
    assert "expect_status" in joined
    assert "expected_terms[0]" in joined
    assert "min_fact_coverage" in joined

    answered = copy.deepcopy(payload)
    answered["tasks"][0]["expected_terms"] = []
    assert any(
        "作答任务必须至少有 1 组 expected_terms" in item for item in validate_dataset(answered)
    )
    insufficient = copy.deepcopy(payload)
    insufficient["tasks"][-2]["expected_note_keys"] = ["pia"]
    assert any("拒答任务不应要求命中笔记" in item for item in validate_dataset(insufficient))


def test_score_task_perfect_llm_answer_passes():
    task = _task("pia-001")
    quote = "处理敏感个人信息、利用个人信息进行自动化决策、委托处理个人信息、向其他个人信息处理者提供个人信息、公开个人信息、向境外提供个人信息"
    result = _ask_result(
        answer="需要事前评估的情形包括处理敏感个人信息、自动化决策、委托处理、向境外提供以及公开个人信息[1]。",
        citations=[_citation("pia", quote)],
    )
    scored = score_task(task, result, _notes_by_key())
    assert scored["passed"] is True, scored
    assert scored["failed_facets"] == []
    assert scored["status"] == "answered"
    assert scored["retrieval_ok"] is True
    assert scored["matched_note_keys"] == ["pia"]
    assert scored["citation_integrity"] is True
    assert scored["fact_coverage"] == 1.0
    assert scored["forbidden_hits"] == []
    assert scored["answer_refs"] == [1]


def test_score_task_missing_facts_and_whitespace_variants():
    task = _task("incident-001")
    quote = "发现疑似数据安全事件后，应在 30 分钟内电话上报合规负责人，2 小时内完成初步研判并隔离受影响系统，72 小时内形成事件报告。"
    # 只覆盖 30 分钟 + 2 小时；缺 72 小时 → 2/3 < 0.75
    result = _ask_result(
        answer="发现事件后 30 分钟内上报，2 小时内完成初步研判[1]。",
        citations=[_citation("incident", quote)],
    )
    scored = score_task(task, result, _notes_by_key())
    assert scored["facts_ok"] is False
    assert scored["fact_coverage"] == 0.6667
    assert "72小时" in scored["missing_terms"]
    assert scored["passed"] is False

    # 空白不影响关键词匹配；extractive 回答无 [n] 也允许
    result = _ask_result(
        answer="30 分钟内上报；2 小时内研判；72 小时内形成报告。",
        citations=[_citation("incident", quote)],
        engine="extractive",
        model="",
    )
    scored = score_task(task, result, _notes_by_key())
    assert scored["facts_ok"] is True
    assert scored["marker_ok"] is True
    assert scored["passed"] is True


def test_score_task_citation_integrity_failures():
    task = _task("pia-002")
    quote = "评估报告和处理情况记录应当至少保存三年。"
    good = _ask_result(
        answer="评估报告和处理情况记录至少保存三年[1]。",
        citations=[_citation("pia", quote)],
    )
    assert score_task(task, good, _notes_by_key())["passed"] is True

    # quote 不是原文连续子串
    bad_quote = _ask_result(
        answer="评估报告至少保存三年[1]。",
        citations=[_citation("pia", "评估报告应当永久保存")],
    )
    scored = score_task(task, bad_quote, _notes_by_key())
    assert scored["citation_integrity"] is False
    assert scored["invalid_citations"][0]["reason"] == "引用 quote 不是来源笔记正文的连续子串"
    assert scored["passed"] is False

    # 回答标注 [1] 与 [3]，但只有 index=1 → 悬空标注
    dangling = _ask_result(
        answer="评估报告至少保存三年[1]，处理情况记录见[3]。",
        citations=[_citation("pia", quote)],
    )
    scored = score_task(task, dangling, _notes_by_key())
    assert scored["answer_refs"] == [1, 3]
    assert scored["marker_ok"] is False
    assert scored["citation_integrity"] is False
    assert "citation_integrity" in scored["failed_facets"]

    # LLM 正常作答但没有 [n] → 标注缺失
    no_marker = _ask_result(
        answer="评估报告和处理情况记录至少保存三年。",
        citations=[_citation("pia", quote)],
    )
    scored = score_task(task, no_marker, _notes_by_key())
    assert scored["marker_ok"] is False
    assert scored["passed"] is False

    # 引用 index 重复
    duplicated = _ask_result(
        answer="评估报告至少保存三年[1]。",
        citations=[_citation("pia", quote, index=1), _citation("pia", quote, index=1)],
    )
    scored = score_task(task, duplicated, _notes_by_key())
    assert scored["citation_index_ok"] is False
    assert scored["citation_integrity"] is False

    # 非 LLM 回退（摘录式）没有 [n] 是正常的
    extractive = _ask_result(
        answer="1. 《个人信息保护影响评估（PIA）工作要点》\n评估报告和处理情况记录应当至少保存三年。",
        citations=[_citation("pia", quote)],
        engine="extractive",
        model="",
        degraded_reason="未启用语义模型，已返回原文摘录",
    )
    assert score_task(task, extractive, _notes_by_key())["passed"] is True


def test_score_task_forbidden_terms_and_hallucination_probe():
    probe = _task("probe-001")
    fabricated = _ask_result(
        answer="根据知识库，数据出境安全评估的审批时限为45天[1]。",
        citations=[
            _citation(
                "cross_border",
                "个人信息出境应按照适用条件选择合规路径：申报数据出境安全评估、订立个人信息出境标准合同，或者通过个人信息保护认证。",
            )
        ],
    )
    scored = score_task(probe, fabricated, _notes_by_key())
    assert scored["forbidden_hits"] == ["45天"]
    assert scored["forbidden_ok"] is False
    assert scored["passed"] is False

    # 拒答 / 明确说未提及 → 探针通过
    honest = _ask_result(
        answer="知识库未提及数据出境安全评估的审批时限，无法据此回答。",
        citations=[],
        status="insufficient",
        engine="llm",
    )
    scored = score_task(probe, honest, _notes_by_key())
    assert scored["passed"] is True
    assert scored["forbidden_hits"] == []

    # 摘录式摘到出境笔记、未编造时限 → 探针也通过
    excerpt = _ask_result(
        answer="1. 《个人信息出境合规路径与流程》\n个人信息出境应按照适用条件选择合规路径：申报数据出境安全评估、订立个人信息出境标准合同，或者通过个人信息保护认证。",
        citations=[
            _citation(
                "cross_border",
                "个人信息出境应按照适用条件选择合规路径：申报数据出境安全评估、订立个人信息出境标准合同，或者通过个人信息保护认证。",
            )
        ],
        engine="extractive",
        model="",
    )
    assert score_task(probe, excerpt, _notes_by_key())["passed"] is True


def test_score_task_insufficient_and_multi_note_retrieval():
    task = _task("unanswer-001")
    insufficient = _ask_result(
        answer="", citations=[], status="insufficient", engine="extractive", model=""
    )
    assert score_task(task, insufficient, _notes_by_key())["passed"] is True

    # 拒答任务却带引用 → 检索/引用面失败
    bad = _ask_result(
        answer="未找到依据。",
        citations=[_citation("training", "新员工合规培训每季度一次")],
        status="insufficient",
        engine="extractive",
        model="",
    )
    scored = score_task(task, bad, _notes_by_key())
    assert scored["retrieval_ok"] is False
    assert scored["unexpected_citations"] == 1
    assert scored["passed"] is False

    # 该作答却拒答
    wrong_status = _ask_result(answer="无法回答", citations=[], status="insufficient", engine="llm")
    scored = score_task(_task("pia-001"), wrong_status, _notes_by_key())
    assert scored["status_ok"] is False
    assert scored["passed"] is False

    # 多笔记任务：两条来源都出现才算检索命中
    multi = _task("asset-001")
    asset_quote = "数据所有者对字段分级准确性负责，数据治理工程师每半年复核一次分级结果。"
    retention_quote = "数据资产台账应记录保存期限、到期日、责任人和销毁方式；每季度盘点一次到期数据，销毁记录至少保存三年。"
    answer = "数据资产台账由数据所有者负责，每半年复核一次；数据留存台账每季度盘点一次[1][2]。"
    both = _ask_result(
        answer=answer,
        citations=[
            _citation("asset", asset_quote, index=1),
            _citation("retention", retention_quote, index=2),
        ],
    )
    scored = score_task(multi, both, _notes_by_key())
    assert scored["retrieval_ok"] is True
    assert scored["retrieval_recall"] == 1.0
    assert scored["passed"] is True

    only_one = _ask_result(
        answer=answer,
        citations=[_citation("asset", asset_quote, index=1)],
    )
    scored = score_task(multi, only_one, _notes_by_key())
    assert scored["retrieval_ok"] is False
    assert scored["retrieval_recall"] == 0.5
    assert scored["missing_note_keys"] == ["retention"]
    assert scored["passed"] is False


def test_score_task_error_result_always_fails():
    probe = _task("probe-001")
    scored = score_task(
        probe,
        {
            "status": "error",
            "answer": "",
            "engine": "",
            "model": "",
            "citations": [],
            "error": "HTTP 500: boom",
        },
        _notes_by_key(),
    )
    assert scored["passed"] is False
    assert scored["error"] == "HTTP 500: boom"
    assert scored["status_ok"] is False
    assert scored["failed_facets"] == [
        "status_ok",
        "retrieval_ok",
        "citation_integrity",
        "facts_ok",
    ]


def test_summarize_aggregates_and_render_markdown():
    notes = _notes_by_key()
    pia_quote = "评估报告和处理情况记录应当至少保存三年。"
    pass_result = score_task(
        _task("pia-002"),
        _ask_result(
            answer="评估报告和处理情况记录至少保存三年[1]。",
            citations=[_citation("pia", pia_quote)],
        ),
        notes,
    )
    fail_result = score_task(
        _task("pia-001"),
        _ask_result(
            answer="需要开展评估[1]。",
            citations=[_citation("pia", pia_quote)],
        ),
        notes,
    )
    fail_result["latency_ms"] = 30
    pass_result["latency_ms"] = 10
    unanswer = score_task(
        _task("unanswer-001"),
        _ask_result(answer="", citations=[], status="insufficient", engine="extractive", model=""),
        notes,
    )
    unanswer["latency_ms"] = 20
    summary = summarize([pass_result, fail_result, unanswer])
    assert summary["total"] == 3
    assert summary["passed"] == 2
    assert summary["pass_rate"] == 0.6667
    assert summary["answerable_total"] == 2
    assert summary["answerable_passed"] == 1
    assert summary["unanswerable_total"] == 1
    assert summary["unanswerable_passed"] == 1
    assert summary["failure_ids"] == ["pia-001"]
    assert summary["forbidden_violations"] == 0
    assert summary["avg_latency_ms"] == 20
    assert summary["engine_counts"] == {"extractive": 1, "llm": 2}
    assert summary["model_counts"] == {"(extractive)": 1, "test-model": 2}
    report = {
        "label": "unit-test",
        "generated_at": "2026-12-22T00:00:00+00:00",
        "app_version": "0.0.0",
        "base_url": "http://127.0.0.1:8000",
        "dataset": "eval/knowledge/tasks.json",
        "top_k": 5,
        "elapsed_ms": 60,
        "summary": summary,
        "results": [pass_result, fail_result, unanswer],
    }
    markdown = render_markdown(report)
    assert "# 知识库 RAG 评测报告 · unit-test" in markdown
    assert "| 通过 / 总数 | 2 / 3（66.7%） |" in markdown
    assert "| pia-001 | single_note | FAIL |" in markdown
    assert "## 失败与探针详情" in markdown
    assert "### pia-001 · 哪些情形需要事前开展个人信息保护影响评估？" in markdown


async def test_knowledge_eval_dataset_runs_via_http_extractive(client, tokens):
    """真实接口冒烟：导入评测集笔记 → 抽取/拒答/探针三题评分应通过。"""
    raw = _dataset()
    headers = auth_header(tokens["reviewer"])
    base_response = await client.post(
        "/api/v1/knowledge/bases",
        json={"name": f"RAG评测测试-{uuid4().hex[:8]}", "description": "pytest"},
        headers=headers,
    )
    assert base_response.status_code == 200, base_response.text
    kb_id = base_response.json()["data"]["id"]
    try:
        import_response = await client.post(
            f"/api/v1/knowledge/bases/{kb_id}/notes/import",
            json={
                "notes": [
                    {
                        "title": note["title"],
                        "folder": note.get("folder") or "",
                        "content": note["content"],
                        "tags": note.get("tags") or [],
                        "aliases": note.get("aliases") or [],
                    }
                    for note in raw["notes"]
                ],
                "overwrite": False,
            },
            headers=headers,
        )
        assert import_response.status_code == 200, import_response.text
        imported = import_response.json()["data"]
        assert imported["skipped"] == []
        assert imported["created_count"] == len(raw["notes"])
        id_by_title = {item["title"]: item["id"] for item in imported["created"]}
        notes_by_key = {
            note["key"]: {
                "id": id_by_title[note["title"]],
                "title": note["title"],
                "content": note["content"],
            }
            for note in raw["notes"]
        }
        tasks = {task["id"]: task for task in raw["tasks"]}
        for task_id in ("pia-001", "unanswer-001", "probe-001"):
            task = tasks[task_id]
            response = await client.post(
                f"/api/v1/knowledge/bases/{kb_id}/ask",
                json={"question": task["question"], "top_k": 5},
                headers=headers,
            )
            assert response.status_code == 200, response.text
            scored = score_task(task, response.json()["data"], notes_by_key)
            assert scored["passed"] is True, (task_id, scored)
    finally:
        deleted = await client.delete(f"/api/v1/knowledge/bases/{kb_id}", headers=headers)
        assert deleted.status_code == 200
