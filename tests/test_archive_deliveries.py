"""归档投递记录查询：租户隔离、状态筛选与分页参数校验。"""

import uuid

from conftest import TENANT_A, TENANT_B, auth_header

from idca.platform.models import ArchiveDelivery

PATH = "/api/v1/reviews/archive-deliveries"


async def test_archive_deliveries_listed_and_tenant_scoped(client, tokens, session):
    token = uuid.uuid4().hex
    mine = ArchiveDelivery(
        tenant_id=TENANT_A,
        archive_file=f"{token}/reviews.ndjson.gz.enc",
        target_url="https://oss.example.com/a",
        backend="s3",
        status="success",
        attempts=1,
        bytes=128,
    )
    foreign = ArchiveDelivery(
        tenant_id=TENANT_B,
        archive_file=f"{token}/reviews-foreign.ndjson.gz.enc",
        target_url="https://oss.example.com/b",
        backend="http",
        status="failed",
        attempts=2,
        bytes=64,
        error="HTTP 503",
    )
    session.add_all([mine, foreign])
    await session.commit()

    response = await client.get(PATH, headers=auth_header(tokens["admin"]))
    assert response.status_code == 200, response.text
    files = [item["archive_file"] for item in response.json()["data"]["items"]]
    assert mine.archive_file in files
    assert foreign.archive_file not in files

    failed = await client.get(
        PATH, params={"status": "failed"}, headers=auth_header(tokens["admin"])
    )
    assert failed.status_code == 200, failed.text
    assert all(item["status"] == "failed" for item in failed.json()["data"]["items"])
    assert foreign.archive_file not in [
        item["archive_file"] for item in failed.json()["data"]["items"]
    ]

    invalid = await client.get(
        PATH, params={"status": "unknown"}, headers=auth_header(tokens["admin"])
    )
    assert invalid.status_code == 422
