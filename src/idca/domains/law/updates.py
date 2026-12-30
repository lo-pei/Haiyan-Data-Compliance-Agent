"""法规语料更新流水线：差异比对、影响条款提示与重建索引。

外部法规变更时，先把新语料作为一张「更新单」提交，与库里现行条文逐条比对，
再解析内置规则引用的条文号，列出会被这次变更影响的规则；人工确认后才应用，
应用时重写 `law_articles`（检索索引即条文表本身）并记录版本。

与条文表一致，更新单全租户共享：法规是公共参考数据，不按租户区分。
"""

from __future__ import annotations

import difflib
import json
import re
from datetime import UTC, datetime, timedelta

import yaml
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.domains.law.service import normalize_corpus
from idca.platform.audit import AuditContext
from idca.platform.models import (
    LawArticle,
    LawCorpusRollbackApproval,
    LawCorpusUpdate,
    LawCorpusUpdateApproval,
    LawQaRecord,
)
from idca.rules.dsl import Rule
from idca.rules.engine import load_rules

# 未指定法规代码时的默认值：保持旧调用方口径（只核对《个人信息保护法》）
RULE_LAW_CODE = "PIPL"
# 规则库已覆盖的法规：代码用于匹配，名称仅用于展示与旧规则反查
RULE_LAW_NAMES: dict[str, str] = {
    "PIPL": "中华人民共和国个人信息保护法",
    "DSL": "中华人民共和国数据安全法",
    "CSL": "中华人民共和国网络安全法",
    "NDSR": "网络数据安全管理条例",
}
# 规则影响核对结论：命中 / 已核对无关联规则 / 暂未建立映射（未知法规）
RULE_IMPACT_MATCHED = "matched"
RULE_IMPACT_NO_MATCH = "no_match"
RULE_IMPACT_UNMAPPED = "unmapped"
MAX_APPROVERS = 10
# 租户级法规会签人按法规代码配置：特殊键 "*" 为未命中法规时使用的默认组
LAW_APPROVER_DEFAULT_CODE = "*"
MAX_LAW_APPROVER_CODES = 20
_LAW_CODE_KEY = re.compile(r"^(?:\*|[A-Za-z0-9_-]{1,32})$")
# 正文差异只保留有限行数，避免把整部法规的 diff 塞进更新单 JSON
TEXT_DIFF_LINES = 120
FIELD_PREVIEW_CHARS = 2000
# 结构化款/项差异：单条更新单 JSON 里的体积上限，超出部分截断并置 truncated
STRUCTURED_DIFF_UNITS = 60
STRUCTURED_DIFF_CHANGES = 60
STRUCTURED_UNIT_CHARS = 500
# 项的行首标记：（一）（二）… 用中文数字编号
_ITEM_MARKER = re.compile(r"^（[零〇一二两三四五六七八九十百千]+）")
# 来源页快照是折叠空白后的整段文本（没有换行），按项标记在任意位置断行，
# 把项恢复成行首形态后再拆款/项；仅用于来源变化历史，更新单正文本身带换行
_INLINE_ITEM = re.compile(r"(?=（[零〇一二两三四五六七八九十百千]+）)")
# 问答引用检查只扫描租户最近的这些记录，避免全表扫描
QA_SCAN_LIMIT = 5000


class NotUpdateApproverError(ValueError):
    """当前用户不在更新单会签名单内。"""

_CN_DIGITS = {
    "零": 0,
    "〇": 0,
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}
_CN_UNITS = {"十": 10, "百": 100, "千": 1000}

_ARTICLE_REF = re.compile(r"第([零〇一二两三四五六七八九十百千]+)条")
# 条号后缀（之一/之二…）：与基本条是不同条文，匹配时不能混用（CR-20261230-023）
_ARTICLE_WITH_SUFFIX = re.compile(
    r"第([零〇一二两三四五六七八九十百千]+)条(?:之([零〇一二两三四五六七八九十]+))?"
)
_ARTICLE_RANGE = re.compile(
    r"第([零〇一二两三四五六七八九十百千]+)条\s*(?:至|到|—|－|-|~|～)\s*第?"
    r"([零〇一二两三四五六七八九十百千]+)条"
)

# 参与「是否变化」比较的字段；语料版本单独处理，不会因此把每条都算成内容更新
_COMPARE_FIELDS = ("topic", "content", "law_name", "effective_date", "source_url")


def parse_payload(payload: dict | None, yaml_text: str | None) -> dict:
    """把接口收到的结构化 payload 或 YAML 文本统一成语料字典。"""
    if payload and yaml_text:
        raise ValueError("payload 与 yaml 只能传一个")
    if yaml_text:
        try:
            data = yaml.safe_load(yaml_text)
        except yaml.YAMLError as exc:
            raise ValueError(f"YAML 解析失败：{exc}") from exc
        if not isinstance(data, dict):
            raise ValueError("YAML 顶层必须是对象")
        return data
    if not isinstance(payload, dict):
        raise ValueError("缺少语料 payload 或 yaml")
    return payload


def chinese_number(text: str) -> int:
    """中文数字转阿拉伯数字（支持到千位）：四十四 → 44，一百零五 → 105。"""
    total = 0
    current = 0
    for char in text:
        if char in _CN_DIGITS:
            current = _CN_DIGITS[char]
        elif char in _CN_UNITS:
            total += (current or 1) * _CN_UNITS[char]
            current = 0
        else:
            return 0
    return total + current


def article_number(article_no: str) -> int | None:
    """「第四十五条」→ 45；无法解析时返回 None。"""
    match = _ARTICLE_REF.search(article_no)
    if match is None:
        return None
    value = chinese_number(match.group(1))
    return value or None


def referenced_numbers(article_text: str) -> set[int]:
    """解析规则里的条文引用：支持单条、顿号列举与「第X条至第Y条」区间。"""
    numbers: set[int] = set()
    for start, end in _ARTICLE_RANGE.findall(article_text):
        first, last = chinese_number(start), chinese_number(end)
        if first and last and first <= last and last - first <= 200:
            numbers.update(range(first, last + 1))
    for item in _ARTICLE_REF.findall(article_text):
        value = chinese_number(item)
        if value:
            numbers.add(value)
    return numbers


