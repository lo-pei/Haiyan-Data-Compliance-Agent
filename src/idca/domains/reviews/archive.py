"""审查归档：删除前把审查、风险项、证据、复核历史与任务行落成 gzip NDJSON。

归档是平台级运维动作，按租户拆文件，根目录附 SHA-256 清单；可按配置再做
AES-256-GCM 加密、HMAC 清单签名与 HTTP 投递（对象存储网关）。
写入走「临时文件 + 原子替换」，中途失败不会留下半截文件冒充完整归档。
"""

import base64
import gzip
import hashlib
import hmac
import json
import os
from datetime import UTC, datetime
from pathlib import Path

import httpx
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from idca.platform.models import Review, ReviewJob

# 加密文件头：用于区分「加密归档」与历史明文 gzip
MAGIC = b"IDCA1"
NONCE_SIZE = 12
KEY_SIZE = 32


class ArchiveDeliveryError(OSError):
    """归档投递失败：调用方据此中止删除，避免「传丢了还删库」。"""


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
                "restored_from": item.restored_from,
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


def load_archive_key(raw: str) -> bytes:
    """解析 base64 密钥；长度或编码不合法直接报错，绝不静默降级为明文。"""
    try:
        key = base64.b64decode(raw.strip(), validate=True)
    except Exception as exc:  # noqa: BLE001 base64 的异常类型随实现而异
        raise ValueError("归档密钥必须是 base64 编码") from exc
    if len(key) != KEY_SIZE:
        raise ValueError(f"归档密钥必须是 {KEY_SIZE} 字节（AES-256）")
    return key


def encrypt_file(source: Path, key: bytes) -> Path:
    """把 gzip 归档加密为 AES-256-GCM 文件并删除明文，返回密文路径。

    文件格式：`IDCA1` + 12 字节 nonce + 密文 + 16 字节 tag。
    """
    target = source.with_name(source.name + ".enc")
    temp = target.with_name(target.name + ".tmp")
    aes = AESGCM(key)
    nonce = os.urandom(NONCE_SIZE)
    ciphertext = aes.encrypt(nonce, source.read_bytes(), None)
    with temp.open("wb") as handle:
        handle.write(MAGIC)
        handle.write(nonce)
        handle.write(ciphertext)
        handle.flush()
        os.fsync(handle.fileno())
    temp.replace(target)
    source.unlink()
    return target


def decrypt_file(source: Path, key: bytes) -> bytes:
    """解密归档并返回 gzip 字节；供运维脚本与测试校验，密钥错误会抛异常。"""
    data = source.read_bytes()
    if not data.startswith(MAGIC):
        raise ValueError("不是 IDCA 加密归档")
    nonce = data[len(MAGIC) : len(MAGIC) + NONCE_SIZE]
    return AESGCM(key).decrypt(nonce, data[len(MAGIC) + NONCE_SIZE :], None)


def sign_manifest(path: Path, key: bytes) -> Path:
    """用 HMAC-SHA256 给清单签名，输出 `<清单>.sig`（十六进制）。"""
    signature = hmac.new(key, path.read_bytes(), hashlib.sha256).hexdigest()
    target = path.with_name(path.name + ".sig")
    target.write_text(signature + "\n", encoding="ascii")
    return target


def verify_manifest(path: Path, signature_path: Path, key: bytes) -> bool:
    """校验清单签名：搬运后先验签再对账，避免被篡改的清单冒充归档依据。"""
    expected = hmac.new(key, path.read_bytes(), hashlib.sha256).hexdigest()
    actual = signature_path.read_text(encoding="ascii").strip()
    return hmac.compare_digest(expected, actual)


def _content_type(path: Path) -> str:
    if path.suffix == ".json":
        return "application/json"
    if path.suffix == ".sig":
        return "text/plain; charset=utf-8"
    return "application/octet-stream"


async def deliver_files(
    base_url: str,
    *,
    archive_root: Path,
    paths: list[Path],
    token: str = "",
    timeout: float = 10.0,
    client: httpx.AsyncClient | None = None,
) -> int:
    """把归档、清单与签名 PUT 到对象存储网关，返回成功上传的文件数。

    目标地址为 `{base_url}/{相对归档目录的路径}`；连续两次失败抛
    `ArchiveDeliveryError`，调用方必须据此跳过删除。
    """
    base = base_url.rstrip("/")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    root = archive_root.resolve()
    owned = client is None
    http = client or httpx.AsyncClient(timeout=timeout)
    uploaded = 0
    try:
        for path in paths:
            relative = path.resolve().relative_to(root).as_posix()
            url = f"{base}/{relative}"
            last_error = ""
            for _ in range(2):
                try:
                    response = await http.put(
                        url,
                        content=path.read_bytes(),
                        headers={**headers, "Content-Type": _content_type(path)},
                    )
                except httpx.HTTPError as exc:
                    last_error = str(exc)
                    continue
                if response.status_code < 400:
                    uploaded += 1
                    break
                last_error = f"HTTP {response.status_code}"
            else:
                raise ArchiveDeliveryError(f"归档投递失败：{url}（{last_error}）")
    finally:
        if owned:
            await http.aclose()
    return uploaded
