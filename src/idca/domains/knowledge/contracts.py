"""知识库的请求 / 响应模型与字段校验、规范化。

校验失败统一抛 `InvalidPayloadError`（422 / code 1008）；导入接口逐条调用
`normalize_note_fields` 并把异常信息记入 skipped，不中断整批。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from idca.platform.errors import InvalidPayloadError

# ---------------------------------------------------------------------------
# 上限与提示词版本
# ---------------------------------------------------------------------------

RAG_PROMPT_VERSION = "knowledge-rag-v1"

MAX_BASES_PER_USER = 50
MAX_NOTES_PER_KB = 500
MAX_NOTE_CHARS = 200_000
MAX_KB_TOTAL_CHARS = 2_000_000
MAX_IMPORT_NOTES = 100

MAX_BASE_NAME_CHARS = 60
MAX_DESCRIPTION_CHARS = 200
MAX_TITLE_CHARS = 120
MAX_FOLDER_CHARS = 200
MAX_FOLDER_DEPTH = 6
MAX_FOLDER_SEGMENT_CHARS = 60
MAX_TAGS = 20
MAX_TAG_CHARS = 40
MAX_ALIASES = 10
MAX_ALIAS_CHARS = 80
MAX_EXTRA_FRONTMATTER_CHARS = 10_000
MAX_QUESTION_CHARS = 1000
MAX_SEARCH_QUERY_CHARS = 200
MAX_SEARCH_LIMIT = 30
MAX_ASK_TOP_K = 10
REVISION_HISTORY_LIMIT = 50

_TITLE_FORBIDDEN = frozenset('/\\:*?"<>|')
_FOLDER_FORBIDDEN = frozenset(':*?"<>|')


# ---------------------------------------------------------------------------
# 规范化辅助
# ---------------------------------------------------------------------------


def _has_control(text: str) -> bool:
    """是否含 Unicode 控制 / 格式字符（Cc、Cf 等，含零宽字符与 BOM）。"""

    return any(unicodedata.category(ch).startswith("C") for ch in text)


def normalize_base_name(raw: Any) -> str:
    if not isinstance(raw, str):
        raise InvalidPayloadError("知识库名称必须为字符串")
    if _has_control(raw):
        raise InvalidPayloadError("知识库名称不能包含控制字符")
    text = raw.strip()
    if not text:
        raise InvalidPayloadError("知识库名称不能为空")
    if len(text) > MAX_BASE_NAME_CHARS:
        raise InvalidPayloadError(f"知识库名称不能超过 {MAX_BASE_NAME_CHARS} 字")
    return text


def normalize_description(raw: Any) -> str:
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise InvalidPayloadError("知识库描述必须为字符串")
    text = raw.strip()
    if len(text) > MAX_DESCRIPTION_CHARS:
        raise InvalidPayloadError(f"知识库描述不能超过 {MAX_DESCRIPTION_CHARS} 字")
    return text


def normalize_title(raw: Any) -> str:
    """标题：strip → 禁控制字符 / 非法字符 → 去末尾点与空格 → 1–120 字。"""

    if not isinstance(raw, str):
        raise InvalidPayloadError("标题必须为字符串")
    if _has_control(raw):
        raise InvalidPayloadError("标题不能包含控制字符")
    text = raw.strip()
    if not text:
        raise InvalidPayloadError("标题不能为空")
    bad = sorted({ch for ch in text if ch in _TITLE_FORBIDDEN})
    if bad:
        raise InvalidPayloadError("标题不能包含以下字符：" + " ".join(bad))
    text = text.rstrip(" .")
    if not text or text in {".", ".."}:
        raise InvalidPayloadError("标题不能为 . 或 ..，且不能只包含点或空格")
    if len(text) > MAX_TITLE_CHARS:
        raise InvalidPayloadError(f"标题不能超过 {MAX_TITLE_CHARS} 字")
    return text


def normalize_folder(raw: Any) -> str:
    """文件夹：`\\`→`/`、压缩重复斜杠、去首尾斜杠；空串表示根目录。"""

    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise InvalidPayloadError("文件夹必须为字符串")
    if _has_control(raw):
        raise InvalidPayloadError("文件夹不能包含控制字符")
    text = raw.replace("\\", "/").strip()
    text = re.sub(r"/+", "/", text).strip("/")
    if not text:
        return ""
    bad = sorted({ch for ch in text if ch in _FOLDER_FORBIDDEN})
    if bad:
        raise InvalidPayloadError("文件夹不能包含以下字符：" + " ".join(bad))
    segments = [segment.strip() for segment in text.split("/")]
    if any(not segment for segment in segments):
        raise InvalidPayloadError("文件夹路径不能包含空分段")
    for segment in segments:
        if segment in {".", ".."}:
            raise InvalidPayloadError("文件夹路径不能包含 . 或 .. 分段")
        if len(segment) > MAX_FOLDER_SEGMENT_CHARS:
            raise InvalidPayloadError(f"文件夹每段不能超过 {MAX_FOLDER_SEGMENT_CHARS} 字")
    if len(segments) > MAX_FOLDER_DEPTH:
        raise InvalidPayloadError(f"文件夹层级不能超过 {MAX_FOLDER_DEPTH} 层")
    result = "/".join(segments)
    if len(result) > MAX_FOLDER_CHARS:
        raise InvalidPayloadError(f"文件夹总长度不能超过 {MAX_FOLDER_CHARS} 字")
    return result


def normalize_tags(raw: Any) -> list[str]:
    """标签：去空白、去前导 #、去空、casefold 去重；≤20 个、每个 ≤40 字。"""

    if raw is None:
        return []
    if not isinstance(raw, (list, tuple)):
        raise InvalidPayloadError("标签必须为字符串列表")
    result: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, str):
            raise InvalidPayloadError("标签必须为字符串列表")
        text = item.strip().lstrip("#").strip()
        if not text:
            continue
        if _has_control(text):
            raise InvalidPayloadError("标签不能包含控制字符")
        if len(text) > MAX_TAG_CHARS:
            raise InvalidPayloadError(f"单个标签不能超过 {MAX_TAG_CHARS} 字")
        key = text.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(text)
    if len(result) > MAX_TAGS:
        raise InvalidPayloadError(f"标签数量不能超过 {MAX_TAGS} 个")
    return result