def article_keys(article_text: str) -> set[tuple[int, int]]:
    """把条号引用解析为 ``(条号, 后缀序号)`` 集合；基本条后缀为 0。

    「第四十五条」→ ``{(45, 0)}``；「第四十五条之一」→ ``{(45, 1)}``；
    顿号列举逐条解析；「第四十四条至第四十七条」只展开基本条 44~47。
    基本条与「之一/之二」是不同条文：更新基本条不会命中后缀条引用，反之亦然。
    """
    keys: set[tuple[int, int]] = set()
    for start, end in _ARTICLE_RANGE.findall(article_text):
        first, last = chinese_number(start), chinese_number(end)
        if first and last and first <= last and last - first <= 200:
            keys.update((number, 0) for number in range(first, last + 1))
    for number_text, suffix_text in _ARTICLE_WITH_SUFFIX.findall(article_text):
        number = chinese_number(number_text)
        if not number:
            continue
        suffix = chinese_number(suffix_text) if suffix_text else 0
        keys.add((number, suffix))
    return keys


def _email(value: str) -> str:
    return (value or "").strip().lower()


def normalize_approvers(approvers: list[str] | None) -> list[str]:
    """去空、去重、统一小写，最多 10 位；顺序保持输入顺序。"""
    result: list[str] = []
    for raw in approvers or []:
        value = _email(raw)
        if value and value not in result:
            result.append(value)
    if len(result) > MAX_APPROVERS:
        raise ValueError(f"会签人最多 {MAX_APPROVERS} 位")
    return result


def normalize_threshold(approvers: list[str], threshold: int | None) -> int:
    if not approvers:
        return 1
    value = len(approvers) if threshold is None else int(threshold)
    if value < 1 or value > len(approvers):
        raise ValueError(f"通过人数需在 1~{len(approvers)} 之间")
    return value


def normalize_law_code_key(code: str) -> str:
    """法规会签人配置键：法规代码统一转大写作键，"*" 保留为默认组。"""
    value = (code or "").strip().upper()
    if value == LAW_APPROVER_DEFAULT_CODE:
        return value
    if not value:
        raise ValueError("法规代码不能为空")
    if not _LAW_CODE_KEY.match(value):
        raise ValueError(
            f"法规代码「{code}」不合法：仅限字母、数字、下划线与连字符，最多 32 字符"
        )
    return value


def _preview(value: object) -> str:
    text = "" if value is None else str(value)
    if len(text) <= FIELD_PREVIEW_CHARS:
        return text
    return text[:FIELD_PREVIEW_CHARS] + "…（已截断）"


def content_diff(old: str, new: str) -> list[str]:
    """给变化条文生成统一 diff 片段，供页面预览；过长只保留前 120 行。"""
    lines = list(
        difflib.unified_diff(
            (old or "").splitlines(),
            (new or "").splitlines(),
            fromfile="现行",
            tofile="提交",
            lineterm="",
        )
    )
    if len(lines) > TEXT_DIFF_LINES:
        lines = lines[:TEXT_DIFF_LINES] + ["…（差异过长，已截断）"]
    return lines


def _split_inline_items(text: str) -> str:
    """在每个「（一）」项标记前断行，把折叠空白后没有换行的正文恢复成行首形态。"""
    return _INLINE_ITEM.sub("\n", text or "")


def _content_units(text: str, *, inline_items: bool = False) -> list[dict]:
    """把条文正文按行拆成款/项单元：以（一）（二）… 开头的行为项，其余非空行为款。

    款按出现顺序编号「第N款」，项沿用行首标记作标签；中文法规的项直接写在款下。
    `inline_items` 为真时先按项标记断行，适配没有换行的来源页快照。
    """
    source = _split_inline_items(text) if inline_items else text
    units: list[dict] = []
    paragraph_no = 0
    for line in (source or "").splitlines():
        value = line.strip()
        if not value:
            continue
        marker = _ITEM_MARKER.match(value)
        if marker is not None:
            units.append({"kind": "item", "label": marker.group(0), "text": value})
            continue
        paragraph_no += 1
        units.append({"kind": "paragraph", "label": f"第{paragraph_no}款", "text": value})
    return units


def _clip_unit(text: str) -> str:
    if len(text) <= STRUCTURED_UNIT_CHARS:
        return text
    return text[:STRUCTURED_UNIT_CHARS] + "…（已截断）"


def structured_content_diff(old: str, new: str, *, inline_items: bool = False) -> dict:
    """按款/项对齐正文变化，返回结构化差异与并排视图数据。

    `old_units` / `new_units` 为两侧完整（受上限约束）的款/项单元，供页面并排展示；
    `changes` 只列出有变化的单元配对（一一配对的变化记 updated，多出的一侧记
    added / removed），并用两侧下标指回单元列表。单元数、变化数与单条字数都有
    上限，任一上限触发即置 `truncated`。`inline_items` 见 `_content_units`。
    """
    old_all = _content_units(old, inline_items=inline_items)
    new_all = _content_units(new, inline_items=inline_items)
    summary = {
        "paragraphs_old": sum(1 for unit in old_all if unit["kind"] == "paragraph"),
        "paragraphs_new": sum(1 for unit in new_all if unit["kind"] == "paragraph"),
        "items_old": sum(1 for unit in old_all if unit["kind"] == "item"),
        "items_new": sum(1 for unit in new_all if unit["kind"] == "item"),
        "added": 0,
        "removed": 0,
        "updated": 0,
    }
    truncated = len(old_all) > STRUCTURED_DIFF_UNITS or len(new_all) > STRUCTURED_DIFF_UNITS
    old_units = [dict(unit) for unit in old_all[:STRUCTURED_DIFF_UNITS]]
    new_units = [dict(unit) for unit in new_all[:STRUCTURED_DIFF_UNITS]]
    for unit in old_units + new_units:
        if len(unit["text"]) > STRUCTURED_UNIT_CHARS:
            truncated = True
        unit["text"] = _clip_unit(unit["text"])

    matcher = difflib.SequenceMatcher(
        a=[unit["text"] for unit in old_units],
        b=[unit["text"] for unit in new_units],
        autojunk=False,
    )
    changes: list[dict] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        pairs: list[tuple[int | None, int | None]] = []
        if tag == "delete":
            pairs = [(index, None) for index in range(i1, i2)]
        elif tag == "insert":
            pairs = [(None, index) for index in range(j1, j2)]
        else:  # replace：同类型（款↔款、项↔项）按下标一一配对，其余记删除/新增
            depth = 0
            limit = min(i2 - i1, j2 - j1)
            while (
                depth < limit
                and old_units[i1 + depth]["kind"] == new_units[j1 + depth]["kind"]
            ):
                depth += 1
            pairs = [(i1 + offset, j1 + offset) for offset in range(depth)]
            pairs += [(index, None) for index in range(i1 + depth, i2)]
            pairs += [(None, index) for index in range(j1 + depth, j2)]
        for old_index, new_index in pairs:
            old_unit = old_units[old_index] if old_index is not None else None
            new_unit = new_units[new_index] if new_index is not None else None
            unit = new_unit or old_unit
            assert unit is not None  # 配对至少一侧存在
            if old_unit is not None and new_unit is not None:
                change_type = "updated"
            elif old_unit is not None:
                change_type = "removed"
            else:
                change_type = "added"
            summary[change_type] += 1
            changes.append(
                {
                    "kind": unit["kind"],
                    "type": change_type,
                    "old_index": old_index,
                    "new_index": new_index,
                    "old_label": old_unit["label"] if old_unit is not None else "",
                    "new_label": new_unit["label"] if new_unit is not None else "",
                    "old": old_unit["text"] if old_unit is not None else "",
                    "new": new_unit["text"] if new_unit is not None else "",
                }
            )
    if len(changes) > STRUCTURED_DIFF_CHANGES:
        changes = changes[:STRUCTURED_DIFF_CHANGES]
        truncated = True
    return {
        "summary": summary,
        "old_units": old_units,
        "new_units": new_units,
        "changes": changes,
        "truncated": truncated,
    }


