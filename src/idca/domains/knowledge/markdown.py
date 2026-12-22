"""知识库 Markdown 纯函数：wikilink 解析与改写、分块、检索、摘要与摘录。

不依赖数据库与 FastAPI，便于单测。分块保证 `content[start:end] == 块文本`：
重叠不是重新拼接，而是对原文连续切片的起点回退 ~75 字，因此每条 chunk 的
`content` 都是笔记原文的连续子串，可直接用于引用核验与原文摘录。
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------

TARGET_CHUNK_CHARS = 500
MAX_CHUNK_CHARS = 800
SINGLE_SECTION_CHARS = 600
CHUNK_OVERLAP_CHARS = 75
MAX_HEADING_CHARS = 300

SNIPPET_WIDTH = 140
SNIPPET_MAX_CHARS = 160
BACKLINK_MAX_CHARS = 160
EXCERPT_LIMIT = 140
EXTRACTIVE_QUOTE_LIMIT = 200

EXTRACTIVE_PREFIX = "以下为知识库中与问题最相关的原文摘录（未调用模型生成结论）："
NO_HIT_ANSWER = "知识库中没有找到与该问题相关的内容，暂不能回答。"
INSUFFICIENT_DEFAULT_ANSWER = "知识库中检索到的内容不足以回答该问题。"

# ---------------------------------------------------------------------------
# Wikilink
# ---------------------------------------------------------------------------

_FENCE_OPEN_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_WIKILINK_INNER_RE = re.compile(r"\[\[([^\[\]\n]+?)\]\]")
_WIKILINK_SUB_RE = re.compile(r"\[\[([^\[\]\n]+?)\]\]")


@dataclass(frozen=True, slots=True)
class WikiLink:
    """正文中一个位于代码之外的 `[[...]]`。

    `start` 指向 `[[`，`end` 指向 `]]` 之后；`suffix` 是从 `#`/`|` 起的原始
    后缀（用于改名时原样保留 heading 与 alias）。
    """

    start: int
    end: int
    target: str
    suffix: str
    heading: str = ""
    alias: str = ""


def _split_fenced(text: str) -> list[tuple[int, int, bool]]:
    """按行切出 (start, end, is_code)：围栏代码块（``` / ~~~）整体标为代码。"""

    segments: list[tuple[int, int, bool]] = []
    if not text:
        return segments
    in_fence = False
    fence_char = ""
    fence_len = 0
    seg_start = 0
    pos = 0
    for line in text.splitlines(keepends=True):
        line_start = pos
        line_end = pos + len(line)
        pos = line_end
        stripped = line.rstrip("\r\n")
        if not in_fence:
            match = _FENCE_OPEN_RE.match(stripped)
            # 反引号围栏的 info string 不允许再出现反引号（CommonMark）
            if match and not (match.group(1)[0] == "`" and "`" in match.group(2)):
                if line_start > seg_start:
                    segments.append((seg_start, line_start, False))
                seg_start = line_start
                in_fence = True
                fence_char = match.group(1)[0]
                fence_len = len(match.group(1))
            continue
        closing = stripped.strip()
        if (
            closing
            and set(closing) == {fence_char}
            and len(closing) >= fence_len
            and len(stripped) - len(stripped.lstrip(" ")) <= 3
        ):
            segments.append((seg_start, line_end, True))
            seg_start = line_end
            in_fence = False
            fence_char = ""
            fence_len = 0
    if seg_start < len(text):
        segments.append((seg_start, len(text), in_fence))
    return segments


def _inline_code_ranges(segment: str, base: int) -> list[tuple[int, int]]:
    """返回段内行内代码（成对同长度反引号）覆盖的绝对区间。"""

    ranges: list[tuple[int, int]] = []
    i = 0
    n = len(segment)
    while i < n:
        if segment[i] != "`":
            i += 1
            continue
        j = i
        while j < n and segment[j] == "`":
            j += 1
        ticks = j - i
        k = j
        closing = -1
        while k < n:
            if segment[k] != "`":
                k += 1
                continue
            m = k
            while m < n and segment[m] == "`":
                m += 1
            if m - k == ticks:
                closing = m
                break
            k = m
        if closing == -1:
            i = j
            continue
        ranges.append((base + i, base + closing))
        i = closing
    return ranges