def normalize_aliases(raw: Any) -> list[str]:
    """别名：去空白、去空、casefold 去重；≤10 个、每个 ≤80 字。"""

    if raw is None:
        return []
    if not isinstance(raw, (list, tuple)):
        raise InvalidPayloadError("别名必须为字符串列表")
    result: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, str):
            raise InvalidPayloadError("别名必须为字符串列表")
        text = item.strip()
        if not text:
            continue
        if _has_control(text):
            raise InvalidPayloadError("别名不能包含控制字符")
        if len(text) > MAX_ALIAS_CHARS:
            raise InvalidPayloadError(f"单个别名不能超过 {MAX_ALIAS_CHARS} 字")
        key = text.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(text)
    if len(result) > MAX_ALIASES:
        raise InvalidPayloadError(f"别名数量不能超过 {MAX_ALIASES} 个")
    return result


def normalize_content(raw: Any) -> str:
    """正文：CRLF / 孤立 CR 统一为 LF；≤200,000 字。"""

    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise InvalidPayloadError("正文必须为字符串")
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    if len(text) > MAX_NOTE_CHARS:
        raise InvalidPayloadError(f"单篇笔记正文不能超过 {MAX_NOTE_CHARS} 字")
    return text


def normalize_extra_frontmatter(raw: Any) -> str:
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise InvalidPayloadError("extra_frontmatter 必须为字符串")
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    if len(text) > MAX_EXTRA_FRONTMATTER_CHARS:
        raise InvalidPayloadError(
            f"extra_frontmatter 不能超过 {MAX_EXTRA_FRONTMATTER_CHARS} 字"
        )
    return text


def normalize_search_query(raw: Any) -> str:
    if not isinstance(raw, str):
        raise InvalidPayloadError("搜索关键词必须为字符串")
    text = raw.strip()
    if not text:
        raise InvalidPayloadError("搜索关键词不能为空")
    if len(text) > MAX_SEARCH_QUERY_CHARS:
        raise InvalidPayloadError(f"搜索关键词不能超过 {MAX_SEARCH_QUERY_CHARS} 字")
    return text


def normalize_question(raw: Any) -> str:
    if not isinstance(raw, str):
        raise InvalidPayloadError("问题必须为字符串")
    text = raw.strip()
    if not text:
        raise InvalidPayloadError("问题不能为空")
    if len(text) > MAX_QUESTION_CHARS:
        raise InvalidPayloadError(f"问题不能超过 {MAX_QUESTION_CHARS} 字")
    return text