def diff_corpus(rows: list[dict], current_rows: list[LawArticle]) -> dict:
    """按条文号比对：新增 / 内容变化 / 删除 / 未变，返回可入库的差异快照。

    变化项附带字段级新旧值，正文另附统一 diff 片段与结构化款/项差异，便于应用前预览。
    """
    current = {item.article_no: item for item in current_rows}
    incoming = {row["article_no"]: row for row in rows}
    added: list[dict] = []
    updated: list[dict] = []
    unchanged = 0
    for article_no, row in incoming.items():
        existing = current.get(article_no)
        if existing is None:
            added.append({"article_no": article_no, "topic": row["topic"], "fields": ["新增"]})
            continue
        fields = [
            field for field in _COMPARE_FIELDS if getattr(existing, field) != row[field]
        ]
        if fields:
            changes = {
                field: {
                    "old": _preview(getattr(existing, field, "")),
                    "new": _preview(row.get(field, "")),
                }
                for field in fields
            }
            item = {
                "article_no": article_no,
                "topic": row["topic"],
                "fields": fields,
                "changes": changes,
            }
            if "content" in fields:
                item["content_diff"] = content_diff(existing.content, row["content"])
                item["structured_diff"] = structured_content_diff(
                    existing.content, row["content"]
                )
            updated.append(item)
        else:
            unchanged += 1
    removed = [
        {"article_no": article_no, "topic": item.topic, "fields": ["删除"]}
        for article_no, item in current.items()
        if article_no not in incoming
    ]
    return {
        "added": sorted(added, key=lambda item: item["article_no"]),
        "updated": sorted(updated, key=lambda item: item["article_no"]),
        "removed": sorted(removed, key=lambda item: item["article_no"]),
        "unchanged": unchanged,
    }


# 法规主体名称（含简称）反查法规代码：仅用于兼容未写 law_code 的旧规则
_LAW_NAME_ALIASES: dict[str, str] = {
    "个人信息保护法": "PIPL",
    "个保法": "PIPL",
    "数据安全法": "DSL",
    "数安法": "DSL",
    "网络安全法": "CSL",
    "网安法": "CSL",
    "网络数据安全管理条例": "NDSR",
}


def normalize_law_code(law_code: str | None) -> str:
    """法规代码统一去空白、转大写；空值返回空串。"""
    return (law_code or "").strip().upper()


def law_name_key(law_name: str | None) -> str:
    """法规主体名称规范化：去空白、书名号与「中华人民共和国」前缀。"""
    value = re.sub(r"\s+", "", law_name or "")
    value = value.strip("《》")
    if value.startswith("中华人民共和国"):
        value = value[len("中华人民共和国") :]
    return value


def law_code_from_name(law_name: str | None) -> str:
    """法规主体名称 → 法规代码；无法识别时返回空串，由调用方列入待核对清单。"""
    return _LAW_NAME_ALIASES.get(law_name_key(law_name), "")


def _wanted_keys(article_nos: list[str]) -> dict[tuple[int, int], str]:
    """把条文号文本解析成 {(条号, 后缀序号): 原始文本}；无法解析的条号跳过。"""
    wanted: dict[tuple[int, int], str] = {}
    for article_no in article_nos or []:
        for key in sorted(article_keys(article_no)):
            wanted.setdefault(key, article_no)
    return wanted


def _labels(keys: list[tuple[int, int]], wanted: dict[tuple[int, int], str]) -> list[str]:
    """把命中的条号键还原为原始条号文本，保持顺序并去重。"""
    labels: list[str] = []
    for key in keys:
        label = wanted[key]
        if label not in labels:
            labels.append(label)
    return labels


def _rule_law_refs(rule: Rule) -> tuple[list[dict], list[dict]]:
    """拆出一条规则的法规引用，返回（可匹配引用, 无法映射的引用）。

    - 显式写了 `references` 时逐项读取，每项优先按 `law_code` 匹配，缺代码时按法规主体
      名称反查；此时不再回退到规则展示字段，避免展示字段误带其他法规；
    - 否则用单法规字段 `law_code` + `article`，缺代码时同样按 `law` 名称反查；
    - 无法映射的引用不归到任何法规，由调用方列入待核对清单。
    """
    if rule.references:
        source = [(ref.law_code, ref.law, ref.article) for ref in rule.references]
    else:
        source = [(rule.law_code, rule.law, rule.article)]
    resolved: list[dict] = []
    unresolved: list[dict] = []
    for raw_code, law_name, article in source:
        code = normalize_law_code(raw_code)
        if not code:
            code = law_code_from_name(law_name)
        if not code:
            unresolved.append(
                {
                    "law_code": normalize_law_code(raw_code),
                    "law": law_name or rule.law,
                    "article": article or "",
                }
            )
            continue
        resolved.append(
            {
                "law_code": code,
                "law": law_name or RULE_LAW_NAMES.get(code) or rule.law,
                "article": article or "",
                "keys": article_keys(article or ""),
            }
        )
    return resolved, unresolved


