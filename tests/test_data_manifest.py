"""Phase 5 数据清单脚本（scripts/build_data_manifest.py）的测试。

除 ``test_real_repo_manifest_matches_filesystem`` 外，全部使用临时目录中的小型
workspace 与临时 SQLite，不读取也不写入真实 ``var/idca.db``；真实仓库测试仅在
``knowledge/``、规则目录与已生成的 manifest 都存在时做只读文件系统断言。
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "build_data_manifest.py"

README_DEFAULTS: dict[str, object] = {
    "version": "9.9.9",
    "rules": 5,
    "domains": 3,
    "core_laws": 2,
    "laws": 3,
    "jurisdictions": 2,
    "subtags": 3,
    "law_bases": 2,
    "jurisdiction_bases": 1,
    "original_bases": 1,
    "originals": 5,
    "docx": 3,
    "doc": 2,
    "cases": 2,
    "data_ai": 1,
    "full": 1,
    "points": 2,
    "local_bases": 4,
    "local_notes": 6,
    "usage": 1,
    "cloud_bases": 2,
    "cloud_notes": 3,
}


@pytest.fixture(scope="module")
def manifest_mod():
    spec = importlib.util.spec_from_file_location("build_data_manifest_under_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------------------
# 测试夹具
# ---------------------------------------------------------------------------


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _yaml(data: object) -> str:
    return yaml.safe_dump(data, allow_unicode=True, sort_keys=False)


def _note(frontmatter: dict[str, object], body: str) -> str:
    return f"---\n{_yaml(frontmatter)}---\n\n{body}"


def make_readme(**overrides: object) -> str:
    v = {**README_DEFAULTS, **overrides}
    version = v["version"]
    rules = v["rules"]
    domains = v["domains"]
    core_laws = v["core_laws"]
    laws = v["laws"]
    jurisdictions = v["jurisdictions"]
    subtags = v["subtags"]
    law_bases = v["law_bases"]
    jurisdiction_bases = v["jurisdiction_bases"]
    original_bases = v["original_bases"]
    originals = v["originals"]
    docx = v["docx"]
    doc = v["doc"]
    cases = v["cases"]
    data_ai = v["data_ai"]
    full = v["full"]
    points = v["points"]
    local_bases = v["local_bases"]
    local_notes = v["local_notes"]
    usage = v["usage"]
    cloud_bases = v["cloud_bases"]
    cloud_notes = v["cloud_notes"]
    return (
        "\n".join(
            [
                "# 测试 README",
                "",
                f"[![Version](https://img.shields.io/badge/version-{version}-blue"
                "?style=flat-square)](docs/changelog/STATE.md)",
                f"[![Rules](https://img.shields.io/badge/rules-{rules}%20%C2%B7%20"
                f"{domains}%20domains-informational?style=flat-square)](src/idca/rules)",
                f"[![Data](https://img.shields.io/badge/laws-{laws}%20%C2%B7%20"
                f"{jurisdictions}%20jurisdictions-1b3555?style=flat-square)]"
                "(docs/changelog/STATE.md)",
                "",
                f"- **规则先判**：{rules} 条 YAML 规则覆盖 {domains} 个义务域；确定性规则。",
                f"**法律法规库** — {laws} 篇法规、{jurisdictions} 个法域类目；检索。",
                "",
                "## 核心能力",
                "",
                f"| 法律法规库 | {laws} 篇法规；法域筛选 |",
                f"| 案例数据库 | {cases} 篇案例（含 {data_ai} 篇数据与人工智能专题；"
                f"{full} 篇判决全文、{points} 篇裁判要点）；按案由检索 |",
                f"| 知识库与助手 | {local_bases} 个本地知识库、{local_notes} 篇笔记；"
                "本地 Markdown |",
                "",
                "## 当前数据",
                "",
                f"| 法规 | **{laws} 篇**，覆盖 **{jurisdictions} 个法域类目**（细分）；"
                f"按 {law_bases} 个法条分库（{jurisdiction_bases} 个法域分库 + "
                f"{original_bases} 个法律原件库）组织 |",
                f"| 法规原件 | **{originals} 份**（DOCX {docx} / DOC {doc}），原字节保存 |",
                f"| 案例 | **{cases} 篇**（与本地知识库「案例查询 · 典型案例」同步） |",
                f"| 知识库 | **{local_bases} 个 / {local_notes} 篇笔记**（本地 Markdown："
                f"法规 {laws}、案例 {cases}、使用说明 {usage}；另有 {cloud_bases} 个云端分库 / "
                f"{cloud_notes} 篇笔记） |",
                f"| 内置规则 | **{rules} 条** YAML 规则，覆盖 {domains} 个义务域、"
                f"{core_laws} 部核心法律/条例 |",
                "",
                f"> 统计口径（2026-12-30）：排除 `.trash`；细分标签 {subtags} 个。",
                "",
            ]
        )
        + "\n"
    )


def _write_rules(root: Path) -> None:
    base = root / "src" / "idca" / "rules" / "builtin"
    version = "2099.01.01"
    _write(
        base / "01_alpha.yaml",
        _yaml(
            {
                "version": version,
                "jurisdiction": "CN",
                "rules": [
                    {"id": "R-1", "category": "告知与同意", "law": "法A", "law_code": "PIPL"},
                    {"id": "R-2", "category": "个人权利", "law": "法A", "law_code": "PIPL"},
                ],
            }
        ),
    )
    _write(
        base / "02_beta.yaml",
        _yaml(
            {
                "version": version,
                "jurisdiction": "CN",
                "rules": [
                    {"id": "R-3", "category": "告知与同意", "law": "法B", "law_code": "DSL"},
                ],
            }
        ),
    )
    _write(
        base / "03_gamma.yaml",
        _yaml(
            {
                "version": version,
                "jurisdiction": "CN",
                "rules": [
                    {"id": "R-4", "category": "数据跨境", "law": "法B", "law_code": "DSL"},
                    {"id": "R-5", "category": "数据跨境", "law": "法B", "law_code": "DSL"},
                ],
            }
        ),
    )


def _write_knowledge(root: Path) -> None:
    account = root / "knowledge" / "tenant-1" / "user-1"
    law_base = account / "法条查询 · 测试"
    law_schema = {"law_metadata_schema": "idca-law-md-v1"}
    _write(
        law_base / "中国" / "法A.md",
        _note({"tags": ["法条查询"], **law_schema, "jurisdiction": "中国"}, "# 法A\n"),
    )
    _write(
        law_base / "美国" / "法B.md",
        _note({"tags": ["法条查询"], **law_schema, "jurisdiction": "美国/加州"}, "# 法B\n"),
    )
    _write(
        law_base / "使用说明" / "使用说明 · 测试.md",
        _note({"tags": ["法条查询"]}, "# 使用说明\n"),
    )
    original_base = account / "法条查询 · 法律原件（一）"
    _write(
        original_base / "中国" / "法A原件.md",
        _note(
            {"tags": ["法条查询", "法律原件"], **law_schema, "jurisdiction": "中国/香港"},
            "# 原件\n",
        ),
    )
    case_base = account / "案例查询 · 典型案例"
    _write(
        case_base / "案例" / "数据与人工智能" / "案例一.md",
        _note(
            {"tags": ["案例查询"]},
            "# 案例一\n\n### 裁判要点\n要点\n\n### 本院认为\n理由\n",
        ),
    )
    _write(
        case_base / "案例" / "典型案例" / "案例二.md",
        _note(
            {"tags": ["案例查询"]},
            "# 案例二\n\n### 裁判要点\n要点二\n\n"
            "正文提到本院认为，但不是标题。\n\n#### 裁判结果\n不计数\n",
        ),
    )
    (account / "默认知识库").mkdir(parents=True, exist_ok=True)
    (root / "knowledge" / "tenant-1" / "user-2" / "默认知识库").mkdir(
        parents=True, exist_ok=True
    )
    # 任意层级的 .trash 目录都不计入（也不计入分库数、法规数、法域数）。
    _write(
        account / ".trash" / "旧法.md",
        _note({"tags": ["法条查询"], **law_schema, "jurisdiction": "火星"}, "# 旧法\n"),
    )
    _write(
        law_base / ".trash" / "旧法2.md",
        _note({"tags": ["法条查询"], **law_schema, "jurisdiction": "月球"}, "# 旧法2\n"),
    )


def _write_migrations(root: Path) -> None:
    base = root / "alembic" / "versions"
    _write(base / "0001_a.py", '"""a"""\nrevision = "0001_a"\ndown_revision = None\n')
    _write(
        base / "0002_b.py",
        '"""b"""\nrevision = "0002_b"\ndown_revision = "0001_a"\n',
    )


def _write_version_files(root: Path, version: str = "9.9.9") -> None:
    _write(
        root / "pyproject.toml",
        f'[project]\nname = "idca"\nversion = "{version}"\n',
    )
    _write(
        root / "src" / "idca" / "__init__.py",
        f'"""test."""\n\n__version__ = "{version}"\n',
    )
    _write(
        root / "uv.lock",
        f'version = 1\n\n[[package]]\nname = "idca"\nversion = "{version}"\n',
    )


def _create_db(db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE law_originals (id INTEGER PRIMARY KEY, ext TEXT, size_bytes INTEGER);
            CREATE TABLE law_articles (id INTEGER PRIMARY KEY, law_code TEXT);
            CREATE TABLE knowledge_bases (id INTEGER PRIMARY KEY);
            CREATE TABLE knowledge_notes (id INTEGER PRIMARY KEY);
            CREATE TABLE knowledge_local_bases (id INTEGER PRIMARY KEY);
            CREATE TABLE alembic_version (version_num TEXT NOT NULL);
            """
        )
        conn.executemany(
            "INSERT INTO law_originals (ext, size_bytes) VALUES (?, ?)",
            [(".docx", 100), ("docx", 200), ("DOCX", 300), (".doc", 50), ("doc", 70)],
        )
        conn.executemany(
            "INSERT INTO law_articles (law_code) VALUES (?)",
            [("PIPL",), ("PIPL",), ("DSL",)],
        )
        conn.executemany("INSERT INTO knowledge_bases (id) VALUES (?)", [(1,), (2,)])
        conn.executemany("INSERT INTO knowledge_notes (id) VALUES (?)", [(1,), (2,), (3,)])
        conn.executemany(
            "INSERT INTO knowledge_local_bases (id) VALUES (?)",
            [(1,), (2,), (3,), (4,)],
        )
        conn.execute("INSERT INTO alembic_version (version_num) VALUES ('0002_b')")
        conn.commit()
    finally:
        conn.close()


