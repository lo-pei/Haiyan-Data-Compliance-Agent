"""迁移 revision id 长度约束（审核 low #87）。

Alembic 默认把 `alembic_version.version_num` 建成 VARCHAR(32)，超过 32 字符的
revision id 在 PostgreSQL 上会因 "value too long" 升级失败。项目里已有
`0026_classification_rule_versions`（33 字符）这一历史例外：id 已写入既有环境的
版本表，改名会让这些库找不到当前版本，因此保留，并由 `alembic/env.py` 把版本列
加宽到 VARCHAR(255)（CR-146）。

本测试的作用是拦住「新增」超长 id：除了白名单里的历史例外，其余修订必须 ≤ 32 字符。
"""

import ast
from pathlib import Path

VERSIONS = Path(__file__).resolve().parents[1] / "alembic" / "versions"
MAX_LENGTH = 32
# 历史例外（33–40 字符）：这些 id 已写入既有环境的 alembic_version，改名会让库找不到
# 当前版本。容纳方式见 alembic/env.py 的 _VERSION_COLUMN_LENGTH = 255（CR-146）。
# 本测试只拦「新增」的超长 id；新增修订请控制在 32 字符以内。
DOCUMENTED_LONG_IDS = {
    "0026_classification_rule_versions",  # 33
    "0048_tenant_remediation_approvers",  # 33
    "0049_tenant_remediation_alert_recipients",  # 40
    "0068_product_reviewer_note_ignored",  # 34
    "0072_product_reviewer_note_reasons",  # 34
    "0074_remediation_reopen_pending_unique",  # 38
    "0079_assistant_context_compression",  # 34
    "0099_revision_finding_dispositions",  # 34
}


def _revision_ids() -> dict[str, str]:
    """返回 {revision_id: 文件名}。"""
    found: dict[str, str] = {}
    for path in sorted(VERSIONS.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if (
                isinstance(node, ast.Assign)
                and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id == "revision"
                and isinstance(node.value, ast.Constant)
                and isinstance(node.value.value, str)
            ):
                found[node.value.value] = path.name
    return found


def test_revision_ids_fit_default_version_column():
    ids = _revision_ids()
    assert ids, "未解析到任何 revision id，检查 glob / AST 逻辑"

    too_long = {
        revision: name
        for revision, name in ids.items()
        if len(revision) > MAX_LENGTH and revision not in DOCUMENTED_LONG_IDS
    }
    assert not too_long, f"新增修订的 revision id 超过 {MAX_LENGTH} 字符：{too_long}"


def test_documented_exception_still_exists():
    """白名单里的例外必须真实存在，否则说明记录已过期，应删掉白名单项。"""
    ids = _revision_ids()
    missing = DOCUMENTED_LONG_IDS - set(ids)
    assert not missing, f"白名单中的 revision 已不存在：{missing}"
    assert all(len(revision) > MAX_LENGTH for revision in DOCUMENTED_LONG_IDS)


def test_chain_is_single_head_and_ids_unique():
    """顺带校验 revision id 唯一、链上只有一个 head（与 alembic heads 一致）。"""
    ids = _revision_ids()
    files = list(VERSIONS.glob("*.py"))
    assert len(ids) == len(files), "有迁移文件未定义 revision 或被重复解析"

    down_revisions: set[str] = set()
    for path in sorted(VERSIONS.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if (
                isinstance(node, ast.Assign)
                and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id == "down_revision"
            ):
                value = node.value
                if isinstance(value, ast.Constant) and isinstance(value.value, str):
                    down_revisions.add(value.value)
                elif isinstance(value, ast.Tuple):
                    for element in value.elts:
                        if isinstance(element, ast.Constant):
                            down_revisions.add(element.value)

    heads = set(ids) - down_revisions
    assert len(heads) == 1, f"迁移链应只有一个 head，实际：{sorted(heads)}"