def _rules_with_refs(
    rules: list[Rule],
) -> tuple[list[tuple[Rule, list[dict]]], list[dict]]:
    """解析全部规则的法规引用，并汇总无法映射的旧引用（待核对清单）。"""
    entries: list[tuple[Rule, list[dict]]] = []
    unresolved_rules: list[dict] = []
    for rule in rules:
        refs, unresolved = _rule_law_refs(rule)
        entries.append((rule, refs))
        if unresolved:
            unresolved_rules.append(
                {
                    "rule_id": rule.id,
                    "name": rule.name,
                    "law": rule.law,
                    "article": rule.article,
                    "unresolved_references": unresolved,
                }
            )
    return entries, unresolved_rules


def _rule_hit(
    rule: Rule,
    law_code: str,
    applied: list[tuple[dict, list[tuple[int, int]]]],
    keys: list[tuple[int, int]],
    wanted: dict[tuple[int, int], str],
) -> dict:
    """构造一条命中结果；`applied` 是同一法规下命中的引用及条号键。"""
    matched_references = [
        {
            "law_code": law_code,
            "law": ref["law"],
            "article": ref["article"],
            "changed_articles": _labels(
                [value for value in ref_keys if value in keys], wanted
            ),
        }
        for ref, ref_keys in applied
        if any(value in keys for value in ref_keys)
    ]
    return {
        "rule_id": rule.id,
        "name": rule.name,
        "article": rule.article,
        "severity": rule.severity,
        "changed_articles": _labels(keys, wanted),
        "law": rule.law,
        "law_code": law_code,
        "matched_references": matched_references,
    }


def affected_rules_report(
    changed_nos: list[str],
    law_code: str = RULE_LAW_CODE,
    *,
    removed_nos: list[str] | None = None,
) -> dict:
    """核对条文变更会波及哪些内置规则，并给出可区分的核对状态。

    先按法规代码过滤规则引用，再对同一部法规的条号（含范围、顿号列举与
    「之一/之二」后缀，基本条与后缀条视为不同条文）求交集；
    同一条规则引用多部法规时逐项分别匹配，同一部法规内的多条规则逐条返回，
    同条号的不同法规不会串到一起。

    返回字典字段：
      - `law_code`：规范化后的法规代码；
      - `mapped`：该法规是否已建立规则映射（规则库登记过，或有规则显式引用它）；
      - `status`：`matched` 有规则命中 / `no_match` 已核对无关联规则 /
        `unmapped` 暂未建立映射（未知法规，不能据此认为零影响）；
      - `rules`：命中的规则清单，含法规代码、展示名称、条号与规则名称；
      - `removed_rules` / `removed_status`：只按 `removed_nos` 计算的删除条文提示，
        与 `rules` 来自同一次匹配，供删除提示与更新预览共用；
      - `unresolved_rules`：无法映射法规的引用清单，供人工核对（不冒充零影响）。
    """
    code = normalize_law_code(law_code)
    _, rules = load_rules()
    entries, unresolved_rules = _rules_with_refs(rules)
    mapped_codes = set(RULE_LAW_NAMES)
    for _rule, refs in entries:
        mapped_codes.update(ref["law_code"] for ref in refs)
    mapped = bool(code) and code in mapped_codes

    changed = _wanted_keys(changed_nos)
    removed = _wanted_keys(removed_nos or [])
    report = {
        "law_code": code,
        "mapped": mapped,
        "status": RULE_IMPACT_UNMAPPED if not mapped else RULE_IMPACT_NO_MATCH,
        "rules": [],
        "removed_status": RULE_IMPACT_UNMAPPED if not mapped else RULE_IMPACT_NO_MATCH,
        "removed_rules": [],
        "unresolved_rules": unresolved_rules,
    }
    if not mapped or (not changed and not removed):
        return report

    # 两个视角共用一次逐规则匹配：先按全部相关条号求命中，再拆成「全部变更」与「仅删除」
    combined = dict(removed)
    combined.update(changed)
    hits: list[dict] = []
    removed_hits: list[dict] = []
    for rule, refs in entries:
        applied: list[tuple[dict, list[tuple[int, int]]]] = []
        for ref in refs:
            if ref["law_code"] != code:
                continue
            matched_keys = sorted(value for value in ref["keys"] if value in combined)
            if matched_keys:
                applied.append((ref, matched_keys))
        if not applied:
            continue
        all_keys = sorted({value for _, values in applied for value in values})
        changed_keys = [value for value in all_keys if value in changed]
        removed_keys = [value for value in all_keys if value in removed]
        if changed_keys:
            hits.append(_rule_hit(rule, code, applied, changed_keys, changed))
        if removed_keys:
            removed_hits.append(_rule_hit(rule, code, applied, removed_keys, removed))
    report["rules"] = hits
    report["status"] = RULE_IMPACT_MATCHED if hits else RULE_IMPACT_NO_MATCH
    report["removed_rules"] = removed_hits
    report["removed_status"] = (
        RULE_IMPACT_MATCHED if removed_hits else RULE_IMPACT_NO_MATCH
    )
    return report


def affected_rules(changed_nos: list[str], law_code: str = RULE_LAW_CODE) -> list[dict]:
    """列出条文变更会波及的规则（兼容旧调用方：只返回规则清单）。

    需要区分「已核对无关联规则」与「暂未建立映射」时，改用 `affected_rules_report`
    读取 `status` / `mapped`。
    """
    return affected_rules_report(changed_nos, law_code)["rules"]


def _changed_article_nos(diff: dict) -> list[str]:
    return [
        item["article_no"]
        for bucket in ("added", "updated", "removed")
        for item in diff[bucket]
    ]


def removed_rule_refs(diff: dict, law_code: str) -> list[dict]:
    """删除条文仍被哪些内置规则引用；删除后这些规则会失去条文依据。"""
    removed_nos = [item["article_no"] for item in diff.get("removed", [])]
    return affected_rules_report(removed_nos, law_code)["rules"]


def _qa_article_keys(result: object) -> set[tuple[int, int]]:
    """从问答结果的 `retrieved` 与 `basis` 里取出条文键（条号 + 后缀）。"""
    keys: set[tuple[int, int]] = set()
    if not isinstance(result, dict):
        return keys
    for key in ("retrieved", "basis"):
        for entry in result.get(key) or []:
            if not isinstance(entry, dict):
                continue
            keys.update(article_keys(str(entry.get("article_no", ""))))
    return keys