def _build_workspace(root: Path, **readme_overrides: object) -> Path:
    _write_version_files(root)
    _write_rules(root)
    _write_knowledge(root)
    _write_migrations(root)
    _write(root / "README.md", make_readme(**readme_overrides))
    db_path = root / "var" / "idca.db"
    _create_db(db_path)
    return db_path


def _write_readme(root: Path, **overrides: object) -> None:
    _write(root / "README.md", make_readme(**overrides))


# ---------------------------------------------------------------------------
# 计算与纯函数
# ---------------------------------------------------------------------------


def test_build_manifest_from_real_sources(manifest_mod, tmp_path):
    root = tmp_path / "repo"
    db_path = _build_workspace(root)

    manifest = manifest_mod.build_manifest(
        root, db_path, generated_at="2026-01-02T03:04:05Z"
    )

    assert manifest["schema"] == "idca-data-manifest/1"
    assert manifest["generated_at"] == "2026-01-02T03:04:05Z"
    assert manifest["version"] == "9.9.9"
    assert manifest["migration_head"] == "0002_b"

    rules = manifest["rules"]
    assert rules["yaml_files"] == 3
    assert rules["obligation_domains"] == 3
    assert rules["rules"] == 5
    assert rules["categories"] == 3
    assert rules["core_laws"] == 2
    assert rules["rule_set_versions"] == ["2099.01.01"]
    assert set(rules["categories_list"]) == {"告知与同意", "个人权利", "数据跨境"}
    assert rules["core_law_keys"] == ["DSL", "PIPL"]
    assert rules["core_law_codes"] == ["DSL", "PIPL"]
    assert rules["files"] == ["01_alpha.yaml", "02_beta.yaml", "03_gamma.yaml"]

    law_library = manifest["law_library"]
    assert law_library["originals"] == 5
    assert law_library["originals_docx"] == 3
    assert law_library["originals_doc"] == 2
    assert law_library["originals_bytes"] == 720
    assert law_library["originals_by_ext"] == {"doc": 2, "docx": 3}
    assert law_library["structured_laws"] == 2
    assert law_library["structured_articles"] == 3
    assert law_library["structured_law_codes"] == ["DSL", "PIPL"]

    assert manifest["cases"] == {
        "cases": 2,
        "data_ai_cases": 1,
        "full_text_cases": 1,
        "judgment_point_cases": 2,
    }

    knowledge = manifest["knowledge"]
    assert knowledge["law_notes"] == 3
    assert knowledge["case_notes"] == 2
    assert knowledge["usage_notes"] == 1
    assert knowledge["unclassified_notes"] == 0
    assert knowledge["local_bases"] == 4
    assert knowledge["local_notes"] == 6
    assert knowledge["law_bases"] == 2
    assert knowledge["jurisdiction_bases"] == 1
    assert knowledge["original_bases"] == 1
    assert knowledge["jurisdictions"] == 2
    assert knowledge["jurisdiction_subtags"] == 3
    assert knowledge["cloud_bases"] == 2
    assert knowledge["cloud_notes"] == 3
    assert knowledge["registered_local_bases"] == 4
    assert knowledge["local_notes"] == (
        knowledge["law_notes"] + knowledge["case_notes"] + knowledge["usage_notes"]
    )
    assert set(manifest["sources"]) == {
        "rules",
        "knowledge",
        "law_library",
        "cases",
        "database",
        "version",
        "migration",
    }
    assert manifest["sources"]["database"].startswith("var/idca.db")


