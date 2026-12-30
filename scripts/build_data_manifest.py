#!/usr/bin/env python3
"""IDCA 数据清单（manifest）生成与校验。

从真实数据源计算规则、法规/案例、本地知识库与数据库计数，生成：

- ``docs/data-manifest.json``：机器可读清单（schema ``idca-data-manifest/1``）
- ``docs/data-snapshot.md``：由清单渲染的中文数据快照

用法::

    python scripts/build_data_manifest.py --generate [--root ROOT] [--db DB]
    python scripts/build_data_manifest.py --check    [--root ROOT] [--db DB]

``--check`` 会重新计算并与已存在的 manifest / snapshot 对比（忽略 ``generated_at``
与快照生成时间），同时校验 README 关键数字、版本源（``src/idca/__init__.py``、
``uv.lock``、README 版本徽章）以及 Alembic head / 数据库 ``alembic_version``。
校验失败时逐条列出 PASS/FAIL 并退出 1，不修改任何文件；``--generate`` 不校验
README / 版本源 / 数据库迁移是否一致（``--check`` 才校验），但会输出警告。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import tomllib
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import zip_longest
from pathlib import Path
from typing import Any

import yaml
from alembic.config import Config
from alembic.script import ScriptDirectory

DEFAULT_ROOT = Path(__file__).resolve().parents[1]

RULES_DIR_REL = Path("src/idca/rules/builtin")
KNOWLEDGE_DIR_REL = Path("knowledge")
ALEMBIC_DIR_REL = Path("alembic")
README_REL = Path("README.md")
PYPROJECT_REL = Path("pyproject.toml")
INIT_REL = Path("src/idca/__init__.py")
UV_LOCK_REL = Path("uv.lock")
MANIFEST_REL = Path("docs/data-manifest.json")
SNAPSHOT_REL = Path("docs/data-snapshot.md")
DEFAULT_DB_REL = Path("var/idca.db")

SCHEMA = "idca-data-manifest/1"
CASE_BASE_NAME = "案例查询 · 典型案例"
LAW_BASE_PREFIX = "法条查询"
ORIGINAL_BASE_MARK = "法律原件"
LAW_METADATA_SCHEMA = "idca-law-md-v1"
USAGE_MARK = "使用说明"
DATA_AI_DIR = "数据与人工智能"
TRASH_DIR = ".trash"

REQUIRED_TABLES = (
    "law_originals",
    "law_articles",
    "knowledge_bases",
    "knowledge_notes",
    "alembic_version",
)

FULL_TEXT_CASE_RE = re.compile(r"^### (?:本院认为|本院查明|裁判结果)", re.MULTILINE)
JUDGMENT_POINT_CASE_RE = re.compile(r"^### 裁判要点", re.MULTILINE)
SNAPSHOT_GENERATED_RE = re.compile(r"^- 生成时间（UTC）：.*$", re.MULTILINE)
README_PUNCTUATION = str.maketrans(
    {
        "，": ",",
        "、": ",",
        "；": ";",
        "：": ":",
        "（": "(",
        "）": ")",
        "　": " ",
    }
)


class ManifestError(RuntimeError):
    """数据源缺失、格式错误或统计口径不平衡。"""


@dataclass(frozen=True, slots=True)
class CheckResult:
    group: str
    name: str
    ok: bool
    detail: str = ""


@dataclass(frozen=True, slots=True)
class ReadmeRequirement:
    name: str
    pattern: str
    requirement: str


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _display_path(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


# ---------------------------------------------------------------------------
# 规则
# ---------------------------------------------------------------------------


def load_rules(root: Path) -> dict[str, Any]:
    """读取 ``src/idca/rules/builtin/*.yaml`` 并计算规则统计。"""

    rules_dir = root / RULES_DIR_REL
    if not rules_dir.is_dir():
        raise ManifestError(f"缺少规则目录：{RULES_DIR_REL.as_posix()}")
    files = sorted(rules_dir.glob("*.yaml"), key=lambda path: path.name)
    if not files:
        raise ManifestError(f"规则目录下没有 YAML 规则分册：{RULES_DIR_REL.as_posix()}")

    total = 0
    categories: set[str] = set()
    law_codes: set[str] = set()
    law_keys: set[str] = set()
    law_names: set[str] = set()
    rule_ids: set[str] = set()
    versions: set[str] = set()

    for path in files:
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
        except (OSError, yaml.YAMLError) as exc:
            raise ManifestError(f"规则分册无法解析：{path.name}：{exc}") from exc
        if not isinstance(data, dict):
            raise ManifestError(f"规则分册顶层必须是 YAML 映射：{path.name}")
        raw_version = data.get("version")
        version = str(raw_version).strip() if raw_version is not None else ""
        if not version:
            raise ManifestError(f"规则分册缺少 version：{path.name}")
        versions.add(version)
        rules = data.get("rules")
        if not isinstance(rules, list) or not rules:
            raise ManifestError(f"规则分册 rules 为空或不是列表：{path.name}")
        for index, rule in enumerate(rules, 1):
            if not isinstance(rule, dict):
                raise ManifestError(f"规则不是 YAML 映射：{path.name} 第 {index} 条")
            rule_id = str(rule.get("id") or "").strip()
            if not rule_id:
                raise ManifestError(f"规则缺少 id：{path.name} 第 {index} 条")
            if rule_id in rule_ids:
                raise ManifestError(f"规则 id 重复：{rule_id}（{path.name}）")
            rule_ids.add(rule_id)
            category = str(rule.get("category") or "").strip()
            if not category:
                raise ManifestError(f"规则缺少 category：{rule_id}（{path.name}）")
            categories.add(category)
            law_code = str(rule.get("law_code") or "").strip()
            law_name = str(rule.get("law") or "").strip()
            key = law_code or law_name
            if not key:
                raise ManifestError(f"规则缺少 law_code / law：{rule_id}（{path.name}）")
            if law_code:
                law_codes.add(law_code)
            law_keys.add(key)
            if law_name:
                law_names.add(law_name)
            total += 1

    if len(versions) != 1:
        raise ManifestError(f"规则分册 version 不一致：{'、'.join(sorted(versions))}")

    return {
        "yaml_files": len(files),
        "obligation_domains": len(files),
        "rules": total,
        "categories": len(categories),
        "core_laws": len(law_keys),
        "rule_set_versions": sorted(versions),
        "categories_list": sorted(categories),
        "core_law_keys": sorted(law_keys),
        "core_law_codes": sorted(law_codes),
        "core_law_names": sorted(law_names),
        "files": [path.name for path in files],
    }


# ---------------------------------------------------------------------------
# 知识库（本地 Markdown）
# ---------------------------------------------------------------------------


def _parse_frontmatter(text: str) -> tuple[dict[Any, Any], str]:
    """拆分 YAML frontmatter 与正文；无 frontmatter / 解析失败时返回空映射。"""

    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.splitlines(keepends=True)
    if not lines or lines[0].rstrip(" \t\r\n") != "---":
        return {}, normalized
    for index in range(1, len(lines)):
        if lines[index].strip() not in ("---", "..."):
            continue
        raw = "".join(lines[1:index])
        try:
            loaded = yaml.safe_load(raw) if raw.strip() else {}
        except yaml.YAMLError:
            return {}, normalized
        if loaded is None:
            loaded = {}
        if not isinstance(loaded, dict):
            return {}, normalized
        return loaded, "".join(lines[index + 1 :])
    return {}, normalized


def _frontmatter_tags(frontmatter: dict[Any, Any]) -> list[str]:
    raw = frontmatter.get("tags")
    if isinstance(raw, str):
        return [raw]
    if isinstance(raw, (list, tuple, set)):
        return [str(item) for item in raw if item is not None]
    return []


def load_knowledge(root: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    """扫描本地知识库，返回 (knowledge 段, cases 段)。"""

    knowledge_dir = root / KNOWLEDGE_DIR_REL
    if not knowledge_dir.is_dir():
        raise ManifestError(f"缺少知识库目录：{KNOWLEDGE_DIR_REL.as_posix()}")

    active_files: list[tuple[Path, tuple[str, ...]]] = []
    base_names: set[str] = set()
    for dirpath, dirnames, filenames in os.walk(knowledge_dir):
        current = Path(dirpath)
        dirnames[:] = sorted(
            name
            for name in dirnames
            if name != TRASH_DIR and not (current / name).is_symlink()
        )
        rel_dir = current.relative_to(knowledge_dir)
        if len(rel_dir.parts) == 3:
            base_names.add(rel_dir.parts[2])
        for filename in sorted(filenames):
            if Path(filename).suffix.lower() != ".md":
                continue
            active_files.append((current / filename, (rel_dir / filename).parts))
    active_files.sort(key=lambda item: tuple(part.casefold() for part in item[1]))

    law_notes = 0
    case_notes = 0
    usage_notes = 0
    usage_law_overlap = 0
    usage_case_overlap = 0
    data_ai_cases = 0
    full_text_cases = 0
    judgment_point_cases = 0
    unclassified: list[str] = []
    jurisdictions: set[str] = set()
    jurisdiction_subtags: set[str] = set()

    for path, rel_parts in active_files:
        try:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError as exc:
            raise ManifestError(f"无法读取知识库笔记：{path}：{exc}") from exc
        frontmatter, body = _parse_frontmatter(text)
        tags = _frontmatter_tags(frontmatter)
        base_name = rel_parts[2] if len(rel_parts) >= 4 else None
        is_usage = USAGE_MARK in path.name or any(USAGE_MARK in tag for tag in tags)
        is_law = frontmatter.get("law_metadata_schema") == LAW_METADATA_SCHEMA
        is_case_base = base_name == CASE_BASE_NAME

        if is_usage:
            usage_notes += 1
            usage_law_overlap += int(is_law)
            usage_case_overlap += int(is_case_base)
            continue
        if is_law:
            law_notes += 1
            raw_jurisdiction = frontmatter.get("jurisdiction")
            if isinstance(raw_jurisdiction, str) and raw_jurisdiction.strip():
                value = raw_jurisdiction.strip()
                jurisdiction_subtags.add(value)
                top = value.split("/", 1)[0].strip()
                if top:
                    jurisdictions.add(top)
            continue
        if is_case_base:
            case_notes += 1
            rel_to_base = rel_parts[3:]
            if any(part == DATA_AI_DIR for part in rel_to_base[:-1]):
                data_ai_cases += 1
            if FULL_TEXT_CASE_RE.search(body):
                full_text_cases += 1
            if JUDGMENT_POINT_CASE_RE.search(body):
                judgment_point_cases += 1
            continue
        unclassified.append("/".join(rel_parts))

    local_notes = len(active_files)
    if usage_law_overlap or usage_case_overlap:
        raise ManifestError(
            "使用说明笔记与法规/案例分类重叠："
            f"带法规元数据 {usage_law_overlap} 篇、位于案例分库 {usage_case_overlap} 篇；"
            "请调整文件名/tags 或移出法规、案例分库"
        )
    classified = law_notes + case_notes + usage_notes
    if unclassified or classified != local_notes:
        preview = "、".join(unclassified[:10]) or "（无）"
        suffix = f" 等 {len(unclassified)} 篇" if len(unclassified) > 10 else ""
        raise ManifestError(
            "本地笔记分类不平衡："
            f"法规 {law_notes} + 案例 {case_notes} + 使用说明 {usage_notes} = {classified}，"
            f"活动 .md 总数 {local_notes}；未分类 {len(unclassified)} 篇：{preview}{suffix}"
        )

    law_bases = sorted(name for name in base_names if name.startswith(LAW_BASE_PREFIX))
    original_bases = [name for name in law_bases if ORIGINAL_BASE_MARK in name]
    jurisdiction_bases = [name for name in law_bases if ORIGINAL_BASE_MARK not in name]

    knowledge = {
        "law_notes": law_notes,
        "case_notes": case_notes,
        "usage_notes": usage_notes,
        "unclassified_notes": len(unclassified),
        "local_bases": len(base_names),
        "local_notes": local_notes,
        "law_bases": len(law_bases),
        "jurisdiction_bases": len(jurisdiction_bases),
        "original_bases": len(original_bases),
        "jurisdictions": len(jurisdictions),
        "jurisdiction_subtags": len(jurisdiction_subtags),
        "law_base_names": law_bases,
        "local_base_names": sorted(base_names),
    }
    cases = {
        "cases": case_notes,
        "data_ai_cases": data_ai_cases,
        "full_text_cases": full_text_cases,
        "judgment_point_cases": judgment_point_cases,
    }
    return knowledge, cases


# ---------------------------------------------------------------------------
# 数据库（只读）
# ---------------------------------------------------------------------------


def connect_readonly(db_path: Path) -> sqlite3.Connection:
    if not db_path.is_file():
        raise ManifestError(
            f"数据库不存在：{db_path}（可用 --db 指定 SQLite 数据库；只读 mode=ro）"
        )
    uri = db_path.resolve().as_uri() + "?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True)
        conn.execute("PRAGMA query_only = ON")
    except sqlite3.Error as exc:
        raise ManifestError(f"无法以只读方式打开数据库：{db_path}：{exc}") from exc
    return conn


def _table_names(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    return {str(row[0]) for row in rows}


def _require_columns(conn: sqlite3.Connection, table: str, columns: tuple[str, ...]) -> None:
    existing = {str(row[1]) for row in conn.execute(f'PRAGMA table_info("{table}")')}
    missing = [column for column in columns if column not in existing]
    if missing:
        raise ManifestError(f"数据库表 {table} 缺少列：{'、'.join(missing)}")


def read_db_snapshot(db_path: Path) -> dict[str, Any]:
    """读取数据库计数；只读打开，不写入。"""

    conn = connect_readonly(db_path)
    try:
        tables = _table_names(conn)
        missing = [table for table in REQUIRED_TABLES if table not in tables]
        if missing:
            raise ManifestError(f"数据库缺少所需表：{'、'.join(missing)}（{db_path}）")
        _require_columns(conn, "law_originals", ("ext", "size_bytes"))
        _require_columns(conn, "law_articles", ("law_code",))
        _require_columns(conn, "alembic_version", ("version_num",))

        by_ext: dict[str, int] = {}
        ext_rows = conn.execute(
            "SELECT ext, COUNT(*) FROM law_originals GROUP BY ext"
        ).fetchall()
        for raw_ext, count in ext_rows:
            ext = str(raw_ext or "").strip().lower().lstrip(".")
            by_ext[ext] = by_ext.get(ext, 0) + int(count)
        originals = sum(by_ext.values())
        originals_bytes = int(
            conn.execute("SELECT COALESCE(SUM(size_bytes), 0) FROM law_originals").fetchone()[0]
        )

        law_code_rows = conn.execute(
            "SELECT DISTINCT law_code FROM law_articles "
            "WHERE law_code IS NOT NULL ORDER BY law_code"
        ).fetchall()
        structured_law_codes = [str(row[0]) for row in law_code_rows]
        structured_articles = int(
            conn.execute("SELECT COUNT(*) FROM law_articles").fetchone()[0]
        )

        cloud_bases = int(conn.execute("SELECT COUNT(*) FROM knowledge_bases").fetchone()[0])
        cloud_notes = int(conn.execute("SELECT COUNT(*) FROM knowledge_notes").fetchone()[0])
        registered_local_bases: int | None = None
        if "knowledge_local_bases" in tables:
            registered_local_bases = int(
                conn.execute("SELECT COUNT(*) FROM knowledge_local_bases").fetchone()[0]
            )
        alembic_versions = [
            str(row[0])
            for row in conn.execute(
                "SELECT version_num FROM alembic_version ORDER BY version_num"
            ).fetchall()
        ]

        return {
            "law_library": {
                "originals": originals,
                "originals_docx": by_ext.get("docx", 0),
                "originals_doc": by_ext.get("doc", 0),
                "originals_bytes": originals_bytes,
                "originals_by_ext": dict(sorted(by_ext.items())),
                "structured_laws": len(structured_law_codes),
                "structured_articles": structured_articles,
                "structured_law_codes": structured_law_codes,
            },
            "knowledge": {
                "cloud_bases": cloud_bases,
                "cloud_notes": cloud_notes,
                "registered_local_bases": registered_local_bases,
            },
            "alembic_versions": alembic_versions,
        }
    except ManifestError:
        raise
    except sqlite3.Error as exc:
        raise ManifestError(f"读取数据库失败（{db_path}）：{exc}") from exc
    finally:
        conn.close()


def read_db_alembic_versions(db_path: Path) -> list[str]:
    conn = connect_readonly(db_path)
    try:
        tables = _table_names(conn)
        if "alembic_version" not in tables:
            return []
        _require_columns(conn, "alembic_version", ("version_num",))
        return [
            str(row[0])
            for row in conn.execute(
                "SELECT version_num FROM alembic_version ORDER BY version_num"
            ).fetchall()
        ]
    except ManifestError:
        raise
    except sqlite3.Error as exc:
        raise ManifestError(f"读取数据库 alembic_version 失败（{db_path}）：{exc}") from exc
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 版本 / 迁移
# ---------------------------------------------------------------------------


def read_project_meta(root: Path) -> tuple[str, str]:
    """返回 ``(project.name, project.version)``。"""

    path = root / PYPROJECT_REL
    if not path.is_file():
        raise ManifestError(f"缺少版本源：{PYPROJECT_REL.as_posix()}")
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ManifestError(f"无法解析 {PYPROJECT_REL.as_posix()}：{exc}") from exc
    project = data.get("project")
    if not isinstance(project, dict):
        raise ManifestError(f"{PYPROJECT_REL.as_posix()} 缺少 [project]")
    name = project.get("name")
    version = project.get("version")
    if not isinstance(name, str) or not name.strip():
        raise ManifestError(f"{PYPROJECT_REL.as_posix()} 缺少 [project].name")
    if not isinstance(version, str) or not version.strip():
        raise ManifestError(f"{PYPROJECT_REL.as_posix()} 缺少 [project].version")
    return name.strip(), version.strip()


def read_version(root: Path) -> str:
    return read_project_meta(root)[1]


def load_migration_head(root: Path) -> str:
    alembic_dir = root / ALEMBIC_DIR_REL
    if not alembic_dir.is_dir():
        raise ManifestError(f"缺少迁移目录：{ALEMBIC_DIR_REL.as_posix()}")
    config = Config()
    config.set_main_option("script_location", str(alembic_dir).replace("%", "%%"))
    try:
        script = ScriptDirectory.from_config(config)
        heads = sorted(script.get_heads())
    except Exception as exc:  # Alembic 可能抛出多种解析异常
        raise ManifestError(
            f"无法从 {ALEMBIC_DIR_REL.as_posix()} 解析 Alembic head：{exc}"
        ) from exc
    if not heads:
        raise ManifestError("Alembic 迁移链没有 head")
    if len(heads) != 1:
        raise ManifestError(
            f"Alembic 迁移链应只有一个 head，实际 {len(heads)} 个：{'、'.join(heads)}"
        )
    return heads[0]


def read_init_version(root: Path) -> tuple[str | None, str]:
    path = root / INIT_REL
    if not path.is_file():
        return None, f"{INIT_REL.as_posix()} 不存在"
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return None, f"无法读取 {INIT_REL.as_posix()}：{exc}"
    match = re.search(r'^__version__\s*=\s*["\']([^"\']+)["\']', text, re.MULTILINE)
    if not match:
        return None, f"{INIT_REL.as_posix()} 未找到 __version__"
    return match.group(1), ""


def read_uv_lock_version(root: Path, project_name: str) -> tuple[str | None, str]:
    path = root / UV_LOCK_REL
    if not path.is_file():
        return None, f"{UV_LOCK_REL.as_posix()} 不存在"
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        return None, f"无法解析 {UV_LOCK_REL.as_posix()}：{exc}"
    packages = data.get("package")
    if not isinstance(packages, list):
        return None, f"{UV_LOCK_REL.as_posix()} 缺少 [[package]]"
    versions = sorted(
        {
            package.get("version")
            for package in packages
            if isinstance(package, dict)
            and package.get("name") == project_name
            and isinstance(package.get("version"), str)
        }
    )
    if not versions:
        return None, f"{UV_LOCK_REL.as_posix()} 未找到项目 {project_name} 的 package 记录"
    if len(versions) > 1:
        return None, f"{UV_LOCK_REL.as_posix()} 项目版本不唯一：{'、'.join(versions)}"
    return versions[0], ""


# ---------------------------------------------------------------------------
# manifest 计算
# ---------------------------------------------------------------------------


def build_manifest(
    root: Path, db_path: Path, *, generated_at: str | None = None
) -> dict[str, Any]:
    root = root.expanduser().resolve()
    if not root.is_dir():
        raise ManifestError(f"工作区不存在：{root}")
    db_path = db_path.expanduser().resolve()

    rules = load_rules(root)
    knowledge, cases = load_knowledge(root)
    version = read_version(root)
    migration_head = load_migration_head(root)
    database = read_db_snapshot(db_path)
    knowledge.update(database["knowledge"])
    db_display = _display_path(db_path, root)

    sources = {
        "rules": (
            "src/idca/rules/builtin/*.yaml；义务域=YAML 规则分册数；分类=规则 category 去重；"
            "核心法律/条例=按 law_code（缺省回退 law）去重；逐分册校验 version 一致、"
            "规则 id 唯一、分册非空"
        ),
        "knowledge": (
            "knowledge/<tenant>/<user>/<分库>/**/*.md，排除任何 .trash 目录；只读 frontmatter "
            "与正文标题，不解析法规正文语义；本地分库=活动分库目录名去重（含“默认知识库”）；"
            "本地笔记=活动 .md 总数；分类须满足 法规+案例+使用说明=本地笔记"
        ),
        "law_library": (
            "本地法规笔记=frontmatter 的 law_metadata_schema 为 idca-law-md-v1；"
            "法域类目=jurisdiction 按 / 取首段后去重；细分标签=jurisdiction 完整值去重；"
            "法条分库=名称以“法条查询”开头的分库，按名称是否含“法律原件”拆分为"
            "法域分库/法律原件库"
        ),
        "cases": (
            "案例 base=案例查询 · 典型案例；数据与人工智能专题=相对 base 路径的目录含"
            "“数据与人工智能”；判决全文=正文行首含 ### 本院认为/### 本院查明/### 裁判结果 "
            "任一；裁判要点=正文行首含 ### 裁判要点"
        ),
        "database": (
            f"{db_display}（SQLite 只读 mode=ro）；法规原件=law_originals 行数，"
            "DOCX/DOC 按 ext 归一化后计数，字节=SUM(size_bytes)；结构化法规/法条="
            "law_articles 的 distinct law_code / 行数；云端分库/笔记=knowledge_bases / "
            "knowledge_notes 行数；registered_local_bases=knowledge_local_bases 行数"
            "（仅供参考）"
        ),
        "version": (
            "pyproject.toml 的 [project].version 为基准；校验 src/idca/__init__.py、"
            "uv.lock 中项目版本、README 版本徽章"
        ),
        "migration": (
            "alembic/ 迁移链的唯一 head（Alembic ScriptDirectory）；--check 同时校验"
            "数据库 alembic_version"
        ),
    }

    return {
        "schema": SCHEMA,
        "generated_at": generated_at or utc_now(),
        "version": version,
        "migration_head": migration_head,
        "rules": rules,
        "law_library": database["law_library"],
        "cases": cases,
        "knowledge": knowledge,
        "sources": sources,
    }