async def qa_reference_check(
    session: AsyncSession,
    tenant_id: str,
    law_code: str,
    removed_nos: list[str],
) -> dict:
    """统计本租户问答记录里还引用着删除条文的条数。

    更新单全租户共享，问答记录按租户隔离，因此只在请求时按当前租户现算、
    不写进更新单，避免把其他租户的引用情况带出去。只扫描最近
    `QA_SCAN_LIMIT` 条已作答记录，超出时 `truncated` 为真。
    """
    wanted = _wanted_keys(removed_nos)
    empty = {"article_nos": [], "qa_records": 0, "scanned": 0, "truncated": False}
    if not wanted or not tenant_id:
        return empty
    rows = list(
        await session.scalars(
            select(LawQaRecord)
            .where(
                LawQaRecord.tenant_id == tenant_id,
                LawQaRecord.status == "answered",
                LawQaRecord.law_code.in_([law_code, ""]),
            )
            .order_by(LawQaRecord.created_at.desc(), LawQaRecord.id.desc())
            .limit(QA_SCAN_LIMIT + 1)
        )
    )
    truncated = len(rows) > QA_SCAN_LIMIT
    rows = rows[:QA_SCAN_LIMIT]
    hit_records = 0
    hit_keys: set[tuple[int, int]] = set()
    for record in rows:
        hits = _qa_article_keys(record.result) & wanted.keys()
        if hits:
            hit_records += 1
            hit_keys.update(hits)
    return {
        "article_nos": _labels(sorted(hit_keys), wanted),
        "qa_records": hit_records,
        "scanned": len(rows),
        "truncated": truncated,
    }


async def _load_current(session: AsyncSession, law_code: str) -> dict[str, LawArticle]:
    rows = await session.scalars(select(LawArticle).where(LawArticle.law_code == law_code))
    return {item.article_no: item for item in rows}


async def preview_update(session: AsyncSession, payload: dict) -> dict:
    """只做比对、不落库：给提交前的预演与脚本使用。"""
    rows = normalize_corpus(payload)
    law_code = rows[0]["law_code"]
    version = str(payload.get("corpus_version") or "").strip()
    if not version:
        raise ValueError("语料缺少 corpus_version，无法生成更新单")

    current = await _load_current(session, law_code)
    diff = diff_corpus(rows, list(current.values()))
    changed_nos = _changed_article_nos(diff)
    removed_nos = [item["article_no"] for item in diff["removed"]]
    # 影响规则与删除提示共用同一次核对结果，避免两个提示口径漂移
    report = affected_rules_report(changed_nos, law_code, removed_nos=removed_nos)
    diff["removed_references"] = report["removed_rules"]
    diff["removed_references_status"] = report["removed_status"]
    diff["affected_rules_status"] = report["status"]
    return {
        "law_code": law_code,
        "law_name": rows[0]["law_name"],
        "corpus_version": version,
        "previous_version": max(
            (row.corpus_version for row in current.values()), default=""
        ),
        "changed": bool(changed_nos),
        "diff": diff,
        "affected_rules": report["rules"],
        "affected_rules_status": report["status"],
        "unresolved_rules": report["unresolved_rules"],
    }


async def create_update(
    session: AsyncSession,
    payload: dict,
    *,
    note: str = "",
    created_by: str = "",
    tenant_id: str = "",
    approvers: list[str] | None = None,
    approval_threshold: int | None = None,
) -> LawCorpusUpdate:
    """按新语料生成待审更新单；与现行条文无差异时直接拒绝，避免空更新单。

    `approvers` 为 `None` 时按租户「法规更新会签人」配置自动带出（先按法规
    代码、未命中用默认组）；显式传空列表表示本次不需要会签。
    """
    preview = await preview_update(session, payload)
    if not preview["changed"]:
        raise ValueError("语料与现行条文一致，无需新建更新单")

    if approvers is None:
        if tenant_id:
            # 局部导入：settings.service 需要读取本模块的法规键校验，顶层导入会成环
            from idca.domains.settings.service import SettingsService

            emails = await SettingsService(session).law_approvers_for(
                tenant_id, preview["law_code"]
            )
        else:
            emails = []
    else:
        emails = normalize_approvers(approvers)
    threshold = normalize_threshold(emails, approval_threshold)
    # YAML 可能把日期解析成 date 对象：入库前统一转成可 JSON 序列化的原始类型
    stored = json.loads(json.dumps(payload, default=str, ensure_ascii=False))
    item = LawCorpusUpdate(
        law_code=preview["law_code"],
        law_name=preview["law_name"],
        corpus_version=preview["corpus_version"],
        previous_version=preview["previous_version"],
        status="pending",
        note=note,
        payload=stored,
        diff=preview["diff"],
        affected_rules=preview["affected_rules"],
        approvers=emails,
        approval_threshold=threshold,
        created_by=created_by,
    )
    session.add(item)
    await session.flush()
    # 同一秒内创建的多行 created_at 相同（SQLite 秒级精度），此前用随机 UUID 兜底排序，
    # 返回顺序不稳定；显式写入递增微秒，保证会签行按配置顺序返回（与回滚会签同一做法）。
    base = datetime.now(UTC)
    session.add_all(
        LawCorpusUpdateApproval(
            update_id=item.id,
            approver_email=email,
            decision="pending",
            created_at=base + timedelta(microseconds=index),
        )
        for index, email in enumerate(emails)
    )
    await session.commit()
    await session.refresh(item)
    return item


async def get_update(session: AsyncSession, update_id: str) -> LawCorpusUpdate | None:
    return await session.get(LawCorpusUpdate, update_id)


async def list_approvals(
    session: AsyncSession, update_id: str
) -> list[LawCorpusUpdateApproval]:
    rows = await session.scalars(
        select(LawCorpusUpdateApproval)
        .where(LawCorpusUpdateApproval.update_id == update_id)
        .order_by(
            LawCorpusUpdateApproval.created_at.asc(), LawCorpusUpdateApproval.id.asc()
        )
    )
    return list(rows)


async def _approved_count(session: AsyncSession, update_id: str) -> int:
    value = await session.scalar(
        select(func.count(LawCorpusUpdateApproval.id)).where(
            LawCorpusUpdateApproval.update_id == update_id,
            LawCorpusUpdateApproval.decision == "approved",
        )
    )
    return int(value or 0)


