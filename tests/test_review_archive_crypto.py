"""归档加密、清单签名与 HTTP 投递的单元级验证。"""

import base64
import gzip
import hashlib
import hmac
import json

import httpx
import pytest
from cryptography.exceptions import InvalidTag

from idca.domains.reviews.archive import (
    ArchiveDeliveryError,
    S3Target,
    decrypt_file,
    deliver_files,
    deliver_s3,
    encrypt_file,
    fetch_key_ring,
    key_id_of,
    load_archive_key,
    load_key_ring,
    sign_manifest,
    verify_manifest,
    write_archive,
    write_manifest,
)

KEY = bytes(range(32))
WRONG_KEY = bytes(range(1, 33))


def _write_sample(path):
    records = [{"review": {"id": "r-1"}, "findings": []}]
    write_archive(path, records)
    return records


def test_encrypt_removes_plaintext_and_roundtrips(tmp_path):
    source = tmp_path / "tenant" / "reviews-a.ndjson.gz"
    records = _write_sample(source)

    encrypted = encrypt_file(source, KEY)
    assert encrypted.suffix == ".enc"
    assert not source.exists()

    plain = decrypt_file(encrypted, KEY)
    assert gzip.decompress(plain).decode("utf-8").strip()
    assert json.loads(gzip.decompress(plain).decode("utf-8")) == records[0]

    with pytest.raises(InvalidTag):
        decrypt_file(encrypted, WRONG_KEY)


def test_load_archive_key_validates_base64_and_length():
    assert load_archive_key(base64.b64encode(KEY).decode()) == KEY
    with pytest.raises(ValueError):
        load_archive_key("not-base64")
    with pytest.raises(ValueError):
        load_archive_key(base64.b64encode(b"short").decode())


def test_manifest_signature_roundtrip(tmp_path):
    manifest = write_manifest(tmp_path / "manifest.json", [{"tenant_id": "t1"}])
    signature = sign_manifest(manifest, KEY)

    assert verify_manifest(manifest, signature, KEY)
    expected = hmac.new(KEY, manifest.read_bytes(), hashlib.sha256).hexdigest()
    assert signature.read_text(encoding="ascii").strip() == expected

    manifest.write_text("{}", encoding="utf-8")
    assert not verify_manifest(manifest, signature, KEY)


