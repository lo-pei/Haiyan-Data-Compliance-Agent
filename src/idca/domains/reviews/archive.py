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
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import quote, urlsplit

import httpx
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy.ext.asyncio import AsyncSession

from idca.platform.config import Settings
from idca.platform.models import ArchiveDelivery, Review, ReviewJob

# 加密文件头：IDCA1 为单密钥旧格式，IDCA2 带密钥 ID 便于轮换
MAGIC = b"IDCA1"
MAGIC_V2 = b"IDCA2"
NONCE_SIZE = 12
KEY_SIZE = 32
# 密钥 ID 长度上限（1 字节存储）
KEY_ID_MAX = 255


class ArchiveDeliveryError(OSError):
    """归档投递失败：调用方据此中止删除，避免「传丢了还删库」。

    `results` 保留已尝试文件的逐条结果，供调用方先落投递记录再抛出。
    """

    def __init__(self, message: str, results: list["DeliveryResult"] | None = None) -> None:
        super().__init__(message)
        self.results = results or []


@dataclass(frozen=True)
class KeyRing:
    """一组归档密钥：加密用 active，解密按文件里的 key_id 选择。"""

    active_id: str
    keys: dict[str, bytes]

    def active_key(self) -> tuple[str, bytes]:
        return self.active_id, self.keys[self.active_id]

    def resolve(self, key_id: str) -> bytes:
        key = self.keys.get(key_id)
        if key is None:
            raise ValueError(f"归档密钥不存在：{key_id}")
        return key


@dataclass(frozen=True)
class DeliveryResult:
    """单个归档文件的投递结果：成功与失败都返回，便于逐条落投递记录。"""

    relative: str
    url: str
    backend: str
    success: bool
    attempts: int
    bytes: int
    error: str = ""


def parse_key_ring(payload: dict) -> KeyRing:
    """把 `{active, keys:{id: base64}}` 解析成密钥环；空表、坏密钥直接报错。"""
    raw_keys = payload.get("keys")
    if not isinstance(raw_keys, dict) or not raw_keys:
        raise ValueError("归档密钥环必须包含非空的 keys")
    keys = {
        str(key_id): load_archive_key(str(raw))
        for key_id, raw in raw_keys.items()
    }
    active = str(payload.get("active") or "").strip() or sorted(keys)[0]
    if active not in keys:
        raise ValueError(f"归档活动密钥不存在：{active}")
    return KeyRing(active_id=active, keys=keys)


def load_key_ring(
    raw_json: str = "",
    *,
    path: str = "",
    single: str = "",
    active: str = "",
) -> KeyRing | None:
    """加载密钥环：优先 JSON 配置，其次密钥文件，最后单密钥环境变量。

    密钥文件可由 KMS/Secret 挂载提供；单密钥按 ID `default` 处理，兼容旧配置。
    """
    if raw_json.strip():
        try:
            payload = json.loads(raw_json)
        except json.JSONDecodeError as exc:
            raise ValueError("归档密钥环不是合法 JSON") from exc
        if not isinstance(payload, dict):
            raise ValueError("归档密钥环必须是 JSON 对象")
        ring = parse_key_ring(payload)
        if active.strip() and active.strip() != ring.active_id:
            if active.strip() not in ring.keys:
                raise ValueError(f"归档活动密钥不存在：{active.strip()}")
            return KeyRing(active_id=active.strip(), keys=ring.keys)
        return ring
    if path.strip():
        try:
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
        except OSError as exc:
            raise ValueError(f"归档密钥文件不可读：{path}") from exc
        except json.JSONDecodeError as exc:
            raise ValueError("归档密钥文件不是合法 JSON") from exc
        if not isinstance(payload, dict):
            raise ValueError("归档密钥文件必须是 JSON 对象")
        ring = parse_key_ring(payload)
        target = active.strip() or ring.active_id
        if target not in ring.keys:
            raise ValueError(f"归档活动密钥不存在：{target}")
        return KeyRing(active_id=target, keys=ring.keys)
    if single.strip():
        return KeyRing(active_id="default", keys={"default": load_archive_key(single)})
    return None