def _visible_ranges(text: str) -> list[tuple[int, int]]:
    """代码之外、可能包含 wikilink 的连续区间。"""

    visible: list[tuple[int, int]] = []
    for seg_start, seg_end, is_code in _split_fenced(text):
        if is_code:
            continue
        cursor = seg_start
        for code_start, code_end in _inline_code_ranges(text[seg_start:seg_end], seg_start):
            if code_start > cursor:
                visible.append((cursor, code_start))
            cursor = max(cursor, code_end)
        if cursor < seg_end:
            visible.append((cursor, seg_end))
    return visible


def iter_wikilinks(text: str) -> list[WikiLink]:
    """按出现顺序返回代码之外的 wikilink（不做去重）；空 target（如 `[[#标题]]`）忽略。"""

    links: list[WikiLink] = []
    if not text:
        return links
    for start, end in _visible_ranges(text):
        for match in _WIKILINK_INNER_RE.finditer(text, start, end):
            inner = match.group(1)
            cut = len(inner)
            for mark in ("#", "|"):
                idx = inner.find(mark)
                if idx != -1 and idx < cut:
                    cut = idx
            target = inner[:cut].strip()
            if not target:
                continue
            suffix = inner[cut:]
            head_part, _, alias_part = suffix.partition("|")
            heading = head_part[1:].strip() if head_part.startswith("#") else ""
            alias = alias_part.strip()
            links.append(
                WikiLink(
                    start=match.start(),
                    end=match.end(),
                    target=target,
                    suffix=suffix,
                    heading=heading,
                    alias=alias,
                )
            )
    return links


def extract_wikilinks(text: str) -> list[str]:
    """解析 `[[target]]` / `[[target|alias]]` / `[[target#h]]` / `[[target#h|alias]]`。

    忽略围栏代码与行内代码；target 去空白；按出现顺序、casefold 去重。
    """

    seen: set[str] = set()
    result: list[str] = []
    for link in iter_wikilinks(text):
        key = link.target.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(link.target)
    return result


def rewrite_wikilinks_with_count(
    text: str, old_title: str, new_title: str
) -> tuple[str, int]:
    """把目标标题等于 old_title（casefold）的 wikilink 改为 new_title。

    保留 `#heading` 与 `|alias` 原始文本；代码块 / 行内代码里的内容不改。
    返回 (改写后的文本, 实际改写的 wikilink 个数)。
    """

    if not text:
        return text, 0
    old_key = (old_title or "").strip().casefold()
    new_clean = (new_title or "").strip()
    if not old_key or not new_clean:
        return text, 0
    pieces: list[str] = []
    last = 0
    count = 0
    for link in iter_wikilinks(text):
        if link.target.casefold() != old_key:
            continue
        pieces.append(text[last : link.start])
        pieces.append(f"[[{new_clean}{link.suffix}]]")
        last = link.end
        count += 1
    if count == 0:
        return text, 0
    pieces.append(text[last:])
    return "".join(pieces), count


def rewrite_wikilinks(text: str, old_title: str, new_title: str) -> str:
    """`rewrite_wikilinks_with_count` 的简化版（只返回文本）。"""

    rewritten, _ = rewrite_wikilinks_with_count(text, old_title, new_title)
    return rewritten


def resolve_outgoing_links(
    content: str, notes_by_title: Mapping[str, tuple[str, str]]
) -> list[dict[str, Any]]:
    """解析出链：`notes_by_title` 为 `casefold(title 或 alias) -> (规范标题, note_id)`。

    按链接目标去重、保持出现顺序；命中标题或别名时返回规范标题与 note_id，
    同库未命中的 target 原样返回且 `target_id=None`。
    """

    seen: set[str] = set()
    result: list[dict[str, Any]] = []
    for target in extract_wikilinks(content):
        key = target.casefold()
        if key in seen:
            continue
        seen.add(key)
        hit = notes_by_title.get(key)
        if hit is None:
            result.append({"title": target, "target_id": None})
        else:
            result.append({"title": hit[0], "target_id": hit[1]})
    return result


def build_link_targets(
    entries: Sequence[tuple[str, str, Sequence[str]]],
) -> dict[str, tuple[str, str]]:
    """构建 wikilink 解析表：`casefold(title 或 alias) -> (规范标题, note_id)`。

    - 标题优先：先登记全部笔记标题，别名不得覆盖任何笔记的标题；
    - 别名之间同样先到先得；空别名跳过；标题与别名都按 casefold 比较。
    """

    targets: dict[str, tuple[str, str]] = {}
    for title, note_id, _aliases in entries:
        text = (title or "").strip()
        if not text:
            continue
        targets.setdefault(text.casefold(), (text, note_id))
    for title, note_id, aliases in entries:
        for alias in aliases or []:
            text = str(alias).strip()
            if not text:
                continue
            targets.setdefault(text.casefold(), (title, note_id))
    return targets


