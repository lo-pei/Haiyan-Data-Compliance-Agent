"""local_store 扫描签名缓存 / 写操作失效 / phrase 预计算字段回归测试。

覆盖：
- 缓存命中返回相同内容与浅拷贝列表（调用方可排序 / 增删元素而不污染缓存）；
- 新增 / 修改 / 删除 / 改名 / 移动 / 目录或根目录删除重建后签名失效；同大小外部修改靠 mtime
  变化识别；数量 / 大小上限与被跳过候选的签名语义；
- 签名边界（空库、非目录、hash、忽略项、深度限制）、缓存 key（resolve + base_id）与 LRU 上限；
- 写函数（_write_local_note / _atomic_write_text / _remove_note_file / _remove_old_note_path）
  的主动失效，包括「同 mtime + 同 size」重写且签名本身未变化的情形；
- 走 HTTP API 的更新 / 导入 / 删除后缓存不旧、phrase 检索结果即时刷新；
- `_phrase_*` 预计算字段与 `_phrase_compact` 一致，`_phrase_match_type` 在同义简称、多 token、
  大小写 / 空白、空查询、title→tag→body 优先级下与旧逻辑（现场压缩的参考实现）一致。
- 二阶段：`_ScanCacheEntry` 懒缓存 sorted notes / link_targets / summaries_by_id；`list_notes`
  命中缓存摘要（第二次不重算 `_summary` / `_link_targets`）、folder / tag 过滤与旧路径逐字段
  一致；更新 / 外部改写 / 删除 / `clear_scan_cache()` 后摘要刷新；并发构建不重复、不半成品；
  `get_note_detail` 复用条目缓存并保持 backlinks 等字段不变。
- 三阶段：公开法规分库（目录名以「法条查询 · 」开头）的持久化只读缓存（JSON，临时
  `IDCA_STORAGE_ROOT`）：落盘 → 清内存 → 从盘加载与 fresh-scan 逐字段一致且不重扫、不重算
  摘要；签名变化 / 损坏 / 错 schema / 错归属 / 越界 rel_path 回退 fresh；写操作与
  `clear_scan_cache()` 删除磁盘条目并推进代次（残留旧文件也不命中）；非法规分库不读不写；
  LRU 淘汰后可从盘命中；并发落盘只写一次；容量清理不越界；写入失败仅告警、有限重试。

全部使用临时目录，不读写真实知识库。
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import threading
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
import pytest_asyncio
from conftest import auth_header
from sqlalchemy import delete

from idca.domains.knowledge import local_store
from idca.platform.config import get_settings
from idca.platform.db import get_session_factory, init_db
from idca.platform.models import (
    KnowledgeBase,
    KnowledgeChunk,
    KnowledgeLocalBase,
    KnowledgeNote,
    KnowledgeNoteRevision,
    KnowledgeQaRecord,
)

WS = "/api/v1/knowledge/workspace"
BASE_ID = "base-cache-test"


# ---------------------------------------------------------------------------
# fixtures / helpers
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _isolate_scan_cache():
    local_store.clear_scan_cache()
    yield
    local_store.clear_scan_cache()


def _make_base(tmp_path: Path, name: str = "缓存库") -> tuple[Path, Path]:
    account_dir = tmp_path / "account"
    base_dir = account_dir / name
    base_dir.mkdir(parents=True, exist_ok=True)
    return account_dir, base_dir


def _write_md(
    path: Path,
    body: str,
    *,
    title: str | None = None,
    tags: tuple[str, ...] = (),
    aliases: tuple[str, ...] = (),
) -> Path:
    """直接写 Markdown（绕过 local_store，模拟外部编辑 / 测试预置数据）。"""

    path.parent.mkdir(parents=True, exist_ok=True)
    fields: list[str] = []
    if title is not None:
        fields.append(f"title: {title}")
    if tags:
        fields.append("tags:")
        fields.extend(f"- {tag}" for tag in tags)
    if aliases:
        fields.append("aliases:")
        fields.extend(f"- {alias}" for alias in aliases)
    text = body
    if fields:
        text = "---\n" + "\n".join(fields) + "\n---\n\n" + body
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def _scan(base_dir: Path, base_id: str = BASE_ID) -> list:
    return local_store.scan_base(base_dir, base_id=base_id)


def _by_rel(notes) -> dict:
    return {note.rel_path: note for note in notes}


def _ids(notes) -> list[str]:
    return [note.id for note in notes]


def _snapshot(notes) -> list[tuple]:
    return [
        (
            note.id,
            note.base_id,
            note.title,
            note.folder,
            note.content,
            tuple(note.tags),
            tuple(note.aliases),
            note.rel_path,
        )
        for note in notes
    ]


def _counting_fresh_scan(monkeypatch) -> list[tuple[Path, str]]:
    """包装 `_scan_base_fresh` 记录真实重扫次数（命中缓存时不应再调用）。"""

    calls: list[tuple[Path, str]] = []
    real = local_store._scan_base_fresh

    def _counted(base_dir: Path, *, base_id: str) -> list:
        calls.append((base_dir, base_id))
        return real(base_dir, base_id=base_id)

    monkeypatch.setattr(local_store, "_scan_base_fresh", _counted)
    return calls


# ---------------------------------------------------------------------------
# 1. 签名缓存命中 / 副本隔离 / 忽略项
# ---------------------------------------------------------------------------


def test_scan_cache_hit_returns_equal_shallow_copy_without_rescan(tmp_path, monkeypatch):
    _, base_dir = _make_base(tmp_path)
    _write_md(base_dir / "根笔记.md", "根正文")
    _write_md(
        base_dir / "制度" / "子笔记.markdown",
        "子正文",
        tags=("合规",),
        aliases=("子别名",),
    )
    _write_md(base_dir / ".隐藏.md", "隐藏正文")
    _write_md(base_dir / ".隐藏目录" / "x.md", "隐藏目录正文")
    _write_md(base_dir / "node_modules" / "x.md", "依赖正文")
    _write_md(base_dir / "说明.txt", "非笔记")
    calls = _counting_fresh_scan(monkeypatch)

    first = _scan(base_dir)
    assert len(calls) == 1
    assert {note.rel_path for note in first} == {"根笔记.md", "制度/子笔记.markdown"}
    key = local_store._scan_cache_key(base_dir, BASE_ID)
    assert key == (str(base_dir.resolve()), BASE_ID)
    assert list(local_store._SCAN_CACHE) == [key]

    second = _scan(base_dir)
    assert len(calls) == 1  # 命中缓存：没有再次 fresh-scan
    assert second is not first
    assert _snapshot(second) == _snapshot(first)
    assert local_store._SCAN_CACHE[key].notes == tuple(first)

    # 调用方排序 / 删除 / 追加返回列表，不得污染缓存
    second.sort(key=lambda note: note.rel_path, reverse=True)
    second.pop()
    second.append(None)  # type: ignore[arg-type]
    assert len(second) == 2
    third = _scan(base_dir)
    assert len(calls) == 1
    assert _snapshot(third) == _snapshot(first)
    # 顺序保持原 fresh-scan 的遍历顺序（目录「制度」排在「根笔记」前）
    assert [note.rel_path for note in third] == ["制度/子笔记.markdown", "根笔记.md"]


def test_public_scan_matches_fresh_scan_exactly(tmp_path):
    _, base_dir = _make_base(tmp_path)
    _write_md(
        base_dir / "制度" / "第一篇.md",
        "第一篇正文",
        tags=("合规", "中国"),
        aliases=("甲", "乙"),
    )
    _write_md(base_dir / "第二篇.markdown", "第二篇正文", title="第二篇标题")
    _write_md(base_dir / "无前言.md", "没有 frontmatter，[[第一篇]] 链接")
    fresh = local_store._scan_base_fresh(base_dir, base_id=BASE_ID)

    first = _scan(base_dir)
    second = _scan(base_dir)
    assert first == fresh
    assert second == fresh
    assert [note.rel_path for note in second] == [note.rel_path for note in fresh]


# ---------------------------------------------------------------------------
# 2. 外部文件变化 → 签名失效（新增 / 修改 / 删除 / 改名 / 移动 / 目录重建）
# ---------------------------------------------------------------------------


def test_scan_cache_refreshes_on_add_modify_delete_rename_move(tmp_path):
    _, base_dir = _make_base(tmp_path)
    _write_md(base_dir / "alpha.md", "alpha")
    _write_md(base_dir / "dir" / "bravo.md", "bravo")
    notes = _scan(base_dir)
    assert set(_by_rel(notes)) == {"alpha.md", "dir/bravo.md"}
    alpha_id = _by_rel(notes)["alpha.md"].id

    # 新增
    _write_md(base_dir / "charlie.md", "charlie")
    notes = _scan(base_dir)
    assert set(_by_rel(notes)) == {"alpha.md", "dir/bravo.md", "charlie.md"}
    assert _by_rel(notes)["charlie.md"].title == "charlie"

    # 修改（正文长度变化）
    _write_md(base_dir / "alpha.md", "alpha 已更新为更长的正文")
    notes = _scan(base_dir)
    assert _by_rel(notes)["alpha.md"].content == "alpha 已更新为更长的正文"

    # 删除
    (base_dir / "charlie.md").unlink()
    notes = _scan(base_dir)
    assert set(_by_rel(notes)) == {"alpha.md", "dir/bravo.md"}

    # 改名（相对路径变化 → note id 变化）
    os.replace(base_dir / "alpha.md", base_dir / "alpha-renamed.md")
    notes = _scan(base_dir)
    assert set(_by_rel(notes)) == {"alpha-renamed.md", "dir/bravo.md"}
    assert _by_rel(notes)["alpha-renamed.md"].id != alpha_id

    # 移动（目录变化）
    (base_dir / "dir" / "sub").mkdir()
    os.replace(base_dir / "dir" / "bravo.md", base_dir / "dir" / "sub" / "bravo.md")
    notes = _scan(base_dir)
    assert set(_by_rel(notes)) == {"alpha-renamed.md", "dir/sub/bravo.md"}
    moved = _by_rel(notes)["dir/sub/bravo.md"]
    assert moved.folder == "dir/sub"
    assert moved.content == "bravo"


def test_scan_cache_refreshes_on_directory_and_root_delete_recreate(tmp_path):
    _, base_dir = _make_base(tmp_path)
    _write_md(base_dir / "子目录" / "笔记.md", "目录笔记正文")
    assert len(_scan(base_dir)) == 1

    shutil.rmtree(base_dir / "子目录")
    assert _scan(base_dir) == []

    _write_md(base_dir / "子目录" / "笔记.md", "目录笔记正文")
    assert [note.rel_path for note in _scan(base_dir)] == ["子目录/笔记.md"]

    # 根目录整体删除再重建（根存在性 + 根 mtime_ns 进入签名）
    shutil.rmtree(base_dir)
    assert _scan(base_dir) == []
    _write_md(base_dir / "子目录" / "笔记.md", "目录笔记正文")
    notes = _scan(base_dir)
    assert [note.rel_path for note in notes] == ["子目录/笔记.md"]
    assert notes[0].content == "目录笔记正文"


def test_external_same_size_edit_detected_by_mtime(tmp_path):
    _, base_dir = _make_base(tmp_path)
    path = _write_md(base_dir / "same.md", "AAAA")
    notes = _scan(base_dir)
    assert notes[0].content == "AAAA"
    sig_before = local_store._scan_signature(base_dir)
    stat_before = path.stat()

    path.write_text("BBBB", encoding="utf-8", newline="\n")
    assert path.stat().st_size == stat_before.st_size  # 仅大小不足以识别
    # 不依赖文件系统时间戳粒度：显式把 mtime 推后，避免同 tick 偶然相同
    current = path.stat()
    os.utime(path, ns=(current.st_atime_ns, stat_before.st_mtime_ns + 5_000_000))
    assert path.stat().st_mtime_ns != stat_before.st_mtime_ns
    assert local_store._scan_signature(base_dir) != sig_before

    notes = _scan(base_dir)
    assert notes[0].content == "BBBB"


# ---------------------------------------------------------------------------
# 3. 签名边界 / 过滤规则 / 上限语义
# ---------------------------------------------------------------------------


def test_scan_signature_boundaries_empty_hash_non_dir_and_filters(tmp_path):
    missing = tmp_path / "missing"
    not_a_dir = tmp_path / "not-a-dir.md"
    not_a_dir.write_text("x", encoding="utf-8")
    assert local_store._scan_signature(missing) == (False, 0, ())
    assert local_store._scan_signature(not_a_dir) == (False, 0, ())
    empty = tmp_path / "empty"
    empty.mkdir()
    empty_sig = local_store._scan_signature(empty)
    assert empty_sig == (True, empty.stat().st_mtime_ns, ())
    assert hash(empty_sig) == hash(empty_sig)
    assert {empty_sig: "ok"}[empty_sig] == "ok"
    assert _scan(empty) == []
    assert _scan(missing) == []

    _, base_dir = _make_base(tmp_path)
    _write_md(base_dir / "keep.md", "keep")
    _write_md(base_dir / "also.markdown", "also")
    _write_md(base_dir / "upper.MD", "upper")
    _write_md(base_dir / ".hidden.md", "hidden")
    _write_md(base_dir / ".hidden" / "x.md", "hidden dir")
    _write_md(base_dir / "node_modules" / "x.md", "ignored")
    _write_md(base_dir / "note.txt", "ignored")
    linked = False
    try:
        (base_dir / "link.md").symlink_to(base_dir / "keep.md")
        linked = True
    except (OSError, NotImplementedError):
        pass

    signature = local_store._scan_signature(base_dir)
    assert signature[0] is True
    assert signature[1] == base_dir.stat().st_mtime_ns
    assert [entry[0] for entry in signature[2]] == ["also.markdown", "keep.md", "upper.MD"]
    scanned = {note.rel_path for note in _scan(base_dir)}
    assert {entry[0] for entry in signature[2]} == scanned
    for rel_path, mtime_ns, size in signature[2]:
        stat_result = (base_dir / rel_path).stat()
        assert mtime_ns == stat_result.st_mtime_ns
        assert size == stat_result.st_size
    if linked:
        assert "link.md" not in scanned


def test_signature_and_scan_share_depth_limit(tmp_path):
    _, base_dir = _make_base(tmp_path)
    current = base_dir
    expected: set[str] = set()
    for depth in range(10):
        rel_prefix = "".join(f"d{index + 1}/" for index in range(depth))
        rel_path = f"{rel_prefix}level{depth}.md"
        _write_md(current / f"level{depth}.md", f"level {depth}")
        if depth <= local_store.MAX_SCAN_DEPTH:
            expected.add(rel_path)
        current = current / f"d{depth + 1}"
        current.mkdir()

    signature = local_store._scan_signature(base_dir)
    rels = {entry[0] for entry in signature[2]}
    notes = _scan(base_dir)
    assert rels == expected
    assert {note.rel_path for note in notes} == expected
    deepest = "".join(f"d{index + 1}/" for index in range(9)) + "level9.md"
    assert deepest not in rels


def test_scan_limits_and_skipped_candidates_preserved_with_cache(tmp_path, monkeypatch):
    _, base_dir = _make_base(tmp_path)
    for name in ("a", "b", "c"):
        _write_md(base_dir / f"{name}.md", f"{name} 正文")
    huge = base_dir / "zz-huge.md"
    huge.write_bytes(b"x" * (local_store.MAX_NOTE_FILE_BYTES + 1))

    monkeypatch.setattr(local_store, "MAX_SCAN_NOTES", 2)
    fresh = local_store._scan_base_fresh(base_dir, base_id=BASE_ID)
    cached = _scan(base_dir)
    assert _ids(cached) == _ids(fresh) == [
        local_store.note_id_for(BASE_ID, "a"),
        local_store.note_id_for(BASE_ID, "b"),
    ]
    assert [note.rel_path for note in cached] == ["a.md", "b.md"]
    assert "zz-huge.md" not in {note.rel_path for note in cached}
    # 签名覆盖被数量 / 大小上限跳过的候选（c.md / zz-huge.md）
    entries = local_store._scan_signature(base_dir)[2]
    assert {entry[0] for entry in entries} == {"a.md", "b.md", "c.md", "zz-huge.md"}

    # 再次扫描（命中缓存）仍保持原来的截断语义
    assert _ids(_scan(base_dir)) == _ids(cached)

    # 被上限跳过的候选变化 → 签名失效并重扫，但截断结果仍与原实现一致
    sig_before = local_store._scan_signature(base_dir)
    _write_md(base_dir / "c.md", "c 正文变更后更长")
    assert local_store._scan_signature(base_dir) != sig_before
    assert _ids(_scan(base_dir)) == _ids(cached)


def test_scan_falls_back_to_fresh_scan_when_signature_unavailable(tmp_path, monkeypatch):
    _, base_dir = _make_base(tmp_path)
    _write_md(base_dir / "a.md", "a")
    _write_md(base_dir / "b.md", "b")
    calls = _counting_fresh_scan(monkeypatch)

    def _unavailable(_base_dir: Path):
        raise local_store._ScanSignatureUnavailable

    monkeypatch.setattr(local_store, "_scan_signature", _unavailable)
    notes = _scan(base_dir)
    assert [note.rel_path for note in notes] == ["a.md", "b.md"]
    assert len(calls) == 1
    assert len(local_store._SCAN_CACHE) == 0
    # 签名不可用时不缓存：每次退回 fresh-scan，结果仍完整
    assert [note.rel_path for note in _scan(base_dir)] == ["a.md", "b.md"]
    assert len(calls) == 2


def test_concurrent_miss_scans_return_complete_results(tmp_path):
    _, base_dir = _make_base(tmp_path)
    for index in range(24):
        _write_md(base_dir / f"n{index:02d}.md", f"body {index}")
    expected = [f"n{index:02d}.md" for index in range(24)]
    barrier = threading.Barrier(4)
    results: list[list] = []
    errors: list[BaseException] = []

    def _worker() -> None:
        try:
            barrier.wait(timeout=10)
            results.append(_scan(base_dir))
        except BaseException as exc:  # pragma: no cover - 仅在并发路径异常时触发
            errors.append(exc)

    threads = [threading.Thread(target=_worker) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert errors == []
    assert len(results) == 4
    for notes in results:
        assert [note.rel_path for note in notes] == expected
    assert len(local_store._SCAN_CACHE) == 1
    assert [note.rel_path for note in _scan(base_dir)] == expected


# ---------------------------------------------------------------------------
# 4. 缓存 key（resolve + base_id）与 LRU 上限
# ---------------------------------------------------------------------------


def test_cache_key_resolves_path_separates_base_id_and_lru_evicts_oldest(tmp_path, monkeypatch):
    dirs = []
    for name in ("one", "two", "three"):
        base = tmp_path / "account" / name
        base.mkdir(parents=True)
        _write_md(base / "n.md", name)
        dirs.append(base)
    (dirs[0] / "sub").mkdir()

    monkeypatch.setattr(local_store, "_SCAN_CACHE_MAX_ENTRIES", 2)
    local_store.clear_scan_cache()
    assert [note.content for note in _scan(dirs[0], "base-one")] == ["one"]
    # 未规范化的同一路径解析后同 key → 命中，不新增条目
    assert [note.content for note in _scan(dirs[0] / "sub" / "..", "base-one")] == ["one"]
    assert len(local_store._SCAN_CACHE) == 1
    # 同一目录不同 base_id → 不同条目，note id 带各自 base_id
    two_notes = _scan(dirs[0], "base-two")
    assert len(local_store._SCAN_CACHE) == 2
    assert [note.base_id for note in two_notes] == ["base-two"]
    assert two_notes[0].id != _scan(dirs[0], "base-one")[0].id

    # 访问 one 使其成为最近使用；再插入 three 淘汰最久未使用的 two
    _scan(dirs[0], "base-one")
    _scan(dirs[2], "base-three")
    keys = list(local_store._SCAN_CACHE)
    assert len(keys) == 2
    assert local_store._scan_cache_key(dirs[0], "base-one") in keys
    assert local_store._scan_cache_key(dirs[2], "base-three") in keys
    assert local_store._scan_cache_key(dirs[0], "base-two") not in keys
    # 被淘汰的 key 重新扫描仍得到正确结果
    assert [note.content for note in _scan(dirs[0], "base-two")] == ["one"]
    assert len(local_store._SCAN_CACHE) == 2


# ---------------------------------------------------------------------------
# 5. 写操作主动失效（含同 mtime / 同 size 重写）
# ---------------------------------------------------------------------------


def test_write_local_note_invalidates_even_when_signature_is_unchanged(tmp_path):
    account_dir, base_dir = _make_base(tmp_path)
    rel_path = "子目录/笔记.md"
    local_store._write_local_note(
        account_dir, base_dir, rel_path, title="笔记", content="AAAA"
    )
    path = base_dir / "子目录" / "笔记.md"
    notes = _scan(base_dir)
    assert notes[0].content == "AAAA"
    assert notes[0]._phrase_content == local_store._phrase_compact("AAAA")
    sig_before = local_store._scan_signature(base_dir)
    old_mtime_ns = path.stat().st_mtime_ns
    generation_before = local_store._SCAN_CACHE_GENERATION

    # 同大小、写后把 mtime 恢复成旧值：签名与写前完全一致，只能靠主动失效
    local_store._write_local_note(
        account_dir, base_dir, rel_path, title="笔记", content="BBBB"
    )
    os.utime(path, ns=(old_mtime_ns, old_mtime_ns))
    assert path.stat().st_size == 4
    assert local_store._scan_signature(base_dir) == sig_before
    assert local_store._SCAN_CACHE_GENERATION > generation_before
    assert len(local_store._SCAN_CACHE) == 0

    notes = _scan(base_dir)
    assert notes[0].content == "BBBB"
    assert notes[0]._phrase_content == local_store._phrase_compact("BBBB")
    assert "AAAA" not in notes[0].content


def test_atomic_write_and_remove_helpers_invalidate_cache(tmp_path):
    account_dir, base_dir = _make_base(tmp_path)
    _write_md(base_dir / "a.md", "one")
    _write_md(base_dir / "gone.md", "bye")
    _write_md(base_dir / "old.md", "old")
    _write_md(base_dir / "folder" / "nested.md", "nested")
    assert len(_scan(base_dir)) == 4

    # _atomic_write_text：直接原子替换正文（不是通过 _write_local_note）
    a_path = base_dir / "a.md"
    old_mtime_ns = a_path.stat().st_mtime_ns
    local_store._atomic_write_text(a_path, "two")
    assert len(local_store._SCAN_CACHE) == 0
    os.utime(a_path, ns=(old_mtime_ns, old_mtime_ns))
    assert _by_rel(_scan(base_dir))["a.md"].content == "two"

    # _remove_note_file：删除文件并清理空目录
    local_store._remove_note_file(account_dir, base_dir, "gone.md")
    assert len(local_store._SCAN_CACHE) == 0
    assert "gone.md" not in _by_rel(_scan(base_dir))

    # _remove_note_file：删除后空目录被清理，签名 / 结果同步刷新
    local_store._remove_note_file(account_dir, base_dir, "folder/nested.md")
    assert len(local_store._SCAN_CACHE) == 0
    assert not (base_dir / "folder").exists()
    assert set(_by_rel(_scan(base_dir))) == {"a.md", "old.md"}

    # _remove_old_note_path：改名 / 移动后的旧路径清理
    local_store._remove_old_note_path(account_dir, base_dir, "old.md", "new-name.md")
    assert len(local_store._SCAN_CACHE) == 0
    assert set(_by_rel(_scan(base_dir))) == {"a.md"}


# ---------------------------------------------------------------------------
# 6. phrase 预计算字段 / 匹配语义
# ---------------------------------------------------------------------------


def _legacy_phrase_match_type(note, tokens: list[str]) -> str:
    """旧实现的逐字参考版本（每次现场 `_phrase_compact`），用于等价性对照。"""

    if not tokens:
        return ""
    title = local_store._phrase_compact(note.title)
    if all(token in title for token in tokens):
        return "title"
    tags = local_store._phrase_compact(" ".join([*note.tags, *note.aliases]))
    if all(token in tags for token in tokens):
        return "tag"
    folder = local_store._phrase_compact(note.folder)
    content = local_store._phrase_compact(note.content)
    if all(token in folder or token in content for token in tokens):
        return "body"
    return ""


_PHRASE_FILES = (
    {
        "rel": "美国/加州隐私.md",
        "body": "第一条 本法适用于加利福尼亚州居民。",
        "tags": ("隐私", "美国"),
        "aliases": ("CCPA",),
    },
    {
        "rel": "美国/加利福尼亚州消费者隐私法.md",
        "body": "本法保护消费者。",
        "tags": ("隐私",),
    },
    {
        "rel": "中国/全国人民代表大会常务委员会关于修改法律的决定.md",
        "body": "第一条 为了维护国家安全，制定本决定。",
    },
    {
        "rel": "中国/全国人大常委会公报.md",
        "body": "公报正文。",
        "tags": ("公报",),
    },
    {
        "rel": "指引/数据合规指引.md",
        "body": "依据《中华人民共和国网络安全法》制定。",
        "tags": ("合规", "数据"),
        "aliases": ("网络安全法指引", "全人常指引"),
    },
    {
        "rel": "欧盟/GDPR实施指南.md",
        "body": "Regulation (EU) 2016/679 applies.",
        "tags": ("EU", "数据保护"),
        "aliases": ("General Data Protection Regulation",),
    },
    {
        "rel": "欧盟/AI法案.md",
        "body": "Act on Artificial Intelligence.",
        "tags": ("AI", "欧盟"),
    },
    {
        "rel": "美国/加州刑法.md",
        "body": "刑法正文，不涉及隐私。",
        "tags": ("刑法",),
    },
    {
        "rel": "优先级/标题命中.md",
        "body": "正文也含加州与隐私。",
        "title": "加州隐私法",
        "tags": ("加州", "隐私"),
        "aliases": ("隐私",),
    },
    {
        "rel": "优先级/标签命中.md",
        "body": "加州与隐私都在正文里。",
        "title": "无关标题甲",
        "tags": ("加州",),
        "aliases": ("隐私",),
    },
    {
        "rel": "优先级/正文命中.md",
        "body": "关于加州隐私法的规定。",
        "title": "无关标题乙",
        "tags": ("其它",),
    },
    {
        "rel": "优先级/空检索.md",
        "body": "空查询不应命中任何笔记。",
    },
)

_PHRASE_QUERIES = (
    "",
    "   ",
    "加州",
    "加利福尼亚州",
    "伊利诺伊州",
    "纽约州",
    "全人常",
    "全国人大常委会",
    "全国人民代表大会常务委员会",
    "全国人大 决定",
    "全人常 修改",
    "全人常 不存在",
    "隐私 加州",
    "加州 隐私",
    "加州 保护",
    "网络安全法",
    "网络安全法 制定",
    "CCPA",
    "ccpa",
    " GDPR ",
    "gdpr",
    "EU 数据保护",
    "EU 2016/679",
    "EU AI Act",
    "AI act",
    "ai  act",
    "2016/679",
    "消费者 隐私",
    "加州\u3000隐私",
    "刑法 加州",
    "数据 合规",
)


def test_phrase_precomputed_fields_match_compact_and_legacy_reference(tmp_path):
    _, base_dir = _make_base(tmp_path)
    for spec in _PHRASE_FILES:
        _write_md(
            base_dir / spec["rel"],
            spec["body"],
            title=spec.get("title"),
            tags=spec.get("tags", ()),
            aliases=spec.get("aliases", ()),
        )
    notes = _scan(base_dir)
    assert len(notes) == len(_PHRASE_FILES)

    # 预计算字段与直接 _phrase_compact 完全相同
    for note in notes:
        assert note._phrase_title == local_store._phrase_compact(note.title)
        assert note._phrase_tags == local_store._phrase_compact(
            " ".join([*note.tags, *note.aliases])
        )
        assert note._phrase_folder == local_store._phrase_compact(note.folder)
        assert note._phrase_content == local_store._phrase_compact(note.content)

    # 预计算路径 / 无字段回退（SimpleNamespace + 手工 LocalNote 默认字段）与旧逻辑一致
    for note in notes:
        legacy_note = SimpleNamespace(
            title=note.title,
            folder=note.folder,
            tags=list(note.tags),
            aliases=list(note.aliases),
            content=note.content,
        )
        default_note = local_store.LocalNote(
            id=note.id,
            base_id=note.base_id,
            title=note.title,
            folder=note.folder,
            content=note.content,
            tags=list(note.tags),
            aliases=list(note.aliases),
            extra_frontmatter=note.extra_frontmatter,
            rel_path=note.rel_path,
            path=note.path,
            created_at=note.created_at,
            updated_at=note.updated_at,
        )
        assert default_note._phrase_title is None
        assert default_note._phrase_content is None
        for query in _PHRASE_QUERIES:
            tokens = local_store._phrase_query_tokens(query)
            expected = _legacy_phrase_match_type(note, tokens)
            assert local_store._phrase_match_type(note, tokens) == expected, (
                note.rel_path,
                query,
                tokens,
            )
            assert local_store._phrase_match_type(legacy_note, tokens) == expected, (
                note.rel_path,
                query,
                tokens,
            )
            assert local_store._phrase_match_type(default_note, tokens) == expected, (
                note.rel_path,
                query,
                tokens,
            )


def test_phrase_match_priority_synonyms_case_whitespace_and_empty_query(tmp_path):
    _, base_dir = _make_base(tmp_path)
    specs = [
        # title 同时命中 title / tags / body → title
        ("优先级/标题优先.md", "正文也含加州与隐私。", "加州隐私法", ("加州", "隐私"), ("隐私",)),
        # title 不含，tags + aliases 命中（body 也命中）→ tag
        ("优先级/标签优先.md", "加州与隐私都在正文里。", "无关标题甲", ("加州",), ("隐私",)),
        # 只有正文命中 → body
        ("优先级/正文命中.md", "关于加州隐私法的规定。", "无关标题乙", ("其它",), ()),
        # 全称标题 / 简称查询
        (
            "优先级/全称标题.md",
            "第一条。",
            "全国人民代表大会常务委员会关于修改法律的决定",
            (),
            (),
        ),
        # 简称标题 / 全称查询
        ("优先级/简称标题.md", "第一条。", "加州隐私法", (), ()),
        # 大小写与英文多 token
        ("优先级/英文.md", "Regulation applies to data.", "GDPR实施指南", ("EU",), ()),
        ("优先级/英文多词.md", "无关正文。", "EU AI Act 解读", ("AI",), ()),
        (
            "优先级/英文正文.md",
            "Regulation (EU) 2016/679 on data protection.",
            "无关标题丙",
            ("数据",),
            (),
        ),
    ]
    for rel, body, title, tags, aliases in specs:
        _write_md(base_dir / rel, body, title=title, tags=tags, aliases=aliases)
    notes = _by_rel(_scan(base_dir))
    assert len(notes) == len(specs)

    def _match(rel: str, query: str) -> str:
        return local_store._phrase_match_type(
            notes[rel], local_store._phrase_query_tokens(query)
        )

    # title → tag → body 优先级
    assert _match("优先级/标题优先.md", "加州") == "title"
    assert _match("优先级/标签优先.md", "加州") == "tag"
    assert _match("优先级/标签优先.md", "隐私") == "tag"
    assert _match("优先级/正文命中.md", "加州") == "body"
    assert _match("优先级/正文命中.md", "加州 隐私") == "body"

    # 同义简称 / 全称互通
    for query in ("全人常", "全国人大常委会", "全国人民代表大会常务委员会", "全人常 决定"):
        assert _match("优先级/全称标题.md", query) == "title"
    assert _match("优先级/简称标题.md", "加州") == "title"
    assert _match("优先级/简称标题.md", "加利福尼亚州") == "title"
    assert _match("优先级/简称标题.md", "加利福尼亚州 隐私") == "title"

    # 多 token 必须全部命中（AND）；不跨字段拼接
    assert _match("优先级/正文命中.md", "加州 隐私") == "body"
    assert _match("优先级/正文命中.md", "加州 不存在") == ""
    assert _match("优先级/正文命中.md", "加州\u3000隐私") == "body"  # 全角空白分词

    # 大小写 / 首尾空白
    assert _match("优先级/英文.md", "gdpr") == "title"
    assert _match("优先级/英文.md", "  GDPR  ") == "title"
    assert _match("优先级/英文.md", "EU gdpr") == ""  # 不同字段不合并 AND
    assert _match("优先级/英文多词.md", "EU AI Act") == "title"
    assert _match("优先级/英文多词.md", "ai  act") == "title"
    assert _match("优先级/英文多词.md", "EU AI 数据") == ""
    assert _match("优先级/英文正文.md", "EU 2016/679 data") == "body"
    assert _match("优先级/英文正文.md", "EU 2016/679 privacy") == ""

    # 空查询 / 纯空白 / 空 token 列表：任何笔记都不命中
    for note in notes.values():
        assert local_store._phrase_match_type(note, []) == ""
        assert local_store._phrase_match_type(note, local_store._phrase_query_tokens("")) == ""
        assert (
            local_store._phrase_match_type(note, local_store._phrase_query_tokens("   ")) == ""
        )


# ---------------------------------------------------------------------------
# 7. API 写路径（更新 / 导入 / 删除）后缓存不旧 + phrase 结果刷新
# ---------------------------------------------------------------------------


async def _reset_knowledge_state() -> None:
    await init_db()
    async with get_session_factory()() as db:
        for model in (
            KnowledgeQaRecord,
            KnowledgeChunk,
            KnowledgeNoteRevision,
            KnowledgeNote,
            KnowledgeBase,
            KnowledgeLocalBase,
        ):
            await db.execute(delete(model))
        await db.commit()


@pytest_asyncio.fixture
async def ws_root(tmp_path, monkeypatch):
    root = tmp_path / "knowledge"
    monkeypatch.setenv("IDCA_KNOWLEDGE_ROOT", str(root))
    get_settings.cache_clear()
    yield root
    get_settings.cache_clear()


@pytest_asyncio.fixture
async def clean_knowledge_state():
    await _reset_knowledge_state()
    yield
    await _reset_knowledge_state()


def _h(token: str) -> dict[str, str]:
    return auth_header(token)


async def _api_create_base(client, token: str, name: str) -> dict:
    response = await client.post(
        f"{WS}/bases",
        json={"name": name, "description": "", "sync_enabled": False},
        headers=_h(token),
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _api_create_note(client, token: str, base_id: str, **fields) -> dict:
    response = await client.post(
        f"{WS}/bases/{base_id}/notes", json=fields, headers=_h(token)
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _api_list_notes(client, token: str, base_id: str, **params) -> dict:
    response = await client.get(
        f"{WS}/bases/{base_id}/notes",
        params=params or None,
        headers=_h(token),
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _api_phrase_search(client, token: str, base_id: str, query: str) -> dict:
    response = await client.get(
        f"{WS}/bases/{base_id}/search",
        params={"q": query, "mode": "phrase", "limit": 30},
        headers=_h(token),
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def test_api_write_paths_refresh_cache_and_phrase_results(
    ws_root, client, tokens, clean_knowledge_state
):
    token = tokens["reviewer"]
    base = await _api_create_base(client, token, name=f"缓存失效-{uuid4().hex[:8]}")
    base_id = base["id"]
    california = await _api_create_note(
        client,
        token,
        base_id,
        title="加利福尼亚州消费者隐私法",
        content="第一条 为了保护消费者隐私，制定本法。",
        tags=["隐私"],
        aliases=["CCPA"],
    )
    guide = await _api_create_note(
        client,
        token,
        base_id,
        title="数据合规实施指引",
        content="本指引依据全国人大常委会决定制定。",
        aliases=["加州合规指引"],
    )
    decision = await _api_create_note(
        client,
        token,
        base_id,
        title="全国人民代表大会常务委员会关于修改法律的决定",
        content="第一条 为了维护国家安全，制定本决定。",
    )

    # 预热缓存：两次列表结果一致且只保留一个缓存条目
    listed = await _api_list_notes(client, token, base_id)
    assert listed["total"] == 3
    assert len(local_store._SCAN_CACHE) == 1
    again = await _api_list_notes(client, token, base_id)
    assert [item["id"] for item in again["items"]] == [
        item["id"] for item in listed["items"]
    ]
    assert len(local_store._SCAN_CACHE) == 1

    # phrase：同义简称（标题 / 别名标签 / 正文）与多 token 走预计算字段
    ca_hits = await _api_phrase_search(client, token, base_id, "加州")
    assert ca_hits["total"] == 2
    assert {item["note_id"]: item["match_type"] for item in ca_hits["items"]} == {
        california["id"]: "title",
        guide["id"]: "tag",
    }
    abbr_hits = await _api_phrase_search(client, token, base_id, "全人常")
    assert {item["note_id"]: item["match_type"] for item in abbr_hits["items"]} == {
        decision["id"]: "title",
        guide["id"]: "body",
    }
    assert abbr_hits["total"] == 2
    multi_hits = await _api_phrase_search(client, token, base_id, "全人常 制定")
    assert {item["note_id"]: item["match_type"] for item in multi_hits["items"]} == {
        guide["id"]: "body"
    }

    # 更新（改标题 → 文件改名 / note id 变化）：写后列表与检索立即反映新内容
    response = await client.put(
        f"{WS}/bases/{base_id}/notes/{guide['id']}",
        json={"title": "数据跨境实施指引"},
        headers=_h(token),
    )
    assert response.status_code == 200, response.text
    renamed = response.json()["data"]
    assert renamed["id"] != guide["id"]
    assert renamed["title"] == "数据跨境实施指引"

    after_update = await _api_list_notes(client, token, base_id)
    assert {item["title"] for item in after_update["items"]} == {
        california["title"],
        "数据跨境实施指引",
        decision["title"],
    }
    renamed_hits = await _api_phrase_search(client, token, base_id, "数据跨境")
    assert {item["note_id"]: item["match_type"] for item in renamed_hits["items"]} == {
        renamed["id"]: "title"
    }
    old_title_hits = await _api_phrase_search(client, token, base_id, "数据合规")
    assert old_title_hits["total"] == 0

    # 导入（含一条同名跳过）：列表 / 检索反映新笔记
    import_resp = await client.post(
        f"{WS}/bases/{base_id}/notes/import",
        json={
            "notes": [
                {
                    "title": "欧盟人工智能法案",
                    "content": "第一条 本法适用于人工智能系统。",
                    "tags": ["欧盟"],
                    "aliases": ["EU AI Act"],
                },
                {"title": "数据跨境实施指引", "content": "批内同名应被跳过。"},
            ],
            "overwrite": False,
        },
        headers=_h(token),
    )
    assert import_resp.status_code == 200, import_resp.text
    imported = import_resp.json()["data"]
    assert imported["created_count"] == 1
    assert imported["skipped_count"] == 1

    after_import = await _api_list_notes(client, token, base_id)
    assert after_import["total"] == 4
    items_by_title = {item["title"]: item for item in after_import["items"]}
    assert "欧盟人工智能法案" in items_by_title
    ai_id = items_by_title["欧盟人工智能法案"]["id"]
    ai_hits = await _api_phrase_search(client, token, base_id, "EU AI Act")
    assert ai_hits["total"] == 1
    assert {item["note_id"]: item["match_type"] for item in ai_hits["items"]} == {
        ai_id: "tag"
    }

    # 删除：列表 / 检索不再返回已删除笔记
    delete_resp = await client.delete(
        f"{WS}/bases/{base_id}/notes/{california['id']}", headers=_h(token)
    )
    assert delete_resp.status_code == 200, delete_resp.text
    after_delete = await _api_list_notes(client, token, base_id)
    assert after_delete["total"] == 3
    assert "加利福尼亚州消费者隐私法" not in {
        item["title"] for item in after_delete["items"]
    }
    ca_after_delete = await _api_phrase_search(client, token, base_id, "加州")
    assert ca_after_delete["total"] == 1
    assert {
        item["note_id"]: item["match_type"] for item in ca_after_delete["items"]
    } == {renamed["id"]: "tag"}


def test_scan_cache_entry_timestamps_are_utc(tmp_path):
    """缓存命中的 note 仍保留原 fresh-scan 的 UTC mtime 语义（透明性补充）。"""

    _, base_dir = _make_base(tmp_path)
    _write_md(base_dir / "时间.md", "正文")
    first = _scan(base_dir)
    second = _scan(base_dir)
    assert first[0].created_at == second[0].created_at
    assert first[0].updated_at == second[0].updated_at
    assert first[0].created_at.tzinfo == UTC
    assert second[0].created_at == datetime.fromtimestamp(
        (base_dir / "时间.md").stat().st_mtime, tz=UTC
    )


# ---------------------------------------------------------------------------
# 8. list_notes / get_note_detail 摘要与链接目标缓存（二阶段）
# ---------------------------------------------------------------------------


def _counting_summary(monkeypatch) -> list[str]:
    """包装 `_summary`，记录每篇被真实构建的 note id；返回调用记录列表。"""

    calls: list[str] = []
    real = local_store._summary

    def _counted(note, link_targets):
        calls.append(note.id)
        return real(note, link_targets)

    monkeypatch.setattr(local_store, "_summary", _counted)
    return calls


def _counting_link_targets(monkeypatch) -> list[int]:
    """包装 `_link_targets`，记录每次构建时的 notes 数量；返回调用记录列表。"""

    calls: list[int] = []
    real = local_store._link_targets

    def _counted(notes):
        calls.append(len(notes))
        return real(notes)

    monkeypatch.setattr(local_store, "_link_targets", _counted)
    return calls


def _norm_item(item: dict) -> dict:
    """把 JSON 响应里的时间字符串转回 datetime，便于与 `model_dump()` 对照。"""

    data = dict(item)
    for key in ("created_at", "updated_at"):
        value = data[key]
        if isinstance(value, str):
            data[key] = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return data


def _entry_for_single_base() -> local_store._ScanCacheEntry:
    assert len(local_store._SCAN_CACHE) == 1
    return next(iter(local_store._SCAN_CACHE.values()))


def _legacy_list_items(entry: local_store._ScanCacheEntry) -> list[dict]:
    """旧 list_notes 路径：`_sorted_notes` + `_link_targets` + 逐篇 `_summary`（dict 对照）。"""

    notes = local_store._sorted_notes(entry.notes)
    link_targets = local_store._link_targets(notes)
    return [local_store._summary(note, link_targets).model_dump() for note in notes]


def test_entry_summary_and_link_cache_match_legacy_and_build_lazily(tmp_path, monkeypatch):
    _, base_dir = _make_base(tmp_path)
    # 遍历顺序与 _sorted_notes 顺序不同：根目录「啊.md」在遍历时排在「制度/」目录之后，
    # 但排序后（folder="" 在前）应最先登记别名「共享别名」（别名先到先得语义）。
    _write_md(
        base_dir / "啊.md",
        "参见 [[共享别名]] 与 [[乙标题]]。",
        title="甲标题",
        aliases=("共享别名",),
    )
    _write_md(
        base_dir / "制度" / "乙.md",
        "参见 [[共享别名]]。",
        title="乙标题",
        aliases=("共享别名", "乙别名"),
    )
    _write_md(
        base_dir / "制度" / "丙.md",
        "| 公布 / 施行 | 2025-10-28 / 2026-01-01 |\n\n正文 [[不存在]]",
        title="丙标题",
        tags=("合规", "跨境"),
    )
    _write_md(
        base_dir / "美国" / "丁.md",
        "略。",
        title="丁标题",
        tags=("隐私",),
        aliases=("CCPA",),
    )

    legacy_sorted = local_store._sorted_notes(_scan(base_dir))
    assert [note.title for note in legacy_sorted] == ["甲标题", "丙标题", "乙标题", "丁标题"]
    real_summary = local_store._summary
    real_link_targets = local_store._link_targets
    legacy_targets = real_link_targets(legacy_sorted)
    jia = next(note for note in legacy_sorted if note.title == "甲标题")
    # 旧路径按排序后 notes 构建 link_targets → 别名「共享别名」归甲标题
    assert legacy_targets["共享别名"] == ("甲标题", jia.id)

    entry = local_store._scan_entry(base_dir, base_id=BASE_ID)
    assert entry.sorted_notes is None
    assert entry.link_targets is None
    assert entry.summaries_by_id == {}
    # 仅 scan_base / _scan_entry 不触发任何派生缓存构建（其他调用方零额外开销）
    _scan(base_dir)
    assert entry.sorted_notes is None
    assert entry.summaries_by_id == {}

    sorted_notes = local_store._entry_sorted_notes(entry)
    assert [note.id for note in sorted_notes] == [note.id for note in legacy_sorted]
    summary_calls = _counting_summary(monkeypatch)
    link_calls = _counting_link_targets(monkeypatch)

    first = local_store._entry_summaries_for(entry, sorted_notes)
    assert len(summary_calls) == 4
    assert link_calls == [4]
    assert len(entry.summaries_by_id) == 4
    # link_targets 与旧路径逐键相等（含别名冲突时的先到先得顺序）
    assert entry.link_targets == legacy_targets
    expected = [
        real_summary(note, legacy_targets).model_dump() for note in legacy_sorted
    ]
    assert [summary.model_dump() for summary in first] == expected

    by_title = {summary.title: summary for summary in first}
    assert by_title["甲标题"].links[0].model_dump() == {
        "title": "甲标题",
        "target_id": jia.id,
    }
    yi = next(note for note in legacy_sorted if note.title == "乙标题")
    assert by_title["甲标题"].links[1].model_dump() == {
        "title": "乙标题",
        "target_id": yi.id,
    }
    assert by_title["丙标题"].publish_date == "2025-10-28"
    assert by_title["丙标题"].effective_date == "2026-01-01"
    assert by_title["丙标题"].links == [
        local_store.WikiLinkRead(title="不存在", target_id=None)
    ]
    assert by_title["丁标题"].tags == ["隐私"]
    assert by_title["丁标题"].aliases == ["CCPA"]
    assert by_title["甲标题"].char_count == len(jia.content)
    assert by_title["甲标题"].excerpt == local_store.make_excerpt(jia.content)

    # 再次请求：不重算 `_summary` / `_link_targets`，返回新列表 + 相同只读摘要实例
    second = local_store._entry_summaries_for(entry, sorted_notes)
    assert len(summary_calls) == 4
    assert link_calls == [4]
    assert second is not first
    assert all(left is right for left, right in zip(second, first, strict=True))
    assert [summary.model_dump() for summary in second] == expected

    # 过滤场景：只构建被选中的笔记，之后逐步补全；不会为未选中的笔记白算摘要
    local_store.clear_scan_cache()
    entry2 = local_store._scan_entry(base_dir, base_id=BASE_ID)
    notes2 = local_store._entry_sorted_notes(entry2)
    summary_calls.clear()
    link_calls.clear()
    only = local_store._entry_summaries_for(entry2, [notes2[1]])
    assert summary_calls == [notes2[1].id]
    assert link_calls == [4]
    assert set(entry2.summaries_by_id) == {notes2[1].id}
    pair = local_store._entry_summaries_for(entry2, [notes2[0], notes2[1]])
    assert summary_calls == [notes2[1].id, notes2[0].id]
    assert len(entry2.summaries_by_id) == 2
    assert pair[1] is only[0]

    # 空选择不构建任何东西；调用方修改返回列表不影响缓存
    summary_calls.clear()
    assert local_store._entry_summaries_for(entry2, []) == []
    assert summary_calls == []
    only.append(None)  # type: ignore[arg-type]
    again = local_store._entry_summaries_for(entry2, [notes2[1]])
    assert len(again) == 1 and again[0] is only[0]


def test_entry_summary_cache_concurrent_build_is_consistent(tmp_path, monkeypatch):
    _, base_dir = _make_base(tmp_path)
    for index in range(12):
        _write_md(
            base_dir / f"n{index:02d}.md",
            f"正文 {index} [[标题{(index + 1) % 12:02d}]]",
            title=f"标题{index:02d}",
            tags=("标签",),
        )
    entry = local_store._scan_entry(base_dir, base_id=BASE_ID)
    notes = local_store._entry_sorted_notes(entry)
    targets = local_store._link_targets(notes)
    expected = [local_store._summary(note, targets).model_dump() for note in notes]
    summary_calls = _counting_summary(monkeypatch)

    barrier = threading.Barrier(4)
    results: list[list] = []
    errors: list[BaseException] = []

    def _worker() -> None:
        try:
            barrier.wait(timeout=10)
            results.append(local_store._entry_summaries_for(entry, notes))
        except BaseException as exc:  # pragma: no cover - 仅在并发路径异常时触发
            errors.append(exc)

    threads = [threading.Thread(target=_worker) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert errors == []
    assert len(results) == 4
    for result in results:
        assert len(result) == len(notes)
        assert [summary.model_dump() for summary in result] == expected
    # 锁内缺失判断 + 写入：每篇只构建一次，所有线程拿到同一完整结果（无半成品）
    assert len(summary_calls) == len(notes)
    assert sorted(summary_calls) == sorted(note.id for note in notes)
    assert len(entry.summaries_by_id) == len(notes)
    for result in results:
        assert all(left is right for left, right in zip(result, results[0], strict=True))


def test_entry_summary_cache_lifetime_follows_scan_entry(tmp_path):
    account_dir, base_dir = _make_base(tmp_path)
    _write_md(base_dir / "笔记.md", "旧正文内容", title="笔记")
    _write_md(base_dir / "目标.md", "目标正文", title="目标")

    def _summaries_for(entry: local_store._ScanCacheEntry) -> dict[str, object]:
        notes = local_store._entry_sorted_notes(entry)
        return {
            summary.id: summary
            for summary in local_store._entry_summaries_for(entry, notes)
        }

    entry1 = local_store._scan_entry(base_dir, base_id=BASE_ID)
    first = _summaries_for(entry1)
    old_summary = next(
        summary for summary in first.values() if summary.title == "笔记"
    )
    assert old_summary.excerpt == "旧正文内容"
    assert entry1.link_targets is not None

    # 外部编辑（大小变化）→ 签名变化 → 新 entry，旧摘要不可复用
    _write_md(base_dir / "笔记.md", "外部改写后的全新正文内容", title="笔记")
    entry2 = local_store._scan_entry(base_dir, base_id=BASE_ID)
    assert entry2 is not entry1
    assert entry2.summaries_by_id == {}
    assert entry2.link_targets is None
    second = _summaries_for(entry2)
    new_summary = next(
        summary for summary in second.values() if summary.title == "笔记"
    )
    assert new_summary.excerpt == "外部改写后的全新正文内容"
    assert old_summary.excerpt == "旧正文内容"  # 旧条目不被新扫描改写
    assert entry1.summaries_by_id  # 旧条目缓存仍在，仅不再被 _SCAN_CACHE 引用

    # 走 _write_local_note 的写操作（主动清缓存）→ 新 entry / 新摘要
    local_store._write_local_note(
        account_dir, base_dir, "笔记.md", title="笔记", content="重写后的正文"
    )
    entry3 = local_store._scan_entry(base_dir, base_id=BASE_ID)
    assert entry3 is not entry2
    assert entry3.summaries_by_id == {}
    third = _summaries_for(entry3)
    assert next(summary for summary in third.values() if summary.title == "笔记").excerpt == (
        "重写后的正文"
    )

    # clear_scan_cache 后即使文件未变也产生新 entry，旧摘要缓存不复用
    local_store.clear_scan_cache()
    entry4 = local_store._scan_entry(base_dir, base_id=BASE_ID)
    assert entry4 is not entry3
    assert entry4.summaries_by_id == {}
    fourth = _summaries_for(entry4)
    assert [s.model_dump() for s in fourth.values()] == [
        s.model_dump() for s in third.values()
    ]
    assert all(
        fourth[key] is not third[key] for key in fourth
    )


async def test_api_list_notes_uses_cached_summaries_filters_and_links(
    ws_root, client, tokens, clean_knowledge_state, monkeypatch
):
    token = tokens["reviewer"]
    base = await _api_create_base(client, token, name=f"摘要缓存-{uuid4().hex[:8]}")
    base_id = base["id"]
    guide = await _api_create_note(
        client,
        token,
        base_id,
        title="数据出境合规指引",
        folder="制度/出境",
        content=(
            "| 公布 / 施行 | 2025-10-28 / 2026-01-01 |\n\n"
            "第一条 为了规范数据出境，制定本指引。参见 [[员工手册]]。"
        ),
        tags=["合规", "跨境"],
        aliases=["出境指引"],
    )
    handbook = await _api_create_note(
        client,
        token,
        base_id,
        title="员工手册",
        folder="制度",
        content="员工手册正文。见 [[数据出境合规指引|出境指引]] 与 [[不存在的笔记]]。",
        tags=["人事"],
    )
    california = await _api_create_note(
        client,
        token,
        base_id,
        title="加州隐私法摘要",
        folder="美国",
        content="美国加州隐私法摘要正文。",
        tags=["CCPA", "隐私"],
    )

    # 首次 list_notes：全量懒构建摘要；字段（日期 / excerpt / links / tags / aliases）
    # 与旧路径 `_summary(note, _link_targets(_sorted_notes(...)))` 逐字段一致、顺序一致
    listed = await _api_list_notes(client, token, base_id)
    assert listed["total"] == 3
    entry = _entry_for_single_base()
    assert len(entry.summaries_by_id) == 3
    assert entry.link_targets is not None
    assert [_norm_item(item) for item in listed["items"]] == _legacy_list_items(entry)
    by_id = {item["id"]: item for item in listed["items"]}
    assert by_id[guide["id"]]["publish_date"] == "2025-10-28"
    assert by_id[guide["id"]]["effective_date"] == "2026-01-01"
    assert by_id[guide["id"]]["links"] == [
        {"title": "员工手册", "target_id": handbook["id"]}
    ]
    assert by_id[handbook["id"]]["links"] == [
        {"title": "数据出境合规指引", "target_id": guide["id"]},
        {"title": "不存在的笔记", "target_id": None},
    ]
    assert by_id[california["id"]]["tags"] == ["CCPA", "隐私"]
    assert by_id[guide["id"]]["aliases"] == ["出境指引"]

    # 第二次 list_notes：不再重算 `_summary` / `_link_targets`，响应完全相同
    summary_calls = _counting_summary(monkeypatch)
    link_calls = _counting_link_targets(monkeypatch)
    again = await _api_list_notes(client, token, base_id)
    assert again == listed
    assert summary_calls == []
    assert link_calls == []

    # folder / tag 过滤：顺序为完整列表的子序列，内容与旧路径一致，仍不重算摘要
    guide_only = await _api_list_notes(client, token, base_id, folder="制度/出境")
    assert guide_only["total"] == 1
    assert [item["id"] for item in guide_only["items"]] == [guide["id"]]
    assert guide_only["items"][0] == by_id[guide["id"]]
    handbook_only = await _api_list_notes(client, token, base_id, folder="制度")
    assert [item["id"] for item in handbook_only["items"]] == [handbook["id"]]
    tag_hits = await _api_list_notes(client, token, base_id, tag="#ccpa")
    assert tag_hits["total"] == 1
    assert [item["id"] for item in tag_hits["items"]] == [california["id"]]
    assert tag_hits["items"][0] == by_id[california["id"]]
    # 过滤语义与旧 list_notes 相同：folder 精确匹配、tag 大小写不敏感且去掉前导 #
    expected_tag_ids = [
        item["id"]
        for item in listed["items"]
        if any(tag.casefold() == "ccpa" for tag in item["tags"])
    ]
    assert [item["id"] for item in tag_hits["items"]] == expected_tag_ids
    assert summary_calls == []
    assert link_calls == []

    # 无命中过滤：空结果，不触发摘要构建
    empty = await _api_list_notes(client, token, base_id, folder="不存在的目录")
    assert empty == {"items": [], "total": 0}
    assert summary_calls == []
    assert link_calls == []


async def test_api_list_notes_summaries_refresh_after_update_external_edit_delete_and_clear(
    ws_root, client, tokens, clean_knowledge_state, monkeypatch
):
    token = tokens["reviewer"]
    base = await _api_create_base(client, token, name=f"摘要刷新-{uuid4().hex[:8]}")
    base_id = base["id"]
    first_note = await _api_create_note(
        client, token, base_id, title="笔记甲", content="甲方正文。", tags=["甲"]
    )
    second_note = await _api_create_note(
        client, token, base_id, title="笔记乙", content="乙方正文。", tags=["乙"]
    )

    listed = await _api_list_notes(client, token, base_id)
    assert listed["total"] == 2
    entry = _entry_for_single_base()
    assert len(entry.summaries_by_id) == 2

    # 更新（API 写操作）→ 主动清缓存 → 新 entry 初始无摘要，首次 list 重新构建
    summary_calls = _counting_summary(monkeypatch)
    response = await client.put(
        f"{WS}/bases/{base_id}/notes/{second_note['id']}",
        json={"content": "乙方全新正文，内容更长。"},
        headers=_h(token),
    )
    assert response.status_code == 200, response.text
    new_entry = _entry_for_single_base()
    assert new_entry is not entry
    assert new_entry.summaries_by_id == {}
    summary_calls.clear()
    after_update = await _api_list_notes(client, token, base_id)
    item = next(i for i in after_update["items"] if i["id"] == second_note["id"])
    assert item["char_count"] == len("乙方全新正文，内容更长。")
    assert item["excerpt"] == "乙方全新正文，内容更长。"
    assert sorted(summary_calls) == sorted([first_note["id"], second_note["id"]])
    assert len(new_entry.summaries_by_id) == 2
    assert [_norm_item(i) for i in after_update["items"]] == _legacy_list_items(new_entry)

    # 外部直接改写文件（绕过 local_store）→ 签名变化 → 新 entry / 新摘要
    note_a = next(note for note in new_entry.notes if note.title == "笔记甲")
    note_a.path.write_text("甲方外部改写正文。", encoding="utf-8", newline="\n")
    after_external = await _api_list_notes(client, token, base_id)
    item_a = next(i for i in after_external["items"] if i["id"] == first_note["id"])
    assert item_a["char_count"] == len("甲方外部改写正文。")
    assert item_a["excerpt"] == "甲方外部改写正文。"
    external_entry = _entry_for_single_base()
    assert external_entry is not new_entry
    assert [_norm_item(i) for i in after_external["items"]] == _legacy_list_items(
        external_entry
    )

    # 删除（API 写操作）→ 列表 / 摘要只保留剩余笔记
    delete_resp = await client.delete(
        f"{WS}/bases/{base_id}/notes/{first_note['id']}", headers=_h(token)
    )
    assert delete_resp.status_code == 200, delete_resp.text
    after_delete = await _api_list_notes(client, token, base_id)
    assert after_delete["total"] == 1
    assert [i["id"] for i in after_delete["items"]] == [second_note["id"]]
    delete_entry = _entry_for_single_base()
    assert delete_entry is not external_entry
    assert [_norm_item(i) for i in after_delete["items"]] == _legacy_list_items(
        delete_entry
    )

    # clear_scan_cache 后：新 entry、摘要重新构建、结果不变
    local_store.clear_scan_cache()
    assert len(local_store._SCAN_CACHE) == 0
    summary_calls.clear()
    rebuilt = await _api_list_notes(client, token, base_id)
    assert rebuilt == after_delete
    assert summary_calls == [second_note["id"]]
    rebuilt_entry = _entry_for_single_base()
    assert rebuilt_entry is not delete_entry
    assert len(rebuilt_entry.summaries_by_id) == 1


async def test_api_get_note_detail_reuses_entry_cache_and_refreshes_backlinks(
    ws_root, client, tokens, clean_knowledge_state, monkeypatch
):
    token = tokens["reviewer"]
    base = await _api_create_base(client, token, name=f"详情缓存-{uuid4().hex[:8]}")
    base_id = base["id"]
    target = await _api_create_note(
        client, token, base_id, title="目标笔记", content="目标正文。"
    )
    source = await _api_create_note(
        client,
        token,
        base_id,
        title="来源笔记",
        content="参见 [[目标笔记]]。",
        tags=["链接"],
    )
    # 预热：list_notes 构建扫描条目与全部摘要（含目标笔记）
    await _api_list_notes(client, token, base_id)
    entry = _entry_for_single_base()
    assert len(entry.summaries_by_id) == 2

    first = await client.get(
        f"{WS}/bases/{base_id}/notes/{target['id']}", headers=_h(token)
    )
    assert first.status_code == 200, first.text
    first_data = first.json()["data"]
    assert first_data["backlinks"] == [
        {
            "note_id": source["id"],
            "title": "来源笔记",
            "context": "参见 [[目标笔记]]。",
        }
    ]
    assert first_data["content"] == "目标正文。"

    # 二次 detail：复用条目 link_targets / 摘要，不重算；返回字段与首次完全相同
    summary_calls = _counting_summary(monkeypatch)
    link_calls = _counting_link_targets(monkeypatch)
    second = await client.get(
        f"{WS}/bases/{base_id}/notes/{target['id']}", headers=_h(token)
    )
    assert second.status_code == 200, second.text
    assert second.json()["data"] == first_data
    assert summary_calls == []
    assert link_calls == []

    # 外部改写来源笔记、去掉 wikilink → 新条目，反链按新内容重算，摘要只按需构建当前笔记
    note_source = next(note for note in entry.notes if note.title == "来源笔记")
    note_source.path.write_text(
        "来源笔记已改写，不再引用目标。", encoding="utf-8", newline="\n"
    )
    third = await client.get(
        f"{WS}/bases/{base_id}/notes/{target['id']}", headers=_h(token)
    )
    assert third.status_code == 200, third.text
    third_data = third.json()["data"]
    assert third_data["backlinks"] == []
    assert third_data["id"] == target["id"]
    assert third_data["content"] == "目标正文。"
    new_entry = _entry_for_single_base()
    assert new_entry is not entry
    assert summary_calls == [target["id"]]
    assert list(new_entry.summaries_by_id) == [target["id"]]
    assert link_calls == [2]


# ---------------------------------------------------------------------------
# 9. 公开法规分库的持久化只读缓存（冷启动）
# ---------------------------------------------------------------------------

LAW_BASE_NAME = "法条查询 · 冷启动测试"


@pytest.fixture
def law_cache_env(tmp_path, monkeypatch):
    """临时 IDCA_STORAGE_ROOT → 专用磁盘缓存目录落在 tmp_path/var/knowledge-law-cache。"""

    storage_root = tmp_path / "var" / "storage"
    storage_root.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("IDCA_STORAGE_ROOT", str(storage_root))
    get_settings.cache_clear()
    local_store.clear_scan_cache()
    cache_dir = storage_root.parent / local_store.LAW_CACHE_DIR_NAME
    assert local_store._law_cache_dir() == cache_dir
    yield cache_dir
    local_store.clear_scan_cache()
    get_settings.cache_clear()


def _law_entry_files(cache_dir: Path) -> list[Path]:
    if not cache_dir.is_dir():
        return []
    return [p for p in cache_dir.iterdir() if local_store._LAW_CACHE_FILE_RE.match(p.name)]


def _populate_law_base(base_dir: Path) -> None:
    _write_md(
        base_dir / "加州隐私法.md",
        "第一条 本法适用于加州居民，参见 [[执法指引]]。",
        title="加州隐私法",
        tags=("隐私", "美国"),
        aliases=("CCPA", "加利福尼亚州隐私法"),
    )
    _write_md(
        base_dir / "制度" / "执法指引.md",
        "| 公布 / 施行 | 2025-10-28 / 2026-01-01 |\n\n依据 [[加州隐私法]] 制定。",
        title="执法指引",
        tags=("合规",),
    )


def _build_all_summaries(base_dir: Path) -> tuple[local_store._ScanCacheEntry, list]:
    """扫描 + 构建全部摘要（触发法条分库落盘），返回 (entry, summaries)。"""

    entry = local_store._scan_entry(base_dir, base_id=BASE_ID)
    notes = local_store._entry_sorted_notes(entry)
    summaries = local_store._entry_summaries_for(entry, notes)
    return entry, summaries


def test_law_cache_persists_and_disk_reload_matches_fresh_scan(
    law_cache_env, tmp_path, monkeypatch
):
    _, base_dir = _make_base(tmp_path, LAW_BASE_NAME)
    _populate_law_base(base_dir)
    # 旧路径基线（后续对照）
    fresh_notes = local_store._scan_base_fresh(base_dir, base_id=BASE_ID)
    fresh_sorted = local_store._sorted_notes(fresh_notes)
    fresh_targets = local_store._link_targets(fresh_sorted)
    fresh_summary_dumps = [
        local_store._summary(note, fresh_targets).model_dump() for note in fresh_sorted
    ]

    entry = local_store._scan_entry(base_dir, base_id=BASE_ID)
    assert entry.disk_path is not None and entry.disk_path.parent == law_cache_env
    assert local_store._LAW_CACHE_FILE_RE.match(entry.disk_path.name)
    assert entry.cache_epoch == 0
    assert not entry.disk_path.exists()  # 摘要未齐不落盘

    notes = local_store._entry_sorted_notes(entry)
    summaries = local_store._entry_summaries_for(entry, notes)
    assert [s.model_dump() for s in summaries] == fresh_summary_dumps
    assert entry.persisted is True and entry.disk_path.is_file()
    disk_path = entry.disk_path

    payload = json.loads(disk_path.read_text(encoding="utf-8"))
    assert payload["schema"] == "idca-law-scan-cache/1"
    assert payload["base_id"] == BASE_ID
    assert payload["base_dir"] == str(base_dir.resolve())
    assert payload["epoch"] == 0
    assert isinstance(payload["saved_at"], str) and payload["saved_at"]
    assert payload["signature"] == local_store._scan_signature_to_json(
        local_store._scan_signature(base_dir)
    )
    assert len(payload["notes"]) == 2
    for raw_note in payload["notes"]:
        assert "path" not in raw_note  # 不持久化绝对 Path；读取时按 rel_path 重建
        for key in ("_phrase_title", "_phrase_tags", "_phrase_folder", "_phrase_content"):
            assert isinstance(raw_note[key], str)
        assert raw_note["rel_path"] in {"加州隐私法.md", "制度/执法指引.md"}
    assert set(payload["summaries_by_id"]) == {note.id for note in fresh_notes}
    for summary_dump in payload["summaries_by_id"].values():
        assert set(summary_dump) >= {"id", "kb_id", "title", "excerpt", "links", "publish_date"}

    # 模拟后端重启：内存清空、磁盘条目保留
    local_store._clear_memory_scan_cache()
    assert len(local_store._SCAN_CACHE) == 0 and disk_path.is_file()

    writes: list[str] = []
    real_atomic = local_store._law_cache_atomic_write

    def _counted_atomic(path, text):
        writes.append(path.name)
        return real_atomic(path, text)

    monkeypatch.setattr(local_store, "_law_cache_atomic_write", _counted_atomic)
    fresh_calls = _counting_fresh_scan(monkeypatch)
    summary_calls = _counting_summary(monkeypatch)

    reloaded = local_store._scan_entry(base_dir, base_id=BASE_ID)
    assert fresh_calls == []  # 磁盘命中：不得再 fresh-scan
    assert reloaded.loaded_from_disk is True and reloaded.persisted is False
    assert reloaded is not entry and reloaded.disk_path == disk_path
    reloaded_notes = local_store._entry_sorted_notes(reloaded)
    assert reloaded_notes == tuple(fresh_sorted)  # LocalNote 全字段（含 _phrase_* / path / 时间）
    assert [note.id for note in reloaded.notes] == [note.id for note in fresh_notes]
    assert local_store._entry_link_targets(reloaded) == fresh_targets
    reloaded_summaries = local_store._entry_summaries_for(reloaded, reloaded_notes)
    assert summary_calls == [] and fresh_calls == []
    assert [s.model_dump() for s in reloaded_summaries] == fresh_summary_dumps
    for note in reloaded_notes:
        assert note._phrase_title == local_store._phrase_compact(note.title)
        assert note._phrase_tags == local_store._phrase_compact(
            " ".join([*note.tags, *note.aliases])
        )
        assert note._phrase_folder == local_store._phrase_compact(note.folder)
        assert note._phrase_content == local_store._phrase_compact(note.content)
    for query in ("加州", "加利福尼亚州", "隐私 美国", "不存在"):
        tokens = local_store._phrase_query_tokens(query)
        assert [local_store._phrase_match_type(n, tokens) for n in reloaded_notes] == [
            local_store._phrase_match_type(n, tokens) for n in fresh_sorted
        ]
    # 从盘加载的 entry 不再重写
    again = local_store._entry_summaries_for(reloaded, reloaded_notes)
    assert summary_calls == []
    assert [s.model_dump() for s in again] == fresh_summary_dumps
    assert writes == []


@pytest.mark.parametrize(
    "name",
    [
        "我的私人笔记",
        "案例查询 · 典型案例",
        "法条查询",
        "法条查询·无空格",
        " 法条查询 · 前导空格",
    ],
)
def test_law_cache_skips_non_law_bases(law_cache_env, tmp_path, name, monkeypatch):
    _, base_dir = _make_base(tmp_path, name)
    _write_md(base_dir / "私人笔记.md", "个人内容", title="私人笔记")
    entry = local_store._scan_entry(base_dir, base_id=BASE_ID)
    assert entry.disk_path is None and entry.cache_epoch is None
    notes = local_store._entry_sorted_notes(entry)
    summaries = local_store._entry_summaries_for(entry, notes)
    assert [s.title for s in summaries] == ["私人笔记"]
    assert entry.persisted is False
    assert _law_entry_files(law_cache_env) == []

    # 清内存后重扫：不会读盘（fresh-scan 被调用），也不产生磁盘文件
    local_store._clear_memory_scan_cache()
    calls = _counting_fresh_scan(monkeypatch)
    again = local_store._scan_entry(base_dir, base_id=BASE_ID)
    assert len(calls) == 1
    assert again.loaded_from_disk is False and again.disk_path is None
    local_store._entry_summaries_for(again, local_store._entry_sorted_notes(again))
    assert _law_entry_files(law_cache_env) == []
    assert not law_cache_env.exists()  # 非法规分库完全不触碰专用缓存目录


def test_law_cache_signature_change_rescans_and_rewrites(law_cache_env, tmp_path, monkeypatch):
    _, base_dir = _make_base(tmp_path, LAW_BASE_NAME)
    _write_md(base_dir / "甲.md", "甲方正文。", title="甲")
    _write_md(base_dir / "乙.md", "乙方正文。", title="乙")

    entry, _ = _build_all_summaries(base_dir)
    assert entry.persisted and entry.disk_path is not None
    cache_path = entry.disk_path
    first_payload = json.loads(cache_path.read_text(encoding="utf-8"))
    assert {n["title"] for n in first_payload["notes"]} == {"甲", "乙"}
    calls = _counting_fresh_scan(monkeypatch)

    # 外部修改内容 → 签名变化 → 内存空时不命中旧盘条目，重扫并覆盖同一缓存文件
    _write_md(base_dir / "甲.md", "甲方外部修改后更长的正文内容。", title="甲")
    local_store._clear_memory_scan_cache()
    entry2, _ = _build_all_summaries(base_dir)
    assert len(calls) == 1
    assert entry2.loaded_from_disk is False and entry2.persisted
    assert entry2.disk_path == cache_path
    second_payload = json.loads(cache_path.read_text(encoding="utf-8"))
    assert second_payload["signature"] != first_payload["signature"]
    contents = {n["title"]: n["content"] for n in second_payload["notes"]}
    assert contents["甲"] == "甲方外部修改后更长的正文内容。"
    assert _law_entry_files(law_cache_env) == [cache_path]  # 同一 key 只保留最新文件

    # 新增文件
    calls.clear()
    _write_md(base_dir / "丙.md", "丙方正文。", title="丙")
    local_store._clear_memory_scan_cache()
    entry3, _ = _build_all_summaries(base_dir)
    assert len(calls) == 1 and entry3.loaded_from_disk is False
    third_payload = json.loads(cache_path.read_text(encoding="utf-8"))
    assert {n["title"] for n in third_payload["notes"]} == {"甲", "乙", "丙"}

    # 删除文件
    calls.clear()
    (base_dir / "乙.md").unlink()
    local_store._clear_memory_scan_cache()
    entry4, _ = _build_all_summaries(base_dir)
    assert len(calls) == 1 and entry4.loaded_from_disk is False
    fourth_payload = json.loads(cache_path.read_text(encoding="utf-8"))
    assert {n["title"] for n in fourth_payload["notes"]} == {"甲", "丙"}

    # 清内存后从盘加载最新条目：不重扫、不重算摘要，输出与旧路径一致
    calls.clear()
    summary_calls = _counting_summary(monkeypatch)
    local_store._clear_memory_scan_cache()
    entry5, summaries5 = _build_all_summaries(base_dir)
    assert entry5.loaded_from_disk is True
    assert calls == [] and summary_calls == []
    assert {s.title for s in summaries5} == {"甲", "丙"}
    fresh_notes = local_store._scan_base_fresh(base_dir, base_id=BASE_ID)
    fresh_sorted = local_store._sorted_notes(fresh_notes)
    fresh_targets = local_store._link_targets(fresh_sorted)
    assert [s.model_dump() for s in summaries5] == [
        local_store._summary(note, fresh_targets).model_dump() for note in fresh_sorted
    ]


def test_law_cache_clear_deletes_disk_and_epoch_rejects_residual_entry(
    law_cache_env, tmp_path, monkeypatch
):
    account_dir, base_dir = _make_base(tmp_path, LAW_BASE_NAME)
    # 无 frontmatter 的纯正文文件（标题=stem），便于构造同 size 的内部重写
    _write_md(base_dir / "子目录" / "笔记.md", "AAAA")

    entry, _ = _build_all_summaries(base_dir)
    assert entry.disk_path is not None and entry.disk_path.is_file()
    cache_path = entry.disk_path
    assert json.loads(cache_path.read_text(encoding="utf-8"))["epoch"] == 0
    state_path = law_cache_env / local_store.LAW_CACHE_STATE_FILE
    assert not state_path.exists()

    # clear_scan_cache：内存 + 磁盘条目都删除，并推进磁盘代次
    local_store.clear_scan_cache()
    assert len(local_store._SCAN_CACHE) == 0
    assert not cache_path.exists()
    state = json.loads(state_path.read_text(encoding="utf-8"))
    assert state["schema"] == local_store.LAW_CACHE_STATE_SCHEMA
    assert state["epoch"] == 1
    assert _law_entry_files(law_cache_env) == []

    # 重新落盘（代次 1）
    entry2, _ = _build_all_summaries(base_dir)
    assert entry2.persisted and entry2.cache_epoch == 1
    epoch1_bytes = cache_path.read_bytes()
    assert json.loads(epoch1_bytes.decode("utf-8"))["epoch"] == 1
    sig_before_write = local_store._scan_signature(base_dir)

    # 同 mtime / 同 size 的内部写：_write_local_note → clear_scan_cache 主动删除 + 代次推进
    path = base_dir / "子目录" / "笔记.md"
    old_mtime_ns = path.stat().st_mtime_ns
    local_store._write_local_note(
        account_dir, base_dir, "子目录/笔记.md", title="笔记", content="BBBB"
    )
    os.utime(path, ns=(old_mtime_ns, old_mtime_ns))
    assert path.read_text(encoding="utf-8") == "BBBB"
    assert path.stat().st_size == 4
    assert local_store._scan_signature(base_dir) == sig_before_write  # 签名本身完全一致
    assert not cache_path.exists()
    epoch_after_write = json.loads(state_path.read_text(encoding="utf-8"))["epoch"]
    assert epoch_after_write > 1

    # 模拟「旧文件残留」：把清空前的旧缓存（epoch 1）原样写回。签名与当前完全一致，
    # 只能靠磁盘代次拒绝 → 必须 fresh-scan 得到新内容
    cache_path.write_bytes(epoch1_bytes)
    local_store._clear_memory_scan_cache()
    calls = _counting_fresh_scan(monkeypatch)
    entry3 = local_store._scan_entry(base_dir, base_id=BASE_ID)
    assert len(calls) == 1
    assert entry3.loaded_from_disk is False
    notes3 = local_store._entry_sorted_notes(entry3)
    assert notes3[0].content == "BBBB"
    # 摘要补齐后覆盖为当前代次的合法缓存
    local_store._entry_summaries_for(entry3, notes3)
    assert entry3.persisted
    repaired = json.loads(cache_path.read_text(encoding="utf-8"))
    assert repaired["epoch"] == epoch_after_write
    assert repaired["notes"][0]["content"] == "BBBB"


def test_law_cache_corrupt_or_mismatched_payloads_fall_back_to_fresh(
    law_cache_env, tmp_path, monkeypatch, caplog
):
    _, base_dir = _make_base(tmp_path, LAW_BASE_NAME)
    _write_md(base_dir / "甲.md", "甲方正文 [[乙]]", title="甲")
    _write_md(base_dir / "乙.md", "乙方正文。", title="乙")
    entry, _ = _build_all_summaries(base_dir)
    assert entry.disk_path is not None
    cache_path = entry.disk_path
    valid = json.loads(cache_path.read_text(encoding="utf-8"))

    def _dumped(mutate) -> bytes:
        payload = json.loads(json.dumps(valid))
        mutate(payload)
        return json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def _set_schema(payload):
        payload["schema"] = "idca-law-scan-cache/2"

    def _set_base_id(payload):
        payload["base_id"] = "other-base"

    def _set_base_dir(payload):
        payload["base_dir"] = str(tmp_path / "elsewhere")

    def _set_epoch(payload):
        payload["epoch"] = 99

    def _set_signature(payload):
        payload["signature"][1] += 1

    def _notes_not_list(payload):
        payload["notes"] = {}

    def _notes_empty(payload):
        payload["notes"] = []

    def _note_bad_type(payload):
        payload["notes"][0]["content"] = 123

    def _note_missing_phrase(payload):
        del payload["notes"][0]["_phrase_title"]

    def _note_traversal(payload):
        payload["notes"][0]["rel_path"] = "../outside.md"
        payload["notes"][0]["folder"] = ".."

    def _note_abs_path(payload):
        payload["notes"][0]["rel_path"] = "/etc/passwd"
        payload["notes"][0]["folder"] = ""

    def _note_bad_time(payload):
        payload["notes"][0]["created_at"] = "not-a-date"

    def _note_naive_time(payload):
        payload["notes"][0]["created_at"] = "2026-12-30T10:00:00"

    def _note_duplicate(payload):
        payload["notes"].append(payload["notes"][0])

    def _summary_missing(payload):
        payload["summaries_by_id"].pop(next(iter(payload["summaries_by_id"])))

    def _summary_wrong_id(payload):
        key = next(iter(payload["summaries_by_id"]))
        payload["summaries_by_id"][key]["id"] = "local:other:xxx"

    def _summary_bad(payload):
        key = next(iter(payload["summaries_by_id"]))
        payload["summaries_by_id"][key] = {"id": 1}

    variants: list[tuple[str, bytes]] = [
        ("corrupt-json", b"{not valid json"),
        ("not-object", b"[1, 2, 3]"),
        ("empty-file", b""),
        ("schema", _dumped(_set_schema)),
        ("base_id", _dumped(_set_base_id)),
        ("base_dir", _dumped(_set_base_dir)),
        ("epoch", _dumped(_set_epoch)),
        ("signature", _dumped(_set_signature)),
        ("notes-not-list", _dumped(_notes_not_list)),
        ("notes-empty", _dumped(_notes_empty)),
        ("note-bad-type", _dumped(_note_bad_type)),
        ("note-missing-phrase", _dumped(_note_missing_phrase)),
        ("note-traversal", _dumped(_note_traversal)),
        ("note-abs-path", _dumped(_note_abs_path)),
        ("note-bad-time", _dumped(_note_bad_time)),
        ("note-naive-time", _dumped(_note_naive_time)),
        ("note-duplicate", _dumped(_note_duplicate)),
        ("summary-missing", _dumped(_summary_missing)),
        ("summary-wrong-id", _dumped(_summary_wrong_id)),
        ("summary-bad", _dumped(_summary_bad)),
    ]

    fresh_calls = _counting_fresh_scan(monkeypatch)
    for label, bad_bytes in variants:
        fresh_calls.clear()
        cache_path.write_bytes(bad_bytes)
        local_store._clear_memory_scan_cache()
        caplog.clear()
        with caplog.at_level(logging.WARNING, logger=local_store.logger.name):
            bad_entry = local_store._scan_entry(base_dir, base_id=BASE_ID)
            assert bad_entry.loaded_from_disk is False, label
            assert len(fresh_calls) == 1, label
            notes = local_store._entry_sorted_notes(bad_entry)
            assert [note.title for note in notes] == ["乙", "甲"], label
            assert any("磁盘缓存" in record.getMessage() for record in caplog.records), label
            # 回退后的 fresh 条目在摘要补齐后覆盖为合法缓存
            local_store._entry_summaries_for(bad_entry, notes)
        assert bad_entry.persisted is True, label
        repaired = json.loads(cache_path.read_text(encoding="utf-8"))
        assert repaired["schema"] == local_store.LAW_CACHE_SCHEMA, label
        assert len(repaired["notes"]) == 2, label

    # 文件缺失：静默忽略、不抛错，回退 fresh-scan
    cache_path.unlink()
    local_store._clear_memory_scan_cache()
    fresh_calls.clear()
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger=local_store.logger.name):
        missing_entry = local_store._scan_entry(base_dir, base_id=BASE_ID)
        assert missing_entry.loaded_from_disk is False
        assert len(fresh_calls) == 1
        notes = local_store._entry_sorted_notes(missing_entry)
        assert [note.title for note in notes] == ["乙", "甲"]
        assert [record for record in caplog.records if "磁盘缓存" in record.getMessage()] == []
    local_store._entry_summaries_for(missing_entry, notes)
    assert cache_path.is_file()


def test_law_cache_survives_memory_lru_eviction_and_reloads_from_disk(
    law_cache_env, tmp_path, monkeypatch
):
    _, base_a = _make_base(tmp_path / "case-a", LAW_BASE_NAME)
    _write_md(base_a / "甲.md", "甲方正文。", title="甲")
    entry_a, _ = _build_all_summaries(base_a)
    assert entry_a.persisted and entry_a.disk_path is not None
    disk_a = entry_a.disk_path
    assert disk_a.is_file()
    key_a = local_store._scan_cache_key(base_a, BASE_ID)

    # LRU 上限 1：扫描另一个分库把 A 挤出内存；磁盘条目保留
    monkeypatch.setattr(local_store, "_SCAN_CACHE_MAX_ENTRIES", 1)
    _, base_b = _make_base(tmp_path / "case-b", "我的笔记")
    _write_md(base_b / "乙.md", "乙方正文。", title="乙")
    local_store._scan_entry(base_b, base_id="base-b")
    assert list(local_store._SCAN_CACHE) == [local_store._scan_cache_key(base_b, "base-b")]
    assert disk_a.is_file()

    writes: list[str] = []
    real_atomic = local_store._law_cache_atomic_write

    def _counted_atomic(path, text):
        writes.append(path.name)
        return real_atomic(path, text)

    monkeypatch.setattr(local_store, "_law_cache_atomic_write", _counted_atomic)
    fresh_calls = _counting_fresh_scan(monkeypatch)
    summary_calls = _counting_summary(monkeypatch)

    reloaded = local_store._scan_entry(base_a, base_id=BASE_ID)
    assert key_a in local_store._SCAN_CACHE
    assert reloaded.loaded_from_disk is True and reloaded.disk_path == disk_a
    notes = local_store._entry_sorted_notes(reloaded)
    summaries = local_store._entry_summaries_for(reloaded, notes)
    assert fresh_calls == [] and summary_calls == [] and writes == []
    assert [s.title for s in summaries] == ["甲"]
    assert disk_a.is_file()


def test_law_cache_concurrent_build_persists_once_and_concurrent_reload_is_consistent(
    law_cache_env, tmp_path, monkeypatch
):
    _, base_dir = _make_base(tmp_path, LAW_BASE_NAME)
    for index in range(12):
        _write_md(
            base_dir / f"n{index:02d}.md",
            f"正文 {index} [[标题{(index + 1) % 12:02d}]]",
            title=f"标题{index:02d}",
            tags=("标签",),
        )
    entry = local_store._scan_entry(base_dir, base_id=BASE_ID)
    notes = local_store._entry_sorted_notes(entry)
    targets = local_store._link_targets(notes)
    expected = [local_store._summary(note, targets).model_dump() for note in notes]
    summary_calls = _counting_summary(monkeypatch)
    writes: list[str] = []
    real_atomic = local_store._law_cache_atomic_write

    def _counted_atomic(path, text):
        writes.append(path.name)
        return real_atomic(path, text)

    monkeypatch.setattr(local_store, "_law_cache_atomic_write", _counted_atomic)

    barrier = threading.Barrier(4)
    results: list[list] = []
    errors: list[BaseException] = []

    def _worker() -> None:
        try:
            barrier.wait(timeout=10)
            results.append(local_store._entry_summaries_for(entry, notes))
        except BaseException as exc:  # pragma: no cover - 仅在并发路径异常时触发
            errors.append(exc)

    threads = [threading.Thread(target=_worker) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert errors == []
    assert len(results) == 4
    assert entry.persisted is True and entry.disk_path is not None
    assert entry.disk_path.is_file()
    assert len(writes) == 1  # 并发首建：同一 entry 只落盘一次
    assert len(summary_calls) == len(notes)
    for result in results:
        assert [s.model_dump() for s in result] == expected
    payload = json.loads(entry.disk_path.read_text(encoding="utf-8"))
    assert payload["schema"] == local_store.LAW_CACHE_SCHEMA
    assert len(payload["notes"]) == 12
    assert set(payload["summaries_by_id"]) == {note.id for note in notes}

    # 清内存 → 4 线程并发从盘加载：不 fresh-scan、不构建摘要、不重写
    local_store._clear_memory_scan_cache()
    fresh_calls = _counting_fresh_scan(monkeypatch)
    barrier2 = threading.Barrier(4)
    loaded_entries: list[local_store._ScanCacheEntry] = []
    load_errors: list[BaseException] = []

    def _loader() -> None:
        try:
            barrier2.wait(timeout=10)
            loaded_entries.append(local_store._scan_entry(base_dir, base_id=BASE_ID))
        except BaseException as exc:  # pragma: no cover - 仅在并发路径异常时触发
            load_errors.append(exc)

    loaders = [threading.Thread(target=_loader) for _ in range(4)]
    for thread in loaders:
        thread.start()
    for thread in loaders:
        thread.join(timeout=30)
    assert load_errors == []
    assert len(loaded_entries) == 4
    assert fresh_calls == []
    assert len(summary_calls) == len(notes)  # 加载后不再构建摘要
    assert len(writes) == 1
    for loaded in loaded_entries:
        assert loaded.loaded_from_disk is True
        loaded_notes = local_store._entry_sorted_notes(loaded)
        assert [note.id for note in loaded_notes] == [note.id for note in notes]
        assert [s.model_dump() for s in local_store._entry_summaries_for(loaded, loaded_notes)] == (
            expected
        )
    assert len(writes) == 1


def test_law_cache_prune_respects_limits_and_only_touches_own_files(
    law_cache_env, tmp_path, monkeypatch
):
    monkeypatch.setattr(local_store, "LAW_CACHE_MAX_FILES", 2)
    files: list[Path] = []
    for index, name in enumerate(["法条查询 · 甲", "法条查询 · 乙", "法条查询 · 丙"]):
        _, base_dir = _make_base(tmp_path / f"case{index}", name)
        _write_md(base_dir / "n.md", f"正文 {index}", title=f"笔记{index}")
        entry, _ = _build_all_summaries(base_dir)
        assert entry.persisted and entry.disk_path is not None
        files.append(entry.disk_path)
        if index == 0:
            os.utime(files[-1], ns=(1_000_000_000_000_000_000, 1_000_000_000_000_000_000))
        elif index == 1:
            os.utime(files[-1], ns=(1_000_000_001_000_000_000, 1_000_000_001_000_000_000))
    # 第三次写入后：按 mtime 删除最旧的甲，保留较新的乙与刚写入的丙
    remaining = _law_entry_files(law_cache_env)
    assert len(remaining) == 2
    assert files[2] in remaining and files[1] in remaining and files[0] not in remaining

    # 字节上限：上限调到 1 字节后，下一次写入只保留刚写入的文件
    monkeypatch.setattr(local_store, "LAW_CACHE_MAX_FILES", 256)
    monkeypatch.setattr(local_store, "LAW_CACHE_MAX_BYTES", 1)
    _, base_dir = _make_base(tmp_path / "case3", "法条查询 · 丁")
    _write_md(base_dir / "n.md", "正文 丁", title="笔记丁")
    entry, _ = _build_all_summaries(base_dir)
    assert entry.disk_path is not None
    assert _law_entry_files(law_cache_env) == [entry.disk_path]

    # 目录内不属于本模块的文件（非哈希命名 / 非 .json / 子目录）不得被清理或删除
    foreign_json = law_cache_env / "user-notes.json"
    foreign_txt = law_cache_env / "readme.txt"
    foreign_dir = law_cache_env / ("a" * 32)
    foreign_json.write_text("keep", encoding="utf-8")
    foreign_txt.write_text("keep", encoding="utf-8")
    foreign_dir.mkdir()
    _, base_dir = _make_base(tmp_path / "case4", "法条查询 · 戊")
    _write_md(base_dir / "n.md", "正文 戊", title="笔记戊")
    entry, _ = _build_all_summaries(base_dir)
    assert foreign_json.read_text(encoding="utf-8") == "keep"
    assert foreign_txt.read_text(encoding="utf-8") == "keep"
    assert foreign_dir.is_dir()
    # clear_scan_cache 也只删除本模块条目文件，并保留状态文件
    local_store.clear_scan_cache()
    assert _law_entry_files(law_cache_env) == []
    assert foreign_json.exists() and foreign_txt.exists() and foreign_dir.is_dir()
    assert (law_cache_env / local_store.LAW_CACHE_STATE_FILE).is_file()


def test_law_cache_write_failures_only_warn_and_retry_bounded(
    law_cache_env, tmp_path, monkeypatch
):
    _, base_dir = _make_base(tmp_path, LAW_BASE_NAME)
    _write_md(base_dir / "甲.md", "甲方正文。", title="甲")
    entry = local_store._scan_entry(base_dir, base_id=BASE_ID)
    assert entry.disk_path is not None
    attempts: list[str] = []
    real_atomic = local_store._law_cache_atomic_write

    def _failing_atomic(path, text):
        attempts.append(path.name)
        raise OSError("disk full (simulated)")

    monkeypatch.setattr(local_store, "_law_cache_atomic_write", _failing_atomic)
    notes = local_store._entry_sorted_notes(entry)
    summaries = local_store._entry_summaries_for(entry, notes)  # 不抛异常
    assert [s.title for s in summaries] == ["甲"]
    assert entry.persisted is False and entry.persist_attempts == 1
    assert len(attempts) == 1

    # 第二次请求再试一次；失败达到上限后本 entry 不再尝试落盘
    again = local_store._entry_summaries_for(entry, notes)
    assert [s.model_dump() for s in again] == [s.model_dump() for s in summaries]
    assert entry.persist_attempts == 2 and entry.disk_path is None
    assert len(attempts) == 2
    for _ in range(3):
        third = local_store._entry_summaries_for(entry, notes)
        assert [s.model_dump() for s in third] == [s.model_dump() for s in summaries]
    assert len(attempts) == 2  # 不会每请求重试大文件写入
    assert entry.persisted is False
    assert _law_entry_files(law_cache_env) == []

    # 恢复写能力后，重新扫描的新 entry 可以正常落盘
    monkeypatch.setattr(local_store, "_law_cache_atomic_write", real_atomic)
    local_store._clear_memory_scan_cache()
    entry2, _ = _build_all_summaries(base_dir)
    assert entry2.persisted is True
    assert entry2.disk_path is not None and entry2.disk_path.is_file()


def test_law_cache_unwritable_directory_falls_back_to_memory(tmp_path, monkeypatch):
    # 用桩模拟无法创建 / 写入的缓存目录：目录路径的父级是一个普通文件
    blocker = tmp_path / "var-not-a-dir"
    blocker.write_text("x", encoding="utf-8")
    broken_cache_dir = blocker / local_store.LAW_CACHE_DIR_NAME
    monkeypatch.setattr(local_store, "_law_cache_dir", lambda: broken_cache_dir)
    local_store.clear_scan_cache()

    _, base_dir = _make_base(tmp_path, LAW_BASE_NAME)
    _write_md(base_dir / "甲.md", "甲方正文。", title="甲")
    entry = local_store._scan_entry(base_dir, base_id=BASE_ID)
    assert entry.loaded_from_disk is False
    notes = local_store._entry_sorted_notes(entry)
    summaries = local_store._entry_summaries_for(entry, notes)  # 读取 / 写入缓存失败均不影响
    assert [s.title for s in summaries] == ["甲"]
    assert entry.persisted is False and entry.persist_attempts == 1

    again = local_store._entry_summaries_for(entry, notes)
    assert [s.model_dump() for s in again] == [s.model_dump() for s in summaries]
    assert entry.persist_attempts == 2 and entry.disk_path is None
    third = local_store._entry_summaries_for(entry, notes)
    assert [s.model_dump() for s in third] == [s.model_dump() for s in summaries]
    assert entry.persist_attempts == 2
    # 内存缓存仍命中，摘要与扫描结果完整
    assert local_store._scan_entry(base_dir, base_id=BASE_ID) is entry


@pytest_asyncio.fixture
async def law_api_env(tmp_path, monkeypatch):
    """API 级测试：临时 knowledge_root + storage_root，磁盘缓存落在 tmp_path/var 下。"""

    knowledge_root = tmp_path / "knowledge"
    storage_root = tmp_path / "var" / "storage"
    storage_root.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("IDCA_KNOWLEDGE_ROOT", str(knowledge_root))
    monkeypatch.setenv("IDCA_STORAGE_ROOT", str(storage_root))
    get_settings.cache_clear()
    local_store.clear_scan_cache()
    yield storage_root.parent / local_store.LAW_CACHE_DIR_NAME
    local_store.clear_scan_cache()
    get_settings.cache_clear()


async def test_api_law_base_persists_and_reloads_after_memory_clear(
    law_api_env, client, tokens, clean_knowledge_state, monkeypatch
):
    token = tokens["reviewer"]
    base = await _api_create_base(client, token, name="法条查询 · 冷启动测试")
    base_id = base["id"]
    privacy = await _api_create_note(
        client,
        token,
        base_id,
        title="加州隐私法",
        content=(
            "| 公布 / 施行 | 2025-10-28 / 2026-01-01 |\n\n"
            "第一条 本法适用于加州居民，参见 [[执法指引]]。"
        ),
        tags=["隐私", "美国"],
        aliases=["CCPA"],
    )
    guide = await _api_create_note(
        client,
        token,
        base_id,
        title="执法指引",
        folder="制度",
        content="依据 [[加州隐私法]] 制定。",
        tags=["合规"],
    )

    first = await _api_list_notes(client, token, base_id)
    assert first["total"] == 2
    entry = _entry_for_single_base()
    assert entry.persisted and entry.disk_path is not None and entry.disk_path.is_file()
    cache_path = entry.disk_path
    assert cache_path.parent == law_api_env
    payload = json.loads(cache_path.read_text(encoding="utf-8"))
    assert payload["schema"] == local_store.LAW_CACHE_SCHEMA
    assert payload["base_id"] == base_id and payload["base_dir"] == entry.cache_base_dir
    assert len(payload["notes"]) == 2
    assert set(payload["summaries_by_id"]) == {n["id"] for n in payload["notes"]}
    first_links = {item["id"]: item["links"] for item in first["items"]}
    assert first_links[privacy["id"]] == [{"title": "执法指引", "target_id": guide["id"]}]

    before_phrase = await _api_phrase_search(client, token, base_id, "加州")
    detail_resp = await client.get(
        f"{WS}/bases/{base_id}/notes/{privacy['id']}", headers=_h(token)
    )
    assert detail_resp.status_code == 200, detail_resp.text
    before_detail = detail_resp.json()["data"]
    assert before_detail["backlinks"] == [
        {"note_id": guide["id"], "title": "执法指引", "context": "依据 [[加州隐私法]] 制定。"}
    ]

    # 模拟后端重启：内存清空、磁盘条目保留
    local_store._clear_memory_scan_cache()
    assert len(local_store._SCAN_CACHE) == 0 and cache_path.is_file()
    fresh_calls = _counting_fresh_scan(monkeypatch)
    summary_calls = _counting_summary(monkeypatch)

    second = await _api_list_notes(client, token, base_id)
    assert second == first
    assert fresh_calls == [] and summary_calls == []
    assert _entry_for_single_base().loaded_from_disk is True

    # detail / phrase 同样复用从盘加载的条目：不重扫、不重算摘要、返回与重启前完全一致
    after_detail = await client.get(
        f"{WS}/bases/{base_id}/notes/{privacy['id']}", headers=_h(token)
    )
    assert after_detail.status_code == 200
    assert after_detail.json()["data"] == before_detail
    after_phrase = await _api_phrase_search(client, token, base_id, "加州")
    assert after_phrase == before_phrase
    assert fresh_calls == [] and summary_calls == []

    # 外部修改文件 → 签名变化 → 不命中旧盘条目，fresh-scan 后重写缓存
    entry = _entry_for_single_base()
    law_note = next(note for note in entry.notes if note.title == "加州隐私法")
    law_note.path.write_text(
        "| 公布 / 施行 | 2025-10-28 / 2026-01-01 |\n\n"
        "第一条 外部改写后的内容更长，仍参见 [[执法指引]]。",
        encoding="utf-8",
        newline="\n",
    )
    third = await _api_list_notes(client, token, base_id)
    item = next(i for i in third["items"] if i["id"] == privacy["id"])
    assert "外部改写后的内容更长" in item["excerpt"]
    assert len(fresh_calls) == 1
    entry3 = _entry_for_single_base()
    assert entry3.loaded_from_disk is False and entry3.persisted is True
    new_payload = json.loads(cache_path.read_text(encoding="utf-8"))
    assert new_payload["signature"] != payload["signature"]
    assert any("外部改写后的内容更长" in n["content"] for n in new_payload["notes"])

    # API 删除笔记 → 写操作清空磁盘缓存；后续 list 重建并重新落盘
    delete_resp = await client.delete(
        f"{WS}/bases/{base_id}/notes/{privacy['id']}", headers=_h(token)
    )
    assert delete_resp.status_code == 200, delete_resp.text
    assert not cache_path.exists()
    after_delete = await _api_list_notes(client, token, base_id)
    assert after_delete["total"] == 1
    assert [i["title"] for i in after_delete["items"]] == ["执法指引"]
    delete_entry = _entry_for_single_base()
    assert delete_entry.loaded_from_disk is False and delete_entry.persisted is True
    delete_payload = json.loads(cache_path.read_text(encoding="utf-8"))
    assert len(delete_payload["notes"]) == 1

    # clear_scan_cache：内存 + 磁盘都清空；再次 list 重建并落盘，结果不变
    local_store.clear_scan_cache()
    assert len(local_store._SCAN_CACHE) == 0 and not cache_path.exists()
    rebuilt = await _api_list_notes(client, token, base_id)
    assert rebuilt == after_delete
    rebuilt_entry = _entry_for_single_base()
    assert rebuilt_entry.persisted is True and rebuilt_entry.loaded_from_disk is False
