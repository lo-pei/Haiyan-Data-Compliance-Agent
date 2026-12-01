#!/usr/bin/env python3
"""IDCA 变更日志校验脚本。

三种模式：
  diff    校验一个提交区间（CI 使用）
  staged  校验暂存区（本地提交前使用）
  all     校验仓库整体一致性（索引、文件、版本号是否对得上）

规则依据：docs/changelog/README.md 与 docs/项目开发计划书.md §14.6
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[1]
CHANGELOG_REL = "docs/changelog"
CHANGELOG_DIR = ROOT / CHANGELOG_REL
INDEX_REL = f"{CHANGELOG_REL}/README.md"
STATE_REL = f"{CHANGELOG_REL}/STATE.md"
INDEX_FILE = ROOT / INDEX_REL
STATE_FILE = ROOT / STATE_REL

EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"

CR_FILE_RE = re.compile(r"^CR-(\d{8})-(\d{3})-[a-z0-9][a-z0-9-]*\.md$")
STATE_VERSION_RE = re.compile(r"当前版本\s*\|\s*`?\s*v?(\d+)\.(\d+)\.(\d+)")
CR_VERSION_RE = re.compile(
    r"项目版本[^\n]*?v?(\d+)\.(\d+)\.(\d+)\s*(?:→|->)\s*v?(\d+)\.(\d+)\.(\d+)"
)
INDEX_LINK_RE = re.compile(r"\]\((\d{4}/(CR-\d{8}-\d{3}-[a-z0-9-]+\.md))\)")

REQUIRED_FIELDS = ("项目版本", "变更类型", "日期", "回滚", "下一步")


class GitError(RuntimeError):
    """git 命令执行失败。"""


def git(*args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        raise GitError(proc.stderr.strip() or f"git {' '.join(args)} 执行失败")
    return proc.stdout


def rev_exists(rev: str) -> bool:
    if not rev or set(rev) == {"0"}:
        return False
    proc = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    return proc.returncode == 0


def parse_entries(raw: str) -> list[tuple[str, str]]:
    entries: list[tuple[str, str]] = []
    for line in raw.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        entries.append((parts[0][:1], parts[-1].replace("\\", "/")))
    return entries


def diff_entries(base: str, head: str) -> list[tuple[str, str]]:
    return parse_entries(git("diff", "--name-status", "--find-renames", base, head))


def staged_entries() -> list[tuple[str, str]]:
    return parse_entries(git("diff", "--cached", "--name-status", "--find-renames"))


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.exists() else ""


def read_at(rev: str, rel: str) -> str:
    try:
        return git("show", f"{rev}:{rel}")
    except GitError:
        return ""


def rel(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def fmt(version: tuple[int, int, int] | None) -> str:
    return "未知" if version is None else "v" + ".".join(str(x) for x in version)


def parse_state_version(text: str) -> tuple[int, int, int] | None:
    match = STATE_VERSION_RE.search(text)
    if not match:
        return None
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


def cr_id_of(path: Path) -> str | None:
    match = CR_FILE_RE.match(path.name)
    return None if not match else f"CR-{match.group(1)}-{match.group(2)}"


def cr_target_version(path: Path) -> tuple[int, int, int] | None:
    match = CR_VERSION_RE.search(read_text(path))
    if not match:
        return None
    return (int(match.group(4)), int(match.group(5)), int(match.group(6)))


def validate_cr_file(path: Path, errors: list[str]) -> None:
    """校验单个 CR 文件的命名与必填字段。"""
    cr_id = cr_id_of(path)
    if cr_id is None:
        errors.append(f"{rel(path)}：文件名不符合 CR-YYYYMMDD-NNN-<slug>.md")
        return
    text = read_text(path)
    if cr_id not in text:
        errors.append(f"{rel(path)}：正文未出现编号 {cr_id}")
    missing = [field for field in REQUIRED_FIELDS if field not in text]
    if missing:
        errors.append(f"{rel(path)}：缺少必需字段 {'、'.join(missing)}")


def check_repository(errors: list[str]) -> None:
    """校验仓库整体一致性：CR 文件、索引表、STATE 三者互相对应。"""
    index_text = read_text(INDEX_FILE)
    if not index_text:
        errors.append(f"缺少 {INDEX_REL}")
        return

    cr_files = sorted(p for p in CHANGELOG_DIR.rglob("CR-*.md") if p.is_file())
    if not cr_files:
        errors.append(f"{CHANGELOG_REL} 下没有任何 CR 记录")

    for path in cr_files:
        cr_id = cr_id_of(path)
        if cr_id is None:
            errors.append(f"{rel(path)}：文件名不符合 CR-YYYYMMDD-NNN-<slug>.md")
        elif cr_id not in index_text:
            errors.append(f"{rel(path)}：未在变更索引表中登记（{cr_id}）")

    for match in INDEX_LINK_RE.finditer(index_text):
        target = match.group(1)
        if not (CHANGELOG_DIR / target).exists():
            errors.append(f"索引表指向的文件不存在：{target}")

    if parse_state_version(read_text(STATE_FILE)) is None:
        errors.append(f"{STATE_REL} 中未找到「当前版本」")


def report(errors: list[str], notes: list[str]) -> int:
    for note in notes:
        print(f"[信息] {note}")
    if errors:
        print("\n变更日志校验未通过：")
        for item in errors:
            print(item if item.startswith("  ") else f"  ✗ {item}")
        print("\n修正方式见 docs/changelog/README.md。")
        return 1
    print("变更日志校验通过。")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="IDCA 变更日志校验")
    parser.add_argument("--mode", choices=("diff", "staged", "all"), default="diff")
    parser.add_argument("--base", default=None, help="diff 模式的基线 revision")
    parser.add_argument("--head", default="HEAD", help="diff 模式的终点 revision")
    args = parser.parse_args(argv)

    errors: list[str] = []
    notes: list[str] = []

    if args.mode == "all":
        check_repository(errors)
        return report(errors, notes)

    if args.mode == "staged":
        entries = staged_entries()
        base_rev = "HEAD"
    else:
        requested = args.base or "HEAD~1"
        if rev_exists(requested):
            base_rev = requested
        else:
            base_rev = EMPTY_TREE
            notes.append(f"基线 {requested} 不可用，按首次提交（空树）处理")
        entries = diff_entries(base_rev, args.head)

    if not entries:
        notes.append("本次改动为空，跳过区间校验")
        check_repository(errors)
        return report(errors, notes)

    new_crs: list[Path] = []
    project_changed: list[str] = []
    touched: set[str] = set()

    for status, path in entries:
        touched.add(path)
        if status == "D":
            continue
        if path.startswith(CHANGELOG_REL + "/"):
            if status == "A" and CR_FILE_RE.match(Path(path).name):
                new_crs.append(ROOT / path)
        else:
            project_changed.append(path)

    if project_changed and not new_crs:
        errors.append(
            f"检测到 {len(project_changed)} 个非日志文件改动，但未新增任何 CR 记录："
        )
        errors.extend(f"  - {item}" for item in project_changed[:20])
        if len(project_changed) > 20:
            errors.append(f"  ...（其余 {len(project_changed) - 20} 个略）")

    if new_crs:
        for path in new_crs:
            if path.exists():
                validate_cr_file(path, errors)
            else:
                errors.append(f"{rel(path)}：出现在改动集中但工作区不存在")

        if INDEX_REL not in touched:
            errors.append(f"新增了 CR，但未更新变更索引表 {INDEX_REL}")
        if STATE_REL not in touched:
            errors.append(f"新增了 CR，但未更新基线快照 {STATE_REL}")

        targets = [v for v in (cr_target_version(p) for p in new_crs if p.exists()) if v]
        new_version = parse_state_version(read_text(STATE_FILE))
        base_version = parse_state_version(read_at(base_rev, STATE_REL))

        if new_version is None:
            errors.append(f"无法从 {STATE_REL} 解析出「当前版本」")
        else:
            if base_version is not None and new_version <= base_version:
                errors.append(
                    f"项目版本未递增：{fmt(base_version)} → {fmt(new_version)}"
                )
            if targets and new_version not in targets:
                errors.append(
                    "CR 记录的目标版本 "
                    + "、".join(fmt(v) for v in targets)
                    + f" 与 STATE.md 当前版本 {fmt(new_version)} 不一致"
                )

    check_repository(errors)
    return report(errors, notes)


if __name__ == "__main__":
    sys.exit(main())