def backlink_context(
    content: str, target_title: str, limit: int = BACKLINK_MAX_CHARS
) -> str | None:
    """反向链接上下文：正文中首个指向 target_title 的 wikilink 所在行，≤limit 字。

    行长超限时以链接位置为中心开窗并加省略号；没有指向该标题的链接返回 None。
    """

    return backlink_context_for(content, [target_title], limit)


def backlink_context_for(
    content: str, names: Sequence[str], limit: int = BACKLINK_MAX_CHARS
) -> str | None:
    """反向链接上下文：正文中首个指向 `names`（标题或等价别名）的 wikilink 所在行。

    `[[标题]]`、`[[别名#heading|显示]]` 等都按 target（`#`/`|` 之前的部分）匹配；
    casefold 比较；行长超限时以链接位置为中心开窗并加省略号。
    """

    if not content:
        return None
    keys = {str(name).strip().casefold() for name in names if str(name).strip()}
    if not keys:
        return None
    for link in iter_wikilinks(content):
        if link.target.casefold() not in keys:
            continue
        line_start = content.rfind("\n", 0, link.start) + 1
        line_end = content.find("\n", link.end)
        if line_end == -1:
            line_end = len(content)
        raw_line = content[line_start:line_end]
        collapsed = re.sub(r"\s+", " ", raw_line).strip()
        if not collapsed:
            return content[link.start : link.end][:limit]
        if len(collapsed) <= limit:
            return collapsed
        width = max(20, limit - 2)
        rel = max(0, link.start - line_start)
        start = max(0, rel - width // 3)
        end = min(len(raw_line), start + width)
        if end - start < width:
            start = max(0, end - width)
        prefix = "…" if start > 0 else ""
        suffix = "…" if end < len(raw_line) else ""
        snippet = re.sub(r"\s+", " ", f"{prefix}{raw_line[start:end].strip()}{suffix}")
        return snippet.strip()[:limit]
    return None


# ---------------------------------------------------------------------------
# Markdown 去格式 / 摘要
# ---------------------------------------------------------------------------

_FENCE_LINE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_HR_RE = re.compile(r"^\s*(?:[-*_]\s*){3,}$")
_HEADING_MARKER_RE = re.compile(r"^\s{0,3}#{1,6}\s+")
_LIST_MARKER_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
_IMAGE_LINK_RE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _wikilink_display(match: re.Match[str]) -> str:
    inner = match.group(1)
    target_part, _, alias = inner.partition("|")
    target = target_part.split("#", 1)[0].strip()
    return (alias.strip() or target).strip()


def strip_markdown(text: str) -> str:
    """粗略去除 Markdown 标记，生成单行纯文本（用于摘要 / snippet 回退）。"""

    raw = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines: list[str] = []
    fence = ""
    for line in raw.split("\n"):
        stripped = line.strip()
        if fence:
            if (
                stripped
                and set(stripped) == {fence[0]}
                and len(stripped) >= len(fence)
            ):
                fence = ""
                continue
            lines.append(stripped)
            continue
        match = _FENCE_LINE_RE.match(line)
        if match and not (match.group(1)[0] == "`" and "`" in line[match.end() :]):
            fence = match.group(1)
            continue
        if not stripped or _HR_RE.match(stripped):
            continue
        text_line = _HEADING_MARKER_RE.sub("", stripped)
        text_line = re.sub(r"^>\s?", "", text_line)
        text_line = _LIST_MARKER_RE.sub("", text_line)
        text_line = _WIKILINK_SUB_RE.sub(_wikilink_display, text_line)
        text_line = _IMAGE_LINK_RE.sub(r"\1", text_line)
        text_line = _MD_LINK_RE.sub(r"\1", text_line)
        text_line = _HTML_TAG_RE.sub(" ", text_line)
        text_line = re.sub(r"[*_`~]+", "", text_line)
        text_line = text_line.replace("|", " ")
        text_line = re.sub(r"\s+", " ", text_line).strip()
        if text_line:
            lines.append(text_line)
    joined = " ".join(lines).strip()
    return re.sub(r"\s+", " ", joined)


def make_excerpt(content: str, limit: int = EXCERPT_LIMIT) -> str:
    """去 Markdown 摘要，硬上限 limit 字（超长截断并加省略号）。"""

    text = strip_markdown(content or "")
    if len(text) <= limit:
        return text
    if limit <= 1:
        return text[:limit]
    return text[: limit - 1].rstrip() + "…"


# ---------------------------------------------------------------------------
# 分块
# ---------------------------------------------------------------------------

_HEADING_LINE_RE = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.*)$")
_CLOSING_HASHES_RE = re.compile(r"[ \t]+#+[ \t]*$")
_STRONG_BREAK_CHARS = frozenset("\n。！？!?；;")
_WEAK_BREAK_CHARS = frozenset("，,、：: \t")


