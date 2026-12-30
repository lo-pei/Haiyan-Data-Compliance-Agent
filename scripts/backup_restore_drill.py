#!/usr/bin/env python3
"""IDCA 桌面备份恢复演练脚本（Phase 5）。

对给定的 SQLite 数据库文件（旧版本备份或当前库）与工作区 ``knowledge/``、
``var/storage/``，在独立工作目录完成：

    01-backup  一致性备份 DB + knowledge（排除 .trash）+ storage + manifest
    02-upgrade 复制备份目录，执行 Alembic ``upgrade head`` 并核对
    03-restore 从 01-backup 恢复 DB/knowledge/storage，核对恢复后状态，再执行
               Alembic ``upgrade head``，最后做业务核对

脚本只读源数据库（``mode=ro`` 打开），不会修改 ``--db``、``--knowledge``、
``--storage``，不依赖项目 ``.env`` 或真实 ``var/idca.db``。Alembic 子进程通过
环境变量 ``IDCA_DATABASE_URL`` 指向隔离目录中的临时数据库。

退出码 0 表示全部关键检查 PASS；任何关键检查失败会打印原因并以 1 退出，
此时仍尽量生成 Markdown 报告与 ``drill-summary.json``。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import random
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import tomllib
from collections import Counter
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path, PurePosixPath
from typing import Any

TRASH_DIR_NAME = ".trash"
EXPECTED_HEAD_FOR_FEATURE = "0099_revision_finding_dispositions"
EXPECTED_MIGRATION_FEATURE_TABLE = "revision_finding_dispositions"
CHUNK_SIZE = 1024 * 1024
SHA_PREFIX_LEN = 16
STAGE_DIR_NAMES = ("01-backup", "02-upgrade", "03-restore")
PHASE_KEYS = ("backup", "upgrade", "restore", "final_checks")
PHASE_LABELS = {
    "backup": "01 备份",
    "upgrade": "02 升级",
    "restore": "03 恢复",
    "final_checks": "最终核对",
}
KNOWLEDGE_SAMPLE_COUNT = 3
FAILURE_EXAMPLE_LIMIT = 10

# 报告中重点展示、并写入 manifest 的关键表；计数对比实际覆盖全部业务表。
KEY_TABLES = (
    "documents",
    "reviews",
    "findings",
    "remediation_tasks",
    "assistant_sessions",
    "law_articles",
    "law_originals",
    "knowledge_notes",
    "knowledge_bases",
    "report_snapshots",
    "law_qa_records",
    "law_impact_notices",
    "knowledge_qa_records",
    "revision_finding_dispositions",
    "evidences",
    "segments",
    "revision_checks",
    "law_corpus_updates",
    "knowledge_chunks",
    "knowledge_local_bases",
    "knowledge_note_revisions",
    "audit_logs",
    "users",
    "roles",
    "user_roles",
)

NOT_COVERED = (
    "未启动桌面应用或后台服务验证真实“打开旧备份”流程；本次以隔离目录中的 "
    "Alembic upgrade head 模拟桌面升级。",
    "未覆盖 PostgreSQL / MySQL、对象存储与附件归档目录的备份恢复；仅验证 SQLite "
    "与本地 knowledge/var/storage 文件。",
    "未模拟磁盘损坏、断电、杀进程或 WAL 中未落盘事务；一致性备份依赖 sqlite3.Connection.backup。",
    "未校验 storage 中未被 documents 引用的孤儿文件内容与归属，仅统计数量并作为既有提示。",
    "未校验 knowledge 下非 Markdown 文件内容（只做摘要一致性校验）；仅随机抽取 3 个 "
    "Markdown 读取前 200 字作为可读性证据。",
    "未对历史报告与审查当前状态/模板做业务一致性重算，只校验冻结字节的 sha256、"
    "size_bytes、关联 review 存在与格式魔数。",
    "未校验法规原件与 law_articles 正文之间的语义一致性；仅逐行校验 content 的 "
    "sha256/size_bytes 与升级后的表行数。",
    "未核对旧引用中不可解析条目的补录/修复方案，仅按既有数据缺口分类记录。",
    "未验证迁移的 downgrade/回滚路径与跨版本中间迁移；本次仅执行 upgrade head 到当前 head。",
    "未验证应用层 API 在恢复后对 report_snapshots/law_originals/documents 的读取；"
    "仅直接读取 SQLite 与文件系统。",
    "本次实跑仅验证默认 knowledge/storage 布局与给定 0096 夹具；未在 0099 当前库或"
    "其他历史版本库上实跑。",
)

HEAD_LINE_RE = re.compile(r"([0-9A-Za-z_]+)\s+\(head\)")
RANGE_ARTICLE_RE = re.compile(r"至|到|~|～|—|–|－|、|,|，|-")


# ---------------------------------------------------------------------------
# 通用纯函数（可独立测试）
# ---------------------------------------------------------------------------


def utc_now() -> str:
    """返回带时区的 UTC ISO 时间字符串。"""
    return datetime.now(UTC).isoformat(timespec="seconds")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK_SIZE):
            digest.update(chunk)
    return digest.hexdigest()


def normalize_storage_path(value: str | None) -> str:
    """把 documents.storage_path 的反斜杠统一为 ``/``，用于跨平台解析。"""
    if not value:
        return ""
    return value.strip().replace("\\", "/")


def resolve_under_root(root: Path, rel_path: str) -> Path | None:
    """在 root 下解析相对路径；空路径、绝对路径或越界路径返回 None。"""
    if not rel_path:
        return None
    if re.match(r"^[A-Za-z]:", rel_path):
        return None
    pure = PurePosixPath(rel_path)
    if pure.is_absolute():
        return None
    root_resolved = root.resolve()
    candidate = (root_resolved / pure).resolve()
    try:
        candidate.relative_to(root_resolved)
    except ValueError:
        return None
    return candidate


def tree_summary(root: Path, exclude_dirs: tuple[str, ...] = (TRASH_DIR_NAME,)) -> dict[str, Any]:
    """遍历目录并生成确定性摘要。

    排除相对路径中任一段命中 ``exclude_dirs`` 的文件（例如任意层级的 ``.trash``），
    被排除文件只计数不计入摘要。聚合摘要定义为按 POSIX 相对路径排序后，对每个文件
    拼接 ``rel_path + "\\0" + file_sha256 + "\\n"`` 再取 SHA-256。
    """
    if not root.is_dir():
        raise FileNotFoundError(f"目录不存在：{root}")
    excluded_names = set(exclude_dirs)
    entries: list[tuple[str, str]] = []
    files = md_files = total_bytes = 0
    excluded_files = excluded_bytes = 0
    excluded_examples: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        filenames.sort()
        dir_path = Path(dirpath)
        rel_dir = dir_path.relative_to(root)
        parts = set(rel_dir.parts)
        in_excluded = bool(parts & excluded_names)
        for name in filenames:
            file_path = dir_path / name
            rel = (rel_dir / name).as_posix()
            if in_excluded:
                excluded_files += 1
                excluded_bytes += file_path.stat().st_size
                if len(excluded_examples) < 5:
                    excluded_examples.append(rel)
                continue
            entries.append((rel, sha256_file(file_path)))
            files += 1
            total_bytes += file_path.stat().st_size
            if name.lower().endswith(".md"):
                md_files += 1
    digest = hashlib.sha256()
    for rel, file_hash in sorted(entries, key=lambda item: item[0]):
        digest.update(rel.encode("utf-8"))
        digest.update(b"\0")
        digest.update(file_hash.encode("ascii"))
        digest.update(b"\n")
    return {
        "path": str(root),
        "files": files,
        "md_files": md_files,
        "total_bytes": total_bytes,
        "digest": digest.hexdigest(),
        "digest_algorithm": "sha256(sorted(rel_path + NUL + file_sha256 + LF))",
        "excluded": {
            "dir_names": list(exclude_dirs),
            "files": excluded_files,
            "bytes": excluded_bytes,
            "examples": sorted(excluded_examples),
        },
    }


def tree_signature(summary: dict[str, Any] | None) -> dict[str, Any] | None:
    """提取用于跨阶段比较的摘要字段。"""
    if summary is None:
        return None
    return {
        "files": summary["files"],
        "md_files": summary["md_files"],
        "total_bytes": summary["total_bytes"],
        "digest": summary["digest"],
    }


def copy_tree(source: Path, dest: Path, exclude_dirs: tuple[str, ...] = ()) -> dict[str, Any]:
    """复制目录内容（保留相对结构与元数据），可排除指定名称的目录。"""
    if not source.is_dir():
        raise FileNotFoundError(f"目录不存在：{source}")
    dest.mkdir(parents=True, exist_ok=True)
    excluded_names = set(exclude_dirs)
    files = bytes_copied = 0
    for dirpath, dirnames, filenames in os.walk(source):
        dirnames[:] = sorted(name for name in dirnames if name not in excluded_names)
        dir_path = Path(dirpath)
        rel_dir = dir_path.relative_to(source)
        target_dir = dest / rel_dir
        target_dir.mkdir(parents=True, exist_ok=True)
        for name in sorted(filenames):
            source_file = dir_path / name
            target_file = target_dir / name
            shutil.copy2(source_file, target_file)
            files += 1
            bytes_copied += source_file.stat().st_size
    return {"files": files, "bytes": bytes_copied, "source": str(source), "dest": str(dest)}


def remove_tree(path: Path) -> None:
    """删除目录树，遇到只读文件时先去掉只读属性。"""
    if not path.exists():
        return

    def _on_error(function: Callable[..., Any], target: str, _exc: Any) -> None:
        os.chmod(target, stat.S_IWRITE)
        function(target)

    if path.is_dir():
        shutil.rmtree(path, onexc=_on_error)
    else:
        path.unlink()


def is_within(path: Path, parent: Path) -> bool:
    try:
        return path.resolve().is_relative_to(parent.resolve())
    except OSError:
        return False


def parse_alembic_heads(output: str) -> list[str]:
    """从 ``alembic heads`` 输出解析 head revision（保持出现顺序、去重）。"""
    heads: list[str] = []
    for line in output.splitlines():
        match = HEAD_LINE_RE.search(line)
        if match and match.group(1) not in heads:
            heads.append(match.group(1))
    return heads


def read_pyproject_version(path: Path) -> str:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return "unknown"
    project = data.get("project")
    if isinstance(project, dict):
        version = project.get("version")
        if isinstance(version, str) and version:
            return version
    return "unknown"


def package_version(name: str) -> str:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return "unknown"


def connect_readonly(db_path: Path) -> sqlite3.Connection:
    """以只读 URI 打开 SQLite，确保演练不会写入源库。"""
    connection = sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def backup_sqlite(source_db: Path, target_db: Path) -> None:
    """使用 sqlite3.Connection.backup 做一致性备份（源库只读打开）。"""
    target_db.parent.mkdir(parents=True, exist_ok=True)
    source_uri = source_db.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(source_uri, uri=True)) as source_conn:
        with closing(sqlite3.connect(str(target_db))) as target_conn:
            source_conn.backup(target_conn)
            target_conn.commit()


def inspect_sqlite(db_path: Path) -> dict[str, Any]:
    """读取完整性、外键、alembic_version 与 head。"""
    with closing(connect_readonly(db_path)) as conn:
        integrity_raw = [str(row[0]) for row in conn.execute("PRAGMA integrity_check").fetchall()]
        fk_rows = [list(row) for row in conn.execute("PRAGMA foreign_key_check").fetchall()]
        has_version = (
            conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='alembic_version'"
            ).fetchone()
            is not None
        )
        versions = (
            [
                str(row[0])
                for row in conn.execute(
                    "SELECT version_num FROM alembic_version ORDER BY version_num"
                ).fetchall()
            ]
            if has_version
            else []
        )
    return {
        "integrity_ok": integrity_raw == ["ok"],
        "integrity": integrity_raw[:20],
        "integrity_message_count": len(integrity_raw),
        "foreign_key_violations": fk_rows,
        "foreign_key_count": len(fk_rows),
        "alembic_versions": versions,
        "alembic_versions_count": len(versions),
        "head": versions[0] if len(versions) == 1 else None,
    }


def all_table_counts(db_path: Path) -> dict[str, int]:
    """统计所有业务表行数（排除 sqlite_* 与 alembic_version）。"""
    with closing(connect_readonly(db_path)) as conn:
        tables = [
            str(row[0])
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%' AND name != 'alembic_version' ORDER BY name"
            ).fetchall()
        ]
        counts: dict[str, int] = {}
        for table in tables:
            quoted = table.replace('"', '""')
            counts[table] = int(conn.execute(f'SELECT COUNT(*) FROM "{quoted}"').fetchone()[0])
    return counts


def key_counts(counts: dict[str, int]) -> dict[str, int | None]:
    return {table: counts.get(table) for table in KEY_TABLES}


def compare_table_counts(
    base: dict[str, int], target: dict[str, int], *, allow_new: bool
) -> dict[str, Any]:
    """比较两组全表计数：既有表行数不得变化，目标多出的表仅在允许时记为新增。"""
    violations: list[dict[str, Any]] = []
    new_tables: dict[str, int] = {}
    for table in sorted(base):
        expected = base[table]
        if table not in target:
            violations.append({"table": table, "reason": "目标库缺少该表", "expected": expected})
        elif target[table] != expected:
            violations.append(
                {
                    "table": table,
                    "reason": "行数不一致",
                    "expected": expected,
                    "actual": target[table],
                }
            )
    for table in sorted(set(target) - set(base)):
        if allow_new:
            new_tables[table] = target[table]
        else:
            violations.append(
                {"table": table, "reason": "出现未预期的新表", "actual": target[table]}
            )
    return {
        "passed": not violations,
        "violations": violations,
        "new_tables": new_tables,
        "compared_tables": len(base),
        "base_tables": len(base),
        "target_tables": len(target),
    }


def new_fk_violations(baseline: list[list[Any]], current: list[list[Any]]) -> list[list[Any]]:
    base = {tuple(row) for row in baseline}
    return [row for row in current if tuple(row) not in base]


def validate_report_bytes(fmt: str, content: bytes) -> list[str]:
    """按格式校验历史报告冻结字节的基本魔数/可解码性。"""
    problems: list[str] = []
    if not content:
        return ["content 为空"]
    if fmt == "md":
        try:
            content.decode("utf-8")
        except UnicodeDecodeError:
            problems.append("md 不是有效 UTF-8")
    elif fmt == "docx":
        if not content.startswith(b"PK"):
            problems.append("docx 缺少 PK 魔数")
    elif fmt == "pdf":
        if not content.startswith(b"%PDF"):
            problems.append("pdf 缺少 %PDF 魔数")
    else:
        problems.append(f"未知格式 {fmt!r}")
    return problems


def _as_bytes(value: Any) -> bytes:
    if value is None:
        return b""
    if isinstance(value, memoryview):
        return value.tobytes()
    if isinstance(value, bytearray):
        return bytes(value)
    if isinstance(value, bytes):
        return value
    if isinstance(value, str):
        return value.encode("utf-8")
    return bytes(value)


def check_report_snapshots(db_path: Path, *, max_failures: int = 20) -> dict[str, Any]:
    """逐行校验 report_snapshots：content sha256/size、review 存在、格式魔数。"""
    with closing(connect_readonly(db_path)) as conn:
        review_ids = {str(row[0]) for row in conn.execute("SELECT id FROM reviews").fetchall()}
        rows = conn.execute(
            "SELECT id, review_id, format, template, filename, sha256, size_bytes, content "
            "FROM report_snapshots ORDER BY id"
        ).fetchall()
    formats: Counter[str] = Counter()
    failures: list[dict[str, Any]] = []
    verified = 0
    for row in rows:
        fmt = str(row["format"] or "")
        formats[fmt or "（空）"] += 1
        content = _as_bytes(row["content"])
        reasons: list[str] = []
        if not content:
            reasons.append("content 为空")
        if sha256_bytes(content) != str(row["sha256"] or "").lower():
            reasons.append("sha256 不匹配")
        if len(content) != row["size_bytes"]:
            reasons.append(f"size_bytes 不匹配（记录 {row['size_bytes']}，实际 {len(content)}）")
        if str(row["review_id"]) not in review_ids:
            reasons.append("关联 review 不存在")
        reasons.extend(validate_report_bytes(fmt, content))
        reasons = list(dict.fromkeys(reasons))
        if reasons:
            failures.append(
                {
                    "id": str(row["id"]),
                    "review_id": str(row["review_id"]),
                    "format": fmt,
                    "filename": str(row["filename"] or ""),
                    "reasons": reasons,
                }
            )
        else:
            verified += 1
    total = len(rows)
    note = "未包含可核验历史报告" if total == 0 else ""
    return {
        "total": total,
        "verified": verified,
        "failed": len(failures),
        "formats": dict(sorted(formats.items())),
        "failures": failures[:max_failures],
        "failure_count": len(failures),
        "note": note,
        "passed": not failures,
    }


def check_law_originals(
    db_path: Path, *, max_examples: int = FAILURE_EXAMPLE_LIMIT
) -> dict[str, Any]:
    """逐行校验 law_originals.content 的 sha256 与 size_bytes。"""
    total = matched = mismatched = 0
    bytes_checked = 0
    examples: list[dict[str, Any]] = []
    with closing(connect_readonly(db_path)) as conn:
        rows = conn.execute(
            "SELECT id, sha256, size_bytes, content FROM law_originals ORDER BY id"
        ).fetchall()
    for row in rows:
        total += 1
        content = _as_bytes(row["content"])
        bytes_checked += len(content)
        actual_sha = sha256_bytes(content)
        recorded_sha = str(row["sha256"] or "").lower()
        reasons: list[str] = []
        if actual_sha != recorded_sha:
            reasons.append("sha256 不匹配")
        if len(content) != row["size_bytes"]:
            reasons.append(f"size_bytes 不匹配（记录 {row['size_bytes']}，实际 {len(content)}）")
        if reasons:
            mismatched += 1
            if len(examples) < max_examples:
                examples.append(
                    {
                        "id": str(row["id"]),
                        "sha256_recorded": recorded_sha,
                        "sha256_actual": actual_sha,
                        "size_recorded": row["size_bytes"],
                        "size_actual": len(content),
                        "reasons": reasons,
                    }
                )
        else:
            matched += 1
    return {
        "total": total,
        "matched": matched,
        "mismatched": mismatched,
        "bytes_checked": bytes_checked,
        "examples": examples,
        "passed": mismatched == 0,
    }


def check_document_links(
    root: Path, db_path: Path, *, max_examples: int = FAILURE_EXAMPLE_LIMIT
) -> dict[str, Any]:
    """核对 documents.storage_path 在恢复根目录下存在且大小等于 size_bytes。"""
    root_resolved = root.resolve()
    storage_dir = root_resolved / "var" / "storage"
    storage_files = (
        [path for path in storage_dir.rglob("*") if path.is_file()] if storage_dir.is_dir() else []
    )
    referenced: set[str] = set()
    total = ok = missing = size_mismatch = invalid = 0
    failures: list[dict[str, Any]] = []
    with closing(connect_readonly(db_path)) as conn:
        rows = conn.execute(
            "SELECT id, filename, storage_path, size_bytes FROM documents ORDER BY id"
        ).fetchall()
    for row in rows:
        total += 1
        raw_path = str(row["storage_path"] or "")
        rel_path = normalize_storage_path(raw_path)
        target = resolve_under_root(root_resolved, rel_path)
        if target is None:
            invalid += 1
            failures.append(
                {
                    "id": str(row["id"]),
                    "filename": str(row["filename"] or ""),
                    "storage_path": raw_path,
                    "reason": "storage_path 为空或路径越界",
                }
            )
            continue
        referenced.add(os.path.normcase(str(target)))
        if not target.is_file():
            missing += 1
            failures.append(
                {
                    "id": str(row["id"]),
                    "filename": str(row["filename"] or ""),
                    "storage_path": rel_path,
                    "reason": "文件不存在",
                }
            )
            continue
        actual_size = target.stat().st_size
        if actual_size != row["size_bytes"]:
            size_mismatch += 1
            failures.append(
                {
                    "id": str(row["id"]),
                    "filename": str(row["filename"] or ""),
                    "storage_path": rel_path,
                    "reason": "大小不一致",
                    "expected": row["size_bytes"],
                    "actual": actual_size,
                }
            )
            continue
        ok += 1
    orphan_files = [
        path for path in storage_files if os.path.normcase(str(path.resolve())) not in referenced
    ]
    orphan_rel = sorted(path.relative_to(root_resolved).as_posix() for path in orphan_files)
    return {
        "root": str(root_resolved),
        "total": total,
        "ok": ok,
        "missing": missing,
        "size_mismatch": size_mismatch,
        "invalid_path": invalid,
        "failure_count": len(failures),
        "failures": failures[:max_examples],
        "storage_files": len(storage_files),
        "orphan_files": len(orphan_files),
        "orphan_examples": orphan_rel[:max_examples],
        "passed": not failures,
    }


def _load_findings(conn: sqlite3.Connection) -> list[dict[str, str]]:
    rows = conn.execute("SELECT id, review_id, law, article FROM findings ORDER BY id").fetchall()
    return [
        {
            "id": str(row["id"]),
            "review_id": str(row["review_id"] or ""),
            "law": str(row["law"] or ""),
            "article": str(row["article"] or ""),
        }
        for row in rows
    ]


def _load_article_map(conn: sqlite3.Connection) -> dict[tuple[str, str], dict[str, Any]]:
    mapping: dict[tuple[str, str], dict[str, Any]] = {}
    rows = conn.execute(
        "SELECT id, law_name, article_no, content, corpus_version FROM law_articles ORDER BY id"
    ).fetchall()
    for row in rows:
        key = (str(row["law_name"] or ""), str(row["article_no"] or ""))
        mapping.setdefault(
            key,
            {
                "id": str(row["id"]),
                "law_name": key[0],
                "article_no": key[1],
                "content": row["content"] or "",
                "corpus_version": str(row["corpus_version"] or ""),
            },
        )
    return mapping


def classify_unresolved_article(
    law: str,
    article: str,
    article_map: dict[tuple[str, str], dict[str, Any]],
) -> tuple[str, str]:
    """对不可解析旧引用分类：范围条号 / 正文未入库 / 其他。"""
    if not article:
        return "其他", "条文号为空"
    if RANGE_ARTICLE_RE.search(article):
        return "范围条号", "条文号为范围或并列写法，未拆分为单条"
    law_names = {key[0] for key in article_map}
    if law not in law_names:
        return "正文未入库", f"法规未在 law_articles 中入库：{law or '（空）'}"
    return "正文未入库", "法规存在，但该条文号未入库"


def check_citations(
    source_db: Path,
    final_db: Path,
    *,
    seed: int,
    sample_count: int,
) -> dict[str, Any]:
    """抽样旧引用，并在恢复后的最终库中复核可解析性与正文哈希。

    旧 finding 没有 law_code / citation_snapshot 时按
    ``law_articles.law_name = findings.law AND law_articles.article_no = findings.article``
    关联。不可解析条目只作为既有数据缺口统计，不判恢复失败。
    """
    with closing(connect_readonly(source_db)) as conn:
        source_findings = _load_findings(conn)
        source_articles = _load_article_map(conn)
    resolvable: list[dict[str, str]] = []
    unresolved: list[dict[str, str]] = []
    for finding in source_findings:
        key = (finding["law"], finding["article"])
        if key in source_articles:
            resolvable.append(finding)
        else:
            unresolved.append(finding)

    categories: dict[tuple[str, str], int] = Counter()
    unresolved_details: list[dict[str, Any]] = []
    for finding in unresolved:
        category, detail = classify_unresolved_article(
            finding["law"], finding["article"], source_articles
        )
        categories[(category, detail)] += 1
        if len(unresolved_details) < 5:
            unresolved_details.append(
                {
                    "finding_id": finding["id"],
                    "review_id": finding["review_id"],
                    "law": finding["law"],
                    "article": finding["article"],
                    "category": category,
                    "detail": detail,
                }
            )
    category_rows: list[dict[str, Any]] = []
    for category in sorted({item[0] for item in categories}):
        details = [
            {"detail": detail, "count": count}
            for (cat, detail), count in sorted(categories.items())
            if cat == category
        ]
        category_rows.append(
            {
                "category": category,
                "count": sum(item["count"] for item in details),
                "details": details,
            }
        )
    category_rows.sort(key=lambda item: (-item["count"], item["category"]))

    population = sorted(resolvable, key=lambda item: item["id"])
    rng = random.Random(seed)
    k = min(max(sample_count, 0), len(population))
    chosen = rng.sample(population, k) if k else []
    samples: list[dict[str, Any]] = []
    for finding in chosen:
        article = source_articles[(finding["law"], finding["article"])]
        content_sha = sha256_text(str(article["content"]))
        samples.append(
            {
                "finding_id": finding["id"],
                "review_id": finding["review_id"],
                "law": finding["law"],
                "article": finding["article"],
                "law_article_id": article["id"],
                "corpus_version": article["corpus_version"],
                "content_sha256": content_sha,
                "content_sha256_prefix": content_sha[:SHA_PREFIX_LEN],
                "restored_resolved": False,
                "content_sha256_unchanged": False,
            }
        )

    with closing(connect_readonly(final_db)) as conn:
        final_findings = _load_findings(conn)
        final_articles = _load_article_map(conn)
        for sample in samples:
            row = conn.execute(
                "SELECT a.id, a.content FROM findings f "
                "JOIN law_articles a ON a.law_name = f.law AND a.article_no = f.article "
                "WHERE f.id = ? AND a.id = ? ORDER BY a.id",
                (sample["finding_id"], sample["law_article_id"]),
            ).fetchone()
            if row is not None:
                sample["restored_resolved"] = True
                sample["content_sha256_unchanged"] = (
                    sha256_text(str(row["content"] or "")) == sample["content_sha256"]
                )

    source_resolved_ids = {item["id"] for item in resolvable}
    final_resolved_ids = {
        item["id"] for item in final_findings if (item["law"], item["article"]) in final_articles
    }
    resolution_set_unchanged = source_resolved_ids == final_resolved_ids
    verified = sum(
        1
        for sample in samples
        if sample["restored_resolved"] and sample["content_sha256_unchanged"]
    )
    all_samples_ok = verified == len(samples)
    notes: list[str] = []
    if not source_findings:
        notes.append("findings 为空，没有可抽样的旧引用")
    elif not resolvable:
        notes.append("findings 中没有可解析到 law_articles 的旧引用，未抽样")
    elif not samples:
        notes.append("按参数 --sample-count 0 未抽样旧引用，仅核对可解析集合")
    elif len(samples) < sample_count:
        notes.append(
            f"可解析旧引用仅 {len(samples)} 条，少于 --sample-count {sample_count}，已抽样全部"
        )
    return {
        "total_findings": len(source_findings),
        "resolvable": len(resolvable),
        "unresolved": len(unresolved),
        "final_resolvable": len(final_resolved_ids),
        "final_unresolved": len(final_findings) - len(final_resolved_ids),
        "unresolved_categories": category_rows,
        "unresolved_examples": unresolved_details,
        "sample_count_requested": sample_count,
        "sampled": len(samples),
        "verified": verified,
        "seed": seed,
        "all_samples_ok": all_samples_ok,
        "resolution_set_unchanged": resolution_set_unchanged,
        "samples": samples,
        "notes": notes,
        "passed": all_samples_ok and resolution_set_unchanged,
    }


def sample_markdown_files(
    knowledge_root: Path, *, seed: int, count: int = KNOWLEDGE_SAMPLE_COUNT
) -> list[dict[str, Any]]:
    """从恢复后的 knowledge 随机抽 Markdown 文件，读取前 200 字作为可读性证据。"""
    if not knowledge_root.is_dir():
        return []
    markdown_files = sorted(
        path
        for path in knowledge_root.rglob("*")
        if path.is_file()
        and path.suffix.lower() == ".md"
        and TRASH_DIR_NAME not in path.relative_to(knowledge_root).parts
    )
    rng = random.Random(seed)
    chosen = (
        rng.sample(markdown_files, min(count, len(markdown_files)))
        if markdown_files and count > 0
        else []
    )
    samples: list[dict[str, Any]] = []
    for path in chosen:
        data = path.read_bytes()
        try:
            text = data.decode("utf-8")
            readable = True
        except UnicodeDecodeError:
            text = data.decode("utf-8", errors="replace")
            readable = False
        excerpt = re.sub(r"\s+", " ", text[:200]).strip()
        samples.append(
            {
                "path": path.relative_to(knowledge_root).as_posix(),
                "size_bytes": len(data),
                "readable": readable,
                "excerpt": excerpt,
            }
        )
    return samples


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "IDCA 桌面备份恢复演练：隔离备份 → Alembic 升级到 head → 从备份恢复 → "
            "再升级到 head，并核对 DB、历史报告、法规原件、文档关联、知识库与旧引用。"
        )
    )
    parser.add_argument(
        "--db", required=True, type=Path, help="源 SQLite 数据库文件（旧备份或当前库，只读）"
    )
    parser.add_argument(
        "--knowledge",
        type=Path,
        default=None,
        help="知识库目录，默认 <repo>/knowledge",
    )
    parser.add_argument(
        "--storage",
        type=Path,
        default=None,
        help="文档存储目录（var/storage），默认 <repo>/var/storage",
    )
    parser.add_argument(
        "--workdir",
        type=Path,
        default=None,
        help="隔离演练工作目录，默认 %%TEMP%%/idca-restore-drill-<timestamp>",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=None,
        help="Markdown 报告路径，默认 <workdir>/drill-report.md",
    )
    parser.add_argument(
        "--source-note",
        default="",
        help="写入报告与摘要的源说明（例如备份来源、日期、夹具说明）",
    )
    parser.add_argument(
        "--sample-count",
        type=int,
        default=5,
        help="随机抽样的旧引用条数，默认 5",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=20261230,
        help="旧引用/Markdown 抽样随机种子，默认 20261230",
    )
    return parser


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


# ---------------------------------------------------------------------------
# 演练主流程
# ---------------------------------------------------------------------------


@dataclass
class DrillRun:
    source_db: Path
    knowledge_src: Path
    storage_src: Path
    workdir: Path
    report_path: Path
    summary_path: Path
    source_note: str
    sample_count: int
    seed: int
    argv: list[str]
    repo_root: Path = field(default_factory=lambda: Path(__file__).resolve().parents[1])
    started_at: str = ""
    generated_at: str = ""
    environment: dict[str, Any] = field(default_factory=dict)
    expected_heads: list[str] = field(default_factory=list)
    checks: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)
    phases: dict[str, dict[str, Any]] = field(default_factory=dict)
    phase_extra: dict[str, dict[str, Any]] = field(default_factory=dict)
    durations: dict[str, float | None] = field(default_factory=dict)
    heads: dict[str, Any] = field(default_factory=dict)
    sqlite: dict[str, dict[str, Any]] = field(default_factory=dict)
    baseline_fk: list[list[Any]] = field(default_factory=list)
    counts: dict[str, dict[str, int | None]] = field(default_factory=dict)
    all_counts: dict[str, dict[str, int]] = field(default_factory=dict)
    counts_check: dict[str, Any] = field(default_factory=lambda: {"transitions": []})
    knowledge: dict[str, Any] = field(default_factory=dict)
    storage: dict[str, Any] = field(default_factory=dict)
    manifest: dict[str, Any] = field(default_factory=dict)
    reports: dict[str, Any] = field(default_factory=dict)
    law_originals: dict[str, Any] = field(default_factory=dict)
    documents: dict[str, Any] = field(default_factory=dict)
    citations: dict[str, Any] = field(default_factory=dict)
    passed: bool = False

    @classmethod
    def from_args(cls, args: argparse.Namespace, argv: list[str]) -> DrillRun:
        repo_root = Path(__file__).resolve().parents[1]
        source_db = args.db.expanduser().resolve()
        knowledge_src = (
            (args.knowledge if args.knowledge is not None else repo_root / "knowledge")
            .expanduser()
            .resolve()
        )
        storage_src = (
            (args.storage if args.storage is not None else repo_root / "var" / "storage")
            .expanduser()
            .resolve()
        )
        if args.workdir is not None:
            workdir = args.workdir.expanduser().resolve()
        else:
            timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            workdir = (Path(tempfile.gettempdir()) / f"idca-restore-drill-{timestamp}").resolve()
        report_path = (
            args.report.expanduser().resolve()
            if args.report is not None
            else workdir / "drill-report.md"
        )
        return cls(
            source_db=source_db,
            knowledge_src=knowledge_src,
            storage_src=storage_src,
            workdir=workdir,
            report_path=report_path,
            summary_path=workdir / "drill-summary.json",
            source_note=args.source_note,
            sample_count=args.sample_count,
            seed=args.seed,
            argv=argv,
            repo_root=repo_root,
        )

    # -- 记录辅助 ---------------------------------------------------------

    def add_check(
        self,
        check_id: str,
        name: str,
        passed: bool,
        detail: str,
        *,
        critical: bool = True,
    ) -> dict[str, Any]:
        entry = {
            "id": check_id,
            "name": name,
            "status": "PASS" if passed else "FAIL",
            "critical": critical,
            "detail": detail,
        }
        self.checks.append(entry)
        if not passed and critical:
            self.failures.append(f"{name}：{detail}")
        return entry

    def _decorate_sqlite(self, info: dict[str, Any]) -> dict[str, Any]:
        new_fk = new_fk_violations(self.baseline_fk, info["foreign_key_violations"])
        decorated = dict(info)
        decorated["foreign_key_violations"] = info["foreign_key_violations"][:FAILURE_EXAMPLE_LIMIT]
        decorated["new_foreign_key_violations"] = new_fk[:FAILURE_EXAMPLE_LIMIT]
        decorated["new_foreign_key_count"] = len(new_fk)
        return decorated

    def _sqlite_problems(self, info: dict[str, Any]) -> list[str]:
        problems: list[str] = []
        if not info["integrity_ok"]:
            problems.append(f"integrity_check 失败：{info['integrity'][:3]}")
        if info["alembic_versions_count"] != 1:
            problems.append(
                f"alembic_version 行数异常：{info['alembic_versions_count']}"
                f"（{info['alembic_versions']}）"
            )
        new_fk = new_fk_violations(self.baseline_fk, info["foreign_key_violations"])
        if new_fk:
            problems.append(f"新增外键关联问题 {len(new_fk)} 条：{new_fk[:3]}")
        return problems

    def _sqlite_detail(self, info: dict[str, Any], *, pre: bool = False) -> str:
        new_fk = [] if pre else new_fk_violations(self.baseline_fk, info["foreign_key_violations"])
        existing = len(info["foreign_key_violations"]) - len(new_fk)
        return (
            f"integrity={'ok' if info['integrity_ok'] else 'FAIL'}；"
            f"外键关联问题 {info['foreign_key_count']} 条"
            f"（既有 {max(existing, 0)}，新增 {len(new_fk)}）；"
            f"alembic_version={info['alembic_versions']}"
        )

    def _compare_counts(
        self,
        name: str,
        base_key: str,
        target_key: str,
        *,
        allow_new: bool,
    ) -> dict[str, Any]:
        result = compare_table_counts(
            self.all_counts[base_key],
            self.all_counts[target_key],
            allow_new=allow_new,
        )
        entry = {
            "name": name,
            "base": base_key,
            "target": target_key,
            "allow_new": allow_new,
            **result,
        }
        self.counts_check.setdefault("transitions", []).append(entry)
        return entry

    def _counts_detail(self, comparison: dict[str, Any]) -> str:
        if comparison["passed"]:
            new_tables = comparison["new_tables"]
            new_text = ""
            if new_tables:
                listed = "、".join(f"{name}（{count} 行）" for name, count in new_tables.items())
                new_text = f"；新增表 {len(new_tables)} 张：{listed}"
            return f"比对 {comparison['compared_tables']} 张既有表，行数全部一致{new_text}"
        violations = comparison["violations"]
        listed = "；".join(f"{item['table']}：{item['reason']}" for item in violations[:5])
        return f"计数异常 {len(violations)} 处：{listed}"

    # -- Alembic 调用 -----------------------------------------------------

    def _run_alembic(self, db_path: Path, *args: str, timeout: float = 300.0) -> dict[str, Any]:
        env = os.environ.copy()
        database_url = f"sqlite+aiosqlite:///{db_path.resolve().as_posix()}"
        env["IDCA_DATABASE_URL"] = database_url
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        command = [sys.executable, "-m", "alembic", *args]
        started = time.perf_counter()
        returncode: int | None = None
        stdout = ""
        stderr = ""
        error = ""
        try:
            completed = subprocess.run(
                command,
                cwd=str(self.repo_root),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            )
            returncode = completed.returncode
            stdout = completed.stdout or ""
            stderr = completed.stderr or ""
        except subprocess.TimeoutExpired as exc:
            error = f"超时（{timeout:.0f}s）"
            stdout = _coerce_output(exc.stdout)
            stderr = _coerce_output(exc.stderr)
        except OSError as exc:
            error = f"{type(exc).__name__}: {exc}"
        elapsed = time.perf_counter() - started
        return {
            "command": command,
            "args": list(args),
            "cwd": str(self.repo_root),
            "database_url": database_url,
            "returncode": returncode,
            "stdout": stdout,
            "stderr": stderr,
            "seconds": round(elapsed, 2),
            "error": error,
        }

    def _alembic_failure_text(self, result: dict[str, Any]) -> str:
        if result.get("error"):
            return str(result["error"])
        return (result.get("stderr") or result.get("stdout") or "").strip()[-400:]

    # -- 预检 -------------------------------------------------------------

    def _environment_info(self) -> dict[str, Any]:
        return {
            "repo_root": str(self.repo_root),
            "app_version": read_pyproject_version(self.repo_root / "pyproject.toml"),
            "python": platform.python_version(),
            "python_executable": sys.executable,
            "platform": platform.platform(),
            "alembic_package_version": package_version("alembic"),
            "generated_at": utc_now(),
        }

    def _preflight(self) -> bool:
        problems: list[str] = []
        if not self.source_db.is_file():
            problems.append(f"源数据库不存在或不是文件：{self.source_db}")
        if not self.knowledge_src.is_dir():
            problems.append(f"knowledge 输入目录不存在：{self.knowledge_src}")
        if not self.storage_src.is_dir():
            problems.append(f"storage 输入目录不存在：{self.storage_src}")
        workdir_ok = True
        try:
            self.workdir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            workdir_ok = False
            problems.append(f"无法创建工作目录 {self.workdir}：{exc}")
        if workdir_ok:
            stage_dirs = [self.workdir / name for name in STAGE_DIR_NAMES]
            for stage_dir in stage_dirs:
                for label, input_path in (
                    ("源数据库", self.source_db),
                    ("knowledge 输入", self.knowledge_src),
                    ("storage 输入", self.storage_src),
                ):
                    if is_within(input_path, stage_dir):
                        problems.append(f"{label}位于演练阶段目录内，拒绝清理：{input_path}")
            if not problems:
                for stage_dir in stage_dirs:
                    if stage_dir.exists():
                        try:
                            remove_tree(stage_dir)
                        except OSError as exc:
                            problems.append(f"无法清理旧阶段目录 {stage_dir}：{exc}")
        detail = (
            "；".join(problems)
            if problems
            else (f"源数据库、knowledge、storage 均存在；隔离工作目录就绪：{self.workdir}")
        )
        self.add_check("inputs", "输入文件、目录与隔离工作目录", not problems, detail)
        if problems:
            return False

        placeholder = self.workdir / "_alembic_heads_placeholder.db"
        result = self._run_alembic(placeholder, "heads")
        self.environment["alembic_heads"] = {
            "command": result["command"],
            "cwd": result["cwd"],
            "database_url": result["database_url"],
            "returncode": result["returncode"],
            "stdout": result["stdout"],
            "stderr": result["stderr"],
            "seconds": result["seconds"],
            "error": result["error"],
        }
        heads = parse_alembic_heads(result["stdout"]) or parse_alembic_heads(result["stderr"])
        self.expected_heads = heads
        self.environment["expected_heads"] = heads
        head_problems: list[str] = []
        if result.get("error"):
            head_problems.append(str(result["error"]))
        if result["returncode"] != 0:
            head_problems.append(
                f"alembic heads 返回码 {result['returncode']}：{self._alembic_failure_text(result)}"
            )
        if len(heads) != 1:
            head_problems.append(f"预期 head 数量为 {len(heads)}，应唯一：{heads}")
        if head_problems:
            detail = "；".join(head_problems)
        else:
            detail = (
                f"alembic heads = {heads[0]}（命令："
                f"{' '.join(result['command'])}，耗时 {result['seconds']:.2f}s）"
            )
        self.add_check("expected_head", "Alembic 预期 head 唯一", not head_problems, detail)
        return not head_problems

    # -- 阶段调度 ---------------------------------------------------------

    def _stage(self, key: str, func: Callable[[], str]) -> bool:
        label = PHASE_LABELS[key]
        started = time.perf_counter()
        before = len(self.checks)
        error = ""
        detail = ""
        try:
            detail = func()
        except Exception as exc:  # noqa: BLE001 - 演练需捕获任意异常并生成报告
            error = f"{type(exc).__name__}: {exc}"
            detail = f"阶段中断：{error}"
            self.failures.append(f"{label}：{detail}")
        elapsed = round(time.perf_counter() - started, 2)
        stage_checks = self.checks[before:]
        check_failed = any(item["critical"] and item["status"] == "FAIL" for item in stage_checks)
        ok = not error and not check_failed
        entry: dict[str, Any] = {
            "label": label,
            "status": "PASS" if ok else "FAIL",
            "seconds": elapsed,
            "detail": detail,
        }
        entry.update(self.phase_extra.get(key, {}))
        self.phases[key] = entry
        self.durations[key] = elapsed
        print(f"[{entry['status']}] {label}（{elapsed:.2f}s）", flush=True)
        return ok

    def _skip_stages(self, keys: tuple[str, ...]) -> None:
        for key in keys:
            if key in self.phases:
                continue
            self.phases[key] = {
                "label": PHASE_LABELS[key],
                "status": "SKIPPED",
                "seconds": None,
                "detail": "前置阶段失败，未执行",
            }
            self.durations[key] = None

    # -- 阶段 01：备份 ----------------------------------------------------

    def _stage_backup(self) -> str:
        stage = self.workdir / "01-backup"
        stage.mkdir(parents=True, exist_ok=True)
        source_info = inspect_sqlite(self.source_db)
        self.baseline_fk = source_info["foreign_key_violations"]
        self.sqlite["source"] = self._decorate_sqlite(source_info)
        self.heads["source"] = source_info["head"]
        source_all = all_table_counts(self.source_db)
        self.all_counts["source"] = source_all
        self.counts["source"] = key_counts(source_all)
        source_knowledge = tree_summary(self.knowledge_src)
        source_storage = tree_summary(self.storage_src)
        self.knowledge = {
            "source_root": str(self.knowledge_src),
            "source": source_knowledge,
        }
        self.storage = {
            "source_root": str(self.storage_src),
            "source": source_storage,
        }

        backup_db = stage / "var" / "idca.db"
        backup_sqlite(self.source_db, backup_db)
        source_db_sha = sha256_file(self.source_db)
        backup_db_sha = sha256_file(backup_db)
        source_db_size = self.source_db.stat().st_size
        backup_db_size = backup_db.stat().st_size

        copied_knowledge = copy_tree(
            self.knowledge_src,
            stage / "knowledge",
            exclude_dirs=(TRASH_DIR_NAME,),
        )
        copied_storage = copy_tree(self.storage_src, stage / "var" / "storage")
        backup_knowledge = tree_summary(stage / "knowledge")
        backup_storage = tree_summary(stage / "var" / "storage")
        self.knowledge["backup"] = backup_knowledge
        self.storage["backup"] = backup_storage

        backup_info = inspect_sqlite(backup_db)
        self.sqlite["backup"] = self._decorate_sqlite(backup_info)
        self.heads["backup"] = backup_info["head"]
        backup_all = all_table_counts(backup_db)
        self.all_counts["backup"] = backup_all
        self.counts["backup"] = key_counts(backup_all)

        db_problems: list[str] = []
        if backup_info["head"] != source_info["head"]:
            db_problems.append(
                f"备份 head={backup_info['head']} 与源 head={source_info['head']} 不一致"
            )
        if not backup_info["integrity_ok"]:
            db_problems.append(f"备份库 integrity_check 失败：{backup_info['integrity'][:3]}")
        new_fk = new_fk_violations(self.baseline_fk, backup_info["foreign_key_violations"])
        if new_fk:
            db_problems.append(f"备份库新增外键关联问题 {len(new_fk)} 条：{new_fk[:3]}")
        db_detail = (
            f"head={backup_info['head']}；integrity="
            f"{'ok' if backup_info['integrity_ok'] else 'FAIL'}；"
            f"外键关联问题 {backup_info['foreign_key_count']} 条（新增 {len(new_fk)}）；"
            f"源库 sha256={source_db_sha}（{source_db_size} 字节）；"
            f"备份 sha256={backup_db_sha}（{backup_db_size} 字节）"
        )
        if db_problems:
            db_detail = f"{'；'.join(db_problems)}；{db_detail}"
        self.add_check("backup_db", "01 一致性备份 DB", not db_problems, db_detail)

        comparison = self._compare_counts("源 → 01 备份", "source", "backup", allow_new=False)
        self.add_check(
            "backup_counts",
            "01 备份计数与源一致",
            comparison["passed"],
            self._counts_detail(comparison),
        )

        knowledge_ok = tree_signature(source_knowledge) == tree_signature(backup_knowledge)
        storage_ok = tree_signature(source_storage) == tree_signature(backup_storage)
        excluded = source_knowledge["excluded"]
        files_detail = (
            f"knowledge {backup_knowledge['files']} 文件 / "
            f"{backup_knowledge['md_files']} 个 md / {backup_knowledge['total_bytes']} 字节，"
            f"摘要 {backup_knowledge['digest']}（一致={'是' if knowledge_ok else '否'}）；"
            f"排除 .trash {excluded['files']} 文件 / {excluded['bytes']} 字节；"
            f"storage {backup_storage['files']} 文件 / {backup_storage['total_bytes']} 字节，"
            f"摘要 {backup_storage['digest']}（一致={'是' if storage_ok else '否'}）；"
            f"实际复制 {copied_knowledge['files']} 个 knowledge 文件和 "
            f"{copied_storage['files']} 个 storage 文件"
        )
        self.add_check(
            "backup_files",
            "01 knowledge/storage 备份摘要一致",
            knowledge_ok and storage_ok,
            files_detail,
        )

        manifest = {
            "schema": "idca-restore-drill-manifest/1",
            "generated_at": utc_now(),
            "source": {
                "db_path": str(self.source_db),
                "db_sha256": source_db_sha,
                "db_size_bytes": source_db_size,
                "knowledge_dir": str(self.knowledge_src),
                "storage_dir": str(self.storage_src),
            },
            "backup": {
                "db_path": str(backup_db),
                "db_sha256": backup_db_sha,
                "db_size_bytes": backup_db_size,
                "knowledge_dir": str(stage / "knowledge"),
                "storage_dir": str(stage / "var" / "storage"),
            },
            "head": backup_info["head"],
            "alembic_expected_heads": self.expected_heads,
            "key_table_counts": key_counts(backup_all),
            "all_table_counts": backup_all,
            "knowledge": {
                "source": source_knowledge,
                "backup": backup_knowledge,
                "copied": copied_knowledge,
            },
            "storage": {
                "source": source_storage,
                "backup": backup_storage,
                "copied": copied_storage,
            },
            "app_version": self.environment.get("app_version", "unknown"),
            "python": self.environment.get("python", ""),
            "command": self.argv,
        }
        manifest_path = stage / "manifest.json"
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        manifest_sha = sha256_file(manifest_path)
        loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
        required_keys = {
            "source",
            "backup",
            "head",
            "key_table_counts",
            "knowledge",
            "storage",
            "generated_at",
        }
        manifest_ok = required_keys <= set(loaded) and loaded["head"] == backup_info["head"]
        self.manifest = {
            "path": str(manifest_path),
            "sha256": manifest_sha,
            "generated_at": manifest["generated_at"],
            "source_db_path": str(self.source_db),
            "source_db_sha256": source_db_sha,
            "source_db_size_bytes": source_db_size,
            "backup_db_path": str(backup_db),
            "backup_db_sha256": backup_db_sha,
            "backup_db_size_bytes": backup_db_size,
            "backup_head": backup_info["head"],
            "knowledge_files": backup_knowledge["files"],
            "knowledge_md_files": backup_knowledge["md_files"],
            "knowledge_bytes": backup_knowledge["total_bytes"],
            "knowledge_digest": backup_knowledge["digest"],
            "storage_files": backup_storage["files"],
            "storage_bytes": backup_storage["total_bytes"],
            "storage_digest": backup_storage["digest"],
        }
        manifest_detail = (
            f"{manifest_path}；sha256={manifest_sha}；"
            f"包含 source/backup sha256、head、key_table_counts、"
            f"all_table_counts、knowledge/storage 摘要"
        )
        self.add_check("manifest", "01 备份 manifest 生成", manifest_ok, manifest_detail)

        return (
            f"DB 备份完成（head={backup_info['head']}，{backup_db_size} 字节）；"
            f"knowledge {backup_knowledge['files']} 文件；"
            f"storage {backup_storage['files']} 文件；manifest {manifest_sha[:16]}…"
        )

    # -- 阶段 02：升级 ----------------------------------------------------

    def _stage_upgrade(self) -> str:
        backup_stage = self.workdir / "01-backup"
        stage = self.workdir / "02-upgrade"
        stage.mkdir(parents=True, exist_ok=True)
        backup_db = backup_stage / "var" / "idca.db"
        upgraded_db = stage / "var" / "idca.db"
        upgraded_db.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(backup_db, upgraded_db)
        copy_tree(backup_stage / "knowledge", stage / "knowledge")
        copy_tree(backup_stage / "var" / "storage", stage / "var" / "storage")

        copied_sha = sha256_file(upgraded_db)
        copied_knowledge = tree_summary(stage / "knowledge")
        copied_storage = tree_summary(stage / "var" / "storage")
        copy_problems: list[str] = []
        if copied_sha != self.manifest.get("backup_db_sha256"):
            copy_problems.append("复制后的 DB sha256 与 01-backup 不一致")
        if tree_signature(copied_knowledge) != tree_signature(self.knowledge.get("backup")):
            copy_problems.append("复制后的 knowledge 摘要与 01-backup 不一致")
        if tree_signature(copied_storage) != tree_signature(self.storage.get("backup")):
            copy_problems.append("复制后的 storage 摘要与 01-backup 不一致")
        self.add_check(
            "upgrade_copy",
            "02 备份目录完整复制",
            not copy_problems,
            (
                f"DB sha256={copied_sha}；knowledge {copied_knowledge['files']} 文件；"
                f"storage {copied_storage['files']} 文件"
                + (f"；问题：{'；'.join(copy_problems)}" if copy_problems else "")
            ),
        )

        pre_info = inspect_sqlite(upgraded_db)
        pre_head = pre_info["head"]
        expected_head = self.expected_heads[0]
        migration_needed = pre_head != expected_head
        result = self._run_alembic(upgraded_db, "upgrade", "head")
        self.phase_extra["upgrade"] = {
            "alembic": result,
            "migration_needed": migration_needed,
            "pre_head": pre_head,
        }
        command_ok = result["returncode"] == 0 and not result.get("error")
        command_detail = (
            f"{' '.join(result['command'])}；cwd={result['cwd']}；"
            f"IDCA_DATABASE_URL={result['database_url']}；"
            f"返回码={result['returncode']}；耗时 {result['seconds']:.2f}s"
        )
        if not command_ok:
            command_detail += f"；错误：{self._alembic_failure_text(result)}"
        self.add_check(
            "upgrade_command", "02 Alembic upgrade head 执行成功", command_ok, command_detail
        )

        post_info = inspect_sqlite(upgraded_db)
        self.sqlite["upgraded"] = self._decorate_sqlite(post_info)
        self.heads["upgraded"] = post_info["head"]
        post_all = all_table_counts(upgraded_db)
        self.all_counts["upgraded"] = post_all
        self.counts["upgraded"] = key_counts(post_all)
        self.knowledge["upgraded"] = tree_summary(stage / "knowledge")
        self.storage["upgraded"] = tree_summary(stage / "var" / "storage")

        head_detail = (
            f"升级前 head={pre_head or '（无）'} → 升级后 head="
            f"{post_info['head'] or '（无）'}；预期 head={expected_head}"
        )
        if not migration_needed:
            head_detail += "；源已在当前 head，无需迁移（Alembic 空操作）"
        self.add_check(
            "upgrade_head",
            "02 升级后 head 等于 alembic heads",
            post_info["head"] == expected_head,
            head_detail,
        )

        upgrade_problems = self._sqlite_problems(post_info)
        upgrade_sqlite_detail = self._sqlite_detail(post_info)
        if upgrade_problems:
            upgrade_sqlite_detail = f"{'；'.join(upgrade_problems)}；{upgrade_sqlite_detail}"
        self.add_check(
            "upgrade_integrity",
            "02 升级后 SQLite 完整性与外键",
            not upgrade_problems,
            upgrade_sqlite_detail,
        )

        comparison = self._compare_counts(
            "01 备份 → 02 升级后", "backup", "upgraded", allow_new=True
        )
        self.add_check(
            "upgrade_counts",
            "02 升级不丢失既有表行数",
            comparison["passed"],
            self._counts_detail(comparison),
        )

        feature_present = EXPECTED_MIGRATION_FEATURE_TABLE in post_all
        feature_before = EXPECTED_MIGRATION_FEATURE_TABLE in self.all_counts["backup"]
        if expected_head == EXPECTED_HEAD_FOR_FEATURE:
            feature_ok = feature_present
            feature_detail = (
                f"0096→0099 升级特征表 {EXPECTED_MIGRATION_FEATURE_TABLE}："
                f"升级前存在={'是' if feature_before else '否'}，"
                f"升级后存在={'是' if feature_present else '否'}"
                + (
                    f"（{post_all[EXPECTED_MIGRATION_FEATURE_TABLE]} 行）"
                    if feature_present
                    else ""
                )
            )
        else:
            feature_ok = True
            feature_detail = (
                f"预期 head={expected_head} 非 {EXPECTED_HEAD_FOR_FEATURE}，不强制要求 "
                f"{EXPECTED_MIGRATION_FEATURE_TABLE}；实际存在="
                f"{'是' if feature_present else '否'}"
            )
        self.add_check(
            "upgrade_feature",
            "02 升级特征表 revision_finding_dispositions 存在",
            feature_ok,
            feature_detail,
        )

        return (
            f"{pre_head or '（无）'} → {post_info['head'] or '（无）'}；"
            f"alembic {result['seconds']:.2f}s；迁移需要={'是' if migration_needed else '否'}；"
            f"新增表：{'、'.join(comparison['new_tables']) or '无'}"
        )

    # -- 阶段 03：恢复 + 再升级 -------------------------------------------

    def _stage_restore(self) -> str:
        backup_stage = self.workdir / "01-backup"
        stage = self.workdir / "03-restore"
        stage.mkdir(parents=True, exist_ok=True)
        backup_db = backup_stage / "var" / "idca.db"
        restored_db = stage / "var" / "idca.db"
        restored_db.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(backup_db, restored_db)
        copy_tree(backup_stage / "knowledge", stage / "knowledge")
        copy_tree(backup_stage / "var" / "storage", stage / "var" / "storage")

        restored_sha = sha256_file(restored_db)
        restored_knowledge = tree_summary(stage / "knowledge")
        restored_storage = tree_summary(stage / "var" / "storage")
        self.knowledge["restored"] = restored_knowledge
        self.storage["restored"] = restored_storage

        restore_problems: list[str] = []
        if restored_sha != self.manifest.get("backup_db_sha256"):
            restore_problems.append("恢复后的 DB sha256 与 01-backup 不一致")
        if tree_signature(restored_knowledge) != tree_signature(self.knowledge.get("backup")):
            restore_problems.append("恢复后的 knowledge 摘要与 01-backup 不一致")
        if tree_signature(restored_storage) != tree_signature(self.storage.get("backup")):
            restore_problems.append("恢复后的 storage 摘要与 01-backup 不一致")
        self.add_check(
            "restore_files",
            "03 从 01-backup 完整恢复 DB/knowledge/storage",
            not restore_problems,
            (
                f"DB sha256={restored_sha}；knowledge {restored_knowledge['files']} 文件"
                f"（{restored_knowledge['total_bytes']} 字节）；storage "
                f"{restored_storage['files']} 文件（{restored_storage['total_bytes']} 字节）"
                + (f"；问题：{'；'.join(restore_problems)}" if restore_problems else "")
            ),
        )

        pre_info = inspect_sqlite(restored_db)
        self.sqlite["restored"] = self._decorate_sqlite(pre_info)
        self.heads["restored"] = pre_info["head"]
        pre_all = all_table_counts(restored_db)
        self.all_counts["restored"] = pre_all
        self.counts["restored"] = key_counts(pre_all)

        source_head = self.heads.get("source")
        self.add_check(
            "restore_head",
            "03 恢复后（升级前）head 等于源 head",
            pre_info["head"] == source_head,
            f"恢复后 head={pre_info['head'] or '（无）'}；源 head={source_head or '（无）'}",
        )

        restore_integrity_problems = self._sqlite_problems(pre_info)
        restore_integrity_detail = self._sqlite_detail(pre_info)
        if restore_integrity_problems:
            restore_integrity_detail = (
                f"{'；'.join(restore_integrity_problems)}；{restore_integrity_detail}"
            )
        self.add_check(
            "restore_integrity",
            "03 恢复后（升级前）SQLite 完整性与外键",
            not restore_integrity_problems,
            restore_integrity_detail,
        )

        comparison = self._compare_counts(
            "01 备份 → 03 恢复后（升级前）", "backup", "restored", allow_new=False
        )
        self.add_check(
            "restore_counts",
            "03 恢复后计数与备份一致",
            comparison["passed"],
            self._counts_detail(comparison),
        )

        expected_head = self.expected_heads[0]
        migration_needed = pre_info["head"] != expected_head
        result = self._run_alembic(restored_db, "upgrade", "head")
        command_ok = result["returncode"] == 0 and not result.get("error")
        command_detail = (
            f"{' '.join(result['command'])}；cwd={result['cwd']}；"
            f"IDCA_DATABASE_URL={result['database_url']}；"
            f"返回码={result['returncode']}；耗时 {result['seconds']:.2f}s"
        )
        if not command_ok:
            command_detail += f"；错误：{self._alembic_failure_text(result)}"
        self.add_check(
            "restore_command",
            "03 恢复后再执行 Alembic upgrade head 成功",
            command_ok,
            command_detail,
        )

        final_info = inspect_sqlite(restored_db)
        self.sqlite["final"] = self._decorate_sqlite(final_info)
        self.heads["final"] = final_info["head"]
        final_all = all_table_counts(restored_db)
        self.all_counts["final"] = final_all
        self.counts["final"] = key_counts(final_all)
        self.knowledge["final"] = tree_summary(stage / "knowledge")
        self.storage["final"] = tree_summary(stage / "var" / "storage")
        self.phase_extra["restore"] = {
            "alembic": result,
            "migration_needed": migration_needed,
            "pre_head": pre_info["head"],
            "post_head": final_info["head"],
        }

        final_head_detail = (
            f"恢复后（升级前）head={pre_info['head'] or '（无）'} → "
            f"最终 head={final_info['head'] or '（无）'}；预期 head={expected_head}"
        )
        if not migration_needed:
            final_head_detail += "；恢复库已在当前 head，无需迁移（Alembic 空操作）"
        self.add_check(
            "final_head",
            "03 最终 head 等于 alembic heads",
            final_info["head"] == expected_head,
            final_head_detail,
        )

        final_integrity_problems = self._sqlite_problems(final_info)
        final_integrity_detail = self._sqlite_detail(final_info)
        if final_integrity_problems:
            final_integrity_detail = (
                f"{'；'.join(final_integrity_problems)}；{final_integrity_detail}"
            )
        self.add_check(
            "final_integrity",
            "03 最终 SQLite 完整性与外键",
            not final_integrity_problems,
            final_integrity_detail,
        )

        cmp_restored_final = self._compare_counts(
            "03 恢复后（升级前）→ 03 最终（升级后）", "restored", "final", allow_new=True
        )
        cmp_backup_final = self._compare_counts(
            "01 备份 → 03 最终（升级后）", "backup", "final", allow_new=True
        )
        final_counts_ok = cmp_restored_final["passed"] and cmp_backup_final["passed"]
        final_counts_detail = (
            f"恢复库→最终：{self._counts_detail(cmp_restored_final)}；"
            f"备份→最终：{self._counts_detail(cmp_backup_final)}"
        )
        self.add_check(
            "final_counts",
            "03 最终计数不丢失既有表行数",
            final_counts_ok,
            final_counts_detail,
        )

        return (
            f"恢复后（升级前）head={pre_info['head'] or '（无）'}；"
            f"再升级后 head={final_info['head'] or '（无）'}；"
            f"alembic {result['seconds']:.2f}s；迁移需要={'是' if migration_needed else '否'}"
        )

    # -- 最终业务核对 -----------------------------------------------------

    def _stage_final_checks(self) -> str:
        root = self.workdir / "03-restore"
        final_db = root / "var" / "idca.db"

        self.reports = check_report_snapshots(final_db)
        formats = "、".join(f"{fmt} {count}" for fmt, count in self.reports["formats"].items())
        reports_detail = (
            f"report_snapshots {self.reports['total']} 条；校验通过 "
            f"{self.reports['verified']}，失败 {self.reports['failed']}；格式分布："
            f"{formats or '无'}"
        )
        if self.reports["total"] == 0:
            reports_detail = "未包含可核验历史报告（report_snapshots 0 条）"
        elif self.reports["failed"]:
            failed_ids = "、".join(item["id"] for item in self.reports["failures"][:3])
            reports_detail += f"；失败示例：{failed_ids}"
        self.add_check(
            "reports",
            "历史报告快照：sha256/size_bytes/review/格式魔数",
            self.reports["passed"],
            reports_detail,
        )

        self.law_originals = check_law_originals(final_db)
        originals_detail = (
            f"law_originals {self.law_originals['total']} 条；匹配 "
            f"{self.law_originals['matched']}，不匹配 {self.law_originals['mismatched']}；"
            f"共校验 {self.law_originals['bytes_checked']} 字节"
        )
        if self.law_originals["mismatched"]:
            examples = "、".join(item["id"] for item in self.law_originals["examples"][:3])
            originals_detail += f"；不匹配示例：{examples}"
        self.add_check(
            "law_originals",
            "法规原件：content sha256 与 size_bytes",
            self.law_originals["passed"],
            originals_detail,
        )

        self.documents = check_document_links(root, final_db)
        documents_detail = (
            f"documents {self.documents['total']} 条；存在且大小一致 "
            f"{self.documents['ok']}，缺失 {self.documents['missing']}，大小不一致 "
            f"{self.documents['size_mismatch']}，非法路径 {self.documents['invalid_path']}；"
            f"storage 文件 {self.documents['storage_files']} 个，未被 DB 引用 "
            f"{self.documents['orphan_files']} 个（既有孤儿提示，非失败）"
        )
        if self.documents["failure_count"]:
            examples = "、".join(item["id"] for item in self.documents["failures"][:3])
            documents_detail += f"；失败示例：{examples}"
        self.add_check(
            "documents",
            "文档原件关联：storage_path 存在且 size_bytes 一致",
            self.documents["passed"],
            documents_detail,
        )

        stage_keys = ("source", "backup", "upgraded", "restored", "final")
        knowledge_signatures = {key: tree_signature(self.knowledge.get(key)) for key in stage_keys}
        knowledge_baseline = knowledge_signatures["source"]
        knowledge_mismatched = [
            key
            for key, signature in knowledge_signatures.items()
            if knowledge_baseline is None or signature != knowledge_baseline
        ]
        md_samples = sample_markdown_files(
            root / "knowledge", seed=self.seed, count=KNOWLEDGE_SAMPLE_COUNT
        )
        unreadable = [item["path"] for item in md_samples if not item["readable"]]
        self.knowledge["md_samples"] = md_samples
        self.knowledge["stage_signatures"] = knowledge_signatures
        self.knowledge["consistent"] = not knowledge_mismatched
        source_knowledge = self.knowledge.get("source") or {}
        excluded = source_knowledge.get("excluded") or {}
        knowledge_detail = (
            f"5 个检查点（源/备份/02 升级后/03 恢复后/03 最终）摘要一致："
            f"{'是' if not knowledge_mismatched else '否'}；"
            f"{source_knowledge.get('files', 0)} 文件 / "
            f"{source_knowledge.get('md_files', 0)} 个 md / "
            f"{source_knowledge.get('total_bytes', 0)} 字节；"
            f"摘要={source_knowledge.get('digest', '')}；"
            f"排除 .trash {excluded.get('files', 0)} 文件 / "
            f"{excluded.get('bytes', 0)} 字节；"
            f"抽样 {len(md_samples)} 个 Markdown 可读 "
            f"{len(md_samples) - len(unreadable)}/{len(md_samples)}"
        )
        if knowledge_mismatched:
            knowledge_detail += f"；摘要不一致检查点：{'、'.join(knowledge_mismatched)}"
        if unreadable:
            knowledge_detail += f"；无法按 UTF-8 读取：{'、'.join(unreadable)}"
        self.add_check(
            "knowledge",
            "知识库 Markdown：5 个检查点计数/字节/聚合摘要一致且抽样可读",
            not knowledge_mismatched and not unreadable,
            knowledge_detail,
        )

        storage_signatures = {key: tree_signature(self.storage.get(key)) for key in stage_keys}
        storage_baseline = storage_signatures["source"]
        storage_mismatched = [
            key
            for key, signature in storage_signatures.items()
            if storage_baseline is None or signature != storage_baseline
        ]
        self.storage["stage_signatures"] = storage_signatures
        self.storage["consistent"] = not storage_mismatched
        source_storage = self.storage.get("source") or {}
        storage_detail = (
            f"5 个检查点摘要一致：{'是' if not storage_mismatched else '否'}；"
            f"{source_storage.get('files', 0)} 文件 / "
            f"{source_storage.get('total_bytes', 0)} 字节；"
            f"摘要={source_storage.get('digest', '')}"
        )
        if storage_mismatched:
            storage_detail += f"；摘要不一致检查点：{'、'.join(storage_mismatched)}"
        self.add_check(
            "storage",
            "storage 文件：5 个检查点计数/字节/聚合摘要一致",
            not storage_mismatched,
            storage_detail,
        )

        self.citations = check_citations(
            self.source_db, final_db, seed=self.seed, sample_count=self.sample_count
        )
        citations = self.citations
        categories = "；".join(
            f"{item['category']} {item['count']} 条" for item in citations["unresolved_categories"]
        )
        citations_detail = (
            f"findings {citations['total_findings']} 条；可解析 "
            f"{citations['resolvable']}，不可解析 {citations['unresolved']}"
            + (f"（{categories}）" if categories else "")
            + f"；随机抽样 {citations['sampled']} 条（seed={self.seed}，请求 "
            f"{self.sample_count} 条），恢复后全部可解析且正文 sha256 未变："
            f"{citations['verified']}/{citations['sampled']}；"
            f"可解析 finding 集合与源库一致："
            f"{'是' if citations['resolution_set_unchanged'] else '否'}"
        )
        if citations["notes"]:
            citations_detail += f"；说明：{'；'.join(citations['notes'])}"
        self.add_check(
            "citations",
            "随机旧引用：恢复后可解析且正文 sha256 未变",
            bool(citations["passed"]),
            citations_detail,
        )

        return (
            f"报告 {self.reports['total']} 条（通过 {self.reports['verified']}）；"
            f"法规原件 {self.law_originals['matched']}/{self.law_originals['total']}；"
            f"文档关联 {self.documents['ok']}/{self.documents['total']}；"
            f"旧引用抽样 {citations['verified']}/{citations['sampled']}"
        )

    # -- 汇总 -------------------------------------------------------------

    def _collect_warnings(self) -> list[str]:
        warnings: list[str] = []
        if self.baseline_fk:
            warnings.append(
                f"既有外键关联问题 {len(self.baseline_fk)} 条（源库已存在；"
                "各阶段未新增，按既有警告记录，不判恢复失败）"
            )
        reports = self.reports
        if reports and reports.get("total", 0) == 0:
            warnings.append("未包含可核验历史报告（report_snapshots 0 条）")
        originals = self.law_originals
        if originals and originals.get("total", 0) == 0:
            warnings.append("law_originals 无记录，未核验法规原件")
        documents = self.documents
        if documents.get("orphan_files"):
            examples = "、".join(documents.get("orphan_examples", [])[:3])
            warnings.append(
                f"storage 存在未被 DB 引用的文件 {documents['orphan_files']} 个"
                f"（既有孤儿，非失败）；示例：{examples}"
            )
        citations = self.citations
        if citations:
            unresolved = citations.get("unresolved", 0)
            if unresolved:
                categories = "；".join(
                    f"{item['category']} {item['count']} 条"
                    for item in citations.get("unresolved_categories", [])
                )
                warnings.append(
                    f"旧引用不可解析 {unresolved}/{citations.get('total_findings', 0)} 条"
                    f"（既有数据缺口，不判恢复失败）：{categories}"
                )
            if citations.get("total_findings", 0) > 0 and not citations.get("resolvable", 0):
                warnings.append("findings 中没有可解析到 law_articles 的旧引用，未抽样")
            if not citations.get("sampled", 0) and citations.get("resolvable", 0):
                warnings.append("按参数 --sample-count 0 未抽样旧引用（仅核对可解析集合）")
            sampled = citations.get("sampled", 0)
            if 0 < sampled < self.sample_count:
                warnings.append(
                    f"可解析旧引用仅 {sampled} 条，少于 --sample-count "
                    f"{self.sample_count}，已抽样全部"
                )
        expected = self.expected_heads
        if expected and expected[0] != EXPECTED_HEAD_FOR_FEATURE:
            warnings.append(
                f"当前预期 head 为 {expected[0]}，与脚本内置的 0099 升级特征表检查"
                f"（{EXPECTED_HEAD_FOR_FEATURE}）不同；该特征检查按不适用处理"
            )
        return warnings

    def _phase_summary(self) -> dict[str, Any]:
        phases: dict[str, Any] = {}
        for key in PHASE_KEYS:
            entry = self.phases.get(key)
            if entry is None:
                entry = {
                    "label": PHASE_LABELS[key],
                    "status": "SKIPPED",
                    "seconds": None,
                    "detail": "前置阶段失败，未执行",
                }
            phases[key] = entry
        return phases

    def build_summary(self) -> dict[str, Any]:
        self.generated_at = utc_now()
        self.warnings = self._collect_warnings()
        self.failures = list(dict.fromkeys(self.failures))
        self.passed = not self.failures and not any(
            item["critical"] and item["status"] == "FAIL" for item in self.checks
        )
        phases = self._phase_summary()
        upgrade_alembic = (phases.get("upgrade") or {}).get("alembic") or {}
        restore_alembic = (phases.get("restore") or {}).get("alembic") or {}
        durations = {
            "backup": self.durations.get("backup"),
            "upgrade": self.durations.get("upgrade"),
            "restore": self.durations.get("restore"),
            "final_checks": self.durations.get("final_checks"),
            "alembic_upgrade_02": upgrade_alembic.get("seconds"),
            "alembic_upgrade_03": restore_alembic.get("seconds"),
            "total": self.durations.get("total"),
        }
        counts: dict[str, dict[str, int | None]] = {}
        for stage_key in ("source", "backup", "upgraded", "restored", "final"):
            if stage_key in self.counts:
                counts[stage_key] = self.counts[stage_key]
        counts_check = dict(self.counts_check)
        counts_check["passed"] = all(item["passed"] for item in counts_check.get("transitions", []))
        summary: dict[str, Any] = {
            "schema": "idca-restore-drill-summary/1",
            "generated_at": self.generated_at,
            "passed": self.passed,
            "status": "PASS" if self.passed else "FAIL",
            "exit_code": 0 if self.passed else 1,
            "source_note": self.source_note,
            "command": {
                "argv": self.argv,
                "db": str(self.source_db),
                "knowledge": str(self.knowledge_src),
                "storage": str(self.storage_src),
                "workdir": str(self.workdir),
                "report": str(self.report_path),
                "sample_count": self.sample_count,
                "seed": self.seed,
            },
            "paths": {
                "db": str(self.source_db),
                "knowledge": str(self.knowledge_src),
                "storage": str(self.storage_src),
                "workdir": str(self.workdir),
                "report": str(self.report_path),
                "summary": str(self.summary_path),
            },
            "environment": self.environment,
            "heads": {
                "source": self.heads.get("source"),
                "backup": self.heads.get("backup"),
                "upgraded": self.heads.get("upgraded"),
                "restored": self.heads.get("restored"),
                "final": self.heads.get("final"),
                "expected": self.expected_heads,
            },
            "phases": phases,
            "durations_seconds": durations,
            "checks": self.checks,
            "warnings": self.warnings,
            "failures": self.failures,
            "counts": counts,
            "key_tables": list(KEY_TABLES),
            "counts_check": counts_check,
            "sqlite": self.sqlite,
            "manifest": self.manifest,
            "reports": self.reports,
            "law_originals": self.law_originals,
            "documents": self.documents,
            "knowledge": self.knowledge,
            "storage": self.storage,
            "citations": self.citations,
            "samples": (self.citations or {}).get("samples", []),
            "not_covered": list(NOT_COVERED),
            "report_path": str(self.report_path),
            "summary_path": str(self.summary_path),
        }
        return summary

    # -- Markdown 报告 ----------------------------------------------------

    def build_report(self, summary: dict[str, Any]) -> str:
        lines: list[str] = []
        add = lines.append
        heads = summary["heads"]
        checks = summary["checks"]
        check_by_id = {item["id"]: item for item in checks}
        passed = summary["passed"]
        add("# IDCA 桌面备份恢复演练报告")
        add("")
        add(f"**总体结论：{'PASS' if passed else 'FAIL'}**")
        add("")
        add("## 摘要")
        add("")
        add(f"- 生成时间：{summary['generated_at']}")
        add(f"- 源说明（--source-note）：{summary.get('source_note') or '（未提供）'}")
        add(f"- 演练工作目录：`{summary['paths']['workdir']}`")
        add(f"- 源数据库：`{summary['paths']['db']}`")
        add(f"- 知识库输入：`{summary['paths']['knowledge']}`")
        add(f"- 存储输入：`{summary['paths']['storage']}`")
        add(f"- 报告文件：`{summary['report_path']}`")
        add(f"- 摘要文件：`{summary['summary_path']}`")
        add(f"- 命令参数：`{' '.join(summary['command']['argv'])}`")
        add("")
        pass_count = sum(1 for item in checks if item["status"] == "PASS")
        fail_count = sum(1 for item in checks if item["status"] == "FAIL")
        expected_heads = ", ".join(heads.get("expected") or []) or "（未解析）"
        add("| 项目 | 结果 |")
        add("| --- | --- |")
        add(f"| 总体结论 | **{'PASS' if passed else 'FAIL'}** |")
        add(f"| 核对项 | {pass_count} 项 PASS / {fail_count} 项 FAIL |")
        add(f"| 警告/既有缺口 | {len(summary['warnings'])} 项 |")
        add(f"| 总耗时 | {format_seconds(summary['durations_seconds'].get('total'))} s |")
        add(
            f"| 源 head → 备份 head | {heads.get('source') or '（无）'} → "
            f"{heads.get('backup') or '（无）'} |"
        )
        add(f"| 升级后 head（02-upgrade） | {heads.get('upgraded') or '（无）'} |")
        add(f"| 恢复后 head（升级前） | {heads.get('restored') or '（无）'} |")
        add(f"| 最终 head（03-restore） | {heads.get('final') or '（无）'} |")
        add(f"| 预期 head（alembic heads） | {expected_heads} |")
        add("")
        if summary["failures"]:
            add("**关键失败：**")
            add("")
            for item in summary["failures"]:
                add(f"- {item}")
            add("")

        add("## 环境与版本")
        add("")
        env = summary["environment"]
        add("| 项目 | 值 |")
        add("| --- | --- |")
        add(f"| 代码版本（pyproject.toml） | {env.get('app_version', 'unknown')} |")
        add(f"| Python | {env.get('python', '')} |")
        add(f"| Python 可执行文件 | {md_cell(env.get('python_executable', ''))} |")
        add(f"| 平台 | {md_cell(env.get('platform', ''))} |")
        add(f"| 仓库根目录 | {md_cell(env.get('repo_root', ''))} |")
        add(f"| Alembic 包版本 | {env.get('alembic_package_version', '')} |")
        add(f"| 预期 head（alembic heads） | {expected_heads} |")
        add("")
        add("| 检查点 | Alembic head |")
        add("| --- | --- |")
        for key, label in (
            ("source", "源数据库（演练前）"),
            ("backup", "01 备份"),
            ("upgraded", "02 升级后"),
            ("restored", "03 恢复后（再升级前）"),
            ("final", "03 最终（再升级后）"),
        ):
            add(f"| {label} | {md_cell(heads.get(key) or '（无）')} |")
        add("")

        add("## 阶段结果")
        add("")
        add("| 阶段 | 结果 | 耗时(s) | 说明 |")
        add("| --- | --- | --- | --- |")
        for key in PHASE_KEYS:
            phase = summary["phases"].get(key)
            if phase is None:
                continue
            add(
                f"| {md_cell(phase.get('label', key))} | {phase['status']} | "
                f"{format_seconds(phase.get('seconds'))} | "
                f"{md_cell(phase.get('detail', ''))} |"
            )
        durations = summary["durations_seconds"]
        add("")
        add(
            "- Alembic `upgrade head`（02-upgrade）："
            f"{format_seconds(durations.get('alembic_upgrade_02'))} s"
        )
        add(
            "- Alembic `upgrade head`（03-restore）："
            f"{format_seconds(durations.get('alembic_upgrade_03'))} s"
        )
        add("")

        add("## 关键表计数")
        add("")
        add("计数列为各检查点数据库的实际行数；`不存在` 表示该库尚无此表。")
        add("")
        add("| 表 | 源库 | 01 备份 | 02 升级后 | 03 恢复（升级前） | 03 最终（升级后） |")
        add("| --- | --- | --- | --- | --- | --- |")
        counts_by_stage = summary.get("counts", {})
        for table in summary.get("key_tables", list(KEY_TABLES)):
            row = [table]
            for stage_key in ("source", "backup", "upgraded", "restored", "final"):
                value = counts_by_stage.get(stage_key, {}).get(table)
                row.append("不存在" if value is None else str(value))
            add("| " + " | ".join(md_cell(cell) for cell in row) + " |")
        add("")
        counts_check = summary.get("counts_check", {})
        add(
            "全表计数对比（含非关键表）："
            f"**{'PASS' if counts_check.get('passed') else 'FAIL'}**。"
            "既有表行数不得变化；新增表仅允许出现在升级/最终检查点。"
        )
        add("")
        add("| 对比 | 既有表数 | 结果 | 新增表 |")
        add("| --- | --- | --- | --- |")
        for item in counts_check.get("transitions", []):
            new_tables = "、".join(
                f"{name}（{count}）" for name, count in item.get("new_tables", {}).items()
            )
            add(
                f"| {md_cell(item['name'])} | {item['compared_tables']} | "
                f"{'PASS' if item['passed'] else 'FAIL'} | {md_cell(new_tables or '无')} |"
            )
        violation_rows: list[str] = []
        for item in counts_check.get("transitions", []):
            for violation in item.get("violations", []):
                violation_rows.append(
                    f"- {item['name']}：{violation['table']} {violation['reason']}"
                )
        if violation_rows:
            add("")
            for row in violation_rows[:20]:
                add(row)
        add("")

        add("## 业务核对")
        add("")
        add("| 核对项 | 结果 | 摘要 |")
        add("| --- | --- | --- |")
        for check_id, label in (
            ("reports", "历史报告快照"),
            ("law_originals", "法规原件"),
            ("documents", "文档原件关联"),
            ("knowledge", "知识库 Markdown"),
            ("citations", "随机旧引用"),
        ):
            item = check_by_id.get(check_id)
            if item is None:
                add(f"| {label} | SKIPPED | 前置阶段失败，未执行 |")
            else:
                add(f"| {label} | {item['status']} | {md_cell(item['detail'])} |")
        add("")

        add("### 历史报告快照")
        add("")
        reports = summary.get("reports") or {}
        if reports:
            formats = "、".join(
                f"{fmt} {count}" for fmt, count in reports.get("formats", {}).items()
            )
            add(
                f"- 总数 {reports.get('total', 0)}；校验通过 "
                f"{reports.get('verified', 0)}；失败 {reports.get('failed', 0)}；"
                f"格式分布：{formats or '无'}"
            )
            if reports.get("total", 0) == 0:
                add("- 未包含可核验历史报告（report_snapshots 0 条）。")
            for failure in reports.get("failures", []):
                add(
                    f"- 失败：{failure['id']}（{failure.get('format', '')}）"
                    f"：{'；'.join(failure.get('reasons', []))}"
                )
        else:
            add("- 未执行（前置阶段失败）。")
        add("")

        add("### 法规原件")
        add("")
        originals = summary.get("law_originals") or {}
        if originals:
            add(
                f"- 总数 {originals.get('total', 0)}；content 的 SHA-256 与 "
                f"size_bytes 全部匹配 {originals.get('matched', 0)}；不匹配 "
                f"{originals.get('mismatched', 0)}；共校验 "
                f"{originals.get('bytes_checked', 0)} 字节"
            )
            for example in originals.get("examples", []):
                add(f"- 不匹配示例：{example['id']}：{'；'.join(example.get('reasons', []))}")
        else:
            add("- 未执行（前置阶段失败）。")
        add("")

        add("### 文档原件关联")
        add("")
        documents = summary.get("documents") or {}
        if documents:
            add(
                f"- documents {documents.get('total', 0)} 条；存在且大小一致 "
                f"{documents.get('ok', 0)}；缺失 {documents.get('missing', 0)}；"
                f"大小不一致 {documents.get('size_mismatch', 0)}；非法路径 "
                f"{documents.get('invalid_path', 0)}"
            )
            add(
                f"- storage 文件 {documents.get('storage_files', 0)} 个；未被 DB 引用 "
                f"{documents.get('orphan_files', 0)} 个（既有孤儿提示，非失败）"
            )
            for failure in documents.get("failures", []):
                add(
                    f"- 失败：{failure.get('id', '')}：{failure.get('reason', '')}"
                    f"（{failure.get('storage_path', '')}）"
                )
            if documents.get("orphan_examples"):
                add(
                    "- 孤儿示例："
                    + "、".join(f"`{path}`" for path in documents["orphan_examples"][:5])
                )
        else:
            add("- 未执行（前置阶段失败）。")
        add("")

        add("### 知识库 Markdown")
        add("")
        knowledge = summary.get("knowledge") or {}
        if knowledge:
            add("| 检查点 | 文件数 | md 文件数 | 总字节 | 聚合摘要（SHA-256） |")
            add("| --- | --- | --- | --- | --- |")
            for key, label in (
                ("source", "源 knowledge"),
                ("backup", "01 备份"),
                ("upgraded", "02 升级后"),
                ("restored", "03 恢复后"),
                ("final", "03 最终"),
            ):
                item = knowledge.get(key) or {}
                add(
                    f"| {label} | {item.get('files', '—')} | "
                    f"{item.get('md_files', '—')} | {item.get('total_bytes', '—')} | "
                    f"{md_cell(item.get('digest', '—'))} |"
                )
            excluded = (knowledge.get("source") or {}).get("excluded") or {}
            add("")
            add(
                f"- 排除 .trash：{excluded.get('files', 0)} 个文件 / "
                f"{excluded.get('bytes', 0)} 字节（排除目录名："
                f"{'、'.join(excluded.get('dir_names', [])) or '—'}）"
            )
            add(f"- 各阶段摘要一致：{'是' if knowledge.get('consistent') else '否'}")
            samples = knowledge.get("md_samples") or []
            if samples:
                add("")
                add("恢复后随机抽样 Markdown（前 200 字）：")
                add("")
                add("| 相对路径 | UTF-8 可读 | 前 200 字摘录 |")
                add("| --- | --- | --- |")
                for sample in samples:
                    add(
                        f"| {md_cell(sample['path'])} | "
                        f"{'是' if sample['readable'] else '否'} | "
                        f"{md_cell(sample['excerpt'])} |"
                    )
            storage = summary.get("storage") or {}
            if storage:
                source_storage = storage.get("source") or {}
                add("")
                add(
                    f"- storage 文件：{source_storage.get('files', 0)} 个 / "
                    f"{source_storage.get('total_bytes', 0)} 字节 / 摘要 "
                    f"{source_storage.get('digest', '—')}；5 个检查点一致："
                    f"{'是' if storage.get('consistent') else '否'}"
                )
        else:
            add("- 未执行（前置阶段失败）。")
        add("")

        add("### 旧引用抽样")
        add("")
        citations = summary.get("citations") or {}
        if citations:
            add(
                f"- findings {citations.get('total_findings', 0)} 条；可解析到 "
                f"law_articles {citations.get('resolvable', 0)} 条；不可解析 "
                f"{citations.get('unresolved', 0)} 条（既有数据缺口）"
            )
            add(
                f"- 随机抽样 {citations.get('sampled', 0)} 条（seed="
                f"{citations.get('seed')}，请求 "
                f"{citations.get('sample_count_requested')} 条）；恢复后可解析且"
                f"正文 sha256 未变 {citations.get('verified', 0)}/"
                f"{citations.get('sampled', 0)}；源库与恢复后可解析 finding 集合一致："
                f"{'是' if citations.get('resolution_set_unchanged') else '否'}"
            )
            for note in citations.get("notes", []):
                add(f"- 说明：{note}")
            samples = citations.get("samples") or []
            if samples:
                add("")
                add(
                    "| # | finding_id | review_id | 法规 | 条文 | law_article id | "
                    "corpus_version | content sha256 前缀 | 恢复后解析 | 内容未变 |"
                )
                add("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
                for index, sample in enumerate(samples, start=1):
                    add(
                        f"| {index} | {md_cell(sample['finding_id'])} | "
                        f"{md_cell(sample['review_id'])} | {md_cell(sample['law'])} | "
                        f"{md_cell(sample['article'])} | "
                        f"{md_cell(sample['law_article_id'])} | "
                        f"{md_cell(sample['corpus_version'])} | "
                        f"{md_cell(sample['content_sha256_prefix'])} | "
                        f"{'是' if sample['restored_resolved'] else '否'} | "
                        f"{'是' if sample['content_sha256_unchanged'] else '否'} |"
                    )
            else:
                add("")
                add("- 未抽取到旧引用样本。")
            categories = citations.get("unresolved_categories") or []
            if categories:
                add("")
                add("不可解析旧引用分类：")
                add("")
                add("| 分类 | 数量 | 原因明细 |")
                add("| --- | --- | --- |")
                for item in categories:
                    details = "；".join(
                        f"{detail['detail']}（{detail['count']}）"
                        for detail in item.get("details", [])
                    )
                    add(f"| {md_cell(item['category'])} | {item['count']} | {md_cell(details)} |")
                examples = citations.get("unresolved_examples") or []
                if examples:
                    add("")
                    add("不可解析示例（最多 5 条）：")
                    add("")
                    add("| finding_id | review_id | 法规 | 条文 | 分类 |")
                    add("| --- | --- | --- | --- | --- |")
                    for example in examples:
                        add(
                            f"| {md_cell(example['finding_id'])} | "
                            f"{md_cell(example['review_id'])} | "
                            f"{md_cell(example['law'])} | "
                            f"{md_cell(example['article'])} | "
                            f"{md_cell(example['category'])} |"
                        )
        else:
            add("- 未执行（前置阶段失败）。")
        add("")

        add("## 核对项明细")
        add("")
        add("| 编号 | 核对项 | 结果 | 说明 |")
        add("| --- | --- | --- | --- |")
        for item in checks:
            add(
                f"| {md_cell(item['id'])} | {md_cell(item['name'])} | "
                f"{item['status']} | {md_cell(item['detail'])} |"
            )
        add("")

        add("## 既有缺口与警告")
        add("")
        if summary["warnings"]:
            for warning in summary["warnings"]:
                add(f"- {warning}")
        else:
            add("- 无")
        add("")

        add("## 耗时")
        add("")
        add("| 阶段 | 耗时(s) |")
        add("| --- | --- |")
        for key, label in (
            ("backup", "01 备份"),
            ("upgrade", "02 升级（含复制与校验）"),
            ("restore", "03 恢复（含恢复校验与再升级）"),
            ("final_checks", "最终核对（业务核对）"),
            ("alembic_upgrade_02", "其中：Alembic upgrade head（02）"),
            ("alembic_upgrade_03", "其中：Alembic upgrade head（03 再升级）"),
            ("total", "总耗时"),
        ):
            add(f"| {label} | {format_seconds(durations.get(key))} |")
        add("")

        add("## 备份 manifest 摘要")
        add("")
        manifest = summary.get("manifest") or {}
        if manifest:
            add(f"- manifest 路径：`{manifest.get('path', '')}`")
            add(f"- manifest SHA-256：`{manifest.get('sha256', '')}`")
            add(f"- 生成时间：{manifest.get('generated_at', '')}")
            add(
                f"- 源 DB：`{manifest.get('source_db_path', '')}`"
                f"（SHA-256 `{manifest.get('source_db_sha256', '')}`，"
                f"{manifest.get('source_db_size_bytes', '')} 字节）"
            )
            add(
                f"- 备份 DB：`{manifest.get('backup_db_path', '')}`"
                f"（SHA-256 `{manifest.get('backup_db_sha256', '')}`，"
                f"{manifest.get('backup_db_size_bytes', '')} 字节）"
            )
            add(f"- 备份时 head：{manifest.get('backup_head') or '（无）'}")
            add(
                f"- knowledge：{manifest.get('knowledge_files', '')} 文件 / "
                f"{manifest.get('knowledge_md_files', '')} 个 md / "
                f"{manifest.get('knowledge_bytes', '')} 字节 / 摘要 "
                f"`{manifest.get('knowledge_digest', '')}`"
            )
            add(
                f"- storage：{manifest.get('storage_files', '')} 文件 / "
                f"{manifest.get('storage_bytes', '')} 字节 / 摘要 "
                f"`{manifest.get('storage_digest', '')}`"
            )
        else:
            add("- 未生成（前置阶段失败）。")
        add("")

        add("## Alembic 输出摘要")
        add("")
        for key, label in (("upgrade", "02-upgrade"), ("restore", "03-restore 再升级")):
            alembic = (summary["phases"].get(key) or {}).get("alembic")
            if not alembic:
                continue
            add(f"### {label}")
            add("")
            add(f"- 命令：`{' '.join(alembic['command'])}`")
            add(f"- cwd：`{alembic['cwd']}`")
            add(f"- IDCA_DATABASE_URL：`{alembic['database_url']}`")
            add(
                f"- 返回码：{alembic['returncode']}；耗时 "
                f"{format_seconds(alembic.get('seconds'))} s；"
                f"是否需要迁移：{'是' if summary['phases'][key].get('migration_needed') else '否'}"
            )
            add("")
            add("stdout：")
            add("")
            add("```text")
            add((alembic.get("stdout") or "").rstrip() or "（空）")
            add("```")
            add("")
            add("stderr：")
            add("")
            add("```text")
            add((alembic.get("stderr") or "").rstrip() or "（空）")
            add("```")
            add("")

        add("## 未覆盖项")
        add("")
        for item in summary.get("not_covered", []):
            add(f"- {item}")
        add("")
        return "\n".join(lines)

    # -- 写出与打印 -------------------------------------------------------

    def write_outputs(self) -> list[str]:
        errors: list[str] = []
        summary = self.build_summary()
        try:
            self.summary_path.parent.mkdir(parents=True, exist_ok=True)
            self.summary_path.write_text(
                json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        except (OSError, TypeError, ValueError) as exc:
            errors.append(f"写入摘要 {self.summary_path} 失败：{exc}")
        report = self.build_report(summary)
        try:
            self.report_path.parent.mkdir(parents=True, exist_ok=True)
            self.report_path.write_text(report, encoding="utf-8")
        except OSError as exc:
            errors.append(f"写入报告 {self.report_path} 失败：{exc}")
        return errors

    def print_summary(self, write_errors: list[str]) -> None:
        print("", flush=True)
        for item in self.checks:
            print(f"[{item['status']}] {item['name']}：{item['detail']}", flush=True)
        print("", flush=True)
        if self.warnings:
            print(f"警告/既有缺口（{len(self.warnings)} 项）：", flush=True)
            for warning in self.warnings:
                print(f"  - {warning}", flush=True)
        if self.failures:
            print(f"关键失败（{len(self.failures)} 项）：", flush=True)
            for failure in self.failures:
                print(f"  - {failure}", flush=True)
        if write_errors:
            for error in write_errors:
                print(f"[FAIL] {error}", file=sys.stderr, flush=True)
        durations = {
            "backup": self.durations.get("backup"),
            "upgrade": self.durations.get("upgrade"),
            "restore": self.durations.get("restore"),
            "final_checks": self.durations.get("final_checks"),
            "total": self.durations.get("total"),
        }
        duration_text = " / ".join(
            f"{label} {format_seconds(durations[key])}s"
            for key, label in (
                ("backup", "备份"),
                ("upgrade", "升级"),
                ("restore", "恢复"),
                ("final_checks", "最终核对"),
                ("total", "总计"),
            )
        )
        print(f"耗时：{duration_text}", flush=True)
        print(
            f"总体结论：{'PASS' if self.passed and not write_errors else 'FAIL'}；"
            f"报告：{self.report_path}；摘要：{self.summary_path}",
            flush=True,
        )

    # -- 运行 -------------------------------------------------------------

    def run(self) -> int:
        total_started = time.perf_counter()
        self.started_at = utc_now()
        self.environment = self._environment_info()
        print(
            f"IDCA 备份恢复演练：源={self.source_db}；工作目录={self.workdir}",
            flush=True,
        )
        if not self._preflight():
            self._skip_stages(PHASE_KEYS)
        else:
            backup_ok = self._stage("backup", self._stage_backup)
            if not backup_ok:
                self._skip_stages(("upgrade", "restore", "final_checks"))
            else:
                self._stage("upgrade", self._stage_upgrade)
                restore_ok = self._stage("restore", self._stage_restore)
                if restore_ok:
                    self._stage("final_checks", self._stage_final_checks)
                else:
                    self._skip_stages(("final_checks",))
        self.durations["total"] = round(time.perf_counter() - total_started, 2)
        write_errors = self.write_outputs()
        self.print_summary(write_errors)
        if write_errors:
            return 1
        return 0 if self.passed else 1


def _coerce_output(value: str | bytes | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def md_cell(value: Any) -> str:
    text = "" if value is None else str(value)
    text = text.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    text = text.replace("|", "\\|")
    return text


def format_seconds(value: float | None) -> str:
    if value is None:
        return "—"
    return f"{value:.2f}"


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.sample_count < 0:
        parser.error("--sample-count 必须 >= 0")
    raw_argv = list(sys.argv) if argv is None else ["backup_restore_drill.py", *argv]
    run = DrillRun.from_args(args, raw_argv)
    return run.run()


if __name__ == "__main__":
    _configure_stdio()
    sys.exit(main())