@dataclass(slots=True)
class NoteFields:
    """校验并规范化后的完整笔记字段（创建 / 导入用）。"""

    title: str
    folder: str = ""
    content: str = ""
    tags: list[str] = field(default_factory=list)
    aliases: list[str] = field(default_factory=list)
    extra_frontmatter: str = ""


def normalize_note_fields(raw: dict[str, Any]) -> NoteFields:
    """校验并规范化一条完整笔记；任何字段非法都抛 `InvalidPayloadError`。"""

    if not isinstance(raw, dict):
        raise InvalidPayloadError("笔记格式不合法")
    if "title" not in raw:
        raise InvalidPayloadError("缺少标题")
    return NoteFields(
        title=normalize_title(raw.get("title")),
        folder=normalize_folder(raw.get("folder")),
        content=normalize_content(raw.get("content")),
        tags=normalize_tags(raw.get("tags")),
        aliases=normalize_aliases(raw.get("aliases")),
        extra_frontmatter=normalize_extra_frontmatter(raw.get("extra_frontmatter")),
    )


def normalize_note_updates(fields: dict[str, Any]) -> dict[str, Any]:
    """校验并规范化 PUT 的显式子集；None 仅允许用于 folder（等价根目录）。"""

    updates: dict[str, Any] = {}
    if "title" in fields:
        if fields["title"] is None:
            raise InvalidPayloadError("标题不能为空")
        updates["title"] = normalize_title(fields["title"])
    if "folder" in fields:
        updates["folder"] = normalize_folder(fields["folder"])
    if "content" in fields:
        if fields["content"] is None:
            raise InvalidPayloadError("正文不能为空；如需清空请传空字符串")
        updates["content"] = normalize_content(fields["content"])
    if "tags" in fields:
        if fields["tags"] is None:
            raise InvalidPayloadError("标签必须为字符串列表")
        updates["tags"] = normalize_tags(fields["tags"])
    if "aliases" in fields:
        if fields["aliases"] is None:
            raise InvalidPayloadError("别名必须为字符串列表")
        updates["aliases"] = normalize_aliases(fields["aliases"])
    if "extra_frontmatter" in fields:
        if fields["extra_frontmatter"] is None:
            raise InvalidPayloadError("extra_frontmatter 必须为字符串")
        updates["extra_frontmatter"] = normalize_extra_frontmatter(
            fields["extra_frontmatter"]
        )
    return updates


# ---------------------------------------------------------------------------
# 请求模型
# ---------------------------------------------------------------------------


class KnowledgeBaseCreate(BaseModel):
    name: str
    description: str | None = None


class KnowledgeBaseUpdate(BaseModel):
    name: str | None = None
    description: str | None = None


class KnowledgeNoteCreate(BaseModel):
    title: str
    folder: str | None = None
    content: str | None = None
    tags: list[str] | None = None
    aliases: list[str] | None = None
    extra_frontmatter: str | None = None


class KnowledgeNoteUpdate(BaseModel):
    title: str | None = None
    folder: str | None = None
    content: str | None = None
    tags: list[str] | None = None
    aliases: list[str] | None = None
    extra_frontmatter: str | None = None
    expected_version: int | None = None


class KnowledgeNoteImportRequest(BaseModel):
    # 逐条校验在服务层完成：非法条目记入 skipped 而不是让整批 422。
    notes: list[Any] = Field(min_length=1, max_length=MAX_IMPORT_NOTES)
    overwrite: bool = False


class KnowledgeAskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=MAX_QUESTION_CHARS)
    top_k: int = Field(default=5, ge=1, le=MAX_ASK_TOP_K)


# ---------------------------------------------------------------------------
# 响应模型
# ---------------------------------------------------------------------------


class KnowledgeMetaRead(BaseModel):
    llm_configured: bool
    rag_prompt_version: str = RAG_PROMPT_VERSION
    max_bases_per_user: int = MAX_BASES_PER_USER
    max_notes_per_kb: int = MAX_NOTES_PER_KB
    max_note_chars: int = MAX_NOTE_CHARS
    max_import_notes: int = MAX_IMPORT_NOTES


class KnowledgeBaseRead(BaseModel):
    id: str
    name: str
    description: str = ""
    note_count: int = 0
    char_count: int = 0
    created_at: datetime
    updated_at: datetime