@dataclass(slots=True)
class MarkdownChunk:
    heading: str
    content: str
    char_start: int
    char_end: int


def _heading_text(line: str) -> tuple[int, str] | None:
    """识别 ATX 标题（`#`~`######` 后须有空白）；忽略代码围栏由调用方负责。"""

    match = _HEADING_LINE_RE.match(line)
    if not match:
        return None
    level = len(match.group(1))
    text = _CLOSING_HASHES_RE.sub("", match.group(2)).strip()
    if not text:
        return None
    return level, text


def _find_break(content: str, lo: int, hi: int, chars: frozenset[str]) -> int:
    for idx in range(hi, lo, -1):
        if content[idx - 1] in chars:
            return idx
    return 0


def _best_break(content: str, start: int, soft_end: int, hard_end: int) -> int:
    """优先在 soft_end 内找段落 / 句子断点，其次弱断点，再退到 hard_end 内。"""

    floor = start + max(100, (soft_end - start) // 3)
    attempts = (
        (soft_end, _STRONG_BREAK_CHARS),
        (soft_end, _STRONG_BREAK_CHARS | _WEAK_BREAK_CHARS),
        (hard_end, _STRONG_BREAK_CHARS),
        (hard_end, _STRONG_BREAK_CHARS | _WEAK_BREAK_CHARS),
    )
    for hi, allowed in attempts:
        if hi <= start:
            continue
        lo = min(max(floor, start), hi - 1)
        cut = _find_break(content, lo, hi, allowed)
        if cut > start:
            return cut
    return hard_end


def _chunk_section(
    content: str, start: int, end: int, heading: str
) -> list[MarkdownChunk]:
    """把一段连续正文 [start, end) 切成 ≤800 字、目标 ~500 字、重叠 ~75 字的块。"""

    if end <= start:
        return []
    if end - start <= SINGLE_SECTION_CHARS:
        return [MarkdownChunk(heading, content[start:end], start, end)]
    chunks: list[MarkdownChunk] = []
    cursor = start
    while cursor < end:
        if end - cursor <= SINGLE_SECTION_CHARS:
            cut = end
        else:
            soft_end = min(end, cursor + TARGET_CHUNK_CHARS)
            hard_end = min(end, cursor + MAX_CHUNK_CHARS)
            # 剩余不足 ~600 字才整段收尾；否则继续按 ~500 字软目标 / ≤800 字硬上限切，
            # 避免尾部出现 600–800 字的“大块”。
            cut = _best_break(content, cursor, soft_end, hard_end)
        cut = max(cursor + 1, min(cut, end))
        cut_trim = cut
        while cut_trim > cursor and content[cut_trim - 1].isspace():
            cut_trim -= 1
        if cut_trim > cursor:
            chunks.append(
                MarkdownChunk(heading, content[cursor:cut_trim], cursor, cut_trim)
            )
        if cut >= end:
            break
        if cut_trim <= cursor:
            cursor = min(end, cut + 1)
            continue
        next_cursor = cut_trim - CHUNK_OVERLAP_CHARS
        while next_cursor < cut and content[next_cursor].isspace():
            next_cursor += 1
        if next_cursor <= cursor:
            next_cursor = cut_trim
        cursor = next_cursor
    return chunks


def chunk_markdown(content: str, note_title: str = "") -> list[MarkdownChunk]:
    """按 Markdown 标题分节并切块。

    - 标题行本身不计入块文本，只记入 `heading`（`"一级 / 二级"`，≤300 字）；
    - 围栏代码块中的 `#` 不视为标题；代码块文本仍属于正文；
    - 空 / 纯空白笔记（或只有标题、没有正文）返回空列表；
    - 每块 `content == content[char_start:char_end]`，≤800 字且非空。
    """

    del note_title  # 标题由检索层单独加权；块文本只取正文，保持偏移精确
    if not content or not content.strip():
        return []
    sections: list[tuple[int, int, str]] = []
    stack: list[tuple[int, str]] = []
    current_path = ""
    body_start = 0
    pos = 0
    in_fence = False
    fence_char = ""
    fence_len = 0
    for line in content.splitlines(keepends=True):
        line_start = pos
        line_end = pos + len(line)
        pos = line_end
        stripped = line.rstrip("\r\n")
        if in_fence:
            closing = stripped.strip()
            if (
                closing
                and set(closing) == {fence_char}
                and len(closing) >= fence_len
                and len(stripped) - len(stripped.lstrip(" ")) <= 3
            ):
                in_fence = False
                fence_char = ""
                fence_len = 0
            continue
        opening = _FENCE_OPEN_RE.match(stripped)
        if opening and not (
            opening.group(1)[0] == "`" and "`" in opening.group(2)
        ):
            in_fence = True
            fence_char = opening.group(1)[0]
            fence_len = len(opening.group(1))
            continue
        heading = _heading_text(stripped)
        if heading is None:
            continue
        level, text = heading
        sections.append((body_start, line_start, current_path))
        while stack and stack[-1][0] >= level:
            stack.pop()
        stack.append((level, text))
        current_path = " / ".join(item[1] for item in stack)[:MAX_HEADING_CHARS]
        body_start = line_end
    sections.append((body_start, len(content), current_path))

    chunks: list[MarkdownChunk] = []
    for raw_start, raw_end, heading in sections:
        if raw_end <= raw_start:
            continue
        body = content[raw_start:raw_end]
        lead = len(body) - len(body.lstrip())
        trail = len(body) - len(body.rstrip())
        start = raw_start + lead
        end = raw_end - trail
        if start >= end:
            continue
        chunks.extend(_chunk_section(content, start, end, heading))
    return chunks


# ---------------------------------------------------------------------------
# 分词与 IDF 检索
# ---------------------------------------------------------------------------

_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]+")
_ASCII_WORD_RE = re.compile(r"[A-Za-z0-9_]+")