async def fetch_key_ring(
    url: str,
    *,
    token: str = "",
    timeout: float = 10.0,
    client: httpx.AsyncClient | None = None,
) -> KeyRing:
    """从 KMS/密钥服务拉取密钥环，返回 `{active, keys}` 结构；失败直接报错。"""
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    owned = client is None
    http = client or httpx.AsyncClient(timeout=timeout)
    try:
        response = await http.get(url, headers=headers)
    except httpx.HTTPError as exc:
        raise ArchiveDeliveryError(f"归档密钥服务不可用：{exc}") from exc
    finally:
        if owned:
            await http.aclose()
    if response.status_code >= 400:
        raise ArchiveDeliveryError(f"归档密钥服务返回 HTTP {response.status_code}")
    try:
        payload = response.json()
    except ValueError as exc:
        raise ArchiveDeliveryError("归档密钥服务返回的不是 JSON") from exc
    if not isinstance(payload, dict):
        raise ArchiveDeliveryError("归档密钥服务返回格式不正确")
    try:
        return parse_key_ring(payload)
    except ValueError as exc:
        raise ArchiveDeliveryError(str(exc)) from exc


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
                # 归档同样保留审查时引用快照，法规语料后续更新不影响历史归档
                "law_code": finding.law_code,
                "citation_snapshot": finding.citation_snapshot or {},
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


def encrypt_file(source: Path, key: bytes, *, key_id: str = "") -> Path:
    """把 gzip 归档加密为 AES-256-GCM 文件并删除明文，返回密文路径。

    `key_id` 非空时写 `IDCA2` 格式：`IDCA2` + 1 字节密钥 ID 长度 + 密钥 ID +
    12 字节 nonce + 密文；为空保持 `IDCA1` 旧格式，便于单密钥部署与向后兼容。
    """
    if len(key_id.encode("utf-8")) > KEY_ID_MAX:
        raise ValueError("归档密钥 ID 过长")
    target = source.with_name(source.name + ".enc")
    temp = target.with_name(target.name + ".tmp")
    aes = AESGCM(key)
    nonce = os.urandom(NONCE_SIZE)
    ciphertext = aes.encrypt(nonce, source.read_bytes(), None)
    with temp.open("wb") as handle:
        if key_id:
            encoded = key_id.encode("utf-8")
            handle.write(MAGIC_V2)
            handle.write(bytes([len(encoded)]))
            handle.write(encoded)
        else:
            handle.write(MAGIC)
        handle.write(nonce)
        handle.write(ciphertext)
        handle.flush()
        os.fsync(handle.fileno())
    temp.replace(target)
    source.unlink()
    return target


def _split_encrypted(data: bytes) -> tuple[str, bytes]:
    """解析加密文件头，返回 `(key_id, 密文段)`；IDCA1 的 key_id 为空串。"""
    if data.startswith(MAGIC_V2):
        offset = len(MAGIC_V2)
        if len(data) <= offset:
            raise ValueError("归档文件头不完整")
        length = data[offset]
        offset += 1
        if len(data) < offset + length + NONCE_SIZE:
            raise ValueError("归档文件头不完整")
        key_id = data[offset : offset + length].decode("utf-8")
        return key_id, data[offset + length :]
    if data.startswith(MAGIC):
        return "", data[len(MAGIC) :]
    raise ValueError("不是 IDCA 加密归档")


def key_id_of(source: Path) -> str:
    """读取加密归档使用的密钥 ID；旧格式返回空串。"""
    key_id, _ = _split_encrypted(source.read_bytes())
    return key_id


def decrypt_file(
    source: Path, key: bytes | None = None, *, ring: KeyRing | None = None
) -> bytes:
    """解密归档并返回 gzip 字节；带密钥 ID 的文件优先用密钥环解析。"""
    key_id, payload = _split_encrypted(source.read_bytes())
    if key_id:
        if ring is not None:
            key = ring.resolve(key_id)
        elif key is None:
            raise ValueError("该归档带密钥 ID，解密需要密钥环或显式密钥")
    if key is None:
        raise ValueError("缺少解密密钥")
    nonce = payload[:NONCE_SIZE]
    return AESGCM(key).decrypt(nonce, payload[NONCE_SIZE:], None)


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
) -> list[DeliveryResult]:
    """把归档、清单与签名 PUT 到对象存储网关，返回逐文件结果。

    目标地址为 `{base_url}/{相对归档目录的路径}`；单个文件连续两次失败抛
    `ArchiveDeliveryError`（异常携带已尝试文件的结果），调用方必须据此跳过删除。
    """
    base = base_url.rstrip("/")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    root = archive_root.resolve()
    owned = client is None
    http = client or httpx.AsyncClient(timeout=timeout)
    results: list[DeliveryResult] = []
    try:
        for path in paths:
            relative = path.resolve().relative_to(root).as_posix()
            url = f"{base}/{relative}"
            payload = path.read_bytes()
            last_error = ""
            attempts = 0
            for attempt in range(2):
                attempts = attempt + 1
                try:
                    response = await http.put(
                        url,
                        content=payload,
                        headers={**headers, "Content-Type": _content_type(path)},
                    )
                except httpx.HTTPError as exc:
                    last_error = str(exc)
                    continue
                if response.status_code < 400:
                    results.append(
                        DeliveryResult(
                            relative=relative,
                            url=url,
                            backend="http",
                            success=True,
                            attempts=attempts,
                            bytes=len(payload),
                        )
                    )
                    break
                last_error = f"HTTP {response.status_code}"
            else:
                results.append(
                    DeliveryResult(
                        relative=relative,
                        url=url,
                        backend="http",
                        success=False,
                        attempts=attempts,
                        bytes=len(payload),
                        error=last_error,
                    )
                )
                raise ArchiveDeliveryError(f"归档投递失败：{url}（{last_error}）", results)
    finally:
        if owned:
            await http.aclose()
    return results