async def approvals_map(
    session: AsyncSession, update_ids: list[str]
) -> dict[str, list[LawCorpusUpdateApproval]]:
    """列表页一次性取回会签行，避免逐条查询。"""
    result: dict[str, list[LawCorpusUpdateApproval]] = {item: [] for item in update_ids}
    if not update_ids:
        return result
    rows = await session.scalars(
        select(LawCorpusUpdateApproval)
        .where(LawCorpusUpdateApproval.update_id.in_(update_ids))
        .order_by(
            LawCorpusUpdateApproval.created_at.asc(), LawCorpusUpdateApproval.id.asc()
        )
    )
    for row in rows:
        result.setdefault(row.update_id, []).append(row)
    return result


async def list_rollback_approvals(
    session: AsyncSession, update_id: str
) -> list[LawCorpusRollbackApproval]:
    rows = await session.scalars(
        select(LawCorpusRollbackApproval)
        .where(LawCorpusRollbackApproval.update_id == update_id)
        .order_by(
            LawCorpusRollbackApproval.created_at.asc(),
            LawCorpusRollbackApproval.id.asc(),
        )
    )
    return list(rows)


async def _rollback_approved_count(session: AsyncSession, update_id: str) -> int:
    value = await session.scalar(
        select(func.count(LawCorpusRollbackApproval.id)).where(
            LawCorpusRollbackApproval.update_id == update_id,
            LawCorpusRollbackApproval.decision == "approved",
        )
    )
    return int(value or 0)


async def rollback_approvals_map(
    session: AsyncSession, update_ids: list[str]
) -> dict[str, list[LawCorpusRollbackApproval]]:
    """列表页一次性取回回滚会签行，避免逐条查询。"""
    result: dict[str, list[LawCorpusRollbackApproval]] = {item: [] for item in update_ids}
    if not update_ids:
        return result
    rows = await session.scalars(
        select(LawCorpusRollbackApproval)
        .where(LawCorpusRollbackApproval.update_id.in_(update_ids))
        .order_by(
            LawCorpusRollbackApproval.created_at.asc(),
            LawCorpusRollbackApproval.id.asc(),
        )
    )
    for row in rows:
        result.setdefault(row.update_id, []).append(row)
    return result


async def _withdraw_notices_after_terminal(
    session: AsyncSession,
    item: LawCorpusUpdate,
    *,
    reason: str,
    actor_email: str = "",
    actor_id: str = "",
    context: AuditContext | None = None,
) -> None:
    """更新单已提交为 discarded / rolled_back 后，跨租户撤回未处理提示并审计。

    撤回原先只在 HTTP 路由的四处显式调用；下沉到服务层后，CLI / 后台直接调用
    `discard_update`、`rollback_update`、`decide_approval` 等也会走同一逻辑。
    `withdraw_update_notices` 只处理 open / snoozed 并逐租户写审计，重复调用
    不会重复写审计。撤回失败直接向上抛出：与旧路由路径一样可见（此时更新单
    终态已提交，提示保持未撤回，需重试或人工补偿），不静默吞掉。

    函数内局部导入避免循环：impact_notices → impact → updates。
    """
    from idca.domains.law import impact_notices as notice_service

    await notice_service.withdraw_update_notices(
        session,
        item,
        actor_email=actor_email,
        actor_id=actor_id,
        reason=reason,
        context=context,
    )


async def decide_approval(
    session: AsyncSession,
    item: LawCorpusUpdate,
    *,
    action: str,
    actor_email: str,
    note: str = "",
    actor_id: str = "",
    context: AuditContext | None = None,
) -> LawCorpusUpdate:
    """更新单会签：通过只记结论，驳回直接弃用（需重新提交新语料）。

    驳回使更新单真正进入 discarded 时，由本函数在提交后撤回未处理提示；
    `actor_id` / `context` 仅用于撤回审计，HTTP 路由传入请求上下文。
    """
    if item.status != "pending":
        raise ValueError(f"更新单状态为 {item.status}，不能会签")
    approvers = normalize_approvers(item.approvers)
    if not approvers:
        raise ValueError("该更新单未配置会签人")
    actor = _email(actor_email)
    if actor not in approvers:
        raise NotUpdateApproverError("仅会签人可执行该操作")

    rows = await list_approvals(session, item.id)
    current = next((row for row in rows if row.approver_email == actor), None)
    if current is None:
        raise NotUpdateApproverError("会签人名单已变更，请刷新后重试")
    if action == "approve" and current.decision == "approved":
        raise ValueError("您已通过该更新单，请等待其他会签人")

    current.decision = "approved" if action == "approve" else "rejected"
    current.note = note.strip()
    current.decided_at = datetime.now(UTC)
    if action == "reject":
        item.status = "discarded"
        reason = f"会签驳回：{note.strip()}" if note.strip() else "会签驳回"
        item.note = f"{item.note}\n{reason}".strip()
    await session.commit()
    await session.refresh(item)
    if action == "reject":
        from idca.domains.law.impact_notices import REASON_APPROVAL_REJECTED

        await _withdraw_notices_after_terminal(
            session,
            item,
            reason=REASON_APPROVAL_REJECTED,
            actor_email=actor_email,
            actor_id=actor_id,
            context=context,
        )
    return item


async def list_updates(
    session: AsyncSession,
    *,
    status: str = "",
    law_code: str = "",
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[LawCorpusUpdate], int]:
    conditions = []
    if status:
        conditions.append(LawCorpusUpdate.status == status.strip())
    if law_code:
        conditions.append(LawCorpusUpdate.law_code == law_code.strip().upper())
    total = await session.scalar(
        select(func.count()).select_from(LawCorpusUpdate).where(*conditions)
    )
    rows = list(
        await session.scalars(
            select(LawCorpusUpdate)
            .where(*conditions)
            .order_by(LawCorpusUpdate.created_at.desc(), LawCorpusUpdate.id.desc())
            .limit(limit)
            .offset(offset)
        )
    )
    return rows, int(total or 0)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _article_snapshot(row: LawArticle) -> dict:
    fields = (
        "article_no",
        "topic",
        "content",
        "law_name",
        "effective_date",
        "source_url",
        "corpus_version",
    )
    return {field: getattr(row, field, "") for field in fields}


