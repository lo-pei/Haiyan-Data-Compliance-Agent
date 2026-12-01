"""条款切分：优先按「第X条 / 一、 / （一） / 1.1」等编号切分，无编号时按段落聚合。

片段必须保留 char_start / char_end，供风险结论回跳原文取证。
"""

import re
from dataclasses import dataclass

MAX_SEGMENT_CHARS = 1200

_HEADING_RE = re.compile(
    r"^\s*(?:"
    r"第[〇零一二三四五六七八九十百千0-9]{1,6}[编章节条款]\s*[^\n]{0,30}"
    r"|[一二三四五六七八九十]{1,3}[、．.]"
    r"|[（(][一二三四五六七八九十]{1,3}[）)]"
    r"|[0-9]{1,2}(?:\.[0-9]{1,2}){0,3}[、．.]\s"
    r")",
    re.MULTILINE,
)


@dataclass(slots=True)
class SegmentDraft:
    index: int
    heading: str
    text: str
    char_start: int
    char_end: int


def split(text: str) -> list[SegmentDraft]:
    text = text.strip()
    if not text:
        return []

    matches = list(_HEADING_RE.finditer(text))
    if len(matches) < 2:
        drafts = _by_paragraph(text)
    else:
        drafts = []
        for i, match in enumerate(matches):
            start = match.start()
            end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
            drafts.extend(_explode(text[start:end], start))

    for index, draft in enumerate(drafts):
        draft.index = index
    return drafts


def _by_paragraph(text: str) -> list[SegmentDraft]:
    drafts: list[SegmentDraft] = []
    buffer = ""
    buffer_start = 0
    cursor = 0

    for block in re.split(r"(\n\s*\n)", text):
        if not block:
            continue
        if not buffer:
            buffer_start = cursor
        buffer += block
        cursor += len(block)
        if len(buffer) >= MAX_SEGMENT_CHARS:
            drafts.extend(_explode(buffer, buffer_start))
            buffer = ""

    if buffer.strip():
        drafts.extend(_explode(buffer, buffer_start))
    return drafts


def _explode(raw: str, offset: int) -> list[SegmentDraft]:
    chunk = raw.strip()
    if not chunk:
        return []
    # 去掉前导空白后，偏移量必须同步前移，否则证据无法回跳原文
    offset += len(raw) - len(raw.lstrip())

    if len(chunk) <= MAX_SEGMENT_CHARS * 3 // 2:
        return [SegmentDraft(0, _heading_of(chunk), chunk, offset, offset + len(chunk))]

    drafts: list[SegmentDraft] = []
    cursor = 0
    while cursor < len(chunk):
        end = min(cursor + MAX_SEGMENT_CHARS, len(chunk))
        if end < len(chunk):
            newline = chunk.rfind("\n", cursor, end)
            if newline > cursor + MAX_SEGMENT_CHARS // 2:
                end = newline
        piece = chunk[cursor:end]
        drafts.append(
            SegmentDraft(0, _heading_of(piece), piece.strip(), offset + cursor, offset + end)
        )
        cursor = end
        while cursor < len(chunk) and chunk[cursor] == "\n":
            cursor += 1
    return drafts


def _heading_of(chunk: str) -> str:
    first_line = chunk.strip().split("\n", 1)[0].strip()
    return first_line[:60]