def test_load_knowledge_excludes_trash_and_classifies(manifest_mod, tmp_path):
    root = tmp_path / "repo"
    _write_knowledge(root)

    knowledge, cases = manifest_mod.load_knowledge(root)

    all_md = list((root / "knowledge").rglob("*.md"))
    active_md = [
        path
        for path in all_md
        if ".trash" not in path.relative_to(root / "knowledge").parts
    ]
    assert len(all_md) == 8
    assert len(active_md) == 6
    assert knowledge["local_notes"] == 6
    assert knowledge["law_notes"] == 3
    assert knowledge["case_notes"] == 2
    assert knowledge["usage_notes"] == 1
    assert knowledge["local_bases"] == 4
    assert knowledge["law_bases"] == 2
    assert knowledge["jurisdiction_bases"] == 1
    assert knowledge["original_bases"] == 1
    assert knowledge["jurisdictions"] == 2
    assert knowledge["jurisdiction_subtags"] == 3
    assert knowledge["law_base_names"] == ["法条查询 · 法律原件（一）", "法条查询 · 测试"]
    assert knowledge["local_base_names"] == [
        "案例查询 · 典型案例",
        "法条查询 · 法律原件（一）",
        "法条查询 · 测试",
        "默认知识库",
    ]
    assert cases == {
        "cases": 2,
        "data_ai_cases": 1,
        "full_text_cases": 1,
        "judgment_point_cases": 2,
    }