async def apply_update(
    session: AsyncSession, item: LawCorpusUpdate, *, actor_email: str = ""
) -> dict[str, int | str]:
    """应用更新单：按最新库状态重算差异，增改删条文并重建检索索引。

    只有 pending 可应用；配置了会签人的更新单需先达到通过人数。
    应用前把受影响条文的旧值写入 `snapshot`，供一键回滚。
    """
    if item.status != "pending":
        raise ValueError(f"更新单状态为 {item.status}，不能应用")

    approvers = normalize_approvers(item.approvers)
    if approvers:
        threshold = max(1, min(item.approval_threshold or 1, len(approvers)))
        approved = await _approved_count(session, item.id)
        if approved < threshold:
            raise ValueError(f"会签未达到通过人数（{approved}/{threshold}），不能应用")

    rows = normalize_corpus(item.payload)
    current = await _load_current(session, item.law_code)
    diff = diff_corpus(rows, list(current.values()))
    changed = _changed_article_nos(diff)
    removed = sorted(set(current) - {row["article_no"] for row in rows})
    current_version = max(
        (row.corpus_version for row in current.values()), default=item.previous_version
    )
    affected = {entry["article_no"] for entry in diff["updated"]} | set(removed)
    item.snapshot = {
        "version": current_version,
        "articles": [
            _article_snapshot(current[article_no])
            for article_no in sorted(affected)
            if article_no in current
        ],
    }
    item.previous_version = current_version

    for row in rows:
        existing = current.get(row["article_no"])
        if existing is None:
            session.add(LawArticle(**row))
            continue
        existing.topic = row["topic"]
        existing.content = row["content"]
        existing.law_name = row["law_name"]
        existing.effective_date = row["effective_date"]
        existing.source_url = row["source_url"]
        existing.corpus_version = row["corpus_version"]
    if removed:
        await session.execute(
            delete(LawArticle).where(
                LawArticle.law_code == item.law_code,
                LawArticle.article_no.in_(removed),
            )
        )

    # 差异与影响规则以应用时的库状态为准，覆盖提交时的快照
    report = affected_rules_report(
        changed,
        item.law_code,
        removed_nos=[entry["article_no"] for entry in diff["removed"]],
    )
    diff["removed_references"] = report["removed_rules"]
    diff["removed_references_status"] = report["removed_status"]
    diff["affected_rules_status"] = report["status"]
    item.diff = diff
    item.affected_rules = report["rules"]
    item.status = "applied"
    item.applied_by = actor_email
    item.applied_at = datetime.now(UTC)
    await session.commit()
    await session.refresh(item)
    return {
        "articles": len(rows),
        "added": len(diff["added"]),
        "updated": len(diff["updated"]),
        "removed": len(removed),
        "corpus_version": item.corpus_version,
    }


async def _ensure_rollback_ready(session: AsyncSession, item: LawCorpusUpdate) -> dict:
    """回滚前置条件：已应用、没有更晚应用的单、有快照；返回快照。"""
    if item.status != "applied":
        raise ValueError(f"更新单状态为 {item.status}，不能回滚")
    latest = await session.scalar(
        select(func.max(LawCorpusUpdate.applied_at)).where(
            LawCorpusUpdate.law_code == item.law_code,
            LawCorpusUpdate.status == "applied",
        )
    )
    applied_at = _aware(item.applied_at)
    if latest is not None and applied_at is not None and _aware(latest) > applied_at:
        raise ValueError("已有更晚的更新单应用，不能回滚该单")

    snapshot = item.snapshot or {}
    if not snapshot:
        raise ValueError("该更新单没有回滚快照（早于 0035 的应用记录），不能回滚")
    return snapshot


async def request_rollback(
    session: AsyncSession,
    item: LawCorpusUpdate,
    *,
    actor_email: str = "",
    actor_id: str = "",
    context: AuditContext | None = None,
) -> tuple[dict[str, int | str], bool]:
    """发起回滚：未配置会签人时立即执行；配置了会签人则登记申请，达到阈值后自动执行。

    返回（回滚结果, 是否已执行）；进入会签时结果为空、`rollback_requested_at` 非空。
    立即执行时由 `rollback_update` 统一撤回未处理提示；仅进入会签不撤回。
    """
    approvers = normalize_approvers(item.approvers)
    if not approvers:
        from idca.domains.law.impact_notices import REASON_ROLLED_BACK

        result = await rollback_update(
            session,
            item,
            actor_email=actor_email,
            actor_id=actor_id,
            context=context,
            reason=REASON_ROLLED_BACK,
        )
        return result, True
    if item.rollback_requested_at is not None:
        raise ValueError("该更新单已有回滚申请待会签，不能重复申请")
    await _ensure_rollback_ready(session, item)

    rows = await list_rollback_approvals(session, item.id)
    existing = {row.approver_email: row for row in rows}
    # 显式带微秒的创建时间：SQLite 的秒级 server_default 会让同批会签行并列，
    # 排序退化为随机 UUID，页面上的会签人顺序每次刷新都可能变
    base = datetime.now(UTC)
    for index, approver in enumerate(approvers):
        row = existing.get(approver)
        if row is None:
            session.add(
                LawCorpusRollbackApproval(
                    update_id=item.id,
                    approver_email=approver,
                    created_at=base + timedelta(microseconds=index),
                )
            )
            continue
        # 重新申请：把上一轮结论重置为待定，开启新一轮会签
        row.decision = "pending"
        row.note = ""
        row.decided_at = None
    item.rollback_requested_by = actor_email
    item.rollback_requested_at = datetime.now(UTC)
    await session.commit()
    await session.refresh(item)
    return {}, False


