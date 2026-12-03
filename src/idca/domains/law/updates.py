"""法规语料更新流水线：差异比对、影响条款提示与重建索引。

外部法规变更时，先把新语料作为一张「更新单」提交，与库里现行条文逐条比对，
再解析内置规则引用的条文号，列出会被这次变更影响的规则；人工确认后才应用，
应用时重写 `law_articles`（检索索引即条文表本身）并记录版本。

与条文表一致，更新单全租户共享：法规是公共参考数据，不按租户区分。
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime

import yaml
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.domains.law.service import normalize_corpus
from idca.platform.models import LawArticle, LawCorpusUpdate
from idca.rules.engine import load_rules

# 内置规则只覆盖《个人信息保护法》，其他法规暂不做规则影响提示
RULE_LAW_CODE = "PIPL"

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


def diff_corpus(rows: list[dict], current_rows: list[LawArticle]) -> dict:
    """按条文号比对：新增 / 内容变化 / 删除 / 未变，返回可入库的差异快照。"""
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
            updated.append({"article_no": article_no, "topic": row["topic"], "fields": fields})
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


def affected_rules(changed_nos: list[str], law_code: str = RULE_LAW_CODE) -> list[dict]:
    """列出条文变更会波及的规则：把规则的 article 文本展开成条文号后求交集。"""
    if not changed_nos or law_code.strip().upper() != RULE_LAW_CODE:
        return []
    wanted: dict[int, str] = {}
    for article_no in changed_nos:
        value = article_number(article_no)
        if value:
            wanted[value] = article_no
    if not wanted:
        return []

    _, rules = load_rules()
    result: list[dict] = []
    for rule in rules:
        hits = sorted(value for value in referenced_numbers(rule.article) if value in wanted)
        if not hits:
            continue
        result.append(
            {
                "rule_id": rule.id,
                "name": rule.name,
                "article": rule.article,
                "severity": rule.severity,
                "changed_articles": [wanted[value] for value in hits],
            }
        )
    return result


def _changed_article_nos(diff: dict) -> list[str]:
    return [
        item["article_no"]
        for bucket in ("added", "updated", "removed")
        for item in diff[bucket]
    ]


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
    return {
        "law_code": law_code,
        "law_name": rows[0]["law_name"],
        "corpus_version": version,
        "previous_version": max(
            (row.corpus_version for row in current.values()), default=""
        ),
        "changed": bool(_changed_article_nos(diff)),
        "diff": diff,
        "affected_rules": affected_rules(_changed_article_nos(diff), law_code),
    }


async def create_update(
    session: AsyncSession, payload: dict, *, note: str = "", created_by: str = ""
) -> LawCorpusUpdate:
    """按新语料生成待审更新单；与现行条文无差异时直接拒绝，避免空更新单。"""
    preview = await preview_update(session, payload)
    if not preview["changed"]:
        raise ValueError("语料与现行条文一致，无需新建更新单")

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
        created_by=created_by,
    )
    session.add(item)
    await session.commit()
    await session.refresh(item)
    return item


async def get_update(session: AsyncSession, update_id: str) -> LawCorpusUpdate | None:
    return await session.get(LawCorpusUpdate, update_id)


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


async def apply_update(
    session: AsyncSession, item: LawCorpusUpdate, *, actor_email: str = ""
) -> dict[str, int | str]:
    """应用更新单：按最新库状态重算差异，增改删条文并重建检索索引。

    只有 pending 可应用；重复调用会被拒绝，避免同一份语料写两遍。
    """
    if item.status != "pending":
        raise ValueError(f"更新单状态为 {item.status}，不能应用")

    rows = normalize_corpus(item.payload)
    current = await _load_current(session, item.law_code)
    diff = diff_corpus(rows, list(current.values()))
    changed = _changed_article_nos(diff)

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
    removed = sorted(set(current) - {row["article_no"] for row in rows})
    if removed:
        await session.execute(
            delete(LawArticle).where(
                LawArticle.law_code == item.law_code,
                LawArticle.article_no.in_(removed),
            )
        )

    # 差异与影响规则以应用时的库状态为准，覆盖提交时的快照
    item.diff = diff
    item.affected_rules = affected_rules(changed, item.law_code)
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


async def discard_update(
    session: AsyncSession, item: LawCorpusUpdate, *, note: str = ""
) -> LawCorpusUpdate:
    """弃用待审更新单；语料本身不动，只留弃用原因。"""
    if item.status != "pending":
        raise ValueError(f"更新单状态为 {item.status}，不能弃用")
    item.status = "discarded"
    if note:
        item.note = f"{item.note}\n{note}".strip()
    await session.commit()
    await session.refresh(item)
    return item