# ---------------------------------------------------------------------------
# 渲染
# ---------------------------------------------------------------------------


def dump_manifest_json(manifest: dict[str, Any]) -> str:
    return json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"


def render_snapshot(manifest: dict[str, Any]) -> str:
    r = manifest["rules"]
    ll = manifest["law_library"]
    c = manifest["cases"]
    k = manifest["knowledge"]
    src = manifest["sources"]
    versions = "、".join(r["rule_set_versions"]) or "—"
    registered = k.get("registered_local_bases")
    registered_text = "—" if registered is None else str(registered)
    classified_total = k["law_notes"] + k["case_notes"] + k["usage_notes"]
    balance_text = "一致" if classified_total == k["local_notes"] else "不一致"
    ext_parts = [
        f"{ext or '(空)'} {count}" for ext, count in ll["originals_by_ext"].items()
    ]
    ext_text = "、".join(ext_parts) or "—"

    lines = [
        "<!-- 自动生成，勿手工编辑。由 scripts/build_data_manifest.py --generate 生成，"
        "--check 校验。 -->",
        "",
        "# 海晏 IDCA 数据快照",
        "",
        "> 自动生成，勿手工编辑。数据或规则变化后运行 "
        "`python scripts/build_data_manifest.py --generate` 重新生成，并用 "
        "`python scripts/build_data_manifest.py --check` 校验与 manifest、README、版本、"
        "迁移 head 的一致性。",
        "",
        f"- 生成时间（UTC）：{manifest['generated_at']}",
        f"- 项目版本：{manifest['version']}",
        f"- 迁移 head：`{manifest['migration_head']}`",
        f"- 机器可读清单：`docs/data-manifest.json`（schema `{manifest['schema']}`）",
        "",
        "## 规则",
        "",
        "| 指标 | 数值 | 口径 / 来源 |",
        "| --- | ---: | --- |",
        f"| 规则 YAML 分册 | {r['yaml_files']} | `src/idca/rules/builtin/*.yaml` |",
        f"| 义务域（obligation_domains） | {r['obligation_domains']} | 按 YAML 规则分册计，"
        f"对应 README“{r['obligation_domains']} 个义务域”口径 |",
        f"| 规则条数 | {r['rules']} | 各分册 `rules` 合计 |",
        f"| 规则分类（category 去重） | {r['categories']} | 规则 `category` 唯一值"
        "（与义务域口径不同） |",
        f"| 核心法律/条例 | {r['core_laws']} | 按 `law_code`（缺省回退 `law`）去重 |",
        f"| 规则集版本 | {versions} | 各分册 `version`（须一致） |",
        "",
        f"- 口径说明：**义务域 = YAML 规则分册数（{r['obligation_domains']}）**；"
        f"**规则分类 = `category` 去重（{r['categories']} 类）**。两种口径不同，"
        "分别列示，不混用。",
        f"- 规则分类（{r['categories']}）：{'、'.join(r['categories_list']) or '—'}",
        f"- 核心法律/条例（{r['core_laws']}）：{'、'.join(r['core_law_keys']) or '—'}",
        f"- 规则分册（{r['yaml_files']}）：{'、'.join(r['files']) or '—'}",
        "",
        "## 法规库",
        "",
        "| 指标 | 数值 | 口径 / 来源 |",
        "| --- | ---: | --- |",
        f"| 法规笔记 | {k['law_notes']} | frontmatter 的 `law_metadata_schema` 为 "
        f"`{LAW_METADATA_SCHEMA}` 的本地活动笔记 |",
        f"| 法域类目 | {k['jurisdictions']} | `jurisdiction` 按 `/` 取首段后去重 |",
        f"| 细分标签 | {k['jurisdiction_subtags']} | `jurisdiction` 完整值去重 |",
        f"| 法条分库 | {k['law_bases']} | 名称以“法条查询”开头的活动分库 |",
        f"| 法域分库 | {k['jurisdiction_bases']} | 法条分库中名称不含“法律原件” |",
        f"| 法律原件库 | {k['original_bases']} | 法条分库中名称含“法律原件” |",
        f"| 法规原件 | {ll['originals']} | 数据库 `law_originals` 行数 |",
        f"| DOCX 原件 | {ll['originals_docx']} | `ext=docx`（大小写与前导点归一） |",
        f"| DOC 原件 | {ll['originals_doc']} | `ext=doc`（大小写与前导点归一） |",
        f"| 原件总字节 | {ll['originals_bytes']:,} | 数据库 `SUM(size_bytes)` |",
        f"| 结构化法规 | {ll['structured_laws']} | `law_articles` 中 `law_code` 去重 |",
        f"| 结构化法条 | {ll['structured_articles']} | `law_articles` 行数 |",
        "",
        f"- 法条分库（{k['law_bases']}）：{'、'.join(k['law_base_names']) or '—'}",
        f"- 结构化法规代码（{ll['structured_laws']}）："
        f"{'、'.join(ll['structured_law_codes']) or '—'}",
        f"- 法规原件扩展名分布：{ext_text}",
        "",
        "## 案例",
        "",
        "| 指标 | 数值 | 口径 / 来源 |",
        "| --- | ---: | --- |",
        f"| 案例 | {c['cases']} | base 为 `{CASE_BASE_NAME}` 的案例笔记 |",
        f"| 数据与人工智能专题 | {c['data_ai_cases']} | 相对 base 路径的目录中含 "
        f"`{DATA_AI_DIR}` |",
        f"| 判决全文 | {c['full_text_cases']} | 正文行首含 `### 本院认为` / "
        "`### 本院查明` / `### 裁判结果` 任一标题 |",
        f"| 裁判要点 | {c['judgment_point_cases']} | 正文行首含 `### 裁判要点` 标题 |",
        "",
        "## 知识库",
        "",
        "| 指标 | 数值 | 口径 / 来源 |",
        "| --- | ---: | --- |",
        f"| 本地分库 | {k['local_bases']} | 活动分库目录名去重（含“默认知识库”） |",
        f"| 本地笔记 | {k['local_notes']} | 活动 `.md` 总数（排除 `.trash`） |",
        f"| ├ 法规笔记 | {k['law_notes']} | 见“法规库” |",
        f"| ├ 案例笔记 | {k['case_notes']} | 见“案例” |",
        f"| ├ 使用说明 | {k['usage_notes']} | 文件名或 frontmatter `tags` 含“使用说明” |",
        f"| └ 未分类 | {k['unclassified_notes']} | 不属于上述三类（应为 0，用于平衡校验） |",
        f"| 已登记本地分库（数据库参考） | {registered_text} | "
        "`knowledge_local_bases` 行数；README 校验不取此值 |",
        f"| 云端分库 | {k['cloud_bases']} | `knowledge_bases` 行数 |",
        f"| 云端笔记 | {k['cloud_notes']} | `knowledge_notes` 行数 |",
        "",
        f"- 分类平衡：法规 {k['law_notes']} + 案例 {k['case_notes']} + 使用说明 "
        f"{k['usage_notes']} = {classified_total}；本地笔记 {k['local_notes']}"
        f"（{balance_text}）。",
        "",
        "## 口径与来源",
        "",
        f"- 规则：{src['rules']}",
        f"- 知识库：{src['knowledge']}",
        f"- 法规库：{src['law_library']}",
        f"- 案例：{src['cases']}",
        f"- 数据库：{src['database']}",
        f"- 版本：{src['version']}",
        f"- 迁移：{src['migration']}",
        "- 校验：`python scripts/build_data_manifest.py --check`（对比 manifest / "
        "snapshot 时忽略 `generated_at` 与生成时间；校验 README 关键数字、版本源与数据库"
        "迁移 head）",
        "",
        "---",
        "",
        "自动生成文件；请勿手工编辑 `docs/data-manifest.json` 与 `docs/data-snapshot.md`。",
        "",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# README / 版本 / 迁移 / 文件校验
# ---------------------------------------------------------------------------


def normalize_readme_text(text: str) -> str:
    """去掉 Markdown 强调并统一中英文标点、空白，便于按语义匹配关键数字。"""

    cleaned = text.replace("**", "").replace("__", "").replace("`", "")
    cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = cleaned.translate(README_PUNCTUATION)
    return re.sub(r"[ \t]+", " ", cleaned)


def build_readme_requirements(manifest: dict[str, Any]) -> list[ReadmeRequirement]:
    """用重算后的 manifest 值构造 README 关键数字匹配规则（不硬编码旧值）。"""

    version = manifest["version"]
    r = manifest["rules"]
    ll = manifest["law_library"]
    c = manifest["cases"]
    k = manifest["knowledge"]
    rules_count = r["rules"]
    domains = r["obligation_domains"]
    core_laws = r["core_laws"]
    laws = k["law_notes"]
    jurisdictions = k["jurisdictions"]
    subtags = k["jurisdiction_subtags"]
    law_bases = k["law_bases"]
    jurisdiction_bases = k["jurisdiction_bases"]
    original_bases = k["original_bases"]
    originals = ll["originals"]
    originals_docx = ll["originals_docx"]
    originals_doc = ll["originals_doc"]
    cases = c["cases"]
    data_ai = c["data_ai_cases"]
    full_text = c["full_text_cases"]
    points = c["judgment_point_cases"]
    local_bases = k["local_bases"]
    local_notes = k["local_notes"]
    usage = k["usage_notes"]
    cloud_bases = k["cloud_bases"]
    cloud_notes = k["cloud_notes"]

    return [
        ReadmeRequirement(
            "版本徽章",
            rf"version-{re.escape(version)}-blue",
            f"version-{version}-blue",
        ),
        ReadmeRequirement(
            "规则徽章",
            rf"rules-{rules_count}(?:%20|\s)*%C2%B7(?:%20|\s)*{domains}(?:%20|\s)*domains",
            f"rules-{rules_count} · {domains} domains（%20/%C2%B7 编码）",
        ),
        ReadmeRequirement(
            "数据徽章",
            rf"laws-{laws}(?:%20|\s)*%C2%B7(?:%20|\s)*{jurisdictions}(?:%20|\s)*jurisdictions",
            f"laws-{laws} · {jurisdictions} jurisdictions（%20/%C2%B7 编码）",
        ),
        ReadmeRequirement(
            "规则概述",
            rf"{rules_count}\s*条\s*YAML\s*规则覆盖\s*{domains}\s*个义务域",
            f"{rules_count} 条 YAML 规则覆盖 {domains} 个义务域",
        ),
        ReadmeRequirement(
            "核心法律/条例",
            rf"{core_laws}\s*部核心法律/条例",
            f"{core_laws} 部核心法律/条例",
        ),
        ReadmeRequirement(
            "法规展示",
            rf"{laws}\s*篇法规[^\n]*?{jurisdictions}\s*个法域类目",
            f"{laws} 篇法规、{jurisdictions} 个法域类目",
        ),
        ReadmeRequirement(
            "案例展示",
            rf"{cases}\s*篇案例[^\n]*?{data_ai}\s*篇数据与人工智能专题[^\n]*?"
            rf"{full_text}\s*篇判决全文[^\n]*?{points}\s*篇裁判要点",
            f"{cases} 篇案例（含 {data_ai} 篇数据与人工智能专题；"
            f"{full_text} 篇判决全文、{points} 篇裁判要点）",
        ),
        ReadmeRequirement(
            "知识库展示",
            rf"{local_bases}\s*个本地知识库[^\n]*?{local_notes}\s*篇笔记",
            f"{local_bases} 个本地知识库、{local_notes} 篇笔记",
        ),
        ReadmeRequirement(
            "核心能力-法律法规库",
            rf"法律法规库\s*\|\s*{laws}\s*篇法规",
            f"法律法规库 | {laws} 篇法规",
        ),
        ReadmeRequirement(
            "数据表-法规",
            rf"{laws}\s*篇[^\n]*?覆盖\s*{jurisdictions}\s*个法域类目",
            f"{laws} 篇，覆盖 {jurisdictions} 个法域类目",
        ),
        ReadmeRequirement(
            "数据表-法条分库",
            rf"{law_bases}\s*个法条分库[^\n]*?{jurisdiction_bases}\s*个法域分库[^\n]*?"
            rf"{original_bases}\s*个法律原件库",
            f"{law_bases} 个法条分库（{jurisdiction_bases} 个法域分库 + "
            f"{original_bases} 个法律原件库）",
        ),
        ReadmeRequirement(
            "数据表-法规原件",
            rf"{originals}\s*份[^\n]*?DOCX\s*{originals_docx}\s*/\s*DOC\s*"
            rf"{originals_doc}",
            f"{originals} 份（DOCX {originals_docx} / DOC {originals_doc}）",
        ),
        ReadmeRequirement(
            "数据表-案例",
            rf"\|\s*案例\s*\|\s*{cases}\s*篇",
            f"| 案例 | {cases} 篇",
        ),
        ReadmeRequirement(
            "知识库数据行-本地",
            rf"{local_bases}\s*个\s*/\s*{local_notes}\s*篇笔记",
            f"{local_bases} 个 / {local_notes} 篇笔记",
        ),
        ReadmeRequirement(
            "知识库数据行-分类",
            rf"法规\s*{laws}[^\n]*?案例\s*{cases}[^\n]*?使用说明\s*{usage}",
            f"法规 {laws}、案例 {cases}、使用说明 {usage}",
        ),
        ReadmeRequirement(
            "知识库数据行-云端",
            rf"{cloud_bases}\s*个云端分库\s*/\s*{cloud_notes}\s*篇笔记",
            f"{cloud_bases} 个云端分库 / {cloud_notes} 篇笔记",
        ),
        ReadmeRequirement(
            "数据表-内置规则",
            rf"{rules_count}\s*条\s*YAML\s*规则[^\n]*?覆盖\s*{domains}\s*个义务域"
            rf"[^\n]*?{core_laws}\s*部核心法律/条例",
            f"{rules_count} 条 YAML 规则，覆盖 {domains} 个义务域、"
            f"{core_laws} 部核心法律/条例",
        ),
        ReadmeRequirement(
            "细分标签",
            rf"细分标签\s*{subtags}\s*个",
            f"细分标签 {subtags} 个",
        ),
    ]


def check_readme(root: Path, manifest: dict[str, Any]) -> list[CheckResult]:
    path = root / README_REL
    if not path.is_file():
        return [CheckResult("README", "README.md 可读取", False, f"{README_REL.as_posix()} 不存在")]
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return [CheckResult("README", "README.md 可读取", False, f"无法读取：{exc}")]
    text = normalize_readme_text(raw)
    results: list[CheckResult] = []
    for requirement in build_readme_requirements(manifest):
        matched = re.search(requirement.pattern, text) is not None
        detail = requirement.requirement if matched else f"未找到：{requirement.requirement}"
        results.append(CheckResult("README", requirement.name, matched, detail))
    return results


def check_versions(root: Path, manifest: dict[str, Any]) -> list[CheckResult]:
    version = manifest["version"]
    results: list[CheckResult] = []
    project_name = ""
    try:
        project_name, py_version = read_project_meta(root)
    except ManifestError as exc:
        results.append(CheckResult("版本", "pyproject.toml 基准", False, str(exc)))
    else:
        ok = py_version == version
        detail = (
            f"[project].version = {py_version}"
            if ok
            else f"重算版本 {version}，pyproject.toml 当前 {py_version}"
        )
        results.append(CheckResult("版本", "pyproject.toml 基准", ok, detail))

    init_version, init_error = read_init_version(root)
    if init_version is None:
        results.append(CheckResult("版本", "src/idca/__init__.py __version__", False, init_error))
    else:
        ok = init_version == version
        detail = (
            f"__version__ = {init_version}"
            if ok
            else f"期望 {version}，实际 {init_version}"
        )
        results.append(CheckResult("版本", "src/idca/__init__.py __version__", ok, detail))

    if not project_name:
        results.append(
            CheckResult("版本", "uv.lock 项目版本", False, "无法从 pyproject.toml 读取项目名")
        )
    else:
        uv_version, uv_error = read_uv_lock_version(root, project_name)
        if uv_version is None:
            results.append(CheckResult("版本", "uv.lock 项目版本", False, uv_error))
        else:
            ok = uv_version == version
            detail = (
                f"项目 {project_name} = {uv_version}"
                if ok
                else f"期望 {version}，uv.lock 当前 {uv_version}"
            )
            results.append(CheckResult("版本", "uv.lock 项目版本", ok, detail))
    return results


def check_migration(
    root: Path, manifest: dict[str, Any], db_alembic_versions: list[str]
) -> list[CheckResult]:
    results: list[CheckResult] = []
    head: str | None = None
    try:
        head = load_migration_head(root)
    except ManifestError as exc:
        results.append(CheckResult("迁移", "Alembic 唯一 head", False, str(exc)))
    else:
        results.append(CheckResult("迁移", "Alembic 唯一 head", True, f"head = {head}"))

    if head is not None:
        ok = head == manifest["migration_head"]
        detail = (
            f"manifest.migration_head = {manifest['migration_head']}"
            if ok
            else f"Alembic head={head}，manifest={manifest['migration_head']}"
        )
        results.append(
            CheckResult("迁移", "manifest.migration_head 与 Alembic head 一致", ok, detail)
        )

    if not db_alembic_versions:
        results.append(
            CheckResult("迁移", "数据库 alembic_version 等于 head", False, "alembic_version 为空")
        )
    elif len(db_alembic_versions) != 1:
        results.append(
            CheckResult(
                "迁移",
                "数据库 alembic_version 等于 head",
                False,
                f"alembic_version 行数 {len(db_alembic_versions)}："
                f"{'、'.join(db_alembic_versions)}",
            )
        )
    else:
        db_version = db_alembic_versions[0]
        ok = head is not None and db_version == head
        detail = (
            f"alembic_version = {db_version}"
            if ok
            else f"Alembic head={head}，数据库 alembic_version={db_version}"
        )
        results.append(CheckResult("迁移", "数据库 alembic_version 等于 head", ok, detail))
    return results


def _without_generated_at(manifest: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in manifest.items() if key != "generated_at"}


def _truncate(text: str, limit: int = 180) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _short_json(value: Any, limit: int = 180) -> str:
    return _truncate(json.dumps(value, ensure_ascii=False), limit)


def diff_values(current: Any, expected: Any, path: str = "") -> list[str]:
    """返回当前值相对重算期望值的差异说明（忽略顶层 generated_at）。"""

    if isinstance(expected, dict) and isinstance(current, dict):
        lines: list[str] = []
        for key in sorted(set(expected) | set(current)):
            child = f"{path}.{key}" if path else str(key)
            if key not in current:
                lines.append(f"- 当前缺少字段 {child}（重算值：{_short_json(expected[key])}）")
            elif key not in expected:
                lines.append(f"- 当前多出字段 {child}（当前值：{_short_json(current[key])}）")
            else:
                lines.extend(diff_values(current[key], expected[key], child))
        return lines
    if expected != current:
        return [f"- 字段 {path}：当前={_short_json(current)}，重算={_short_json(expected)}"]
    return []


def normalize_snapshot(text: str) -> str:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    return SNAPSHOT_GENERATED_RE.sub("- 生成时间（UTC）：<ignored>", normalized)


def diff_snapshot(current_text: str, expected_text: str) -> list[str]:
    current = normalize_snapshot(current_text)
    expected = normalize_snapshot(expected_text)
    if current == expected:
        return []
    current_lines = current.split("\n")
    expected_lines = expected.split("\n")
    diffs = [
        f"- 第 {index} 行：期望“{_truncate(expected_line)}”，当前“{_truncate(current_line)}”"
        for index, (expected_line, current_line) in enumerate(
            zip_longest(expected_lines, current_lines, fillvalue=""), 1
        )
        if expected_line != current_line
    ]
    return diffs or ["- 文件末尾换行与规范输出不一致"]


def check_manifest_files(root: Path, manifest: dict[str, Any]) -> list[CheckResult]:
    results: list[CheckResult] = []
    manifest_path = root / MANIFEST_REL
    snapshot_path = root / SNAPSHOT_REL

    raw = ""
    existing: Any = None
    parse_error = ""
    if not manifest_path.is_file():
        parse_error = f"{MANIFEST_REL.as_posix()} 不存在（请先运行 --generate）"
    else:
        try:
            raw = manifest_path.read_bytes().decode("utf-8")
            existing = json.loads(raw)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            parse_error = f"{MANIFEST_REL.as_posix()} 无法解析：{exc}"

    if parse_error:
        results.append(CheckResult("manifest", "存在且可解析", False, parse_error))
    elif not isinstance(existing, dict):
        results.append(CheckResult("manifest", "存在且可解析", False, "顶层不是 JSON 对象"))
    else:
        results.append(CheckResult("manifest", "存在且可解析", True, MANIFEST_REL.as_posix()))
        canonical = dump_manifest_json(existing)
        format_ok = raw.replace("\r\n", "\n") == canonical
        results.append(
            CheckResult(
                "manifest",
                "格式规范",
                format_ok,
                "UTF-8 / ensure_ascii=False / 2 空格缩进 / 尾换行"
                if format_ok
                else "格式与规范输出不一致（应为 UTF-8、ensure_ascii=False、"
                "2 空格缩进、尾换行）",
            )
        )
        current = _without_generated_at(existing)
        expected = _without_generated_at(manifest)
        diffs = diff_values(current, expected)
        if diffs:
            shown = diffs[:20]
            if len(diffs) > len(shown):
                shown.append(f"- 其余 {len(diffs) - len(shown)} 处略")
            detail = "\n".join(shown)
        else:
            detail = MANIFEST_REL.as_posix()
        results.append(
            CheckResult("manifest", "与重算结果一致（忽略 generated_at）", not diffs, detail)
        )

    if not snapshot_path.is_file():
        results.append(
            CheckResult(
                "snapshot",
                "存在",
                False,
                f"{SNAPSHOT_REL.as_posix()} 不存在（请先运行 --generate）",
            )
        )
    else:
        try:
            actual_snapshot = snapshot_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            results.append(CheckResult("snapshot", "存在且可读", False, f"无法读取：{exc}"))
        else:
            expected_snapshot = render_snapshot(manifest)
            diffs = diff_snapshot(actual_snapshot, expected_snapshot)
            if diffs:
                shown = diffs[:20]
                if len(diffs) > len(shown):
                    shown.append(f"- 其余 {len(diffs) - len(shown)} 处略")
                detail = "\n".join(shown)
            else:
                detail = SNAPSHOT_REL.as_posix()
            results.append(
                CheckResult(
                    "snapshot",
                    "与 manifest 渲染结果一致（忽略生成时间）",
                    not diffs,
                    detail,
                )
            )
    return results


def run_checks(root: Path, db_path: Path) -> list[CheckResult]:
    root = root.expanduser().resolve()
    db_path = db_path.expanduser().resolve()
    manifest = build_manifest(root, db_path)
    checks: list[CheckResult] = []
    checks.extend(check_manifest_files(root, manifest))
    checks.extend(check_readme(root, manifest))
    checks.extend(check_versions(root, manifest))
    db_versions = read_db_alembic_versions(db_path)
    checks.extend(check_migration(root, manifest, db_versions))
    return checks


# ---------------------------------------------------------------------------
# 输出 / CLI
# ---------------------------------------------------------------------------


def write_outputs(root: Path, manifest: dict[str, Any]) -> tuple[Path, Path]:
    manifest_path = root / MANIFEST_REL
    snapshot_path = root / SNAPSHOT_REL
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    snapshot_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(dump_manifest_json(manifest), encoding="utf-8", newline="\n")
    snapshot_path.write_text(render_snapshot(manifest), encoding="utf-8", newline="\n")
    return manifest_path, snapshot_path


def _generate_advisories(
    root: Path, manifest: dict[str, Any], db_path: Path
) -> list[str]:
    messages: list[str] = []
    for check in check_versions(root, manifest):
        if not check.ok:
            messages.append(f"{check.group} · {check.name}：{check.detail}")
    db_versions = read_db_alembic_versions(db_path)
    if len(db_versions) != 1 or db_versions[0] != manifest["migration_head"]:
        messages.append(
            "迁移 · 数据库 alembic_version 与 Alembic head 不一致："
            f"head={manifest['migration_head']}，数据库={'、'.join(db_versions) or '（空）'}"
        )
    return messages


def _print_generate_summary(
    manifest: dict[str, Any], manifest_path: Path, snapshot_path: Path, root: Path
) -> None:
    r = manifest["rules"]
    ll = manifest["law_library"]
    c = manifest["cases"]
    k = manifest["knowledge"]
    print(f"已生成 {_display_path(manifest_path, root)}")
    print(f"已生成 {_display_path(snapshot_path, root)}")
    print(f"版本 {manifest['version']}；迁移 head {manifest['migration_head']}")
    print(
        f"规则：{r['yaml_files']} 个分册 / {r['rules']} 条 / category {r['categories']} 类 / "
        f"核心法律条例 {r['core_laws']} 部"
    )
    print(
        f"法规：{k['law_notes']} 篇；法域类目 {k['jurisdictions']}、细分标签 "
        f"{k['jurisdiction_subtags']}；法条分库 {k['law_bases']} 个"
        f"（{k['jurisdiction_bases']}+{k['original_bases']}）；原件 {ll['originals']} 份"
        f"（DOCX {ll['originals_docx']} / DOC {ll['originals_doc']}，"
        f"{ll['originals_bytes']} 字节）；结构化法规 {ll['structured_laws']} / "
        f"法条 {ll['structured_articles']}"
    )
    print(
        f"案例：{c['cases']} 篇（数据与人工智能专题 {c['data_ai_cases']}、判决全文 "
        f"{c['full_text_cases']}、裁判要点 {c['judgment_point_cases']}）"
    )
    print(
        f"知识库：本地 {k['local_bases']} 个分库 / {k['local_notes']} 篇（法规 "
        f"{k['law_notes']}、案例 {k['case_notes']}、使用说明 {k['usage_notes']}）；云端 "
        f"{k['cloud_bases']} 个分库 / {k['cloud_notes']} 篇"
    )


def _print_check_report(checks: list[CheckResult]) -> None:
    for check in checks:
        status = "PASS" if check.ok else "FAIL"
        head = f"[{status}] {check.group} · {check.name}"
        if check.detail and "\n" not in check.detail:
            print(f"{head}：{check.detail}")
        else:
            print(head)
            if check.detail:
                for line in check.detail.splitlines():
                    print(f"    {line}")
    failed = sum(1 for check in checks if not check.ok)
    print()
    print(f"共 {len(checks)} 项检查：{len(checks) - failed} 项通过，{failed} 项失败。")
    if failed:
        print(
            "提示：--check 不会修改 README 或数据；请按失败项修正数据源/文档，"
            "或运行 --generate 更新 manifest 与 snapshot。"
        )


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError, ValueError):
            pass


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="IDCA 数据清单（manifest）生成与校验",
        epilog=(
            "示例：python scripts/build_data_manifest.py --generate && "
            "python scripts/build_data_manifest.py --check"
        ),
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--generate",
        action="store_true",
        help="计算并写入 docs/data-manifest.json 与 docs/data-snapshot.md",
    )
    mode.add_argument(
        "--check",
        action="store_true",
        help="重新计算并校验 manifest、snapshot、README、版本与迁移 head（不写文件）",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=None,
        help="仓库根目录（默认：脚本父目录的上一级）",
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=None,
        help="SQLite 数据库路径（默认：<root>/var/idca.db；始终只读 mode=ro）",
    )
    parser.add_argument("--json", action="store_true", help="输出机器可读 JSON 结果")
    return parser