def test_load_knowledge_usage_by_tags_and_unbalanced_notes(manifest_mod, tmp_path):
    root = tmp_path / "tags"
    account = root / "knowledge" / "t" / "u"
    _write(
        account / "默认知识库" / "阅读说明.md",
        _note({"tags": ["使用说明"]}, "# 说明\n"),
    )
    knowledge, cases = manifest_mod.load_knowledge(root)
    assert knowledge["usage_notes"] == 1
    assert knowledge["local_notes"] == 1
    assert knowledge["local_bases"] == 1
    assert cases["cases"] == 0

    _write(account / "默认知识库" / "随手记.md", _note({"tags": ["笔记"]}, "# 随手记\n"))
    with pytest.raises(manifest_mod.ManifestError, match="分类不平衡") as excinfo:
        manifest_mod.load_knowledge(root)
    message = str(excinfo.value)
    assert "未分类 1 篇" in message
    assert "随手记.md" in message

    overlap_root = tmp_path / "overlap"
    overlap_account = overlap_root / "knowledge" / "t" / "u"
    _write(
        overlap_account / "法条查询 · 测试" / "使用说明" / "使用说明 · 带法规.md",
        _note(
            {"tags": ["使用说明"], "law_metadata_schema": "idca-law-md-v1"},
            "# 冲突\n",
        ),
    )
    with pytest.raises(manifest_mod.ManifestError, match="重叠"):
        manifest_mod.load_knowledge(overlap_root)


def test_load_rules_validates_sources(manifest_mod, tmp_path):
    base = tmp_path / "rules"

    def tree(name: str, files: dict[str, str]) -> Path:
        root = base / name
        for filename, content in files.items():
            _write(root / "src" / "idca" / "rules" / "builtin" / filename, content)
        return root

    def rule(rule_id: str, version: str = "1") -> str:
        return _yaml(
            {
                "version": version,
                "rules": [
                    {"id": rule_id, "category": "c", "law": "法", "law_code": "X"}
                ],
            }
        )

    good = tree("good", {"01.yaml": rule("A"), "02.yaml": rule("B")})
    assert manifest_mod.load_rules(good)["rules"] == 2

    mismatch = tree("mismatch", {"01.yaml": rule("A", "1"), "02.yaml": rule("B", "2")})
    with pytest.raises(manifest_mod.ManifestError, match="version 不一致"):
        manifest_mod.load_rules(mismatch)

    duplicate = tree("duplicate", {"01.yaml": rule("A"), "02.yaml": rule("A")})
    with pytest.raises(manifest_mod.ManifestError, match="id 重复"):
        manifest_mod.load_rules(duplicate)

    invalid = tree("invalid", {"01.yaml": "rules: [unclosed\n"})
    with pytest.raises(manifest_mod.ManifestError, match="无法解析"):
        manifest_mod.load_rules(invalid)

    empty = tree("empty", {"01.yaml": _yaml({"version": "1", "rules": []})})
    with pytest.raises(manifest_mod.ManifestError, match="rules 为空"):
        manifest_mod.load_rules(empty)


