"""助手回答文本规范：去除彩色 emoji/表情符号，仅保留黑白灰文字与符号。"""

from __future__ import annotations

import re

# 彩色 emoji / 装饰符号（含变体选择符、ZWJ、keycap）以及其后可选的一个空格。
_EMOJI_RE = re.compile(
    "(?:"
    "[\U0001F000-\U0001FAFF"
    "\U0001F1E6-\U0001F1FF"
    "\U00002600-\U000027BF"
    "\U00002B00-\U00002BFF"
    "\U0000231A-\U000023FF"
    "\U0000FE00-\U0000FE0F"
    "\U0000200D"
    "\U000020E3"
    "]+[ \t]?)"
)
_ZERO_WIDTH_RE = re.compile("[\u200b\u200c\u200e\u200f\u2060\ufeff]")


def strip_decorative_emoji(text: str) -> str:
    """移除 emoji/彩色装饰符号，保留标点、数字、字母、中文与黑白线条符号。"""
    if not text:
        return text
    cleaned = _EMOJI_RE.sub("", text)
    cleaned = _ZERO_WIDTH_RE.sub("", cleaned)
    return cleaned