class KnowledgeBaseListRead(BaseModel):
    items: list[KnowledgeBaseRead] = Field(default_factory=list)


class WikiLinkRead(BaseModel):
    title: str
    target_id: str | None = None


class BacklinkRead(BaseModel):
    note_id: str
    title: str
    context: str = ""


class KnowledgeNoteSummary(BaseModel):
    id: str
    kb_id: str
    title: str
    folder: str = ""
    tags: list[str] = Field(default_factory=list)
    aliases: list[str] = Field(default_factory=list)
    excerpt: str = ""
    char_count: int = 0
    # 法规笔记的公布 / 施行日期（从笔记元数据表解析；非法规笔记为空）
    publish_date: str = ""
    effective_date: str = ""
    links: list[WikiLinkRead] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
    version: int = 1


class KnowledgeNoteDetail(KnowledgeNoteSummary):
    content: str = ""
    extra_frontmatter: str = ""
    backlinks: list[BacklinkRead] = Field(default_factory=list)


class KnowledgeNoteListRead(BaseModel):
    items: list[KnowledgeNoteSummary] = Field(default_factory=list)
    total: int = 0


class KnowledgeImportSkipped(BaseModel):
    title: str
    reason: str


class KnowledgeImportRead(BaseModel):
    created: list[KnowledgeNoteSummary] = Field(default_factory=list)
    skipped: list[KnowledgeImportSkipped] = Field(default_factory=list)
    total: int
    created_count: int
    skipped_count: int
    overwritten_count: int = 0


class KnowledgeRevisionSummary(BaseModel):
    id: str
    note_id: str
    version: int
    title: str
    tags: list[str] = Field(default_factory=list)
    saved_by: str = ""
    saved_at: datetime
    char_count: int = 0


class KnowledgeRevisionDetail(KnowledgeRevisionSummary):
    folder: str = ""
    content: str = ""
    aliases: list[str] = Field(default_factory=list)
    extra_frontmatter: str = ""


class KnowledgeRevisionListRead(BaseModel):
    items: list[KnowledgeRevisionSummary] = Field(default_factory=list)
    total: int = 0


class KnowledgeSearchItem(BaseModel):
    note_id: str
    title: str
    folder: str = ""
    tags: list[str] = Field(default_factory=list)
    snippet: str = ""
    score: float
    # 法规库短语检索：title / tag / body；旧模糊检索不返回该字段（保持兼容）
    match_type: str | None = None


class KnowledgeSearchRead(BaseModel):
    query: str
    items: list[KnowledgeSearchItem] = Field(default_factory=list)
    total: int = 0


class KnowledgeCitationRead(BaseModel):
    index: int
    note_id: str
    note_title: str
    folder: str = ""
    heading: str = ""
    quote: str
    score: float
    chunk_index: int


class KnowledgeAskRead(BaseModel):
    question: str
    status: str = "answered"
    answer: str = ""
    engine: str = "extractive"
    model: str = ""
    prompt_version: str = RAG_PROMPT_VERSION
    citations: list[KnowledgeCitationRead] = Field(default_factory=list)
    retrieved_count: int = 0
    degraded_reason: str = ""
    # 本地知识库问答记录 id（云端 / 旧问答保持空串）
    record_id: str = ""


# ---------------------------------------------------------------------------
# 本地优先总知识库 / 分知识库（CR-400）
#
# 总知识库 = 账号目录；分知识库 = 账号目录下的子文件夹（登记在 knowledge_local_bases）。
# 笔记类型沿用上面的 KnowledgeNoteSummary / Detail / List / Import / Search / Ask。
# ---------------------------------------------------------------------------

LOCAL_STORAGE_MODE = "local-first"
DEFAULT_LOCAL_BASE_NAME = "默认知识库"
LOCAL_ASK_ENGINE = "local-extractive"
LOCAL_RAG_PROMPT_VERSION = "local-rag-v1"
LOCAL_ASK_DEGRADED_REASON = "本地知识库仅在本机检索，不调用云端模型"


class LocalBaseCreate(BaseModel):
    """新建分知识库：默认本地、不同步；`sync_enabled=true` 时同时建云端副本并镜像。"""

    name: str
    description: str | None = None
    sync_enabled: bool = False