# 中文疑问 / 语气 / 指代 / 虚词。只影响检索词提取，不改动原文。
_ZH_STOPWORDS = frozenset(
    {
        "什么", "为什", "怎么", "怎样", "如何", "为何", "哪些", "哪个", "哪种",
        "哪里", "哪儿", "是否", "能否", "可否", "可以", "请问", "一下", "我们",
        "你们", "他们", "这个", "那个", "这些", "那些", "以及", "或者", "还是",
        "但是", "因为", "所以", "如果", "那么", "然后", "并且", "而且", "关于",
        "对于", "有关", "相关", "多少", "几个", "应该", "需要", "告诉", "介绍",
        "解释", "说明", "总结", "帮我", "帮忙", "么是", "是什", "是个", "有哪",
        "么样", "是指", "的是", "是哪", "是怎", "么做", "么办",
        "吗", "呢", "的", "了", "是", "在", "有", "和", "与", "及", "或", "对",
        "为", "中", "把", "被", "就", "都", "也", "而", "但", "请", "问", "我",
        "你", "他", "它", "们", "这", "那", "个", "之", "其", "于", "以", "等",
        "能", "会", "要", "应", "该", "需", "呀", "吧", "啊", "嘛", "哦", "哪",
        "谁", "几", "多", "少", "么", "什", "何", "否", "可",
    }
)

_EN_STOPWORDS = frozenset(
    {
        "the", "and", "or", "but", "if", "then", "else", "of", "to", "in", "on",
        "at", "by", "for", "with", "from", "as", "is", "are", "was", "were", "be",
        "been", "being", "am", "do", "does", "did", "done", "have", "has", "had",
        "having", "will", "would", "shall", "should", "can", "could", "may",
        "might", "must", "i", "me", "my", "we", "us", "our", "you", "your", "he",
        "she", "it", "its", "they", "them", "their", "this", "that", "these",
        "those", "what", "which", "who", "whom", "whose", "when", "where", "why",
        "how", "about", "into", "over", "under", "again", "further", "once",
        "here", "there", "all", "any", "both", "each", "few", "more", "most",
        "other", "some", "such", "only", "own", "same", "so", "than", "too",
        "very", "just", "please", "tell", "explain", "give", "show", "summarize",
        "summary", "describe", "list", "find", "search", "question", "answer",
        "according", "based", "regarding", "related", "via", "per", "an", "a",
    }
)


