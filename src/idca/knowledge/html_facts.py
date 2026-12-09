"""静态 HTML 事实抽取：可见文本、链接、脚本域名、表单与隐私政策候选。

只用标准库 HTMLParser，不执行 JavaScript；解析失败也按尽力而为返回，
不向上抛异常。抽取结果供产品审查的页面观测使用，均为「启发式证据」。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

# 块级标签：在文本中产生换行，尽量保留段落形态
BLOCK_TAGS = {
    "address",
    "article",
    "aside",
    "blockquote",
    "br",
    "dd",
    "div",
    "dl",
    "dt",
    "fieldset",
    "figcaption",
    "figure",
    "footer",
    "form",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "header",
    "hr",
    "li",
    "main",
    "nav",
    "ol",
    "p",
    "pre",
    "section",
    "table",
    "tbody",
    "td",
    "tfoot",
    "th",
    "thead",
    "tr",
    "ul",
}

# 内容不进入可见文本的标签
SKIP_TAGS = {"script", "style", "noscript", "template", "svg", "canvas"}

# 链接文本命中即视为强隐私政策信号
POLICY_TEXT_KEYWORDS = (
    "隐私政策",
    "隐私权政策",
    "隐私保护",
    "个人信息保护政策",
    "个人信息处理规则",
    "个人信息保护",
    "隐私协议",
    "privacy policy",
    "privacy notice",
)

# 链接地址中的弱信号
POLICY_URL_HINTS = (
    "privacy",
    "yinsi",
    "personal-information",
    "gerenxinxi",
    "隐私",
)

# 常见个人信息收集字段名/类型片段
FIELD_HINTS = (
    "email",
    "tel",
    "phone",
    "mobile",
    "name",
    "realname",
    "idcard",
    "id-card",
    "identity",
    "password",
    "bank",
    "card",
    "address",
    "手机",
    "邮箱",
    "姓名",
    "身份证",
    "银行卡",
)


@dataclass
class LinkFact:
    """一条页面链接（绝对地址 + 文案 + rel）。"""

    href: str
    text: str = ""
    rel: str = ""


@dataclass
class FormFact:
    """一个表单及其字段（字段格式 "type:name"）。"""

    action: str = ""
    method: str = ""
    fields: list[str] = field(default_factory=list)


@dataclass
class HtmlFacts:
    """静态 HTML 抽取结果。"""

    title: str = ""
    text: str = ""
    links: list[LinkFact] = field(default_factory=list)
    script_hosts: list[str] = field(default_factory=list)
    third_party_script_hosts: list[str] = field(default_factory=list)
    inline_script_count: int = 0
    forms: list[FormFact] = field(default_factory=list)
    collected_fields: list[str] = field(default_factory=list)
    policy_candidates: list[str] = field(default_factory=list)


class _FactParser(HTMLParser):
    """轻量 HTML 解析器：只收集事实，不构建 DOM。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self._in_title = False
        self._skip_depth = 0
        self._text_parts: list[str] = []
        self._base_href = ""
        self._links_raw: list[tuple[str, str, str]] = []
        self._anchor_href: str | None = None
        self._anchor_rel = ""
        self._anchor_text: list[str] = []
        self._script_srcs: list[str] = []
        self._inline_scripts = 0
        self._forms: list[FormFact] = []
        self._current_form: FormFact | None = None

    def _newline(self) -> None:
        if self._text_parts and self._text_parts[-1] != "\n":
            self._text_parts.append("\n")

    def handle_starttag(self, tag: str, attrs) -> None:
        attr = {key.lower(): (value or "") for key, value in attrs}
        if tag == "script":
            src = attr.get("src", "").strip()
            if src:
                self._script_srcs.append(src)
            else:
                self._inline_scripts += 1
            self._skip_depth += 1
            return
        if tag in SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if tag == "title":
            self._in_title = True
            return
        if tag == "base":
            href = attr.get("href", "").strip()
            if href and not self._base_href:
                self._base_href = href
            return
        if tag == "a":
            if self._anchor_href is None:
                self._anchor_href = attr.get("href", "").strip()
                self._anchor_rel = attr.get("rel", "")
                self._anchor_text = []
            return
        if tag == "form":
            self._current_form = FormFact(
                action=attr.get("action", ""),
                method=(attr.get("method", "") or "get").lower(),
            )
            self._forms.append(self._current_form)
            self._newline()
            return
        if tag in {"input", "textarea", "select"}:
            if self._current_form is not None:
                field_type = attr.get("type") or tag
                field_name = attr.get("name") or attr.get("id") or ""
                if field_name or tag != "input":
                    self._current_form.fields.append(f"{field_type}:{field_name}")
            return
        if tag in BLOCK_TAGS:
            self._newline()

    def handle_endtag(self, tag: str) -> None:
        if tag in SKIP_TAGS or tag == "script":
            if self._skip_depth:
                self._skip_depth -= 1
            return
        if self._skip_depth:
            return
        if tag == "title":
            self._in_title = False
            return
        if tag == "a":
            if self._anchor_href is not None:
                text = _collapse_ws("".join(self._anchor_text))
                self._links_raw.append((self._anchor_href, text, self._anchor_rel))
                self._anchor_href = None
                self._anchor_rel = ""
                self._anchor_text = []
            return
        if tag == "form":
            self._current_form = None
            self._newline()
            return
        if tag in BLOCK_TAGS:
            self._newline()

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        if self._in_title:
            self.title += data
            return
        if self._anchor_href is not None:
            self._anchor_text.append(data)
        self._text_parts.append(data)


