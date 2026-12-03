"""审查归档：删除前把审查、风险项、证据、复核历史与任务行落成 gzip NDJSON。

归档是平台级运维动作，按租户拆文件，根目录附 SHA-256 清单，便于交付与冷备校验。
写入走「临时文件 + 原子替换」，中途失败不会留下半截文件冒充完整归档。
"""

import gzip
import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path

from idca.platform.models import Review, ReviewJob


def _iso(value: datetime | None) -> str | None:
    """SQLite 读回的时间不带时区，统一按 UTC 输出。"""
    if value is None:
        return None
    aware = value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    return aware.astimezone(UTC).isoformat()


def review_record(review: Review, job: ReviewJob | None, archived_at: datetime) -> dict:
    """把一条审查展开成可长期留存的扁平记录：结论、证据、复核结果与任务状态都在内。"""
    return {
        "archived_at": _iso(archived_at),
        "review": {
            "id": review.id,
            "tenant_id": review.tenant_id,
            "document_id": review.document_id,
            "document_filename": review.document_filename,
            "status": review.status,
            "rule_set_version": review.rule_set_version,
            "semantic_status": review.semantic_status,
            "document_profile": review.document_profile or {},
            "findings_count": review.findings_count,
            "error": review.error,
            "created_by": review.created_by,
            "created_at": _iso(review.created_at),
        },
        "job": None
        if job is None
        else {
            "id": job.id,
            "status": job.status,
            "attempts": job.attempts,
            "error": job.error,
            "enqueued_at": _iso(job.enqueued_at),
            "started_at": _iso(job.started_at),
            "finished_at": _iso(job.finished_at),
        },
        "findings": [
            {
                "id": finding.id,
                "rule_id": finding.rule_id,
                "rule_name": finding.rule_name,
                "category": finding.category,
                "severity": finding.severity,
                "law": finding.law,
                "article": finding.article,
                "source": finding.source,
                "confidence": finding.confidence,
                "suggestion": finding.suggestion,
                "conflict": finding.conflict,
                "semantic_reason": finding.semantic_reason,
                "status": finding.status,
                "decision_note": finding.decision_note,
                "decided_by": finding.decided_by,
                "decided_at": _iso(finding.decided_at),
                "segment_index": finding.segment_index,
                "char_start": finding.char_start,
                "char_end": finding.char_end,
                "evidences": [
                    {
                        "id": evidence.id,
                        "quote": evidence.quote,
                        "char_start": evidence.char_start,
                        "char_end": evidence.char_end,
                    }
                    for evidence in finding.evidences
                ],
            }
            for finding in review.findings
        ],
        "decisions": [
            {
                "id": item.id,
                "finding_id": item.finding_id,
                "rule_id": item.rule_id,
                "rule_name": item.rule_name,
                "decision": item.decision,
                "note": item.note,
                "actor_id": item.actor_id,
                "actor_email": item.actor_email,
                "created_at": _iso(item.created_at),
            }
            for item in review.decisions
        ],
    }


def write_archive(path: Path, records: list[dict]) -> Path:
    """按行写 gzip NDJSON 并原子替换目标文件；目录不存在时自动创建。

    压缩后单份归档通常只有原文件的 1/5 左右，便于搬到冷备；
    `.tmp` + `fsync` + 原子替换保证不会留下截断文件冒充完整归档。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    with gzip.open(temp, "wt", encoding="utf-8", newline="\n") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    temp.replace(path)
    return path


def sha256_file(path: Path) -> str:
    """归档文件校验和：清单用它证明搬运前后内容一致。"""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_manifest(path: Path, entries: list[dict]) -> Path:
    """写归档清单：每份文件一行哈希与条数，供冷备校验与对账。"""
    payload = {
        "created_at": datetime.now(UTC).isoformat(),
        "files": entries,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)
    return path