def tokenize(text: str) -> list[str]:
    """检索分词：中文连续串取 bigram（单字保留）、ASCII 单词小写（len≥2），去停用词。"""

    if not text:
        return []
    tokens: list[str] = []
    for match in _CJK_RE.finditer(text):
        run = match.group(0)
        if len(run) == 1:
            if run not in _ZH_STOPWORDS:
                tokens.append(run)
            continue
        for idx in range(len(run) - 1):
            gram = run[idx : idx + 2]
            if gram not in _ZH_STOPWORDS:
                tokens.append(gram)
    for match in _ASCII_WORD_RE.finditer(text):
        word = match.group(0).lower()
        if len(word) < 2 or word in _EN_STOPWORDS:
            continue
        tokens.append(word)
    return tokens


def query_terms(text: str) -> list[str]:
    """问题 / 搜索词的检索词集合（去重、保序；全是停用词时回退为去标点的原短语）。"""

    tokens = tokenize(text or "")
    unique: list[str] = []
    seen: set[str] = set()
    for token in tokens:
        if token in seen:
            continue
        seen.add(token)
        unique.append(token)
    if unique:
        return unique
    fallback = re.sub(r"\s+", " ", (text or "").strip()).casefold()
    fallback = re.sub(r"[^\w\u3400-\u4dbf\u4e00-\u9fff]+", " ", fallback).strip()
    return [fallback] if fallback else []


def _term_counts(term: str, text: str) -> int:
    """检索词在文本中的命中次数：ASCII 按整词（避免 ai 命中 said），中文按子串。"""

    if not term or not text:
        return 0
    if _ASCII_WORD_RE.fullmatch(term):
        return sum(1 for word in _ASCII_WORD_RE.findall(text) if word.lower() == term)
    if term.isascii():
        return text.casefold().count(term.casefold())
    return text.count(term)


@dataclass(slots=True)
class ChunkRecord:
    """送入检索 / 问答上下文的块记录（chunk 行 + 所属笔记元数据）。"""

    chunk_id: str
    note_id: str
    note_title: str
    folder: str = ""
    tags: list[str] = field(default_factory=list)
    heading: str = ""
    content: str = ""
    chunk_index: int = 0


@dataclass(slots=True)
class ChunkHit(ChunkRecord):
    """带相关度得分的命中块。"""

    score: float = 0.0


