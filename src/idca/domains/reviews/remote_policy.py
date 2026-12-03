"""S3 远端治理：桶生命周期、版本控制与跨区复制配置。

这些是桶级配置，不是对象投递：用同一套 SigV4 签名直接 PUT 桶子资源，
不引入 boto3。配置由运维脚本调用，失败即抛错，不做静默降级。

注意：
- 生命周期只能「过期删除」，不能替代本地归档留存策略的审计；
- 跨区复制要求源桶已开启版本控制，且目标桶需在同账号或配置了复制权限的角色；
- 对象锁必须在建桶时开启，无法对既有桶补开，只能在投递时给对象加保留期。
"""

from __future__ import annotations

from datetime import UTC, datetime
from urllib.parse import urlsplit
from xml.sax.saxutils import escape

import httpx

from idca.domains.reviews.archive import ArchiveDeliveryError, S3Target, sign_s3_request

DEFAULT_ABORT_DAYS = 7


def bucket_url(target: S3Target, query: str = "") -> tuple[str, str, str]:
    """桶根地址：配了 endpoint 走路径风格（MinIO 兼容），否则走虚拟主机。"""
    if target.endpoint.strip():
        path = f"/{target.bucket}/"
        url = f"{target.endpoint.rstrip('/')}{path}"
    else:
        path = "/"
        url = f"https://{target.bucket}.s3.{target.region}.amazonaws.com/"
    if query:
        url = f"{url}?{query}"
    return url, urlsplit(url).netloc, path


def lifecycle_xml(
    *,
    prefix: str = "",
    days: int,
    noncurrent_days: int = 0,
    abort_days: int = DEFAULT_ABORT_DAYS,
) -> bytes:
    """生成生命周期规则：到期删除、非当前版本过期、清理未完成的分片上传。"""
    if days <= 0:
        raise ValueError("生命周期天数必须大于 0")
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<LifecycleConfiguration xmlns="http://s3.amazonaws.com/doc/2006-03-01/">',
        "  <Rule>",
        "    <ID>idca-review-archives</ID>",
        "    <Filter>",
        f"      <Prefix>{escape(prefix.strip('/'))}</Prefix>",
        "    </Filter>",
        "    <Status>Enabled</Status>",
        f"    <Expiration><Days>{int(days)}</Days></Expiration>",
    ]
    if noncurrent_days > 0:
        parts.append(
            "    <NoncurrentVersionExpiration>"
            f"<NoncurrentDays>{int(noncurrent_days)}</NoncurrentDays>"
            "</NoncurrentVersionExpiration>"
        )
    if abort_days > 0:
        parts.append(
            "    <AbortIncompleteMultipartUpload>"
            f"<DaysAfterInitiation>{int(abort_days)}</DaysAfterInitiation>"
            "</AbortIncompleteMultipartUpload>"
        )
    parts += ["  </Rule>", "</LifecycleConfiguration>"]
    return "\n".join(parts).encode("utf-8")


def _bucket_arn(bucket: str) -> str:
    name = bucket.strip()
    if not name:
        raise ValueError("目标桶不能为空")
    return name if name.startswith("arn:") else f"arn:aws:s3:::{name}"


def replication_xml(*, role_arn: str, dest_bucket: str, prefix: str = "") -> bytes:
    """生成跨区复制规则；目标桶用 ARN，角色需具备复制与读取源对象的权限。"""
    role = role_arn.strip()
    if not role:
        raise ValueError("复制角色 ARN 不能为空")
    arn = _bucket_arn(dest_bucket)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<ReplicationConfiguration xmlns="http://s3.amazonaws.com/doc/2006-03-01/">\n'
        f"  <Role>{escape(role)}</Role>\n"
        "  <Rule>\n"
        "    <ID>idca-review-archives</ID>\n"
        "    <Priority>1</Priority>\n"
        "    <Status>Enabled</Status>\n"
        "    <Filter>"
        f"<Prefix>{escape(prefix.strip('/'))}</Prefix>"
        "</Filter>\n"
        "    <Destination>"
        f"<Bucket>{escape(arn)}</Bucket>"
        "<StorageClass>STANDARD</StorageClass>"
        "</Destination>\n"
        "    <DeleteMarkerReplication><Status>Disabled</Status></DeleteMarkerReplication>\n"
        "  </Rule>\n"
        "</ReplicationConfiguration>"
    ).encode()


def versioning_xml(*, enabled: bool = True) -> bytes:
    status = "Enabled" if enabled else "Suspended"
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<VersioningConfiguration xmlns="http://s3.amazonaws.com/doc/2006-03-01/">\n'
        f"  <Status>{status}</Status>\n"
        "</VersioningConfiguration>"
    ).encode()


async def put_bucket_config(
    target: S3Target,
    *,
    query: str,
    payload: bytes,
    timeout: float = 10.0,
    client: httpx.AsyncClient | None = None,
) -> None:
    """对桶子资源发签名 PUT（`lifecycle=` / `replication=` / `versioning=`）。"""
    if not query.endswith("="):
        raise ValueError("桶子资源查询串需以等号结尾，例如 lifecycle=")
    if not target.access_key or not target.secret_key:
        raise ArchiveDeliveryError("S3 配置缺少访问密钥")
    url, host, path = bucket_url(target, query)
    amz_date = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    headers = sign_s3_request(
        "PUT",
        host,
        path,
        payload,
        target,
        amz_date,
        query=query,
        extra_headers={"content-type": "application/xml"},
    )
    owned = client is None
    http = client or httpx.AsyncClient(timeout=timeout)
    try:
        response = await http.put(url, content=payload, headers=headers)
    finally:
        if owned:
            await http.aclose()
    if response.status_code >= 400:
        raise ArchiveDeliveryError(
            f"S3 桶配置写入失败：{query.rstrip('=')} HTTP {response.status_code}"
        )


async def apply_lifecycle(
    target: S3Target,
    *,
    days: int,
    prefix: str = "",
    noncurrent_days: int = 0,
    timeout: float = 10.0,
    client: httpx.AsyncClient | None = None,
) -> None:
    await put_bucket_config(
        target,
        query="lifecycle=",
        payload=lifecycle_xml(
            prefix=prefix, days=days, noncurrent_days=noncurrent_days
        ),
        timeout=timeout,
        client=client,
    )


async def apply_replication(
    target: S3Target,
    *,
    role_arn: str,
    dest_bucket: str,
    prefix: str = "",
    enable_versioning: bool = True,
    timeout: float = 10.0,
    client: httpx.AsyncClient | None = None,
) -> None:
    if enable_versioning:
        await put_bucket_config(
            target,
            query="versioning=",
            payload=versioning_xml(enabled=True),
            timeout=timeout,
            client=client,
        )
    await put_bucket_config(
        target,
        query="replication=",
        payload=replication_xml(
            role_arn=role_arn, dest_bucket=dest_bucket, prefix=prefix
        ),
        timeout=timeout,
        client=client,
    )