def test_read_db_snapshot_counts_and_is_readonly(manifest_mod, tmp_path):
    db_path = tmp_path / "idca.db"
    _create_db(db_path)
    before = hashlib.sha256(db_path.read_bytes()).hexdigest()

    snapshot = manifest_mod.read_db_snapshot(db_path)

    after = hashlib.sha256(db_path.read_bytes()).hexdigest()
    assert before == after
    assert snapshot["law_library"] == {
        "originals": 5,
        "originals_docx": 3,
        "originals_doc": 2,
        "originals_bytes": 720,
        "originals_by_ext": {"doc": 2, "docx": 3},
        "structured_laws": 2,
        "structured_articles": 3,
        "structured_law_codes": ["DSL", "PIPL"],
    }
    assert snapshot["knowledge"] == {
        "cloud_bases": 2,
        "cloud_notes": 3,
        "registered_local_bases": 4,
    }
    assert snapshot["alembic_versions"] == ["0002_b"]
    assert manifest_mod.read_db_alembic_versions(db_path) == ["0002_b"]


def test_read_db_snapshot_reports_missing_sources(manifest_mod, tmp_path):
    with pytest.raises(manifest_mod.ManifestError, match="数据库不存在"):
        manifest_mod.read_db_snapshot(tmp_path / "missing.db")

    missing_table = tmp_path / "missing_table.db"
    conn = sqlite3.connect(missing_table)
    try:
        conn.execute(
            "CREATE TABLE law_originals (id INTEGER PRIMARY KEY, ext TEXT, size_bytes INTEGER)"
        )
        conn.commit()
    finally:
        conn.close()
    with pytest.raises(manifest_mod.ManifestError, match="缺少所需表"):
        manifest_mod.read_db_snapshot(missing_table)

    missing_column = tmp_path / "missing_column.db"
    conn = sqlite3.connect(missing_column)
    try:
        conn.executescript(
            """
            CREATE TABLE law_originals (id INTEGER PRIMARY KEY, ext TEXT);
            CREATE TABLE law_articles (id INTEGER PRIMARY KEY, law_code TEXT);
            CREATE TABLE knowledge_bases (id INTEGER PRIMARY KEY);
            CREATE TABLE knowledge_notes (id INTEGER PRIMARY KEY);
            CREATE TABLE alembic_version (version_num TEXT NOT NULL);
            """
        )
        conn.commit()
    finally:
        conn.close()
    with pytest.raises(manifest_mod.ManifestError, match="缺少列"):
        manifest_mod.read_db_snapshot(missing_column)


def test_readme_requirements_follow_manifest_values(manifest_mod, tmp_path):
    root = tmp_path / "repo"
    db_path = _build_workspace(root)
    manifest = manifest_mod.build_manifest(root, db_path)
    requirements = manifest_mod.build_readme_requirements(manifest)
    rendered = "\n".join(item.pattern + "\n" + item.requirement for item in requirements)

    assert "9.9.9" in rendered
    assert "1106" not in rendered
    assert "1155" not in rendered
    assert "0.394.0" not in rendered

    source = SCRIPT.read_text(encoding="utf-8")
    for token in (
        "1106",
        "1155",
        "14540370",
        "0099_revision_finding_dispositions",
        "0.394.0",
        "2026.12.24",
    ):
        assert token not in source, token