async def decide_rollback(
    session: AsyncSession,
    item: LawCorpusUpdate,
    *,
    action: str,
    actor_email: str,
    note: str = "",
    actor_id: str = "",
    context: AuditContext | None = None,
) -> tuple[LawCorpusUpdate, dict[str, int | str] | None]:
    """回滚会签：通过累计到阈值即自动执行回滚；任一驳回取消本次回滚申请。

    达到阈值时先重新校验回滚前置条件（如期间是否有更晚的更新单应用），
    校验失败则本次通过不落库，申请保持待定。
    真正执行回滚时由 `rollback_update` 统一撤回未处理提示（原因 countersign_rolled_back），
    普通通过未达阈值、驳回取消申请均不撤回。
    """
    if item.status != "applied":
        raise ValueError(f"更新单状态为 {item.status}，不能回滚会签")
    if item.rollback_requested_at is None:
        raise ValueError("该更新单没有待会签的回滚申请")
    approvers = normalize_approvers(item.approvers)
    actor = _email(actor_email)
    if actor not in approvers:
        raise NotUpdateApproverError("仅会签人可执行该操作")

    rows = await list_rollback_approvals(session, item.id)
    current = next((row for row in rows if row.approver_email == actor), None)
    if current is None:
        raise NotUpdateApproverError("会签人名单已变更，请刷新后重试")
    if action == "approve" and current.decision == "approved":
        raise ValueError("您已通过该回滚申请，请等待其他会签人")

    if action == "reject":
        current.decision = "rejected"
        current.note = note.strip()
        current.decided_at = datetime.now(UTC)
        # 任一驳回即取消本次回滚申请，更新单保持已应用
        item.rollback_requested_at = None
        reason = f"回滚会签驳回：{note.strip()}" if note.strip() else "回滚会签驳回"
        item.note = f"{item.note}\n{reason}".strip()
        await session.commit()
        await session.refresh(item)
        return item, None

    threshold = max(1, min(item.approval_threshold or 1, len(approvers)))
    # 计数在写入本次结论前完成：本行当前仍为待定，不进入计数
    approved = await _rollback_approved_count(session, item.id)
    reaches = approved + 1 >= threshold
    if reaches:
        # 执行前重新校验；失败时本次通过不落库，申请保持待定
        await _ensure_rollback_ready(session, item)
    current.decision = "approved"
    current.note = note.strip()
    current.decided_at = datetime.now(UTC)
    if not reaches:
        await session.commit()
        await session.refresh(item)
        return item, None

    from idca.domains.law.impact_notices import REASON_COUNTERSIGN_ROLLED_BACK

    # 与回滚状态在同一事务提交，避免撤回失败时残留待会签申请；撤回由 rollback_update 统一执行
    item.rollback_requested_at = None
    result = await rollback_update(
        session,
        item,
        actor_email=actor_email,
        actor_id=actor_id,
        context=context,
        reason=REASON_COUNTERSIGN_ROLLED_BACK,
    )
    await session.refresh(item)
    return item, result


async def cancel_rollback(
    session: AsyncSession, item: LawCorpusUpdate
) -> LawCorpusUpdate:
    """撤回待会签的回滚申请；更新单保持已应用，之后可重新申请。"""
    if item.status != "applied":
        raise ValueError(f"更新单状态为 {item.status}，不能取消回滚申请")
    if item.rollback_requested_at is None:
        raise ValueError("该更新单没有待会签的回滚申请")
    item.rollback_requested_at = None
    await session.commit()
    await session.refresh(item)
    return item


async def rollback_update(
    session: AsyncSession,
    item: LawCorpusUpdate,
    *,
    actor_email: str = "",
    actor_id: str = "",
    context: AuditContext | None = None,
    reason: str = "",
) -> dict[str, int | str]:
    """把已应用的更新单立即回滚到应用前的条文快照。

    只允许回滚最近一次应用的更新单：若之后又有更新单生效，直接拒绝，
    避免把后续修订覆盖掉。配置了会签人的更新单应经 `request_rollback` 发起。
    回滚提交后由本函数统一撤回未处理提示；`reason` 默认 rolled_back，
    回滚会签执行时由 `decide_rollback` 传入 countersign_rolled_back。
    """
    snapshot = await _ensure_rollback_ready(session, item)
    articles = snapshot.get("articles") or []
    current = await _load_current(session, item.law_code)
    restored_nos: set[str] = set()
    for row in articles:
        article_no = row.get("article_no", "")
        if not article_no:
            continue
        existing = current.get(article_no)
        if existing is None:
            session.add(
                LawArticle(
                    law_code=item.law_code,
                    article_no=article_no,
                    topic=row.get("topic", ""),
                    content=row.get("content", ""),
                    law_name=row.get("law_name", item.law_name),
                    effective_date=row.get("effective_date", ""),
                    source_url=row.get("source_url", ""),
                    corpus_version=row.get("corpus_version", ""),
                )
            )
        else:
            existing.topic = row.get("topic", "")
            existing.content = row.get("content", "")
            existing.law_name = row.get("law_name", existing.law_name)
            existing.effective_date = row.get("effective_date", "")
            existing.source_url = row.get("source_url", "")
            existing.corpus_version = row.get("corpus_version", "")
        restored_nos.add(article_no)

    deleted = 0
    for entry in (item.diff or {}).get("added", []):
        article_no = entry.get("article_no", "")
        if not article_no or article_no in restored_nos or article_no not in current:
            continue
        await session.execute(
            delete(LawArticle).where(
                LawArticle.law_code == item.law_code,
                LawArticle.article_no == article_no,
            )
        )
        deleted += 1

    item.status = "rolled_back"
    item.rolled_back_by = actor_email
    item.rolled_back_at = datetime.now(UTC)
    await session.commit()
    await session.refresh(item)
    from idca.domains.law.impact_notices import REASON_ROLLED_BACK

    await _withdraw_notices_after_terminal(
        session,
        item,
        reason=reason or REASON_ROLLED_BACK,
        actor_email=actor_email,
        actor_id=actor_id,
        context=context,
    )
    return {
        "restored": len(restored_nos),
        "deleted": deleted,
        "corpus_version": str(snapshot.get("version", "")),
    }


async def discard_update(
    session: AsyncSession,
    item: LawCorpusUpdate,
    *,
    note: str = "",
    actor_email: str = "",
    actor_id: str = "",
    context: AuditContext | None = None,
) -> LawCorpusUpdate:
    """弃用待审更新单；语料本身不动，只留弃用原因。

    提交弃用后由本函数撤回该更新单所有租户的未处理提示；`actor_email` /
    `actor_id` / `context` 仅用于撤回审计（脚本等无 HTTP 调用保持默认）。
    """
    if item.status != "pending":
        raise ValueError(f"更新单状态为 {item.status}，不能弃用")
    item.status = "discarded"
    if note:
        item.note = f"{item.note}\n{note}".strip()
    await session.commit()
    await session.refresh(item)
    from idca.domains.law.impact_notices import REASON_DISCARDED

    await _withdraw_notices_after_terminal(
        session,
        item,
        reason=REASON_DISCARDED,
        actor_email=actor_email,
        actor_id=actor_id,
        context=context,
    )
    return item
