from datetime import UTC, datetime

import httpx
import pytest

from idca.domains.reviews.archive import (
    ArchiveDeliveryError,
    S3Target,
    deliver_s3,
    object_lock_headers,
)
from idca.domains.reviews.remote_policy import (
    apply_replication,
    bucket_url,
    lifecycle_xml,
    put_bucket_config,
    replication_xml,
    versioning_xml,
)

TARGET = S3Target(
    bucket="idca-archive",
    region="cn-north-1",
    endpoint="https://s3.example.com",
    access_key="AKIDEXAMPLE",
    secret_key="SECRET",
    prefix="prod",
)


def test_lifecycle_xml_contains_rules():
    xml = lifecycle_xml(prefix="/prod/", days=365, noncurrent_days=30).decode()
    assert "<Prefix>prod</Prefix>" in xml
    assert "<Days>365</Days>" in xml
    assert "<NoncurrentDays>30</NoncurrentDays>" in xml
    assert "<AbortIncompleteMultipartUpload>" in xml

    with pytest.raises(ValueError):
        lifecycle_xml(days=0)


def test_bucket_url_path_style_and_virtual_host():
    url, host, path = bucket_url(TARGET, "lifecycle=")
    assert url == "https://s3.example.com/idca-archive/?lifecycle="
    assert host == "s3.example.com"
    assert path == "/idca-archive/"

    aws = S3Target(bucket="demo", region="ap-east-1")
    url, host, path = bucket_url(aws)
    assert url == "https://demo.s3.ap-east-1.amazonaws.com/"
    assert host == "demo.s3.ap-east-1.amazonaws.com"
    assert path == "/"


async def test_put_bucket_config_signs_request():
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        await put_bucket_config(
            TARGET,
            query="lifecycle=",
            payload=lifecycle_xml(days=90),
            client=client,
        )
    finally:
        await client.aclose()

    request = captured[0]
    assert request.method == "PUT"
    assert str(request.url) == "https://s3.example.com/idca-archive/?lifecycle="
    authorization = request.headers["authorization"]
    assert authorization.startswith("AWS4-HMAC-SHA256 Credential=AKIDEXAMPLE/")
    assert "content-type" in authorization
    assert b"<LifecycleConfiguration" in request.read()


async def test_put_bucket_config_raises_on_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(ArchiveDeliveryError, match="lifecycle"):
            await put_bucket_config(
                TARGET, query="lifecycle=", payload=lifecycle_xml(days=30), client=client
            )
    finally:
        await client.aclose()


async def test_apply_replication_enables_versioning_first():
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        await apply_replication(
            TARGET,
            role_arn="arn:aws:iam::123456789012:role/idca-repl",
            dest_bucket="idca-archive-dr",
            client=client,
        )
    finally:
        await client.aclose()

    assert [str(item.url) for item in captured] == [
        "https://s3.example.com/idca-archive/?versioning=",
        "https://s3.example.com/idca-archive/?replication=",
    ]
    replication_body = captured[1].read().decode()
    assert "<Role>arn:aws:iam::123456789012:role/idca-repl</Role>" in replication_body
    assert "<Bucket>arn:aws:s3:::idca-archive-dr</Bucket>" in replication_body
    assert "<Status>Enabled</Status>" in captured[0].read().decode()


def test_replication_xml_requires_role():
    with pytest.raises(ValueError):
        replication_xml(role_arn=" ", dest_bucket="dr-bucket")


def test_versioning_xml_toggle():
    assert b"<Status>Enabled</Status>" in versioning_xml(enabled=True)
    assert b"<Status>Suspended</Status>" in versioning_xml(enabled=False)


def test_object_lock_headers():
    assert object_lock_headers(0) == {}
    headers = object_lock_headers(7)
    assert headers["x-amz-object-lock-mode"] == "COMPLIANCE"
    until = datetime.strptime(
        headers["x-amz-object-lock-retain-until-date"], "%Y-%m-%dT%H:%M:%SZ"
    ).replace(tzinfo=UTC)
    delta = until - datetime.now(UTC)
    assert 6 <= delta.days <= 7


async def test_deliver_s3_signs_object_lock_headers(tmp_path):
    root = tmp_path / "archives"
    file = root / "tenant-a" / "reviews.ndjson.gz"
    file.parent.mkdir(parents=True)
    file.write_bytes(b"payload")
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        results = await deliver_s3(
            TARGET,
            archive_root=root,
            paths=[file],
            client=client,
            object_lock_days=30,
        )
    finally:
        await client.aclose()

    assert results[0].success
    request = captured[0]
    assert request.headers["x-amz-object-lock-mode"] == "COMPLIANCE"
    assert "x-amz-object-lock-mode" in request.headers["authorization"]