async def test_deliver_uploads_relative_paths(tmp_path):
    root = tmp_path / "archive"
    file = root / "tenant-a" / "reviews.ndjson.gz.enc"
    file.parent.mkdir(parents=True)
    file.write_bytes(b"ciphertext")
    manifest = write_manifest(root / "manifest-1.json", [{"tenant_id": "t1"}])

    seen: list[tuple[str, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((str(request.url), dict(request.headers)))
        return httpx.Response(200)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        results = await deliver_files(
            "https://oss.example.com/archives/",
            archive_root=root,
            paths=[file, manifest],
            token="secret",
            client=client,
        )
    finally:
        await client.aclose()

    assert len(results) == 2
    assert all(item.success for item in results)
    assert [item.relative for item in results] == [
        "tenant-a/reviews.ndjson.gz.enc",
        "manifest-1.json",
    ]
    urls = [url for url, _ in seen]
    assert urls[0] == "https://oss.example.com/archives/tenant-a/reviews.ndjson.gz.enc"
    assert urls[1] == "https://oss.example.com/archives/manifest-1.json"
    assert seen[0][1].get("authorization") == "Bearer secret"


async def test_deliver_raises_after_two_failures(tmp_path):
    file = tmp_path / "reviews.ndjson.gz"
    file.write_bytes(b"data")
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(503)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(ArchiveDeliveryError) as excinfo:
            await deliver_files(
                "https://oss.example.com",
                archive_root=tmp_path,
                paths=[file],
                client=client,
            )
    finally:
        await client.aclose()
    assert attempts == 2
    assert excinfo.value.results[0].success is False
    assert excinfo.value.results[0].attempts == 2
    assert excinfo.value.results[0].error == "HTTP 503"


def test_key_ring_rotation_keeps_old_archives_readable(tmp_path):
    ring = load_key_ring(
        json.dumps(
            {
                "active": "k1",
                "keys": {
                    "k1": base64.b64encode(KEY).decode(),
                    "k2": base64.b64encode(WRONG_KEY).decode(),
                },
            }
        )
    )
    assert ring is not None
    active_id, active_key = ring.active_key()
    assert active_id == "k1"

    source = tmp_path / "tenant" / "reviews-b.ndjson.gz"
    records = _write_sample(source)
    encrypted = encrypt_file(source, active_key, key_id=active_id)
    assert key_id_of(encrypted) == "k1"

    # 轮换到 k2 后，旧归档仍能用环里的 k1 解开
    rotated = load_key_ring(
        json.dumps(
            {
                "active": "k2",
                "keys": {
                    "k1": base64.b64encode(KEY).decode(),
                    "k2": base64.b64encode(WRONG_KEY).decode(),
                },
            }
        )
    )
    plain = decrypt_file(encrypted, ring=rotated)
    assert json.loads(gzip.decompress(plain).decode("utf-8")) == records[0]

    # 环里缺少该 key_id 时直接报错，不猜测密钥
    only_k2 = load_key_ring(
        json.dumps(
            {"active": "k2", "keys": {"k2": base64.b64encode(WRONG_KEY).decode()}}
        )
    )
    with pytest.raises(ValueError):
        decrypt_file(encrypted, ring=only_k2)

    # 旧 IDCA1 格式仍可用单密钥解开
    legacy_source = tmp_path / "legacy" / "reviews-c.ndjson.gz"
    legacy_records = _write_sample(legacy_source)
    legacy = encrypt_file(legacy_source, KEY)
    assert key_id_of(legacy) == ""
    legacy_plain = decrypt_file(legacy, KEY)
    assert json.loads(gzip.decompress(legacy_plain).decode("utf-8")) == legacy_records[0]


def test_key_ring_rejects_bad_config():
    with pytest.raises(ValueError):
        load_key_ring("{not json")
    with pytest.raises(ValueError):
        load_key_ring(json.dumps({"keys": {}}))
    with pytest.raises(ValueError):
        load_key_ring(
            json.dumps({"active": "missing", "keys": {"k1": base64.b64encode(KEY).decode()}})
        )


async def test_fetch_key_ring_from_kms_service():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("authorization") == "Bearer secret"
        return httpx.Response(
            200,
            json={
                "active": "k1",
                "keys": {"k1": base64.b64encode(KEY).decode()},
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        ring = await fetch_key_ring(
            "https://kms.example.com/archive-keys", token="secret", client=client
        )
    finally:
        await client.aclose()
    assert ring.active_id == "k1"
    assert ring.resolve("k1") == KEY


async def test_deliver_s3_signs_put(tmp_path):
    root = tmp_path / "archive"
    file = root / "tenant-a" / "reviews.ndjson.gz.enc"
    file.parent.mkdir(parents=True)
    file.write_bytes(b"ciphertext")
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200)

    target = S3Target(
        bucket="idca-archive",
        region="cn-north-1",
        endpoint="https://s3.example.com",
        access_key="AKIDEXAMPLE",
        secret_key="SECRET",
        prefix="prod",
    )
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        results = await deliver_s3(
            target, archive_root=root, paths=[file], client=client
        )
    finally:
        await client.aclose()

    assert len(results) == 1 and results[0].success
    request = captured[0]
    assert str(request.url) == (
        "https://s3.example.com/idca-archive/prod/tenant-a/reviews.ndjson.gz.enc"
    )
    authorization = request.headers["authorization"]
    assert authorization.startswith("AWS4-HMAC-SHA256 Credential=AKIDEXAMPLE/")
    assert "/cn-north-1/s3/aws4_request" in authorization
    assert "SignedHeaders=host;x-amz-content-sha256;x-amz-date" in authorization
    assert request.headers["x-amz-content-sha256"] == hashlib.sha256(b"ciphertext").hexdigest()