def test_readme_check_good_and_bad(manifest_mod, tmp_path):
    root = tmp_path / "repo"
    db_path = _build_workspace(root)
    manifest = manifest_mod.build_manifest(root, db_path)

    checks = manifest_mod.check_readme(root, manifest)
    assert checks
    assert all(check.ok for check in checks), [check for check in checks if not check.ok]

    annotated = make_readme()
    annotated = annotated.replace(
        "覆盖 3 个义务域、2 部核心法律/条例",
        "覆盖 3 个义务域（按 YAML 规则分册计）、2 部核心法律/条例",
    )
    annotated = annotated.replace(
        "**3 篇**，覆盖 **2 个法域类目**",
        "**3 篇**（口径注记），覆盖 **2 个法域类目**",
    )
    annotated = annotated.replace(
        "（含 1 篇数据与人工智能专题；",
        "（含 1 篇数据与人工智能专题（口径注记）；",
    )
    _write(root / "README.md", annotated)
    annotated_failures = [
        check for check in manifest_mod.check_readme(root, manifest) if not check.ok
    ]
    assert not annotated_failures, annotated_failures

    _write_readme(root, laws=999)
    failed = [check.name for check in manifest_mod.check_readme(root, manifest) if not check.ok]
    assert "数据徽章" in failed
    assert "法规展示" in failed
    assert "知识库数据行-分类" in failed

    _write_readme(root, version="9.9.8")
    failed = [check.name for check in manifest_mod.check_readme(root, manifest) if not check.ok]
    assert failed == ["版本徽章"]


# ---------------------------------------------------------------------------
# 生成 / 校验 CLI
# ---------------------------------------------------------------------------


def test_generate_then_check_passes(manifest_mod, tmp_path, capsys):
    root = tmp_path / "repo"
    db_path = _build_workspace(root)

    rc = manifest_mod.main(["--generate", "--root", str(root), "--db", str(db_path)])
    out = capsys.readouterr().out
    assert rc == 0
    assert "已生成 docs/data-manifest.json" in out
    assert "已生成 docs/data-snapshot.md" in out
    assert "规则：3 个分册 / 5 条 / category 3 类 / 核心法律条例 2 部" in out
    assert "本地 4 个分库 / 6 篇（法规 3、案例 2、使用说明 1）" in out
    assert "云端 2 个分库 / 3 篇" in out

    manifest_path = root / "docs" / "data-manifest.json"
    snapshot_path = root / "docs" / "data-snapshot.md"
    raw_manifest = manifest_path.read_text(encoding="utf-8")
    assert raw_manifest.endswith("\n")
    assert "\\u" not in raw_manifest
    assert "法规" in raw_manifest
    data = json.loads(raw_manifest)
    assert data["schema"] == "idca-data-manifest/1"
    assert data["generated_at"].endswith("Z")
    assert data["knowledge"]["local_notes"] == 6

    snapshot = snapshot_path.read_text(encoding="utf-8")
    assert snapshot.startswith("<!-- 自动生成，勿手工编辑")
    assert "义务域 = YAML 规则分册数（3）" in snapshot
    assert "规则分类 = `category` 去重（3 类）" in snapshot
    assert "分类平衡：法规 3 + 案例 2 + 使用说明 1 = 6；本地笔记 6（一致）" in snapshot

    rc = manifest_mod.main(["--check", "--root", str(root), "--db", str(db_path)])
    out = capsys.readouterr().out
    assert rc == 0
    assert "[PASS] README · 案例展示" in out
    assert "[PASS] 迁移 · 数据库 alembic_version 等于 head" in out
    assert "0 项失败" in out


def test_check_detects_readme_number_and_version_mismatch(manifest_mod, tmp_path, capsys):
    root = tmp_path / "repo"
    db_path = _build_workspace(root)
    assert (
        manifest_mod.main(["--generate", "--root", str(root), "--db", str(db_path)]) == 0
    )
    capsys.readouterr()

    _write_readme(root, rules=99)
    rc = manifest_mod.main(["--check", "--root", str(root), "--db", str(db_path)])
    out = capsys.readouterr().out
    assert rc == 1
    assert "[FAIL] README · 规则概述" in out
    assert "[FAIL] README · 规则徽章" in out
    assert "未找到：5 条 YAML 规则覆盖 3 个义务域" in out
    assert "项失败" in out

    _write_readme(root, version="9.9.8")
    rc = manifest_mod.main(["--check", "--root", str(root), "--db", str(db_path)])
    out = capsys.readouterr().out
    assert rc == 1
    assert "[FAIL] README · 版本徽章" in out
    assert "version-9.9.9-blue" in out

    _write_readme(root)
    rc = manifest_mod.main(["--check", "--root", str(root), "--db", str(db_path)])
    assert rc == 0
    capsys.readouterr()


