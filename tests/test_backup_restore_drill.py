"""Phase 5 备份恢复演练脚本的纯函数测试。

覆盖目录摘要（排除 .trash）、路径规范化、历史报告魔数与哈希校验、法规原件、
文档原件关联、旧引用抽样/不可解析分类、计数对比与 Alembic head 解析。
不读取真实 var/idca.db，也不启动服务。
"""

import hashlib
import importlib.util
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "backup_restore_drill.py"
LAW = "中华人民共和国个人信息保护法"


@pytest.fixture(scope="module")
def drill():
    spec = importlib.util.spec_from_file_location("backup_restore_drill_under_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_tree_summary_excludes_nested_trash_and_is_deterministic(drill, tmp_path):
    source = tmp_path / "knowledge"
    files = {
        "tenant/a.md": b"# A\n",
        "tenant/sub/b.txt": b"hello",
        "tenant/.trash/old.md": b"old",
        "tenant/sub/.trash/nested.md": b"nested",
    }
    for rel, data in files.items():
        path = source / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    summary = drill.tree_summary(source)
    assert summary["files"] == 2
    assert summary["md_files"] == 1
    assert summary["total_bytes"] == len(b"# A\n") + len(b"hello")
    assert summary["excluded"]["files"] == 2
    assert summary["excluded"]["bytes"] == len(b"old") + len(b"nested")
    assert summary["excluded"]["dir_names"] == [".trash"]

    expected = hashlib.sha256()
    for rel in ("tenant/a.md", "tenant/sub/b.txt"):
        expected.update(rel.encode("utf-8"))
        expected.update(b"\0")
        expected.update(hashlib.sha256(files[rel]).hexdigest().encode("ascii"))
        expected.update(b"\n")
    assert summary["digest"] == expected.hexdigest()

    target = tmp_path / "backup"
    copied = drill.copy_tree(source, target, exclude_dirs=(drill.TRASH_DIR_NAME,))
    assert copied["files"] == 2
    assert (target / "tenant/a.md").read_bytes() == b"# A\n"
    assert not (target / "tenant/.trash").exists()
    assert not (target / "tenant/sub/.trash").exists()
    assert drill.tree_summary(target)["digest"] == summary["digest"]

    reordered = tmp_path / "knowledge2"
    (reordered / "tenant/sub").mkdir(parents=True)
    (reordered / "tenant/sub/b.txt").write_bytes(b"hello")
    (reordered / "tenant/a.md").write_bytes(b"# A\n")
    assert drill.tree_summary(reordered)["digest"] == summary["digest"]

    (reordered / "tenant/a.md").write_bytes(b"# A changed\n")
    assert drill.tree_summary(reordered)["digest"] != summary["digest"]


def test_normalize_storage_path_and_resolve_under_root(drill, tmp_path):
    assert drill.normalize_storage_path(r"var\storage\t\doc\a.txt") == "var/storage/t/doc/a.txt"
    assert drill.normalize_storage_path(None) == ""
    assert drill.normalize_storage_path("") == ""

    root = tmp_path / "restore"
    target = root / "var/storage/t/doc/a.txt"
    target.parent.mkdir(parents=True)
    target.write_text("x", encoding="utf-8")
    resolved = drill.resolve_under_root(
        root, drill.normalize_storage_path(r"var\storage\t\doc\a.txt")
    )
    assert resolved == target.resolve()
    assert drill.resolve_under_root(root, "") is None
    assert drill.resolve_under_root(root, "../outside.txt") is None
    assert drill.resolve_under_root(root, "var/storage/../../../escape.txt") is None
    assert drill.resolve_under_root(root, "/etc/passwd") is None
    assert drill.resolve_under_root(root, "C:/Windows/win.ini") is None


def _insert_report(conn, row_id, review_id, fmt, content, *, sha=None, size=None):
    conn.execute(
        "INSERT INTO report_snapshots VALUES (?,?,?,?,?,?,?,?)",
        (
            row_id,
            review_id,
            fmt,
            "standard",
            f"{row_id}.{fmt}",
            sha if sha is not None else hashlib.sha256(content).hexdigest(),
            size if size is not None else len(content),
            sqlite3.Binary(content),
        ),
    )


def test_report_snapshot_checks_validate_hash_size_review_and_magic(drill, tmp_path):
    db = tmp_path / "reports.db"
    md = "# 报告\n".encode()
    docx = b"PK\x03\x04" + b"docx"
    pdf = b"%PDF-1.4\n" + b"pdf"
    conn = sqlite3.connect(db)
    try:
        conn.execute("CREATE TABLE reviews (id TEXT PRIMARY KEY)")
        conn.execute(
            "CREATE TABLE report_snapshots (id TEXT PRIMARY KEY, review_id TEXT, "
            "format TEXT, template TEXT, filename TEXT, sha256 TEXT, "
            "size_bytes INTEGER, content BLOB)"
        )
        conn.execute("INSERT INTO reviews VALUES ('r1')")
        _insert_report(conn, "md-ok", "r1", "md", md)
        _insert_report(conn, "docx-ok", "r1", "docx", docx)
        _insert_report(conn, "pdf-ok", "r1", "pdf", pdf)
        _insert_report(conn, "bad-hash", "r1", "md", md, sha="0" * 64)
        _insert_report(conn, "bad-size", "r1", "pdf", pdf, size=len(pdf) + 1)
        _insert_report(conn, "bad-magic", "r1", "pdf", b"NOPE")
        _insert_report(conn, "bad-review", "r-missing", "md", md)
        _insert_report(conn, "bad-md-utf8", "r1", "md", b"\xff\xfe")
        _insert_report(conn, "empty", "r1", "docx", b"")
        _insert_report(conn, "unknown-format", "r1", "xlsx", b"whatever")
        conn.commit()
    finally:
        conn.close()

    result = drill.check_report_snapshots(db)
    assert result["total"] == 10
    assert result["verified"] == 3
    assert result["failed"] == 7
    assert result["failure_count"] == 7
    assert result["formats"] == {"docx": 2, "md": 4, "pdf": 3, "xlsx": 1}
    assert result["passed"] is False
    by_id = {item["id"]: "；".join(item["reasons"]) for item in result["failures"]}
    assert "sha256 不匹配" in by_id["bad-hash"]
    assert "size_bytes 不匹配" in by_id["bad-size"]
    assert "pdf 缺少 %PDF 魔数" in by_id["bad-magic"]
    assert "关联 review 不存在" in by_id["bad-review"]
    assert "md 不是有效 UTF-8" in by_id["bad-md-utf8"]
    assert by_id["empty"] == "content 为空"
    assert "未知格式" in by_id["unknown-format"]

    empty_db = tmp_path / "empty-reports.db"
    conn = sqlite3.connect(empty_db)
    try:
        conn.execute("CREATE TABLE reviews (id TEXT PRIMARY KEY)")
        conn.execute(
            "CREATE TABLE report_snapshots (id TEXT PRIMARY KEY, review_id TEXT, "
            "format TEXT, template TEXT, filename TEXT, sha256 TEXT, "
            "size_bytes INTEGER, content BLOB)"
        )
        conn.commit()
    finally:
        conn.close()
    empty = drill.check_report_snapshots(empty_db)
    assert empty["total"] == 0
    assert empty["failed"] == 0
    assert empty["passed"] is True
    assert "未包含可核验历史报告" in empty["note"]


def test_law_originals_and_document_links(drill, tmp_path):
    db = tmp_path / "links.db"
    original_ok = b"original-bytes"
    original_bad = b"tampered"
    conn = sqlite3.connect(db)
    try:
        conn.execute(
            "CREATE TABLE law_originals (id TEXT PRIMARY KEY, sha256 TEXT, "
            "size_bytes INTEGER, content BLOB)"
        )
        conn.execute(
            "CREATE TABLE documents (id TEXT PRIMARY KEY, filename TEXT, "
            "storage_path TEXT, size_bytes INTEGER)"
        )
        conn.execute(
            "INSERT INTO law_originals VALUES (?,?,?,?)",
            (
                "o1",
                hashlib.sha256(original_ok).hexdigest(),
                len(original_ok),
                sqlite3.Binary(original_ok),
            ),
        )
        conn.execute(
            "INSERT INTO law_originals VALUES (?,?,?,?)",
            ("o2", "f" * 64, len(original_bad), sqlite3.Binary(original_bad)),
        )
        root = tmp_path / "restore"
        doc_ok = root / "var/storage/tenant/doc/file.txt"
        doc_ok.parent.mkdir(parents=True)
        doc_ok.write_bytes(b"document-content")
        orphan = root / "var/storage/tenant/orphan/extra.txt"
        orphan.parent.mkdir(parents=True)
        orphan.write_bytes(b"orphan")
        conn.execute(
            "INSERT INTO documents VALUES (?,?,?,?)",
            ("d1", "file.txt", r"var\storage\tenant\doc\file.txt", len(b"document-content")),
        )
        conn.execute(
            "INSERT INTO documents VALUES (?,?,?,?)",
            ("d2", "missing.txt", "var/storage/tenant/doc/missing.txt", 3),
        )
        conn.execute(
            "INSERT INTO documents VALUES (?,?,?,?)",
            ("d3", "wrong-size.txt", "var/storage/tenant/doc/file.txt", 999),
        )
        conn.execute(
            "INSERT INTO documents VALUES (?,?,?,?)",
            ("d4", "escape.txt", r"..\outside.txt", 1),
        )
        conn.execute(
            "INSERT INTO documents VALUES (?,?,?,?)",
            ("d5", "empty-path.txt", "", 0),
        )
        conn.commit()
    finally:
        conn.close()

    originals = drill.check_law_originals(db)
    assert originals["total"] == 2
    assert originals["matched"] == 1
    assert originals["mismatched"] == 1
    assert originals["passed"] is False
    assert originals["examples"][0]["id"] == "o2"
    assert "sha256 不匹配" in originals["examples"][0]["reasons"]

    documents = drill.check_document_links(root, db)
    assert documents["total"] == 5
    assert documents["ok"] == 1
    assert documents["missing"] == 1
    assert documents["size_mismatch"] == 1
    assert documents["invalid_path"] == 2
    assert documents["storage_files"] == 2
    assert documents["orphan_files"] == 1
    assert documents["orphan_examples"] == ["var/storage/tenant/orphan/extra.txt"]
    assert documents["passed"] is False
    reasons = {item["id"]: item["reason"] for item in documents["failures"]}
    assert reasons == {
        "d2": "文件不存在",
        "d3": "大小不一致",
        "d4": "storage_path 为空或路径越界",
        "d5": "storage_path 为空或路径越界",
    }


def _write_citation_db(
    path: Path,
    *,
    drop_finding: str | None = None,
    tamper_article: tuple[str, str] | None = None,
) -> None:
    conn = sqlite3.connect(path)
    try:
        conn.execute(
            "CREATE TABLE findings (id TEXT PRIMARY KEY, review_id TEXT, law TEXT, article TEXT)"
        )
        conn.execute(
            "CREATE TABLE law_articles (id TEXT PRIMARY KEY, law_code TEXT, "
            "law_name TEXT, article_no TEXT, content TEXT, corpus_version TEXT)"
        )
        for index in range(6):
            conn.execute(
                "INSERT INTO law_articles VALUES (?,?,?,?,?,?)",
                (
                    f"a{index}",
                    "PIPL",
                    LAW,
                    f"第{index + 1}条",
                    f"正文{index}",
                    "2026.12.2",
                ),
            )
        findings = [(f"f{index}", "r1", LAW, f"第{index + 1}条") for index in range(7)]
        findings.extend(
            [
                ("f-range", "r2", LAW, "第四十四条至第四十七条"),
                ("f-law", "r2", "网络数据安全管理条例", "第二十四条"),
            ]
        )
        for row in findings:
            if row[0] != drop_finding:
                conn.execute("INSERT INTO findings VALUES (?,?,?,?)", row)
        if tamper_article is not None:
            article_id, content = tamper_article
            conn.execute("UPDATE law_articles SET content = ? WHERE id = ?", (content, article_id))
        conn.commit()
    finally:
        conn.close()


def test_citation_sampling_resolution_and_gap_classification(drill, tmp_path):
    source = tmp_path / "source.db"
    _write_citation_db(source)

    result = drill.check_citations(source, source, seed=20261230, sample_count=5)
    assert result["total_findings"] == 9
    assert result["resolvable"] == 6
    assert result["unresolved"] == 3
    assert result["sampled"] == 5
    assert result["verified"] == 5
    assert result["passed"] is True
    assert result["resolution_set_unchanged"] is True
    assert [item["finding_id"] for item in result["samples"]] == [
        item["finding_id"]
        for item in drill.check_citations(source, source, seed=20261230, sample_count=5)["samples"]
    ]
    for sample in result["samples"]:
        assert sample["restored_resolved"] is True
        assert sample["content_sha256_unchanged"] is True
        assert len(sample["content_sha256_prefix"]) == 16
        assert sample["content_sha256"].startswith(sample["content_sha256_prefix"])
        assert sample["law_article_id"] in {f"a{index}" for index in range(6)}
        assert sample["corpus_version"] == "2026.12.2"

    categories = {item["category"]: item["count"] for item in result["unresolved_categories"]}
    assert categories == {"范围条号": 1, "正文未入库": 2}
    details = {
        detail["detail"]: detail["count"]
        for item in result["unresolved_categories"]
        for detail in item["details"]
    }
    assert details["法规未在 law_articles 中入库：网络数据安全管理条例"] == 1
    assert details["法规存在，但该条文号未入库"] == 1
    assert len(result["unresolved_examples"]) == 3

    all_samples = drill.check_citations(source, source, seed=7, sample_count=10)
    assert all_samples["sampled"] == 6
    assert all_samples["verified"] == 6
    assert all_samples["notes"]

    zero = drill.check_citations(source, source, seed=7, sample_count=0)
    assert zero["sampled"] == 0
    assert zero["verified"] == 0
    assert zero["passed"] is True
    assert zero["notes"]

    first_sample = result["samples"][0]
    tampered = tmp_path / "tampered.db"
    _write_citation_db(
        tampered,
        tamper_article=(first_sample["law_article_id"], "被篡改的正文"),
    )
    mutated = drill.check_citations(source, tampered, seed=20261230, sample_count=5)
    changed = next(
        item for item in mutated["samples"] if item["finding_id"] == first_sample["finding_id"]
    )
    assert changed["restored_resolved"] is True
    assert changed["content_sha256_unchanged"] is False
    assert mutated["verified"] == 4
    assert mutated["all_samples_ok"] is False
    assert mutated["passed"] is False

    dropped = tmp_path / "dropped.db"
    _write_citation_db(dropped, drop_finding="f0")
    missing = drill.check_citations(source, dropped, seed=20261230, sample_count=5)
    assert missing["resolution_set_unchanged"] is False
    assert missing["final_resolvable"] == 5
    assert missing["passed"] is False

    assert drill.classify_unresolved_article(LAW, "第四十四条至第四十七条", {})[0] == "范围条号"
    assert (
        drill.classify_unresolved_article("网络数据安全管理条例", "第二十四条", {})[0]
        == "正文未入库"
    )
    articles = {("中华人民共和国个人信息保护法", "第一条"): {"id": "a0"}}
    assert drill.classify_unresolved_article(LAW, "第二条", articles)[0] == "正文未入库"


def test_table_count_comparison_detects_loss_and_allows_new_tables(drill):
    base = {"documents": 12, "findings": 190}
    assert drill.compare_table_counts(base, dict(base), allow_new=False)["passed"] is True

    grown = {**base, "law_impact_notices": 0}
    allowed = drill.compare_table_counts(base, grown, allow_new=True)
    assert allowed["passed"] is True
    assert allowed["new_tables"] == {"law_impact_notices": 0}
    rejected = drill.compare_table_counts(base, grown, allow_new=False)
    assert rejected["passed"] is False
    assert rejected["violations"][0]["reason"] == "出现未预期的新表"

    lost = {"documents": 11, "findings": 190}
    result = drill.compare_table_counts(base, lost, allow_new=False)
    assert result["passed"] is False
    assert result["violations"][0]["table"] == "documents"
    assert result["violations"][0]["reason"] == "行数不一致"

    missing = {"documents": 12}
    result = drill.compare_table_counts(base, missing, allow_new=False)
    assert result["passed"] is False
    assert result["violations"][0]["reason"] == "目标库缺少该表"


def test_sample_markdown_files_reads_excerpt_and_skips_trash(drill, tmp_path):
    root = tmp_path / "knowledge"
    for index in range(4):
        path = root / f"tenant/doc{index}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"# 标题{index}\n\n正文内容 " + "甲" * 300, encoding="utf-8")
    trash = root / "tenant/.trash/old.md"
    trash.parent.mkdir(parents=True)
    trash.write_text("旧文件", encoding="utf-8")
    (root / "tenant/note.txt").write_text("not markdown", encoding="utf-8")

    samples = drill.sample_markdown_files(root, seed=20261230, count=3)
    assert len(samples) == 3
    assert all(item["readable"] for item in samples)
    assert all(len(item["excerpt"]) <= 200 for item in samples)
    assert all(".trash" not in item["path"] for item in samples)
    again = drill.sample_markdown_files(root, seed=20261230, count=3)
    assert [item["path"] for item in samples] == [item["path"] for item in again]


def test_alembic_heads_parsing_and_repo_head(drill):
    assert drill.parse_alembic_heads("0097_law_impact_notices (head)\n") == [
        "0097_law_impact_notices"
    ]
    assert drill.parse_alembic_heads(
        "INFO [alembic] 0097_one (head)\n0098_two (head)\n0097_one (head)\n"
    ) == ["0097_one", "0098_two"]
    assert drill.parse_alembic_heads("") == []

    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    script = ScriptDirectory.from_config(config)
    assert script.get_heads() == ["0102_revision_check_amendments"]
    # 内置特征检查锚在 0099（0096→0099 升级新增 revision_finding_dispositions），
    # 它是历史锚点而不是当前 head：head 推进后脚本按「不适用」处理并给出告警，
    # 因此这里只要求它仍在迁移链上
    assert drill.EXPECTED_HEAD_FOR_FEATURE == "0099_revision_finding_dispositions"
    assert drill.EXPECTED_HEAD_FOR_FEATURE in {
        revision.revision for revision in script.walk_revisions()
    }
