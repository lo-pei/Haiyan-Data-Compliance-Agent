"""知识库领域服务：知识库 / 笔记 CRUD、版本快照与恢复、双链维护、分块、检索与问答检索。

隔离口径：所有查询与写入都同时限定 `tenant_id == user.tenant_id` 与
`user_id == user.id`；嵌套 note / revision 还必须属于路径上的 kb / note。
跨账号、跨租户与未知 ID 一律抛 `NotFoundError`（404），不泄露存在性。

SQLite 不保证外键级联：删除 kb / note 时在服务层显式删除 chunks / revisions / notes。
审计由路由层统一写入（`record_audit`）；服务层返回 (响应数据, 审计 detail)。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from idca.domains.knowledge.contracts import (
    MAX_BASES_PER_USER,
    MAX_KB_TOTAL_CHARS,
    MAX_NOTES_PER_KB,
    REVISION_HISTORY_LIMIT,
    BacklinkRead,
    KnowledgeBaseCreate,
    KnowledgeBaseListRead,
    KnowledgeBaseRead,
    KnowledgeBaseUpdate,
    KnowledgeImportRead,
    KnowledgeImportSkipped,
    KnowledgeNoteCreate,
    KnowledgeNoteDetail,
    KnowledgeNoteListRead,
    KnowledgeNoteSummary,
    KnowledgeNoteUpdate,
    KnowledgeRevisionDetail,
    KnowledgeRevisionListRead,
    KnowledgeRevisionSummary,
    KnowledgeSearchItem,
    KnowledgeSearchRead,
    NoteFields,
    WikiLinkRead,
    normalize_aliases,
    normalize_base_name,
    normalize_content,
    normalize_description,
    normalize_extra_frontmatter,
    normalize_folder,
    normalize_note_fields,
    normalize_note_updates,
    normalize_search_query,
    normalize_tags,
    normalize_title,
)
from idca.domains.knowledge.markdown import (
    ChunkHit,
    ChunkRecord,
    SearchNote,
    backlink_context_for,
    build_link_targets,
    chunk_markdown,
    make_excerpt,
    resolve_outgoing_links,
    retrieve_chunks,
    rewrite_wikilinks_with_count,
    search_notes,
)
from idca.platform.errors import (
    InvalidPayloadError,
    KnowledgeConflictError,
    NotFoundError,
)
from idca.platform.models import (
    KnowledgeBase,
    KnowledgeChunk,
    KnowledgeNote,
    KnowledgeNoteRevision,
    User,
    new_id,
)

# ---------------------------------------------------------------------------
# 通用辅助
# ---------------------------------------------------------------------------


def _now() -> datetime:
    return datetime.now(UTC)


def _as_utc(value: datetime | None) -> datetime | None:
    """SQLite 读回 DateTime(timezone=True) 会丢 tzinfo；统一按 UTC 处理。"""

    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


async def require_base(
    session: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    kb_id: str,
    for_update: bool = False,
) -> KnowledgeBase:
    stmt = select(KnowledgeBase).where(
        KnowledgeBase.id == kb_id,
        KnowledgeBase.tenant_id == tenant_id,
        KnowledgeBase.user_id == user_id,
    )
    if for_update:
        stmt = stmt.with_for_update()
    row = await session.scalar(stmt)
    if row is None:
        raise NotFoundError("知识库不存在")
    return row


async def require_note(
    session: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    kb_id: str,
    note_id: str,
    for_update: bool = False,
) -> KnowledgeNote:
    stmt = select(KnowledgeNote).where(
        KnowledgeNote.id == note_id,
        KnowledgeNote.kb_id == kb_id,
        KnowledgeNote.tenant_id == tenant_id,
        KnowledgeNote.user_id == user_id,
    )
    if for_update:
        stmt = stmt.with_for_update()
    row = await session.scalar(stmt)
    if row is None:
        raise NotFoundError("笔记不存在")
    return row


async def _load_notes(
    session: AsyncSession, *, tenant_id: str, user_id: str, kb_id: str
) -> list[KnowledgeNote]:
    rows = await session.scalars(
        select(KnowledgeNote)
        .where(
            KnowledgeNote.tenant_id == tenant_id,
            KnowledgeNote.user_id == user_id,
            KnowledgeNote.kb_id == kb_id,
        )
        .order_by(
            KnowledgeNote.folder.asc(),
            KnowledgeNote.title.asc(),
            KnowledgeNote.id.asc(),
        )
    )
    return list(rows)


async def _load_chunk_records(
    session: AsyncSession, *, tenant_id: str, user_id: str, kb_id: str
) -> list[ChunkRecord]:
    rows = await session.execute(
        select(
            KnowledgeChunk,
            KnowledgeNote.title,
            KnowledgeNote.folder,
            KnowledgeNote.tags,
        )
        .join(KnowledgeNote, KnowledgeNote.id == KnowledgeChunk.note_id)
        .where(
            KnowledgeChunk.tenant_id == tenant_id,
            KnowledgeChunk.user_id == user_id,
            KnowledgeChunk.kb_id == kb_id,
            KnowledgeNote.tenant_id == tenant_id,
            KnowledgeNote.user_id == user_id,
            KnowledgeNote.kb_id == kb_id,
        )
        .order_by(KnowledgeChunk.note_id.asc(), KnowledgeChunk.chunk_index.asc())
    )
    records: list[ChunkRecord] = []
    for chunk, title, folder, tags in rows:
        records.append(
            ChunkRecord(
                chunk_id=chunk.id,
                note_id=chunk.note_id,
                note_title=title or "",
                folder=folder or "",
                tags=list(tags or []),
                heading=chunk.heading or "",
                content=chunk.content or "",
                chunk_index=int(chunk.chunk_index or 0),
            )
        )
    return records


def _link_targets(notes: list[KnowledgeNote]) -> dict[str, tuple[str, str]]:
    """wikilink 解析表：全部标题 + 别名（标题优先，别名不覆盖任何标题；空别名跳过）。"""

    return build_link_targets(
        [(note.title, note.id, list(note.aliases or [])) for note in notes]
    )


def _summary(
    note: KnowledgeNote, link_targets: dict[str, tuple[str, str]]
) -> KnowledgeNoteSummary:
    content = note.content or ""
    links = [
        WikiLinkRead(title=item["title"], target_id=item["target_id"])
        for item in resolve_outgoing_links(content, link_targets)
    ]
    return KnowledgeNoteSummary(
        id=note.id,
        kb_id=note.kb_id,
        title=note.title,
        folder=note.folder or "",
        tags=list(note.tags or []),
        aliases=list(note.aliases or []),
        excerpt=make_excerpt(content),
        char_count=len(content),
        links=links,
        created_at=_as_utc(note.created_at),
        updated_at=_as_utc(note.updated_at),
        version=int(note.version or 1),
    )


def _detail(note: KnowledgeNote, all_notes: list[KnowledgeNote]) -> KnowledgeNoteDetail:
    link_targets = _link_targets(all_notes)
    summary = _summary(note, link_targets)
    # 反链：按解析表判断——链接目标（标题，或未被其它标题 / 先到别名遮蔽的别名）确实
    # 指向当前笔记才算；被遮蔽的别名归标题拥有者，不重复计入当前笔记。
    names = [key for key, (_title, target_id) in link_targets.items() if target_id == note.id]
    backlinks: list[BacklinkRead] = []
    others = sorted(
        (other for other in all_notes if other.id != note.id),
        key=lambda item: (item.title.casefold(), item.id),
    )
    for other in others:
        context = backlink_context_for(other.content or "", names)
        if context is None:
            continue
        backlinks.append(
            BacklinkRead(note_id=other.id, title=other.title, context=context)
        )
    return KnowledgeNoteDetail(
        **summary.model_dump(),
        content=note.content or "",
        extra_frontmatter=note.extra_frontmatter or "",
        backlinks=backlinks,
    )


async def _detail_for(
    session: AsyncSession, *, tenant_id: str, user_id: str, kb_id: str, note: KnowledgeNote
) -> KnowledgeNoteDetail:
    all_notes = await _load_notes(session, tenant_id=tenant_id, user_id=user_id, kb_id=kb_id)
    return _detail(note, all_notes)


def _ensure_title_free(
    notes: list[KnowledgeNote], title: str, *, exclude_id: str | None = None
) -> None:
    key = title.casefold()
    for note in notes:
        if exclude_id is not None and note.id == exclude_id:
            continue
        if note.title.casefold() == key:
            raise InvalidPayloadError("同库已存在同名笔记")


def _check_total_chars(notes: list[KnowledgeNote], *, exclude_id: str | None, content: str) -> None:
    total = sum(
        len(note.content or "") for note in notes if note.id != exclude_id
    )
    if total + len(content) > MAX_KB_TOTAL_CHARS:
        raise InvalidPayloadError(
            f"知识库总内容不能超过 {MAX_KB_TOTAL_CHARS} 字"
        )


async def _touch_base(
    session: AsyncSession, *, tenant_id: str, user_id: str, kb_id: str, now: datetime
) -> None:
    """刷新知识库 updated_at（笔记增删改 / 恢复后让最近活跃的库排在前面）。"""

    await session.execute(
        update(KnowledgeBase)
        .where(
            KnowledgeBase.id == kb_id,
            KnowledgeBase.tenant_id == tenant_id,
            KnowledgeBase.user_id == user_id,
        )
        .values(updated_at=now)
        .execution_options(synchronize_session=False)
    )


# ---------------------------------------------------------------------------
# 知识库
# ---------------------------------------------------------------------------


async def _stats_by_base(
    session: AsyncSession, *, tenant_id: str, user_id: str, kb_ids: list[str]
) -> dict[str, tuple[int, int]]:
    if not kb_ids:
        return {}
    rows = await session.execute(
        select(
            KnowledgeNote.kb_id,
            func.count(KnowledgeNote.id),
            func.coalesce(func.sum(func.char_length(KnowledgeNote.content)), 0),
        )
        .where(
            KnowledgeNote.tenant_id == tenant_id,
            KnowledgeNote.user_id == user_id,
            KnowledgeNote.kb_id.in_(kb_ids),
        )
        .group_by(KnowledgeNote.kb_id)
    )
    return {
        str(kb_id): (int(count or 0), int(chars or 0))
        for kb_id, count, chars in rows
    }


def _base_read(base: KnowledgeBase, note_count: int, char_count: int) -> KnowledgeBaseRead:
    return KnowledgeBaseRead(
        id=base.id,
        name=base.name,
        description=base.description or "",
        note_count=note_count,
        char_count=char_count,
        created_at=_as_utc(base.created_at),
        updated_at=_as_utc(base.updated_at),
    )


async def _base_read_for(
    session: AsyncSession, *, tenant_id: str, user_id: str, base: KnowledgeBase
) -> KnowledgeBaseRead:
    stats = await _stats_by_base(
        session, tenant_id=tenant_id, user_id=user_id, kb_ids=[base.id]
    )
    note_count, char_count = stats.get(base.id, (0, 0))
    return _base_read(base, note_count, char_count)


async def list_bases(session: AsyncSession, *, user: User) -> KnowledgeBaseListRead:
    tenant_id, user_id = user.tenant_id, user.id
    bases = list(
        await session.scalars(
            select(KnowledgeBase)
            .where(
                KnowledgeBase.tenant_id == tenant_id,
                KnowledgeBase.user_id == user_id,
            )
            .order_by(KnowledgeBase.updated_at.desc(), KnowledgeBase.id.desc())
        )
    )
    stats = await _stats_by_base(
        session, tenant_id=tenant_id, user_id=user_id, kb_ids=[base.id for base in bases]
    )
    items = [
        _base_read(base, *stats.get(base.id, (0, 0))) for base in bases
    ]
    return KnowledgeBaseListRead(items=items)


async def create_base(
    session: AsyncSession, *, user: User, payload: KnowledgeBaseCreate
) -> tuple[KnowledgeBaseRead, dict[str, Any]]:
    tenant_id, user_id = user.tenant_id, user.id
    name = normalize_base_name(payload.name)
    description = normalize_description(payload.description)
    count = await session.scalar(
        select(func.count())
        .select_from(KnowledgeBase)
        .where(
            KnowledgeBase.tenant_id == tenant_id,
            KnowledgeBase.user_id == user_id,
        )
    )
    if int(count or 0) >= MAX_BASES_PER_USER:
        raise InvalidPayloadError(f"知识库数量已达上限（{MAX_BASES_PER_USER} 个）")
    existing_names = list(
        await session.scalars(
            select(KnowledgeBase.name).where(
                KnowledgeBase.tenant_id == tenant_id,
                KnowledgeBase.user_id == user_id,
            )
        )
    )
    key = name.casefold()
    if any(str(item).casefold() == key for item in existing_names):
        raise InvalidPayloadError("已存在同名知识库")
    now = _now()
    base = KnowledgeBase(
        id=new_id(),
        tenant_id=tenant_id,
        user_id=user_id,
        name=name,
        description=description,
        created_at=now,
        updated_at=now,
    )
    session.add(base)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise InvalidPayloadError("已存在同名知识库") from None
    await session.refresh(base)
    detail = {
        "kb_id": base.id,
        "name_chars": len(base.name),
        "has_description": bool(base.description),
    }
    return _base_read(base, 0, 0), detail


async def update_base(
    session: AsyncSession, *, user: User, kb_id: str, payload: KnowledgeBaseUpdate
) -> tuple[KnowledgeBaseRead, dict[str, Any]]:
    tenant_id, user_id = user.tenant_id, user.id
    fields = payload.model_dump(exclude_unset=True)
    if not fields:
        raise InvalidPayloadError("至少提供一个要更新的字段")
    base = await require_base(
        session, tenant_id=tenant_id, user_id=user_id, kb_id=kb_id, for_update=True
    )
    updates: dict[str, Any] = {}
    if "name" in fields:
        if fields["name"] is None:
            raise InvalidPayloadError("知识库名称不能为空")
        updates["name"] = normalize_base_name(fields["name"])
    if "description" in fields:
        updates["description"] = normalize_description(fields["description"])
    if "name" in updates and updates["name"] != base.name:
        new_key = updates["name"].casefold()
        others = list(
            await session.scalars(
                select(KnowledgeBase.name).where(
                    KnowledgeBase.tenant_id == tenant_id,
                    KnowledgeBase.user_id == user_id,
                    KnowledgeBase.id != base.id,
                )
            )
        )
        if any(str(item).casefold() == new_key for item in others):
            raise InvalidPayloadError("已存在同名知识库")
    changed: list[str] = []
    for key, value in updates.items():
        if getattr(base, key) != value:
            changed.append(key)
        setattr(base, key, value)
    now = _now()
    base.updated_at = now
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise InvalidPayloadError("已存在同名知识库") from None
    await session.refresh(base)
    detail = {
        "kb_id": base.id,
        "fields": sorted(updates.keys()),
        "changed": sorted(changed),
        "name_changed": "name" in changed,
        "description_changed": "description" in changed,
        "name_chars": len(base.name),
    }
    return await _base_read_for(
        session, tenant_id=tenant_id, user_id=user_id, base=base
    ), detail


async def delete_base(
    session: AsyncSession, *, user: User, kb_id: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    tenant_id, user_id = user.tenant_id, user.id
    base = await require_base(
        session, tenant_id=tenant_id, user_id=user_id, kb_id=kb_id, for_update=True
    )
    note_count = int(
        await session.scalar(
            select(func.count())
            .select_from(KnowledgeNote)
            .where(
                KnowledgeNote.tenant_id == tenant_id,
                KnowledgeNote.user_id == user_id,
                KnowledgeNote.kb_id == kb_id,
            )
        )
        or 0
    )
    revision_count = int(
        await session.scalar(
            select(func.count())
            .select_from(KnowledgeNoteRevision)
            .where(
                KnowledgeNoteRevision.tenant_id == tenant_id,
                KnowledgeNoteRevision.user_id == user_id,
                KnowledgeNoteRevision.kb_id == kb_id,
            )
        )
        or 0
    )
    chunk_count = int(
        await session.scalar(
            select(func.count())
            .select_from(KnowledgeChunk)
            .where(
                KnowledgeChunk.tenant_id == tenant_id,
                KnowledgeChunk.user_id == user_id,
                KnowledgeChunk.kb_id == kb_id,
            )
        )
        or 0
    )
    # 显式级联（SQLite 不保证外键 ondelete CASCADE）：revisions / chunks → notes → base
    await session.execute(
        delete(KnowledgeNoteRevision).where(
            KnowledgeNoteRevision.tenant_id == tenant_id,
            KnowledgeNoteRevision.user_id == user_id,
            KnowledgeNoteRevision.kb_id == kb_id,
        )
    )
    await session.execute(
        delete(KnowledgeChunk).where(
            KnowledgeChunk.tenant_id == tenant_id,
            KnowledgeChunk.user_id == user_id,
            KnowledgeChunk.kb_id == kb_id,
        )
    )
    await session.execute(
        delete(KnowledgeNote).where(
            KnowledgeNote.tenant_id == tenant_id,
            KnowledgeNote.user_id == user_id,
            KnowledgeNote.kb_id == kb_id,
        )
    )
    await session.delete(base)
    await session.commit()
    detail = {
        "kb_id": kb_id,
        "notes_deleted": note_count,
        "revisions_deleted": revision_count,
        "chunks_deleted": chunk_count,
    }
    return {"deleted": True}, detail


# ---------------------------------------------------------------------------
# 笔记：读取
# ---------------------------------------------------------------------------


async def list_notes(
    session: AsyncSession,
    *,
    user: User,
    kb_id: str,
    folder: str | None = None,
    tag: str | None = None,
) -> KnowledgeNoteListRead:
    tenant_id, user_id = user.tenant_id, user.id
    await require_base(session, tenant_id=tenant_id, user_id=user_id, kb_id=kb_id)
    all_notes = await _load_notes(
        session, tenant_id=tenant_id, user_id=user_id, kb_id=kb_id
    )
    link_targets = _link_targets(all_notes)
    folder_filter: str | None = None
    if folder is not None:
        folder_filter = normalize_folder(folder)
    tag_filter: str | None = None
    if tag is not None:
        cleaned = tag.strip().lstrip("#").strip()
        tag_filter = cleaned.casefold() if cleaned else None
    selected: list[KnowledgeNote] = []
    for note in all_notes:
        if folder_filter is not None and (note.folder or "") != folder_filter:
            continue
        if tag_filter is not None:
            tags = [str(item).casefold() for item in (note.tags or [])]
            if tag_filter not in tags:
                continue
        selected.append(note)
    selected.sort(
        key=lambda note: (
            (note.folder or "").casefold(),
            note.title.casefold(),
            note.id,
        )
    )
    items = [_summary(note, link_targets) for note in selected]
    return KnowledgeNoteListRead(items=items, total=len(items))


async def get_note_detail(
    session: AsyncSession, *, user: User, kb_id: str, note_id: str
) -> KnowledgeNoteDetail:
    tenant_id, user_id = user.tenant_id, user.id
    await require_base(session, tenant_id=tenant_id, user_id=user_id, kb_id=kb_id)
    note = await require_note(
        session, tenant_id=tenant_id, user_id=user_id, kb_id=kb_id, note_id=note_id
    )
    return await _detail_for(
        session, tenant_id=tenant_id, user_id=user_id, kb_id=kb_id, note=note
    )


# ---------------------------------------------------------------------------
# 笔记：写入核心（创建 / 更新 / 改名改写 / 分块 / 历史快照）
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class _UpdateOutcome:
    title_changed: bool
    fields: list[str]
    links_rewritten: int
    links_updated_notes: int
    new_version: int


async def _replace_chunks(
    session: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    kb_id: str,
    note: KnowledgeNote,
    now: datetime,
) -> int:
    await session.execute(
        delete(KnowledgeChunk).where(
            KnowledgeChunk.note_id == note.id,
            KnowledgeChunk.tenant_id == tenant_id,
            KnowledgeChunk.user_id == user_id,
        )
    )
    pieces = chunk_markdown(note.content or "", note_title=note.title)
    for index, piece in enumerate(pieces):
        session.add(
            KnowledgeChunk(
                tenant_id=tenant_id,
                user_id=user_id,
                kb_id=kb_id,
                note_id=note.id,
                chunk_index=index,
                heading=piece.heading,
                content=piece.content,
                char_start=piece.char_start,
                char_end=piece.char_end,
                created_at=now,
            )
        )
    return len(pieces)


async def _snapshot_revision(
    session: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    kb_id: str,
    note: KnowledgeNote,
    saved_by: str,
    now: datetime,
) -> None:
    """把笔记当前状态写入 revisions；每篇仅保留最近 50 条（删最旧）。"""

    session.add(
        KnowledgeNoteRevision(
            tenant_id=tenant_id,
            user_id=user_id,
            kb_id=kb_id,
            note_id=note.id,
            title=note.title,
            folder=note.folder or "",
            content=note.content or "",
            tags=list(note.tags or []),
            aliases=list(note.aliases or []),
            extra_frontmatter=note.extra_frontmatter or "",
            version=int(note.version or 1),
            saved_by=(saved_by or "")[:255],
            saved_at=now,
        )
    )
    await session.flush()
    ids = list(
        await session.scalars(
            select(KnowledgeNoteRevision.id)
            .where(
                KnowledgeNoteRevision.note_id == note.id,
                KnowledgeNoteRevision.tenant_id == tenant_id,
                KnowledgeNoteRevision.user_id == user_id,
            )
            .order_by(
                KnowledgeNoteRevision.saved_at.desc(),
                KnowledgeNoteRevision.id.desc(),
            )
        )
    )
    if len(ids) > REVISION_HISTORY_LIMIT:
        stale = ids[REVISION_HISTORY_LIMIT:]
        await session.execute(
            delete(KnowledgeNoteRevision).where(KnowledgeNoteRevision.id.in_(stale))
        )


async def _rewrite_links_for_rename(
    session: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    kb_id: str,
    current: KnowledgeNote,
    old_title: str,
    new_title: str,
    now: datetime,
) -> tuple[int, int]:
    """标题改名后改写同库所有笔记（含当前笔记）中指向旧标题的 wikilink。

    被改写的其他笔记 version+1、updated_at 刷新并重建 chunks；当前笔记由调用方
    统一 version+1 与重建 chunks。返回 (被改写的其他笔记数, 改写链接总数)。
    """

    rows = list(
        await session.scalars(
            select(KnowledgeNote)
            .where(
                KnowledgeNote.tenant_id == tenant_id,
                KnowledgeNote.user_id == user_id,
                KnowledgeNote.kb_id == kb_id,
            )
            .order_by(KnowledgeNote.title.asc(), KnowledgeNote.id.asc())
        )
    )
    notes_updated = 0
    links_rewritten = 0
    for row in rows:
        rewritten, count = rewrite_wikilinks_with_count(
            row.content or "", old_title, new_title
        )
        if count == 0:
            continue
        links_rewritten += count
        if row.id == current.id:
            row.content = rewritten
            continue
        row.content = rewritten
        row.version = int(row.version or 1) + 1
        row.updated_at = now
        await _replace_chunks(
            session,
            tenant_id=tenant_id,
            user_id=user_id,
            kb_id=kb_id,
            note=row,
            now=now,
        )
        notes_updated += 1
    return notes_updated, links_rewritten


async def _apply_create(
    session: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    kb_id: str,
    data: NoteFields,
    now: datetime,
) -> KnowledgeNote:
    note = KnowledgeNote(
        id=new_id(),
        tenant_id=tenant_id,
        user_id=user_id,
        kb_id=kb_id,
        title=data.title,
        folder=data.folder,
        content=data.content,
        tags=list(data.tags),
        aliases=list(data.aliases),
        extra_frontmatter=data.extra_frontmatter,
        version=1,
        created_at=now,
        updated_at=now,
    )
    session.add(note)
    await session.flush()
    await _replace_chunks(
        session,
        tenant_id=tenant_id,
        user_id=user_id,
        kb_id=kb_id,
        note=note,
        now=now,
    )
    await _touch_base(
        session, tenant_id=tenant_id, user_id=user_id, kb_id=kb_id, now=now
    )
    return note


async def _apply_update(
    session: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    saved_by: str,
    kb_id: str,
    note: KnowledgeNote,
    updates: dict[str, Any],
    now: datetime,
) -> _UpdateOutcome:
    old_title = note.title
    new_title = updates.get("title", old_title)
    title_changed = "title" in updates and new_title != old_title
    await _snapshot_revision(
        session,
        tenant_id=tenant_id,
        user_id=user_id,
        kb_id=kb_id,
        note=note,
        saved_by=saved_by,
        now=now,
    )
    for key in ("title", "folder", "content", "tags", "aliases", "extra_frontmatter"):
        if key in updates:
            setattr(note, key, updates[key])
    note.version = int(note.version or 1) + 1
    note.updated_at = now
    links_updated_notes = 0
    links_rewritten = 0
    if title_changed:
        links_updated_notes, links_rewritten = await _rewrite_links_for_rename(
            session,
            tenant_id=tenant_id,
            user_id=user_id,
            kb_id=kb_id,
            current=note,
            old_title=old_title,
            new_title=new_title,
            now=now,
        )
    await _replace_chunks(
        session,
        tenant_id=tenant_id,
        user_id=user_id,
        kb_id=kb_id,
        note=note,
        now=now,
    )
    await _touch_base(
        session, tenant_id=tenant_id, user_id=user_id, kb_id=kb_id, now=now
    )
    await session.flush()
    return _UpdateOutcome(
        title_changed=title_changed,
        fields=sorted(updates.keys()),
        links_rewritten=links_rewritten,
        links_updated_notes=links_updated_notes,
        new_version=int(note.version),
    )


# ---------------------------------------------------------------------------
# 笔记：创建 / 更新 / 删除
# ---------------------------------------------------------------------------


async def create_note(
    session: AsyncSession, *, user: User, kb_id: str, payload: KnowledgeNoteCreate
) -> tuple[KnowledgeNoteDetail, dict[str, Any]]:
    tenant_id, user_id = user.tenant_id, user.id
    await require_base(session, tenant_id=tenant_id, user_id=user_id, kb_id=kb_id)
    data = normalize_note_fields(payload.model_dump())
    notes = await _load_notes(
        session, tenant_id=tenant_id, user_id=user_id, kb_id=kb_id
    )
    if len(notes) >= MAX_NOTES_PER_KB:
        raise InvalidPayloadError(f"知识库笔记数量已达上限（{MAX_NOTES_PER_KB} 篇）")
    _ensure_title_free(notes, data.title)
    _check_total_chars(notes, exclude_id=None, content=data.content)
    now = _now()
    note = await _apply_create(
        session, tenant_id=tenant_id, user_id=user_id, kb_id=kb_id, data=data, now=now
    )
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise InvalidPayloadError("同库已存在同名笔记") from None
    detail = await _detail_for(
        session, tenant_id=tenant_id, user_id=user_id, kb_id=kb_id, note=note
    )
    audit = {
        "kb_id": kb_id,
        "note_id": note.id,
        "title_chars": len(note.title),
        "folder_depth": len(note.folder.split("/")) if note.folder else 0,
        "content_chars": len(note.content or ""),
        "tags": len(note.tags or []),
        "aliases": len(note.aliases or []),
        "links": len(detail.links),
        "version": int(note.version or 1),
    }
    return detail, audit


async def update_note(
    session: AsyncSession,
    *,
    user: User,
    kb_id: str,
    note_id: str,
    payload: KnowledgeNoteUpdate,
) -> tuple[KnowledgeNoteDetail, dict[str, Any]]:
    tenant_id, user_id, email = user.tenant_id, user.id, user.email
    raw = payload.model_dump(exclude_unset=True)
    expected_version = raw.pop("expected_version", None)
    if not raw:
        raise InvalidPayloadError("至少提供一个要更新的字段")
    await require_base(
        session, tenant_id=tenant_id, user_id=user_id, kb_id=kb_id, for_update=True
    )
    note = await require_note(
        session,
        tenant_id=tenant_id,
        user_id=user_id,
        kb_id=kb_id,
        note_id=note_id,
        for_update=True,
    )
    if expected_version is not None and int(expected_version) != int(note.version or 1):
        raise KnowledgeConflictError()
    updates = normalize_note_updates(raw)
    if not updates:
        raise InvalidPayloadError("至少提供一个要更新的字段")
    notes = await _load_notes(
        session, tenant_id=tenant_id, user_id=user_id, kb_id=kb_id
    )
    if "title" in updates:
        _ensure_title_free(notes, updates["title"], exclude_id=note.id)
    if "content" in updates:
        _check_total_chars(notes, exclude_id=note.id, content=updates["content"])
    now = _now()
    outcome = await _apply_update(
        session,
        tenant_id=tenant_id,
        user_id=user_id,
        saved_by=email,
        kb_id=kb_id,
        note=note,
        updates=updates,
        now=now,
    )
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise InvalidPayloadError("同库已存在同名笔记") from None
    detail = await _detail_for(
        session, tenant_id=tenant_id, user_id=user_id, kb_id=kb_id, note=note
    )
    audit = {
        "kb_id": kb_id,
        "note_id": note_id,
        "fields": outcome.fields,
        "title_changed": outcome.title_changed,
        "content_changed": "content" in updates,
        "version": outcome.new_version,
        "tags": len(note.tags or []),
        "aliases": len(note.aliases or []),
        "links_updated_notes": outcome.links_updated_notes,
        "links_rewritten": outcome.links_rewritten,
    }
    return detail, audit


async def delete_note(
    session: AsyncSession, *, user: User, kb_id: str, note_id: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    tenant_id, user_id = user.tenant_id, user.id
    await require_base(
        session, tenant_id=tenant_id, user_id=user_id, kb_id=kb_id, for_update=True
    )
    note = await require_note(
        session,
        tenant_id=tenant_id,
        user_id=user_id,
        kb_id=kb_id,
        note_id=note_id,
        for_update=True,
    )
    revision_count = int(
        await session.scalar(
            select(func.count())
            .select_from(KnowledgeNoteRevision)
            .where(
                KnowledgeNoteRevision.note_id == note.id,
                KnowledgeNoteRevision.tenant_id == tenant_id,
                KnowledgeNoteRevision.user_id == user_id,
            )
        )
        or 0
    )
    chunk_count = int(
        await session.scalar(
            select(func.count())
            .select_from(KnowledgeChunk)
            .where(
                KnowledgeChunk.note_id == note.id,
                KnowledgeChunk.tenant_id == tenant_id,
                KnowledgeChunk.user_id == user_id,
            )
        )
        or 0
    )
    await session.execute(
        delete(KnowledgeChunk).where(
            KnowledgeChunk.note_id == note.id,
            KnowledgeChunk.tenant_id == tenant_id,
            KnowledgeChunk.user_id == user_id,
        )
    )
    await session.execute(
        delete(KnowledgeNoteRevision).where(
            KnowledgeNoteRevision.note_id == note.id,
            KnowledgeNoteRevision.tenant_id == tenant_id,
            KnowledgeNoteRevision.user_id == user_id,
        )
    )
    await session.delete(note)
    await _touch_base(
        session, tenant_id=tenant_id, user_id=user_id, kb_id=kb_id, now=_now()
    )
    await session.commit()
    audit = {
        "kb_id": kb_id,
        "note_id": note_id,
        "revisions_deleted": revision_count,
        "chunks_deleted": chunk_count,
    }
    return {"deleted": True}, audit


# ---------------------------------------------------------------------------
# 批量导入
# ---------------------------------------------------------------------------


async def import_notes(
    session: AsyncSession, *, user: User, kb_id: str, payload: Any
) -> tuple[KnowledgeImportRead, dict[str, Any]]:
    """批量导入 1–100 篇：逐条校验，非法 / 重名（含批内重复）记入 skipped。

    `overwrite=true` 时同标题（casefold）走更新逻辑（快照 / version+1 / 重建 chunks /
    改名改写链接）；逐条提交，单条失败不影响其它条目。`created` 含新建与覆盖成功
    的笔记摘要，故 `created_count + skipped_count == total`。
    """

    tenant_id, user_id, email = user.tenant_id, user.id, user.email
    await require_base(session, tenant_id=tenant_id, user_id=user_id, kb_id=kb_id)
    raw_notes = list(payload.notes)
    overwrite = bool(payload.overwrite)
    total = len(raw_notes)

    async def _state() -> tuple[list[KnowledgeNote], dict[str, KnowledgeNote], int, int]:
        rows = await _load_notes(
            session, tenant_id=tenant_id, user_id=user_id, kb_id=kb_id
        )
        return (
            rows,
            {row.title.casefold(): row for row in rows},
            sum(len(row.content or "") for row in rows),
            len(rows),
        )

    _, by_title, projected_total, note_count = await _state()
    seen_titles: set[str] = set()
    created_ids: list[str] = []
    skipped: list[KnowledgeImportSkipped] = []
    overwritten = 0

    def _skip(title: str, reason: str) -> None:
        skipped.append(KnowledgeImportSkipped(title=title, reason=reason))

    for item in raw_notes:
        if not isinstance(item, dict):
            _skip("", "笔记格式不合法")
            continue
        raw_title = item.get("title")
        display_title = raw_title[:120] if isinstance(raw_title, str) else ""
        try:
            data = normalize_note_fields(item)
        except InvalidPayloadError as exc:
            _skip(display_title, exc.message)
            continue
        key = data.title.casefold()
        if key in seen_titles:
            _skip(data.title, "批内存在同名笔记")
            continue
        seen_titles.add(key)
        existing = by_title.get(key)
        if existing is not None and not overwrite:
            _skip(data.title, "同库已存在同名笔记")
            continue
        if existing is not None:
            old_len = len(existing.content or "")
            if projected_total - old_len + len(data.content) > MAX_KB_TOTAL_CHARS:
                _skip(data.title, f"知识库总内容不能超过 {MAX_KB_TOTAL_CHARS} 字")
                continue
            updates = {
                "title": data.title,
                "folder": data.folder,
                "content": data.content,
                "tags": list(data.tags),
                "aliases": list(data.aliases),
                "extra_frontmatter": data.extra_frontmatter,
            }
            try:
                note = existing
                await _apply_update(
                    session,
                    tenant_id=tenant_id,
                    user_id=user_id,
                    saved_by=email,
                    kb_id=kb_id,
                    note=note,
                    updates=updates,
                    now=_now(),
                )
                await session.commit()
            except (InvalidPayloadError, IntegrityError) as exc:
                await session.rollback()
                _, by_title, projected_total, note_count = await _state()
                reason = (
                    exc.message
                    if isinstance(exc, InvalidPayloadError)
                    else "写入冲突，已跳过"
                )
                _skip(data.title, reason)
                continue
            overwritten += 1
            created_ids.append(existing.id)
            by_title[key] = existing
            projected_total = projected_total - old_len + len(data.content)
            continue
        if note_count >= MAX_NOTES_PER_KB:
            _skip(data.title, f"知识库笔记数量已达上限（{MAX_NOTES_PER_KB} 篇）")
            continue
        if projected_total + len(data.content) > MAX_KB_TOTAL_CHARS:
            _skip(data.title, f"知识库总内容不能超过 {MAX_KB_TOTAL_CHARS} 字")
            continue
        try:
            note = await _apply_create(
                session,
                tenant_id=tenant_id,
                user_id=user_id,
                kb_id=kb_id,
                data=data,
                now=_now(),
            )
            await session.commit()
        except (InvalidPayloadError, IntegrityError) as exc:
            await session.rollback()
            _, by_title, projected_total, note_count = await _state()
            reason = (
                exc.message if isinstance(exc, InvalidPayloadError) else "写入冲突，已跳过"
            )
            _skip(data.title, reason)
            continue
        created_ids.append(note.id)
        by_title[key] = note
        note_count += 1
        projected_total += len(data.content)

    final_notes = await _load_notes(
        session, tenant_id=tenant_id, user_id=user_id, kb_id=kb_id
    )
    link_targets = _link_targets(final_notes)
    by_id = {note.id: note for note in final_notes}
    created = [
        _summary(by_id[note_id], link_targets)
        for note_id in created_ids
        if note_id in by_id
    ]
    result = KnowledgeImportRead(
        created=created,
        skipped=skipped,
        total=total,
        created_count=len(created),
        skipped_count=len(skipped),
        overwritten_count=overwritten,
    )
    audit = {
        "kb_id": kb_id,
        "total": total,
        "created_count": len(created),
        "skipped_count": len(skipped),
        "overwritten_count": overwritten,
    }
    return result, audit


# ---------------------------------------------------------------------------
# 历史版本与恢复
# ---------------------------------------------------------------------------


async def _require_revision(
    session: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    kb_id: str,
    note_id: str,
    revision_id: str,
) -> KnowledgeNoteRevision:
    row = await session.scalar(
        select(KnowledgeNoteRevision).where(
            KnowledgeNoteRevision.id == revision_id,
            KnowledgeNoteRevision.note_id == note_id,
            KnowledgeNoteRevision.kb_id == kb_id,
            KnowledgeNoteRevision.tenant_id == tenant_id,
            KnowledgeNoteRevision.user_id == user_id,
        )
    )
    if row is None:
        raise NotFoundError("历史版本不存在")
    return row


def _revision_summary(row: KnowledgeNoteRevision) -> KnowledgeRevisionSummary:
    return KnowledgeRevisionSummary(
        id=row.id,
        note_id=row.note_id,
        version=int(row.version or 1),
        title=row.title or "",
        tags=list(row.tags or []),
        saved_by=row.saved_by or "",
        saved_at=_as_utc(row.saved_at),
        char_count=len(row.content or ""),
    )


async def list_revisions(
    session: AsyncSession,
    *,
    user: User,
    kb_id: str,
    note_id: str,
    limit: int = 20,
    offset: int = 0,
) -> KnowledgeRevisionListRead:
    tenant_id, user_id = user.tenant_id, user.id
    await require_base(session, tenant_id=tenant_id, user_id=user_id, kb_id=kb_id)
    await require_note(
        session, tenant_id=tenant_id, user_id=user_id, kb_id=kb_id, note_id=note_id
    )
    conditions = (
        KnowledgeNoteRevision.tenant_id == tenant_id,
        KnowledgeNoteRevision.user_id == user_id,
        KnowledgeNoteRevision.kb_id == kb_id,
        KnowledgeNoteRevision.note_id == note_id,
    )
    total = int(
        await session.scalar(
            select(func.count()).select_from(KnowledgeNoteRevision).where(*conditions)
        )
        or 0
    )
    rows = list(
        await session.scalars(
            select(KnowledgeNoteRevision)
            .where(*conditions)
            .order_by(
                KnowledgeNoteRevision.saved_at.desc(),
                KnowledgeNoteRevision.id.desc(),
            )
            .limit(limit)
            .offset(offset)
        )
    )
    return KnowledgeRevisionListRead(
        items=[_revision_summary(row) for row in rows], total=total
    )


async def get_revision(
    session: AsyncSession,
    *,
    user: User,
    kb_id: str,
    note_id: str,
    revision_id: str,
) -> KnowledgeRevisionDetail:
    tenant_id, user_id = user.tenant_id, user.id
    await require_base(session, tenant_id=tenant_id, user_id=user_id, kb_id=kb_id)
    await require_note(
        session, tenant_id=tenant_id, user_id=user_id, kb_id=kb_id, note_id=note_id
    )
    row = await _require_revision(
        session,
        tenant_id=tenant_id,
        user_id=user_id,
        kb_id=kb_id,
        note_id=note_id,
        revision_id=revision_id,
    )
    summary = _revision_summary(row)
    return KnowledgeRevisionDetail(
        **summary.model_dump(),
        folder=row.folder or "",
        content=row.content or "",
        aliases=list(row.aliases or []),
        extra_frontmatter=row.extra_frontmatter or "",
    )


async def restore_revision(
    session: AsyncSession,
    *,
    user: User,
    kb_id: str,
    note_id: str,
    revision_id: str,
) -> tuple[KnowledgeNoteDetail, dict[str, Any]]:
    """恢复历史版本：先快照当前状态，再覆盖为历史内容，version+1 并重建 chunks。

    若恢复的标题与当前标题不同：按改名逻辑校验唯一性（冲突 422）并改写同库
    其它笔记（含自身）中指向当前标题的 wikilink。
    """

    tenant_id, user_id, email = user.tenant_id, user.id, user.email
    await require_base(
        session, tenant_id=tenant_id, user_id=user_id, kb_id=kb_id, for_update=True
    )
    note = await require_note(
        session,
        tenant_id=tenant_id,
        user_id=user_id,
        kb_id=kb_id,
        note_id=note_id,
        for_update=True,
    )
    revision = await _require_revision(
        session,
        tenant_id=tenant_id,
        user_id=user_id,
        kb_id=kb_id,
        note_id=note_id,
        revision_id=revision_id,
    )
    # 先复制历史值：快照裁剪可能删掉最旧的那条 revision，不能依赖已过期的 ORM 对象
    restored_version = int(revision.version or 1)
    restored_id = revision.id
    restored_title_raw = revision.title or ""
    restored_folder_raw = revision.folder or ""
    restored_content_raw = revision.content or ""
    restored_tags_raw = list(revision.tags or [])
    restored_aliases_raw = list(revision.aliases or [])
    restored_extra_raw = revision.extra_frontmatter or ""

    updates = {
        "title": normalize_title(restored_title_raw),
        "folder": normalize_folder(restored_folder_raw),
        "content": normalize_content(restored_content_raw),
        "tags": normalize_tags(restored_tags_raw),
        "aliases": normalize_aliases(restored_aliases_raw),
        "extra_frontmatter": normalize_extra_frontmatter(restored_extra_raw),
    }
    notes = await _load_notes(
        session, tenant_id=tenant_id, user_id=user_id, kb_id=kb_id
    )
    title_changed = updates["title"] != note.title
    if title_changed:
        _ensure_title_free(notes, updates["title"], exclude_id=note.id)
    _check_total_chars(notes, exclude_id=note.id, content=updates["content"])
    now = _now()
    outcome = await _apply_update(
        session,
        tenant_id=tenant_id,
        user_id=user_id,
        saved_by=email,
        kb_id=kb_id,
        note=note,
        updates=updates,
        now=now,
    )
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise InvalidPayloadError("恢复失败：同库已存在同名标题的笔记") from None
    detail = await _detail_for(
        session, tenant_id=tenant_id, user_id=user_id, kb_id=kb_id, note=note
    )
    audit = {
        "kb_id": kb_id,
        "note_id": note_id,
        "revision_id": restored_id,
        "restored_from_version": restored_version,
        "version": outcome.new_version,
        "title_changed": outcome.title_changed,
        "links_updated_notes": outcome.links_updated_notes,
        "links_rewritten": outcome.links_rewritten,
    }
    return detail, audit


# ---------------------------------------------------------------------------
# 检索与问答召回
# ---------------------------------------------------------------------------


async def retrieve_kb_hits(
    session: AsyncSession,
    *,
    user: User,
    kb_id: str,
    question: str,
    top_k: int = 5,
) -> list[ChunkHit]:
    """问答召回：限定知识库归属后，对全部 chunks 做 IDF 加权检索取 top_k。"""

    tenant_id, user_id = user.tenant_id, user.id
    await require_base(session, tenant_id=tenant_id, user_id=user_id, kb_id=kb_id)
    records = await _load_chunk_records(
        session, tenant_id=tenant_id, user_id=user_id, kb_id=kb_id
    )
    return retrieve_chunks(records, question, limit=top_k)


async def search_kb_notes(
    session: AsyncSession, *, user: User, kb_id: str, query: str, limit: int = 12
) -> KnowledgeSearchRead:
    """关键词检索：按笔记聚合（标题 / 标签 / heading / 正文均参与），返回命中总数与当前页。"""

    tenant_id, user_id = user.tenant_id, user.id
    await require_base(session, tenant_id=tenant_id, user_id=user_id, kb_id=kb_id)
    cleaned = normalize_search_query(query)
    notes = await _load_notes(
        session, tenant_id=tenant_id, user_id=user_id, kb_id=kb_id
    )
    records = await _load_chunk_records(
        session, tenant_id=tenant_id, user_id=user_id, kb_id=kb_id
    )
    by_note: dict[str, list[ChunkRecord]] = {}
    for record in records:
        by_note.setdefault(record.note_id, []).append(record)
    searchable = [
        SearchNote(
            note_id=note.id,
            title=note.title,
            folder=note.folder or "",
            tags=list(note.tags or []),
            content=note.content or "",
            chunks=by_note.get(note.id, []),
        )
        for note in notes
    ]
    hits = search_notes(searchable, cleaned)
    total = len(hits)
    items = [
        KnowledgeSearchItem(
            note_id=hit.note_id,
            title=hit.title,
            folder=hit.folder,
            tags=list(hit.tags),
            snippet=hit.snippet,
            score=hit.score,
        )
        for hit in hits[: max(0, limit)]
    ]
    return KnowledgeSearchRead(query=cleaned, items=items, total=total)