@dataclass(frozen=True)
class S3Target:
    """S3 兼容目标：留空 endpoint 走 AWS 虚拟主机，填了则按路径风格访问。"""

    bucket: str
    region: str = "us-east-1"
    endpoint: str = ""
    access_key: str = ""
    secret_key: str = ""
    session_token: str = ""
    prefix: str = ""


def _object_key(prefix: str, relative: str) -> str:
    clean = prefix.strip("/")
    return f"{clean}/{relative}" if clean else relative


def _quote_key(key: str) -> str:
    return "/".join(quote(part, safe="-_.~") for part in key.split("/"))


def _s3_url(target: S3Target, key: str) -> tuple[str, str, str]:
    quoted = _quote_key(key)
    if target.endpoint.strip():
        url = f"{target.endpoint.rstrip('/')}/{target.bucket}/{quoted}"
    else:
        url = f"https://{target.bucket}.s3.{target.region}.amazonaws.com/{quoted}"
    parts = urlsplit(url)
    return url, parts.netloc, parts.path


def _sha256_hex(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _signing_key(secret: str, date: str, region: str) -> bytes:
    key = hmac.new(("AWS4" + secret).encode(), date.encode(), hashlib.sha256).digest()
    key = hmac.new(key, region.encode(), hashlib.sha256).digest()
    key = hmac.new(key, b"s3", hashlib.sha256).digest()
    return hmac.new(key, b"aws4_request", hashlib.sha256).digest()


def object_lock_headers(days: int) -> dict[str, str]:
    """对象锁：按合规模式给对象加保留期，保留期内任何账号都删不掉。"""
    if days <= 0:
        return {}
    until = (datetime.now(UTC) + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "x-amz-object-lock-mode": "COMPLIANCE",
        "x-amz-object-lock-retain-until-date": until,
    }


def sign_s3_request(
    method: str,
    host: str,
    path: str,
    payload: bytes,
    target: S3Target,
    amz_date: str,
    *,
    query: str = "",
    extra_headers: dict[str, str] | None = None,
) -> dict[str, str]:
    """按 AWS Signature V4 生成 S3 请求头（不依赖 boto3）。

    `query` 传已排序并编码的规范查询串（如 `lifecycle=`）；`extra_headers` 会被
    一并签名——`x-amz-*` 头必须进签名，否则 S3 直接拒绝。
    """
    date = amz_date[:8]
    payload_hash = _sha256_hex(payload)
    headers = {
        "host": host,
        "x-amz-content-sha256": payload_hash,
        "x-amz-date": amz_date,
    }
    if target.session_token:
        headers["x-amz-security-token"] = target.session_token
    for name, value in (extra_headers or {}).items():
        headers[name.lower()] = value
    signed = sorted(headers)
    canonical_headers = "".join(f"{name}:{headers[name]}\n" for name in signed)
    canonical_request = (
        f"{method}\n{path}\n{query}\n{canonical_headers}\n{';'.join(signed)}\n{payload_hash}"
    )
    scope = f"{date}/{target.region}/s3/aws4_request"
    string_to_sign = (
        f"AWS4-HMAC-SHA256\n{amz_date}\n{scope}\n{_sha256_hex(canonical_request.encode())}"
    )
    signature = hmac.new(
        _signing_key(target.secret_key, date, target.region),
        string_to_sign.encode(),
        hashlib.sha256,
    ).hexdigest()
    headers["authorization"] = (
        f"AWS4-HMAC-SHA256 Credential={target.access_key}/{scope}, "
        f"SignedHeaders={';'.join(signed)}, Signature={signature}"
    )
    return headers


async def deliver_s3(
    target: S3Target,
    *,
    archive_root: Path,
    paths: list[Path],
    timeout: float = 10.0,
    client: httpx.AsyncClient | None = None,
    object_lock_days: int = 0,
) -> list[DeliveryResult]:
    """把归档、清单与签名 PUT 到 S3 兼容存储（SigV4），返回逐文件结果。

    `object_lock_days > 0` 时按合规模式附加对象保留期；桶必须已开启对象锁。
    """
    if not target.access_key or not target.secret_key:
        raise ArchiveDeliveryError("S3 投递缺少访问密钥")
    root = archive_root.resolve()
    owned = client is None
    http = client or httpx.AsyncClient(timeout=timeout)
    results: list[DeliveryResult] = []
    try:
        for path in paths:
            relative = path.resolve().relative_to(root).as_posix()
            payload = path.read_bytes()
            url, host, canonical_path = _s3_url(
                target, _object_key(target.prefix, relative)
            )
            last_error = ""
            attempts = 0
            for attempt in range(2):
                attempts = attempt + 1
                amz_date = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
                lock_headers = object_lock_headers(object_lock_days)
                headers = sign_s3_request(
                    "PUT",
                    host,
                    canonical_path,
                    payload,
                    target,
                    amz_date,
                    extra_headers=lock_headers,
                )
                headers["Content-Type"] = _content_type(path)
                try:
                    response = await http.put(url, content=payload, headers=headers)
                except httpx.HTTPError as exc:
                    last_error = str(exc)
                    continue
                if response.status_code < 400:
                    results.append(
                        DeliveryResult(
                            relative=relative,
                            url=url,
                            backend="s3",
                            success=True,
                            attempts=attempts,
                            bytes=len(payload),
                        )
                    )
                    break
                last_error = f"HTTP {response.status_code}"
            else:
                results.append(
                    DeliveryResult(
                        relative=relative,
                        url=url,
                        backend="s3",
                        success=False,
                        attempts=attempts,
                        bytes=len(payload),
                        error=last_error,
                    )
                )
                raise ArchiveDeliveryError(f"归档投递失败：{url}（{last_error}）", results)
    finally:
        if owned:
            await http.aclose()
    return results


# ---------------------------------------------------------------------------
# 共享归档助手：审查留存与法规问答留存共用同一套密钥、签名与投递配置。
# 一次部署准备一套归档基础设施（密钥环 / 签名密钥 / S3 或 HTTP 网关），
# 不同数据类型的归档只在本地目录与文件前缀上区分。
# ---------------------------------------------------------------------------


def stamp(now: datetime) -> str:
    """UTC 时间戳 + 进程号：同一秒两次清理不会互相覆盖。"""
    return f"{now.astimezone(UTC).strftime('%Y%m%dT%H%M%SZ')}-{os.getpid()}"


def tenant_of(relative: str) -> str:
    """归档文件的租户取相对路径第一段；根目录清单/签名为空串。"""
    head, _, rest = relative.partition("/")
    return head if rest and head != relative else ""


async def resolve_key_ring(settings: Settings) -> KeyRing | None:
    """KMS 地址优先；否则密钥环 JSON、密钥文件、单密钥依次回落。"""
    if settings.review_archive_kms_url.strip():
        return await fetch_key_ring(
            settings.review_archive_kms_url,
            token=settings.review_archive_kms_token,
            timeout=settings.review_archive_upload_timeout_seconds,
        )
    return load_key_ring(
        settings.review_archive_keys,
        path=settings.review_archive_key_file,
        single=settings.review_archive_key,
        active=settings.review_archive_active_key,
    )


def s3_target(settings: Settings) -> S3Target | None:
    """S3 原生投递目标：bucket 未配置返回 None，回落 HTTP 网关或只留本地。"""
    if not settings.review_archive_s3_bucket.strip():
        return None
    return S3Target(
        bucket=settings.review_archive_s3_bucket.strip(),
        region=settings.review_archive_s3_region.strip() or "us-east-1",
        endpoint=settings.review_archive_s3_endpoint.strip(),
        access_key=settings.review_archive_s3_access_key.strip(),
        secret_key=settings.review_archive_s3_secret_key.strip(),
        session_token=settings.review_archive_s3_session_token.strip(),
        prefix=settings.review_archive_s3_prefix.strip(),
    )


def record_deliveries(session: AsyncSession, results: list[DeliveryResult]) -> None:
    """把逐文件投递结果写入 archive_deliveries，成功与失败都留档。"""
    for item in results:
        session.add(
            ArchiveDelivery(
                tenant_id=tenant_of(item.relative),
                archive_file=item.relative,
                target_url=item.url,
                backend=item.backend,
                status="success" if item.success else "failed",
                attempts=item.attempts,
                bytes=item.bytes,
                error=item.error[:2000],
            )
        )