def _value(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _coerce_record(
    chunk: Any,
    *,
    fallback_title: str = "",
    note_titles: Mapping[str, str] | None = None,
) -> ChunkRecord:
    if isinstance(chunk, ChunkRecord):
        return ChunkRecord(
            chunk_id=chunk.chunk_id,
            note_id=chunk.note_id,
            note_title=chunk.note_title,
            folder=chunk.folder,
            tags=list(chunk.tags or []),
            heading=chunk.heading,
            content=chunk.content,
            chunk_index=chunk.chunk_index,
        )
    note_id = str(_value(chunk, "note_id", "") or "")
    title = str(_value(chunk, "note_title", "") or "")
    if not title and note_titles and note_id in note_titles:
        title = str(note_titles[note_id])
    if not title:
        title = fallback_title
    tags = _value(chunk, "tags", None)
    return ChunkRecord(
        chunk_id=str(_value(chunk, "chunk_id", None) or _value(chunk, "id", "") or ""),
        note_id=note_id,
        note_title=title,
        folder=str(_value(chunk, "folder", "") or ""),
        tags=[str(tag) for tag in (tags or [])],
        heading=str(_value(chunk, "heading", "") or ""),
        content=str(_value(chunk, "content", "") or ""),
        chunk_index=int(_value(chunk, "chunk_index", 0) or 0),
    )


def _idf_table(contents: Sequence[str], terms: Sequence[str]) -> dict[str, float]:
    """IDF = log((N+1)/(df+1)) + 1；df 为包含该词的块数（按块内容统计）。"""

    total = max(1, len(contents))
    table: dict[str, float] = {}
    for term in terms:
        df = sum(1 for content in contents if _term_counts(term, content) > 0)
        table[term] = math.log((total + 1) / (df + 1)) + 1.0
    return table


def _score_text(
    *,
    content: str,
    heading: str,
    title: str,
    tags: Sequence[str],
    idf: Mapping[str, float],
) -> tuple[float, float]:
    """返回 (总分, 正文命中分)。标题 / heading / 标签按加权加分，正文按命中次数封顶。"""

    tag_text = " ".join(tags or [])
    total = 0.0
    body = 0.0
    for term, weight in idf.items():
        content_hits = _term_counts(term, content)
        if content_hits:
            body += min(content_hits, 5) * weight
        heading_hits = _term_counts(term, heading)
        if heading_hits:
            total += min(heading_hits, 3) * weight * 1.5
        title_hits = _term_counts(term, title)
        if title_hits:
            total += min(title_hits, 3) * weight * 2.0
        tag_hits = _term_counts(term, tag_text)
        if tag_hits:
            total += min(tag_hits, 3) * weight * 1.5
    return total + body, body


def retrieve_chunks(
    chunks: Sequence[Any],
    question: str,
    limit: int = 5,
    *,
    note_title: str = "",
    note_titles: Mapping[str, str] | None = None,
) -> list[ChunkHit]:
    """按 IDF 加权检索块，返回 score>0 的前 limit 条。

    - 中文 bigram / 单字 + 英文小写词；常见疑问停用词不计分；
    - score = 正文命中次数 × IDF + heading×1.5 + 笔记标题×2.0 + 标签×1.5；
    - 按 score 倒序；并列时按 note_title、chunk_index 升序；仅 score>0。
    """

    if limit <= 0:
        return []
    records = [
        _coerce_record(
            chunk, fallback_title=note_title, note_titles=note_titles
        )
        for chunk in chunks
    ]
    if not records:
        return []
    terms = query_terms(question)
    if not terms:
        return []
    idf = _idf_table([record.content for record in records], terms)
    hits: list[ChunkHit] = []
    for record in records:
        score, _ = _score_text(
            content=record.content,
            heading=record.heading,
            title=record.note_title,
            tags=record.tags,
            idf=idf,
        )
        if score <= 0:
            continue
        hits.append(
            ChunkHit(
                chunk_id=record.chunk_id,
                note_id=record.note_id,
                note_title=record.note_title,
                folder=record.folder,
                tags=list(record.tags),
                heading=record.heading,
                content=record.content,
                chunk_index=record.chunk_index,
                score=round(score, 6),
            )
        )
    hits.sort(
        key=lambda hit: (
            -hit.score,
            hit.note_title.casefold(),
            hit.chunk_index,
            hit.note_id,
        )
    )
    return hits[:limit]


# ---------------------------------------------------------------------------
# 搜索（按笔记聚合 + snippet）
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class SearchNote:
    note_id: str
    title: str
    folder: str = ""
    tags: list[str] = field(default_factory=list)
    content: str = ""
    chunks: list[ChunkRecord] = field(default_factory=list)


@dataclass(slots=True)
class SearchHit:
    note_id: str
    title: str
    folder: str
    tags: list[str]
    snippet: str
    score: float


def _find_first_hit(text: str, terms: Sequence[str]) -> tuple[int, int] | None:
    """返回最早出现的检索词 (位置, 长度)；英文按整词不区分大小写，中文按子串。"""

    if not text:
        return None
    best: tuple[int, int] | None = None
    lowered = text.lower()
    for term in terms:
        if not term:
            continue
        if _ASCII_WORD_RE.fullmatch(term):
            match = re.search(
                rf"(?<![A-Za-z0-9_]){re.escape(term)}(?![A-Za-z0-9_])",
                text,
                flags=re.IGNORECASE,
            )
            if match is None:
                continue
            pos, length = match.start(), match.end() - match.start()
        elif term.isascii():
            pos = lowered.find(term.lower())
            if pos < 0:
                continue
            length = len(term)
        else:
            pos = text.find(term)
            if pos < 0:
                continue
            length = len(term)
        if best is None or pos < best[0]:
            best = (pos, length)
    return best


def _window(text: str, pos: int, term_len: int, width: int) -> str:
    """以 pos 为中心取约 width 字的连续窗口，多余空白压缩、两侧加省略号。"""

    if not text:
        return ""
    if len(text) <= width:
        return re.sub(r"\s+", " ", text).strip()
    width = max(20, width)
    start = max(0, pos - max(0, (width - term_len) // 3))
    end = min(len(text), start + width)
    if end - start < width:
        start = max(0, end - width)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(text) else ""
    return re.sub(r"\s+", " ", f"{prefix}{text[start:end]}{suffix}").strip()


def build_snippet(
    content: str,
    heading: str,
    title: str,
    tags: Sequence[str],
    terms: Sequence[str],
    *,
    width: int = SNIPPET_WIDTH,
    max_chars: int = SNIPPET_MAX_CHARS,
) -> str:
    """生成命中附近的摘要（约 140 字，硬上限 160 字，且尽量包含命中词）。"""

    text = content or ""
    hit = _find_first_hit(text, terms)
    if hit is not None:
        return _window(text, hit[0], hit[1], width)[:max_chars]
    excerpt = re.sub(r"\s+", " ", text).strip()
    for source in (heading or "", title or ""):
        found = _find_first_hit(source, terms)
        if found is None:
            continue
        base = _window(source, found[0], found[1], 80)
        room = max_chars - len(base) - 2
        out = base
        if excerpt and room > 20:
            out = f"{base}：{_window(excerpt, 0, 0, room)}"
        return out[:max_chars]
    matched = [tag for tag in (tags or []) if _find_first_hit(tag, terms) is not None]
    if matched:
        base = "标签：" + "、".join(matched)
        room = max_chars - len(base) - 2
        out = base
        if excerpt and room > 20:
            out = f"{base}；{_window(excerpt, 0, 0, room)}"
        return out[:max_chars]
    if excerpt:
        return _window(excerpt, 0, 0, width)[:max_chars]
    return (title or "")[:max_chars]


def search_notes(
    notes: Sequence[SearchNote], query: str, limit: int | None = None
) -> list[SearchHit]:
    """按笔记聚合的检索：标题 / 标签 / heading 单独命中也能召回，返回得分倒序。

    - 每篇得分 = 最高分 chunk 的得分（含标题 / 标签 / heading 加权）；
    - 没有 chunk 的空正文笔记仍可按标题 / 标签命中；
    - snippet 取正文命中附近约 140 字；仅标题 / 标签命中时回退为标题 / 标签文本。
    """

    if not notes:
        return []
    terms = query_terms(query)
    if not terms:
        return []
    all_chunks: list[tuple[str, ChunkRecord]] = []
    for note in notes:
        for chunk in note.chunks:
            all_chunks.append((note.note_id, chunk))
    idf = _idf_table([chunk.content for _, chunk in all_chunks], terms)
    hits: list[SearchHit] = []
    for note in notes:
        chunks = list(note.chunks)
        candidates: list[tuple[float, float, int, ChunkRecord | None]] = []
        for chunk in chunks:
            score, body = _score_text(
                content=chunk.content,
                heading=chunk.heading,
                title=note.title,
                tags=note.tags,
                idf=idf,
            )
            candidates.append((score, body, chunk.chunk_index, chunk))
        if not candidates:
            # 空正文：没有 chunk，仅按标题 / 标签计分
            score, _ = _score_text(
                content="",
                heading="",
                title=note.title,
                tags=note.tags,
                idf=idf,
            )
            candidates.append((score, 0.0, -1, None))
        best = max(candidates, key=lambda item: (item[0], item[1], -item[2]))
        note_score = best[0]
        if note_score <= 0:
            continue
        # snippet 优先选正文命中分最高的块；没有正文命中再用总分最高的块
        body_best = max(candidates, key=lambda item: (item[1], item[0], -item[2]))
        snippet_chunk = body_best[3] if body_best[1] > 0 else best[3]
        if snippet_chunk is not None:
            snippet = build_snippet(
                snippet_chunk.content,
                snippet_chunk.heading,
                note.title,
                note.tags,
                terms,
            )
        else:
            snippet = build_snippet("", "", note.title, note.tags, terms)
        hits.append(
            SearchHit(
                note_id=note.note_id,
                title=note.title,
                folder=note.folder,
                tags=list(note.tags),
                snippet=snippet,
                score=round(note_score, 6),
            )
        )
    hits.sort(key=lambda hit: (-hit.score, hit.title.casefold(), hit.note_id))
    if limit is not None:
        return hits[: max(0, limit)]
    return hits


# ---------------------------------------------------------------------------
# 原文摘录
# ---------------------------------------------------------------------------


def extract_excerpt(
    content: str, terms: Sequence[str], limit: int = EXTRACTIVE_QUOTE_LIMIT
) -> str:
    """从块原文取 ≤limit 字的连续片段（尽量围绕命中词）；结果必为原文连续子串。"""

    text = content or ""
    if not text:
        return ""
    if len(text) <= limit:
        return text.strip()
    hit = _find_first_hit(text, terms)
    if hit is None:
        return text[:limit].strip()
    pos, length = hit
    start = max(0, pos - min(60, max(0, (limit - length) // 3)))
    end = min(len(text), start + limit)
    if end - start < limit:
        start = max(0, end - limit)
    piece = text[start:end].strip()
    return piece or text[:limit].strip()