def test_generate_json_output(manifest_mod, tmp_path, capsys):
    root = tmp_path / "repo"
    db_path = _build_workspace(root)

    rc = manifest_mod.main(
        ["--generate", "--root", str(root), "--db", str(db_path), "--json"]
    )
    payload = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert payload["ok"] is True
    assert payload["mode"] == "generate"
    assert payload["manifest_path"] == "docs/data-manifest.json"
    assert payload["snapshot_path"] == "docs/data-snapshot.md"
    assert payload["warnings"] == []
    assert payload["manifest"]["version"] == "9.9.9"
    assert payload["manifest"]["knowledge"]["local_notes"] == 6


def test_check_detects_version_and_migration_mismatch(manifest_mod, tmp_path, capsys):
    root = tmp_path / "repo"
    db_path = _build_workspace(root)
    assert (
        manifest_mod.main(["--generate", "--root", str(root), "--db", str(db_path)]) == 0
    )
    capsys.readouterr()

    init_path = root / "src" / "idca" / "__init__.py"
    original_init = init_path.read_text(encoding="utf-8")
    init_path.write_text(original_init.replace('"9.9.9"', '"9.9.8"'), encoding="utf-8")
    rc = manifest_mod.main(["--check", "--root", str(root), "--db", str(db_path)])
    out = capsys.readouterr().out
    assert rc == 1
    assert "[FAIL] 版本 · src/idca/__init__.py __version__" in out
    init_path.write_text(original_init, encoding="utf-8")

    uv_path = root / "uv.lock"
    original_uv = uv_path.read_text(encoding="utf-8")
    uv_path.write_text(
        original_uv.replace('version = "9.9.9"', 'version = "9.9.8"'),
        encoding="utf-8",
    )
    rc = manifest_mod.main(["--check", "--root", str(root), "--db", str(db_path)])
    out = capsys.readouterr().out
    assert rc == 1
    assert "[FAIL] 版本 · uv.lock 项目版本" in out
    uv_path.write_text(original_uv, encoding="utf-8")

    conn = sqlite3.connect(db_path)
    try:
        conn.execute("UPDATE alembic_version SET version_num = '0001_a'")
        conn.commit()
    finally:
        conn.close()
    rc = manifest_mod.main(["--check", "--root", str(root), "--db", str(db_path)])
    out = capsys.readouterr().out
    assert rc == 1
    assert "[FAIL] 迁移 · 数据库 alembic_version 等于 head" in out
    assert "0001_a" in out

    conn = sqlite3.connect(db_path)
    try:
        conn.execute("UPDATE alembic_version SET version_num = '0002_b'")
        conn.commit()
    finally:
        conn.close()
    rc = manifest_mod.main(["--check", "--root", str(root), "--db", str(db_path)])
    assert rc == 0
    capsys.readouterr()


def test_check_ignores_generated_at_and_detects_artifact_drift(
    manifest_mod, tmp_path, capsys
):
    root = tmp_path / "repo"
    db_path = _build_workspace(root)
    assert (
        manifest_mod.main(["--generate", "--root", str(root), "--db", str(db_path)]) == 0
    )
    capsys.readouterr()

    manifest_path = root / "docs" / "data-manifest.json"
    snapshot_path = root / "docs" / "data-snapshot.md"
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    old_time = data["generated_at"]
    new_time = "2030-01-01T00:00:00Z"
    data["generated_at"] = new_time
    manifest_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    snapshot = snapshot_path.read_text(encoding="utf-8")
    assert f"- 生成时间（UTC）：{old_time}" in snapshot
    snapshot = snapshot.replace(
        f"- 生成时间（UTC）：{old_time}", f"- 生成时间（UTC）：{new_time}"
    )
    snapshot_path.write_text(snapshot, encoding="utf-8")

    rc = manifest_mod.main(["--check", "--root", str(root), "--db", str(db_path)])
    out = capsys.readouterr().out
    assert rc == 0, out

    data["knowledge"]["local_notes"] = 7
    manifest_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    rc = manifest_mod.main(["--check", "--root", str(root), "--db", str(db_path)])
    out = capsys.readouterr().out
    assert rc == 1
    assert "[FAIL] manifest · 与重算结果一致（忽略 generated_at）" in out
    assert "knowledge.local_notes" in out
    assert "[FAIL] snapshot" not in out

    data["knowledge"]["local_notes"] = 6
    manifest_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    snapshot_path.write_text(
        snapshot.replace("| 本地笔记 | 6 |", "| 本地笔记 | 7 |"), encoding="utf-8"
    )
    rc = manifest_mod.main(["--check", "--root", str(root), "--db", str(db_path)])
    out = capsys.readouterr().out
    assert rc == 1
    assert "[FAIL] snapshot · 与 manifest 渲染结果一致（忽略生成时间）" in out
    assert "第 " in out

    manifest_path.write_text(
        json.dumps(data, ensure_ascii=True, indent=2) + "\n", encoding="utf-8"
    )
    snapshot_path.write_text(snapshot, encoding="utf-8")
    rc = manifest_mod.main(["--check", "--root", str(root), "--db", str(db_path)])
    out = capsys.readouterr().out
    assert rc == 1
    assert "[FAIL] manifest · 格式规范" in out