def _emit_error(message: str, *, mode: str, as_json: bool) -> None:
    if as_json:
        payload = {"ok": False, "mode": mode, "error": message}
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"[错误] {message}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    args = _build_parser().parse_args(argv)
    root = args.root.expanduser().resolve() if args.root else DEFAULT_ROOT
    db_path = args.db.expanduser().resolve() if args.db else root / DEFAULT_DB_REL

    if args.generate:
        try:
            manifest = build_manifest(root, db_path)
            manifest_path, snapshot_path = write_outputs(root, manifest)
            advisories = _generate_advisories(root, manifest, db_path)
        except ManifestError as exc:
            _emit_error(str(exc), mode="generate", as_json=args.json)
            return 1
        if args.json:
            payload = {
                "ok": True,
                "mode": "generate",
                "manifest_path": _display_path(manifest_path, root),
                "snapshot_path": _display_path(snapshot_path, root),
                "warnings": advisories,
                "manifest": manifest,
            }
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            _print_generate_summary(manifest, manifest_path, snapshot_path, root)
            if advisories:
                print(
                    "[警告] 以下一致性检查未通过（--generate 仍已写出 manifest；"
                    "请修正后运行 --check 验证）："
                )
                for item in advisories:
                    print(f"  - {item}")
        return 0

    try:
        checks = run_checks(root, db_path)
    except ManifestError as exc:
        _emit_error(str(exc), mode="check", as_json=args.json)
        return 1
    failed = sum(1 for check in checks if not check.ok)
    if args.json:
        payload = {
            "ok": failed == 0,
            "mode": "check",
            "total": len(checks),
            "passed": len(checks) - failed,
            "failed": failed,
            "checks": [
                {
                    "group": check.group,
                    "name": check.name,
                    "ok": check.ok,
                    "detail": check.detail,
                }
                for check in checks
            ],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        _print_check_report(checks)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
