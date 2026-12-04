"""数据源失败退避与告警阈值。"""

from datetime import UTC, datetime, timedelta

from conftest import TENANT_A, auth_header

from idca.domains.assets.backoff import next_attempt_at, retry_delay_minutes
from idca.domains.assets.scheduler import is_due
from idca.platform.config import get_settings
from idca.platform.models import DataSource


def _source(
    *, interval: int = 30, failures: int = 0, last_minutes_ago: int = 0
) -> DataSource:
    return DataSource(
        tenant_id=TENANT_A,
        name="退避源",
        kind="sqlite",
        config={"sync_interval_minutes": interval},
        consecutive_failures=failures,
        last_attempt_at=datetime.now(UTC) - timedelta(minutes=last_minutes_ago),
    )


def test_retry_delay_doubles_and_caps():
    assert retry_delay_minutes(30, 0, max_minutes=360) == 30
    assert retry_delay_minutes(30, 1, max_minutes=360) == 30
    assert retry_delay_minutes(30, 2, max_minutes=360) == 60
    assert retry_delay_minutes(30, 3, max_minutes=360) == 120
    assert retry_delay_minutes(30, 10, max_minutes=360) == 360
    # 上限低于源间隔时不低于源间隔，避免退避反而提前重试
    assert retry_delay_minutes(1440, 3, max_minutes=360) == 1440
    assert retry_delay_minutes(0, 3, max_minutes=360) == 0


def test_retry_delay_jitter_is_deterministic_and_bounded():
    # 同一来源同一失败次数得到同一偏移，且落在基准 120 的 ±10% 内
    first = retry_delay_minutes(30, 3, max_minutes=360, jitter_ratio=0.1, seed="src-a")
    again = retry_delay_minutes(30, 3, max_minutes=360, jitter_ratio=0.1, seed="src-a")
    assert first == again
    assert 108 <= first <= 132

    # 到封顶后自封顶值向下打散：不突破封顶，也不会所有源都等满上限
    capped = {
        retry_delay_minutes(30, 20, max_minutes=120, jitter_ratio=0.1, seed=f"cap-{i}")
        for i in range(8)
    }
    assert len(capped) > 1
    assert all(108 <= value <= 120 for value in capped)

    # 未失败不抖动
    assert retry_delay_minutes(30, 0, max_minutes=360, jitter_ratio=0.1, seed="x") == 30


def test_is_due_waits_for_backoff_after_repeated_failures(monkeypatch):
    # 关掉抖动，继续验证纯倍增与封顶（抖动本身见上一条用例）
    monkeypatch.setattr(get_settings(), "asset_sync_backoff_jitter_ratio", 0.0)
    # 一次失败仍按原间隔重试
    assert is_due(_source(failures=1, last_minutes_ago=31)) is True
    assert is_due(_source(failures=1, last_minutes_ago=20)) is False
    # 两次连续失败后等 2 倍间隔
    assert is_due(_source(failures=2, last_minutes_ago=45)) is False
    assert is_due(_source(failures=2, last_minutes_ago=61)) is True

    source = _source(failures=3, last_minutes_ago=0)
    expected = datetime.now(UTC) + timedelta(minutes=120)
    assert abs((next_attempt_at(source) - expected).total_seconds()) < 5


def test_next_attempt_at_jitter_is_stable(monkeypatch):
    monkeypatch.setattr(get_settings(), "asset_sync_backoff_jitter_ratio", 0.1)
    source = _source(failures=3, last_minutes_ago=0)
    source.id = "src-jitter"
    first = next_attempt_at(source)
    # 读接口会反复计算，同一来源同一失败次数必须得到同一时间
    assert first == next_attempt_at(source)
    delay = (first - source.last_attempt_at).total_seconds() / 60
    assert 108 <= delay <= 132


async def test_alert_threshold_defaults_to_two_and_can_override(
    client, tokens, monkeypatch
):
    created = await client.post(
        "/api/v1/assets/sources",
        json={
            "name": "阈值退避库",
            "kind": "sqlite",
            "config": {
                "dsn_env": "IDCA_TEST_BACKOFF_DSN",
                "max_tables": 5,
                "sync_interval_minutes": 30,
            },
        },
        headers=auth_header(tokens["admin"]),
    )
    assert created.status_code == 201, created.text
    source_id = created.json()["data"]["id"]
    monkeypatch.delenv("IDCA_TEST_BACKOFF_DSN", raising=False)

    def alerts(**params):
        return client.get(
            "/api/v1/assets/sync-alerts",
            params=params,
            headers=auth_header(tokens["admin"]),
        )

    first = await client.post(
        f"/api/v1/assets/sources/{source_id}/sync", headers=auth_header(tokens["admin"])
    )
    assert first.status_code >= 400, first.text

    # 默认阈值 2：单次失败只上卡片徽标，不进告警清单
    default_page = await alerts()
    assert default_page.status_code == 200, default_page.text
    assert all(item["source_id"] != source_id for item in default_page.json()["data"])
    explicit = await alerts(min_failures=1)
    assert any(item["source_id"] == source_id for item in explicit.json()["data"])

    second = await client.post(
        f"/api/v1/assets/sources/{source_id}/sync", headers=auth_header(tokens["admin"])
    )
    assert second.status_code >= 400, second.text

    page = await alerts()
    items = {item["source_id"]: item for item in page.json()["data"]}
    assert items[source_id]["consecutive_failures"] == 2
    assert items[source_id]["next_attempt_at"] is not None

    detail = await client.get(
        f"/api/v1/assets/sources/{source_id}", headers=auth_header(tokens["admin"])
    )
    source = detail.json()["data"]["source"]
    assert source["consecutive_failures"] == 2
    assert source["next_attempt_at"] is not None