def test_check_reports_missing_docs_and_missing_db(manifest_mod, tmp_path, capsys):
    root = tmp_path / "repo"
    db_path = _build_workspace(root)

    rc = manifest_mod.main(["--check", "--root", str(root), "--db", str(db_path)])
    out = capsys.readouterr().out
    assert rc == 1
    assert "[FAIL] manifest · 存在且可解析" in out
    assert "[FAIL] snapshot · 存在" in out
    assert "docs/data-manifest.json 不存在" in out

    rc = manifest_mod.main(
        ["--generate", "--root", str(root), "--db", str(tmp_path / "missing.db")]
    )
    err = capsys.readouterr().err
    assert rc == 1
    assert "数据库不存在" in err
    assert not (root / "docs" / "data-manifest.json").exists()
    assert not (root / "docs" / "data-snapshot.md").exists()

    rc = manifest_mod.main(
        ["--check", "--root", str(root), "--db", str(tmp_path / "missing.db"), "--json"]
    )
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert rc == 1
    assert payload["ok"] is False
    assert payload["mode"] == "check"
    assert "数据库不存在" in payload["error"]

    rc = manifest_mod.main(
        ["--check", "--root", str(root), "--db", str(db_path), "--json"]
    )
    payload = json.loads(capsys.readouterr().out)
    assert rc == 1
    assert payload["ok"] is False
    assert payload["failed"] >= 2
    assert any(
        item["group"] == "manifest" and item["ok"] is False for item in payload["checks"]
    )


def test_cli_subprocess_roundtrip(tmp_path):
    root = tmp_path / "repo"
    db_path = _build_workspace(root)
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    command = [sys.executable, str(SCRIPT)]

    generated = subprocess.run(
        [*command, "--generate", "--root", str(root), "--db", str(db_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    assert generated.returncode == 0, generated.stderr
    assert "已生成 docs/data-manifest.json" in generated.stdout

    checked = subprocess.run(
        [*command, "--check", "--root", str(root), "--db", str(db_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    assert checked.returncode == 0, checked.stdout + checked.stderr
    assert "0 项失败" in checked.stdout

    _write_readme(root, local_notes=7)
    failed = subprocess.run(
        [*command, "--check", "--root", str(root), "--db", str(db_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    assert failed.returncode == 1
    assert "[FAIL] README · 知识库展示" in failed.stdout


# ---------------------------------------------------------------------------
# 真实仓库（只读文件系统；无 knowledge/ 或 manifest 时跳过）
# ---------------------------------------------------------------------------


def test_real_repo_manifest_matches_filesystem(manifest_mod):
    manifest_path = ROOT / "docs" / "data-manifest.json"
    knowledge_dir = ROOT / "knowledge"
    rules_dir = ROOT / "src" / "idca" / "rules" / "builtin"
    if not manifest_path.is_file():
        pytest.skip("docs/data-manifest.json 尚未生成")
    if not knowledge_dir.is_dir() or not rules_dir.is_dir():
        pytest.skip("当前工作区没有 knowledge/ 或规则数据（可能未随仓库分发）")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    rules = manifest_mod.load_rules(ROOT)
    knowledge, cases = manifest_mod.load_knowledge(ROOT)

    assert manifest["rules"] == rules
    assert manifest["cases"] == cases
    for key in (
        "law_notes",
        "case_notes",
        "usage_notes",
        "unclassified_notes",
        "local_bases",
        "local_notes",
        "law_bases",
        "jurisdiction_bases",
        "original_bases",
        "jurisdictions",
        "jurisdiction_subtags",
        "law_base_names",
        "local_base_names",
    ):
        assert manifest["knowledge"][key] == knowledge[key], key

    active_md = [
        path
        for path in knowledge_dir.rglob("*.md")
        if ".trash" not in path.relative_to(knowledge_dir).parts
    ]
    assert manifest["knowledge"]["local_notes"] == len(active_md)
    assert manifest["rules"]["yaml_files"] == len(list(rules_dir.glob("*.yaml")))