def _collapse_ws(value: str) -> str:
    return " ".join(value.replace("\xa0", " ").split())


def _normalize_text(raw: str) -> str:
    text = raw.replace("\xa0", " ").replace("\r\n", "\n").replace("\r", "\n")
    lines = [" ".join(line.split()) for line in text.split("\n")]
    normalized: list[str] = []
    for line in lines:
        if not line:
            if normalized and normalized[-1] != "":
                normalized.append("")
            continue
        normalized.append(line)
    return "\n".join(normalized).strip()


def _is_personal_field(field_spec: str) -> bool:
    lowered = field_spec.lower()
    return any(hint in lowered for hint in FIELD_HINTS)


def _score_candidate(link: LinkFact, page_host: str) -> int:
    """给链接打隐私政策候选分：文本强信号 + 地址弱信号 + 同域加分。"""
    text = link.text.lower()
    score = 0
    if any(keyword in text for keyword in POLICY_TEXT_KEYWORDS):
        score += 3
    href_lower = link.href.lower()
    if any(hint in href_lower for hint in POLICY_URL_HINTS):
        score += 2
    if "privacy" in link.rel.lower():
        score += 1
    try:
        host = (urlsplit(link.href).hostname or "").lower()
    except ValueError:
        host = ""
    if host and host == page_host:
        score += 2
    return score


def extract_facts(html_text: str, page_url: str) -> HtmlFacts:
    """从 HTML 文本抽取事实；page_url 用于把相对链接转成绝对地址。"""
    parser = _FactParser()
    try:
        parser.feed(html_text)
        parser.close()
    except Exception:  # HTMLParser 在极端畸形输入上可能中断，按已解析部分返回
        pass

    facts = HtmlFacts()
    facts.title = _collapse_ws(parser.title)[:255]
    page_host = (urlsplit(page_url).hostname or "").lower()
    base = urljoin(page_url, parser._base_href) if parser._base_href else page_url

    facts.text = _normalize_text("".join(parser._text_parts))

    links: list[LinkFact] = []
    for href, text, rel in parser._links_raw:
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:", "data:")):
            continue
        absolute = urljoin(base, href)
        if not absolute.startswith(("http://", "https://")):
            continue
        links.append(LinkFact(href=absolute, text=text[:120], rel=rel[:100]))
        if len(links) >= 500:
            break
    facts.links = links

    hosts: list[str] = []
    for src in parser._script_srcs:
        absolute = urljoin(base, src)
        if absolute.startswith("data:"):
            continue
        try:
            host = (urlsplit(absolute).hostname or "").lower()
        except ValueError:
            continue
        if host and host not in hosts:
            hosts.append(host)
    facts.script_hosts = hosts[:100]
    facts.third_party_script_hosts = [host for host in hosts if host != page_host][:100]
    facts.inline_script_count = parser._inline_scripts

    facts.forms = [
        FormFact(
            action=form.action[:300],
            method=form.method[:10],
            fields=form.fields[:50],
        )
        for form in parser._forms[:50]
    ]
    collected: list[str] = []
    for form in facts.forms:
        for field_spec in form.fields:
            if _is_personal_field(field_spec) and field_spec not in collected:
                collected.append(field_spec)
    facts.collected_fields = collected[:30]

    scored: list[tuple[int, str]] = []
    for link in links:
        score = _score_candidate(link, page_host)
        if score >= 3:
            scored.append((score, link.href))
    scored.sort(key=lambda item: (-item[0], len(item[1])))
    seen: set[str] = set()
    candidates: list[str] = []
    for _, href in scored:
        if href in seen:
            continue
        seen.add(href)
        candidates.append(href)
        if len(candidates) >= 3:
            break
    facts.policy_candidates = candidates
    return facts


_POLICY_TEXT_RE = re.compile("|".join(re.escape(k) for k in POLICY_TEXT_KEYWORDS), re.IGNORECASE)


def text_mentions_policy(text: str) -> bool:
    """正文是否出现隐私政策相关关键词（供粘贴文本模式使用）。"""
    return bool(_POLICY_TEXT_RE.search(text or ""))