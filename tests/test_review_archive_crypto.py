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
    decrypt_file,
    deliver_files,
    encrypt_file,
    load_archive_key,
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
        uploaded = await deliver_files(
            "https://oss.example.com/archives/",
            archive_root=root,
            paths=[file, manifest],
            token="secret",
            client=client,
        )
    finally:
        await client.aclose()

    assert uploaded == 2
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
        with pytest.raises(ArchiveDeliveryError):
            await deliver_files(
                "https://oss.example.com",
                archive_root=tmp_path,
                paths=[file],
                client=client,
            )
    finally:
        await client.aclose()
    assert attempts == 2