class LocalBaseUpdate(BaseModel):
    """更新分知识库：显式传入的字段才生效；`sync_enabled` 切换同步开关。"""

    name: str | None = None
    description: str | None = None
    sync_enabled: bool | None = None


class LocalBaseRead(BaseModel):
    """分知识库（本地登记 + 实时统计）。"""

    id: str
    name: str
    description: str = ""
    dir_name: str
    sync_enabled: bool = False
    last_synced_at: datetime | None = None
    sync_error: str = ""
    note_count: int = 0
    char_count: int = 0
    created_at: datetime
    updated_at: datetime


class LocalBaseListRead(BaseModel):
    items: list[LocalBaseRead] = Field(default_factory=list)


class LocalWorkspaceRead(BaseModel):
    """`GET /workspace/bases`：总知识库（账号目录）+ 分知识库列表。"""

    items: list[LocalBaseRead] = Field(default_factory=list)
    root: str
    account_dir: str
    storage_mode: str = LOCAL_STORAGE_MODE
    # 已开启同步 / 仅本地的分知识库数量
    synced_count: int = 0
    local_count: int = 0
    default_base_name: str = DEFAULT_LOCAL_BASE_NAME


class WorkspaceMetaRead(BaseModel):
    """`GET /workspace/meta`：根路径、账号目录与上限（不暴露笔记内容）。"""

    root: str
    account_dir: str
    storage_mode: str = LOCAL_STORAGE_MODE
    default_base_name: str = DEFAULT_LOCAL_BASE_NAME
    # 配置中的原始 knowledge_root（相对路径按 cwd 解析为 root）
    root_configured: str = "knowledge"
    limits: dict[str, int] = Field(default_factory=dict)


class LocalPullRead(BaseModel):
    """`POST /workspace/bases/{id}/pull`：从云端副本恢复本地的计数摘要。"""

    base: LocalBaseRead
    # 云端有而本地缺 → 新建的笔记数
    created: int = 0
    # 云端与本地同名 → 覆盖本地文件的笔记数
    overwritten: int = 0
    # 本地独有（云端没有）→ 保留的笔记数
    kept_local: int = 0


# ---------------------------------------------------------------------------
# 本地知识库问答记录 / 引用快照对比（迁移 0098）
# ---------------------------------------------------------------------------


class KnowledgeQaCitationCurrentRead(BaseModel):
    """引用对应的当前笔记（同一 base 按 note_id 实时扫描）。"""

    available: bool
    note_title: str = ""
    folder: str = ""
    note_sha256: str = ""
    note_char_count: int = 0
    # 保存的 quote.strip() 是否仍在当前笔记正文中；quote 为空时为 None
    quote_present: bool | None = None
    message: str = ""


class KnowledgeQaCitationSnapshotRead(BaseModel):
    """问答时的引用快照 + 与当前笔记的逐项对比。"""

    index: int
    note_id: str
    note_title: str
    folder: str = ""
    heading: str = ""
    quote: str
    score: float = 0
    chunk_index: int = 0
    note_sha256: str = ""
    note_char_count: int = 0
    # same / changed / note_missing / base_missing
    status: Literal["same", "changed", "note_missing", "base_missing"] = "same"
    # 发生变化的字段名，固定顺序：content/title/folder/heading/quote
    changes: list[str] = Field(default_factory=list)
    current: KnowledgeQaCitationCurrentRead


class KnowledgeQaRecordSummaryRead(BaseModel):
    """问答记录摘要（列表用，不含回答与引用快照原文）。"""

    id: str
    base_id: str
    base_name: str = ""
    question: str = ""
    status: str = "answered"
    engine: str = ""
    model: str = ""
    prompt_version: str = ""
    degraded_reason: str = ""
    retrieved_count: int = 0
    top_k: int = 0
    citation_count: int = 0
    created_at: datetime


class KnowledgeQaRecordDetailRead(KnowledgeQaRecordSummaryRead):
    """问答记录详情（含回答与逐条引用快照对比）。"""

    answer: str = ""
    citations: list[KnowledgeQaCitationSnapshotRead] = Field(default_factory=list)
    changed_count: int = 0
    missing_count: int = 0
    # same / changed / no_citations
    comparison_status: Literal["same", "changed", "no_citations"] = "no_citations"
    comparison_message: str = ""


class KnowledgeQaRecordListRead(BaseModel):
    items: list[KnowledgeQaRecordSummaryRead] = Field(default_factory=list)
    total: int = 0
