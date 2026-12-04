"""法规库：内置语料加载、条文检索与统计。

法规是公开参考数据，全租户共享（`law_articles` 不带 `tenant_id`）；检索结果只读，
不写审计，避免知识查询淹没审计流水。任何写操作都走导入脚本或后续的知识更新流水线。
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.platform.models import LawArticle

# 语料随包分发：src/idca/knowledge/laws/*.yaml（每部法规一份文件）
CORPUS_DIR = Path(__file__).resolve().parents[2] / "knowledge" / "laws"


def builtin_corpus_files() -> list[Path]:
    """内置语料文件列表（按文件名排序），目录为空时返回空列表。"""
    return sorted(CORPUS_DIR.glob("*.yaml"))


def builtin_corpus_file(law_code: str) -> Path:
    """按法规代码取内置语料文件（文件名即法规代码，如 pipl.yaml → PIPL）。"""
    code = law_code.strip().upper()
    for path in builtin_corpus_files():
        if path.stem.upper() == code:
            return path
    raise FileNotFoundError(f"内置语料不存在：{law_code}")

# 查询串既支持空格，也支持中文逗号/顿号分隔的多个关键词
_TERM_SPLIT = re.compile(r"[\s,，、;；]+")


def load_corpus_file(path: Path) -> dict:
    """读取一份语料文件，返回原始字典（不做校验，由导入方报错）。"""
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def normalize_corpus(payload: dict) -> list[dict]:
    """把语料字典展开成待写入的行；缺字段直接报错，避免写进半条数据。"""
    law_code = str(payload.get("law_code") or "").strip().upper()
    law_name = str(payload.get("law_name") or "").strip()
    if not law_code or not law_name:
        raise ValueError("语料缺少 law_code 或 law_name")
    articles = payload.get("articles") or []
    if not isinstance(articles, list) or not articles:
        raise ValueError("语料没有 articles")
    rows: list[dict] = []
    seen: set[str] = set()
    for item in articles:
        no = str(item.get("article_no") or "").strip()
        text = str(item.get("text") or "").strip()
        if not no or not text:
            raise ValueError(f"条文缺少编号或正文：{item!r}")
        if no in seen:
            raise ValueError(f"条文号重复：{no}")
        seen.add(no)
        rows.append(
            {
                "law_code": law_code,
                "law_name": law_name,
                "article_no": no,
                "topic": str(item.get("topic") or "").strip(),
                "content": text,
                "effective_date": str(payload.get("effective_date") or ""),
                "source_url": str(payload.get("source_url") or ""),
                "corpus_version": str(payload.get("corpus_version") or ""),
            }
        )
    return rows


async def import_corpus(
    session: AsyncSession, payload: dict, *, dry_run: bool = False
) -> dict[str, int]:
    """按「法规代码 + 条文号」幂等写入语料，返回 inserted / updated / unchanged。

    只更新内容实际变化的行，避免每次导入都刷新 updated_at；dry_run 只统计不落库。
    """
    rows = normalize_corpus(payload)
    existing = {
        (item.law_code, item.article_no): item
        for item in await session.scalars(
            select(LawArticle).where(
                LawArticle.law_code == rows[0]["law_code"],
                LawArticle.article_no.in_([row["article_no"] for row in rows]),
            )
        )
    }
    inserted = updated = unchanged = 0
    for row in rows:
        item = existing.get((row["law_code"], row["article_no"]))
        if item is None:
            if not dry_run:
                session.add(LawArticle(**row))
            inserted += 1
            continue
        changed = (
            item.topic != row["topic"]
            or item.content != row["content"]
            or item.law_name != row["law_name"]
            or item.effective_date != row["effective_date"]
            or item.source_url != row["source_url"]
            or item.corpus_version != row["corpus_version"]
        )
        if not changed:
            unchanged += 1
            continue
        updated += 1
        if dry_run:
            continue
        item.topic = row["topic"]
        item.content = row["content"]
        item.law_name = row["law_name"]
        item.effective_date = row["effective_date"]
        item.source_url = row["source_url"]
        item.corpus_version = row["corpus_version"]
    if not dry_run:
        await session.commit()
    return {"inserted": inserted, "updated": updated, "unchanged": unchanged}


async def ensure_builtin_corpus(
    session: AsyncSession, paths: list[Path] | None = None
) -> int:
    """表为空时导入全部内置语料，让新环境开箱即可检索；已有数据一律不覆盖。"""
    count = await session.scalar(select(func.count()).select_from(LawArticle))
    if count:
        return 0
    inserted = 0
    for path in paths if paths is not None else builtin_corpus_files():
        payload = load_corpus_file(path)
        inserted += (await import_corpus(session, payload))["inserted"]
    return inserted


def _terms(q: str) -> list[str]:
    return [term for term in _TERM_SPLIT.split(q.strip()) if term]


def _score(item: LawArticle, terms: list[str], article_no: str) -> int:
    """条文号精确命中权重最高；要点命中高于正文，正文按出现次数累加。"""
    score = 0
    if article_no and item.article_no == article_no:
        score += 100
    for term in terms:
        if item.article_no == term:
            score += 100
        score += item.article_no.count(term) * 10
        score += item.topic.count(term) * 8
        score += item.law_name.count(term) * 4
        score += item.content.count(term)
    return score


async def search_articles(
    session: AsyncSession,
    *,
    q: str = "",
    law_code: str = "",
    article_no: str = "",
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[LawArticle], int]:
    """按关键词 / 法规代码 / 条文号检索，返回当前页与命中总数。

    语料规模是百条量级，先用 SQL 做候选过滤（任一关键词命中即候选），
    再在内存里按权重排序，避免为 SQLite / PostgreSQL 各写一套全文检索。
    """
    conditions = []
    if law_code:
        conditions.append(LawArticle.law_code == law_code.strip().upper())
    if article_no:
        conditions.append(LawArticle.article_no == article_no.strip())
    terms = _terms(q)
    if terms:
        conditions.append(
            or_(
                *[
                    or_(
                        LawArticle.content.like(f"%{term}%"),
                        LawArticle.topic.like(f"%{term}%"),
                        LawArticle.law_name.like(f"%{term}%"),
                        LawArticle.article_no.like(f"%{term}%"),
                    )
                    for term in terms
                ]
            )
        )

    rows = list(
        await session.scalars(
            select(LawArticle).where(*conditions)
            if conditions
            else select(LawArticle)
        )
    )
    if terms:
        rows.sort(
            key=lambda item: (-_score(item, terms, article_no), item.law_code, item.article_no)
        )
    else:
        rows.sort(key=lambda item: (item.law_code, item.article_no))
    total = len(rows)
    return rows[offset : offset + limit], total


async def get_article(session: AsyncSession, article_id: str) -> LawArticle | None:
    return await session.get(LawArticle, article_id)


_NON_WORD = re.compile(r"[^\w\u4e00-\u9fff]+")


def _bigrams(text: str) -> set[str]:
    """中文没有空格，问题检索用二元组近似分词，避免整句当一个关键词。"""
    cleaned = _NON_WORD.sub("", text)
    if len(cleaned) < 2:
        return {cleaned} if cleaned else set()
    return {cleaned[i : i + 2] for i in range(len(cleaned) - 1)}


async def retrieve_for_question(
    session: AsyncSession, *, question: str, law_code: str = "", limit: int = 5
) -> tuple[list[LawArticle], int]:
    """为问答召回条文：按问题二元组的稀有度加权命中次数排序。

    直接按命中次数排序会被「个人信息」这类高频词主导（几乎每条都命中），
    把真正相关的条文挤出去；这里用「语料条数 / 命中该词的条数」做权重，
    越稀有的词权重越高，高频词保底为 1。
    """
    condition = [LawArticle.law_code == law_code.strip().upper()] if law_code else []
    rows = list(
        await session.scalars(
            select(LawArticle).where(*condition) if condition else select(LawArticle)
        )
    )
    grams = _bigrams(question)
    if not rows or not grams:
        return [], 0

    total_docs = len(rows)
    haystacks = [f"{item.topic}{item.law_name}{item.content}" for item in rows]
    weights = {
        gram: max(1, total_docs // max(1, sum(1 for text in haystacks if gram in text)))
        for gram in grams
    }

    scored: list[tuple[int, LawArticle]] = []
    for item in rows:
        headline = f"{item.topic}{item.law_name}"
        score = 0
        for gram in grams:
            hits = headline.count(gram) * 3 + min(item.content.count(gram), 3)
            score += hits * weights[gram]
        if score:
            scored.append((score, item))
    scored.sort(key=lambda pair: (-pair[0], pair[1].article_no))
    total = len(scored)
    return [item for _, item in scored[:limit]], total


async def list_laws(session: AsyncSession) -> list[dict]:
    """按法规汇总条数、语料版本与官方链接，供检索页展示与校验语料是否已导入。"""
    rows = await session.execute(
        select(
            LawArticle.law_code,
            LawArticle.law_name,
            func.count(LawArticle.id),
            func.max(LawArticle.corpus_version),
            func.max(LawArticle.effective_date),
            func.max(LawArticle.source_url),
        ).group_by(LawArticle.law_code, LawArticle.law_name)
    )
    return [
        {
            "law_code": law_code,
            "law_name": law_name,
            "article_count": int(count),
            "corpus_version": version or "",
            "effective_date": effective or "",
            "source_url": url or "",
        }
        for law_code, law_name, count, version, effective, url in rows
    ]
