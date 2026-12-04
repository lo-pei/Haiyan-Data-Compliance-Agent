"""多副本巡检错峰：偏移计算、配置校验与 worker 首轮延迟。"""

import asyncio

import pytest
from pydantic import ValidationError

from idca.platform.config import Settings, get_settings
from idca.platform.pacing import instance_start_offset


def test_instance_start_offset_single_instance_is_zero():
    assert instance_start_offset(3600.0, 0, 1) == 0
    # 单副本时序号无意义，同样不延迟
    assert instance_start_offset(3600.0, 3, 1) == 0


def test_instance_start_offset_spreads_evenly_and_wraps():
    assert instance_start_offset(60.0, 0, 3) == 0
    assert instance_start_offset(60.0, 1, 3) == pytest.approx(20.0)
    assert instance_start_offset(60.0, 2, 3) == pytest.approx(40.0)
    # 序号越界按取模处理，避免配置失误让巡检停摆
    assert instance_start_offset(60.0, 4, 3) == pytest.approx(20.0)


def test_settings_validate_watch_instance_pair():
    settings = Settings(_env_file=None)
    assert settings.watch_instance_index == 0
    assert settings.watch_instance_count == 1
    ok = Settings(_env_file=None, watch_instance_index=2, watch_instance_count=3)
    assert ok.watch_instance_index == 2
    with pytest.raises(ValidationError):
        Settings(_env_file=None, watch_instance_index=1, watch_instance_count=1)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, watch_instance_count=0)


async def test_law_watch_worker_staggers_first_run(monkeypatch):
    from idca.domains.law import watch as watch_module

    settings = get_settings()
    monkeypatch.setattr(settings, "law_watch_interval_minutes", 1)
    monkeypatch.setattr(settings, "watch_instance_index", 1)
    monkeypatch.setattr(settings, "watch_instance_count", 2)

    calls: list[int] = []

    async def fake_run_due_sources() -> dict[str, int]:
        calls.append(1)
        return {"checked": 0, "changed": 0, "failed": 0, "drafted": 0}

    monkeypatch.setattr(watch_module, "run_due_sources", fake_run_due_sources)

    worker = watch_module.LawWatchWorker()
    await worker.start()
    try:
        await asyncio.sleep(0.1)
        # 周期 60 秒、两副本时偏移 30 秒：任务应在运行，但首轮巡检尚未执行
        assert worker._task is not None and not worker._task.done()
        assert calls == []
    finally:
        await worker.stop()
    assert calls == []


async def test_law_watch_worker_runs_immediately_for_single_instance(monkeypatch):
    from idca.domains.law import watch as watch_module

    settings = get_settings()
    monkeypatch.setattr(settings, "law_watch_interval_minutes", 1)
    monkeypatch.setattr(settings, "watch_instance_index", 0)
    monkeypatch.setattr(settings, "watch_instance_count", 1)

    ran = asyncio.Event()

    async def fake_run_due_sources() -> dict[str, int]:
        ran.set()
        return {"checked": 0, "changed": 0, "failed": 0, "drafted": 0}

    monkeypatch.setattr(watch_module, "run_due_sources", fake_run_due_sources)

    worker = watch_module.LawWatchWorker()
    await worker.start()
    try:
        await asyncio.wait_for(ran.wait(), timeout=2.0)
    finally:
        await worker.stop()