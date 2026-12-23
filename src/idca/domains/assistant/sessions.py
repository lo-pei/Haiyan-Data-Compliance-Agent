"""对话助手服务端会话 / 运行 / 事件持久化（CR-369）。

- 会话（assistant_sessions）按 tenant_id + user_id 归属，支持列表 / 恢复 /
  分叉 / 删除；不再依赖浏览器 localStorage。
- 每次运行（assistant_runs）保存用户输入、最终回复、过程 trace 与元数据；
  运行期间发送的 SSE 事件另存 assistant_run_events 供回放与审计。
- 会话维度留存由 scripts/purge_assistant_sessions.py 按 updated_at 清理。
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from idca.domains.assistant.contracts import (
    MAX_HISTORY_MESSAGES,
    MAX_MESSAGE_CHARS,
    MAX_TOTAL_CHARS,
    AssistantMessageIn,
)
from idca.domains.assistant.conversation_titles import looks_generic_conversation_title
from idca.domains.assistant.project_folders import is_legacy_answer_artifact
from idca.platform.errors import NotFoundError
from idca.platform.models import (
    AssistantRun,
    AssistantRunEvent,
    AssistantSession,
)


def new_session_id() -> str:
    return f"asst_{uuid.uuid4().hex[:16]}"


def new_run_id() -> str:
    return f"run_{uuid.uuid4().hex[:16]}"


def _now() -> datetime:
    return datetime.now(UTC)


def _as_utc(value: datetime | None) -> datetime | None:
    """SQLite 读回 DateTime(timezone=True) 会丢 tzinfo；统一按 UTC 处理。"""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


async def get_session_for_user(
    session: AsyncSession, tenant_id: str, user_id: str, session_id: str
) -> AssistantSession | None:
    return await session.scalar(
        select(AssistantSession).where(
            AssistantSession.id == session_id,
            AssistantSession.tenant_id == tenant_id,
            AssistantSession.user_id == user_id,
        )
    )


async def require_session(
    session: AsyncSession, tenant_id: str, user_id: str, session_id: str
) -> AssistantSession:
    row = await get_session_for_user(session, tenant_id, user_id, session_id)
    if row is None:
        raise NotFoundError("会话不存在")
    return row


async def get_or_create_session(
    session: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    session_id: str | None,
    project: str = "",
) -> AssistantSession:
    """按 id 取自己的会话；不存在则创建（客户端可用自定义 id，仍强制归属）。"""
    if session_id:
        existing = await session.scalar(
            select(AssistantSession).where(AssistantSession.id == session_id)
        )
        if existing is not None:
            if existing.tenant_id != tenant_id or existing.user_id != user_id:
                # 不暴露「存在但不属于你」：统一按不存在处理
                raise NotFoundError("会话不存在")
            if project and not existing.project:
                existing.project = project[:120]
            return existing
    row = AssistantSession(
        id=session_id or new_session_id(),
        tenant_id=tenant_id,
        user_id=user_id,
        title="",
        project=project[:120],
        created_at=_now(),
        updated_at=_now(),
    )
    session.add(row)
    try:
        await session.commit()
    except IntegrityError:
        # 并发用同一个新 session_id 建档：另一方已插入，回读并校验归属。
        await session.rollback()
        existing = await session.scalar(
            select(AssistantSession).where(AssistantSession.id == row.id)
        )
        if (
            existing is None
            or existing.tenant_id != tenant_id
            or existing.user_id != user_id
        ):
            raise NotFoundError("会话不存在") from None
        return existing
    await session.refresh(row)
    return row


def derive_title(text: str) -> str:
    first_line = (text or "").strip().splitlines()[0] if (text or "").strip() else ""
    return first_line[:40] or "未命名对话"


async def update_generated_session_title(
    session: AsyncSession,
    *,
    session_id: str,
    tenant_id: str,
    user_id: str,
    title: str,
    fallback_title: str,
    allow_refresh: bool = False,
) -> bool:
    """用模型概括的标题替换自动推导/模板标题；已有具体标题时通常保留。"""
    clean = (title or "").strip()
    if not clean or clean == fallback_title:
        return False
    row = await session.scalar(
        select(AssistantSession).where(
            AssistantSession.id == session_id,
            AssistantSession.tenant_id == tenant_id,
            AssistantSession.user_id == user_id,
        )
    )
    if row is None:
        return False
    current = (row.title or "").strip()
    if (
        current
        and current != fallback_title
        and not allow_refresh
        and not looks_generic_conversation_title(current)
    ):
        return False
    row.title = clean[:120]
    row.updated_at = _now()
    await session.commit()
    return True


async def attach_run_artifacts(
    session: AsyncSession,
    *,
    run_id: str,
    tenant_id: str,
    artifacts: list[dict[str, Any]],
) -> None:
    """把本次产出文件元数据补写进 run.reply，刷新会话后仍可展示。"""
    if not artifacts:
        return
    row = await session.scalar(
        select(AssistantRun).where(
            AssistantRun.id == run_id,
            AssistantRun.tenant_id == tenant_id,
        )
    )
    if row is None:
        return
    reply = dict(row.reply) if isinstance(row.reply, dict) else {}
    reply["artifacts"] = artifacts
    row.reply = reply
    await session.commit()


async def create_run(
    session: AsyncSession,
    *,
    session_id: str,
    tenant_id: str,
    user_id: str,
    user_text: str,
    permission_profile: str,
    run_id: str | None = None,
) -> AssistantRun:
    """先落一条 running 运行（在 SSE 开始前），流结束再补全。"""
    session_row = await get_session_for_user(session, tenant_id, user_id, session_id)
    if session_row is None:
        raise NotFoundError("会话不存在")
    run = AssistantRun(
        id=run_id or new_run_id(),
        session_id=session_id,
        tenant_id=tenant_id,
        user_id=user_id,
        status="running",
        permission_profile=permission_profile,
        user_text=user_text,
        trace=[],
        # SQLite 的 CURRENT_TIMESTAMP 只到秒；同一会话连续两条运行会并列导致
        # 历史顺序按随机 id 排错，这里显式写带微秒的时间。
        created_at=_now(),
    )
    session.add(run)
    if not session_row.title:
        session_row.title = derive_title(user_text)
    session_row.updated_at = _now()
    await session.commit()
    await session.refresh(run)
    return run


async def acquire_session_lock(
    session: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    session_id: str,
    run_id: str,
    lease_seconds: int | None = None,
) -> bool:
    """条件 UPDATE 抢占会话运行锁（CR-371）；已过期租约可被新运行接管。

    返回 True 表示拿到锁。并发两个请求只有一个 rowcount=1；未拿到锁的请求
    由调用方转 409（``AssistantRunConflictError``）。
    """
    from idca.platform.config import get_settings

    if lease_seconds is None:
        lease_seconds = int(get_settings().assistant_run_lease_seconds)
    now = _now()
    expires = now + timedelta(seconds=max(1, lease_seconds))
    result = await session.execute(
        update(AssistantSession)
        .where(
            AssistantSession.id == session_id,
            AssistantSession.tenant_id == tenant_id,
            AssistantSession.user_id == user_id,
            or_(
                AssistantSession.active_run_id.is_(None),
                AssistantSession.active_run_expires_at.is_(None),
                AssistantSession.active_run_expires_at < now,
            ),
        )
        .values(active_run_id=run_id, active_run_expires_at=expires)
        # SQLite 读回的是 naive datetime，让 SQLAlchemy 的 in-memory 评估器
        # 跳过（否则比较 aware 参数与 naive 值会抛 TypeError）。
        .execution_options(synchronize_session=False)
    )
    await session.commit()
    return int(getattr(result, "rowcount", 0) or 0) == 1


async def renew_session_lock(
    session: AsyncSession,
    *,
    session_id: str,
    run_id: str,
    lease_seconds: int | None = None,
) -> bool:
    """续租：只续自己持有的锁（运行中周期调用，避免长任务被误判过期）。"""
    from idca.platform.config import get_settings

    if lease_seconds is None:
        lease_seconds = int(get_settings().assistant_run_lease_seconds)
    result = await session.execute(
        update(AssistantSession)
        .where(
            AssistantSession.id == session_id,
            AssistantSession.active_run_id == run_id,
        )
        .values(active_run_expires_at=_now() + timedelta(seconds=max(1, lease_seconds)))
        .execution_options(synchronize_session=False)
    )
    await session.commit()
    return int(getattr(result, "rowcount", 0) or 0) == 1


async def release_session_lock(
    session: AsyncSession, *, session_id: str, run_id: str
) -> None:
    """仅释放自己持有的锁（避免误清新运行的锁）。"""
    await session.execute(
        update(AssistantSession)
        .where(
            AssistantSession.id == session_id,
            AssistantSession.active_run_id == run_id,
        )
        .values(active_run_id=None, active_run_expires_at=None)
        .execution_options(synchronize_session=False)
    )
    await session.commit()


async def finalize_run(
    session: AsyncSession,
    *,
    run_id: str,
    tenant_id: str,
    status: str,
    engine: str = "",
    model: str = "",
    intent: str = "",
    num_turns: int = 0,
    duration_ms: int = 0,
    reply: dict[str, Any] | None = None,
    trace: list[dict[str, Any]] | None = None,
    error_message: str = "",
    usage: dict[str, Any] | None = None,
) -> None:
    run = await session.scalar(
        select(AssistantRun).where(
            AssistantRun.id == run_id, AssistantRun.tenant_id == tenant_id
        )
    )
    if run is None:
        return
    run.status = status
    run.engine = engine
    run.model = model[:120]
    run.intent = intent[:50]
    run.num_turns = int(num_turns or 0)
    run.duration_ms = int(duration_ms or 0)
    run.reply = reply
    run.trace = list(trace or [])
    run.error_message = (error_message or "")[:255]
    run.usage = usage
    run.completed_at = _now()
    session_row = await session.scalar(
        select(AssistantSession).where(AssistantSession.id == run.session_id)
    )
    if session_row is not None:
        session_row.updated_at = _now()
        if session_row.active_run_id == run_id:
            session_row.active_run_id = None
            session_row.active_run_expires_at = None
    await session.commit()


async def recover_stale_assistant_runs(
    session: AsyncSession, *, now: datetime | None = None
) -> int:
    """启动时回收过期租约 / 遗留 running 运行（CR-371）。

    只处理租约已过期（或没有租约的旧数据）的运行；仍持有有效租约的运行不动，
    避免多副本同时启动时误杀其它副本上正在进行的请求。
    """
    from idca.platform.config import get_settings

    now = now or _now()
    lease = int(get_settings().assistant_run_lease_seconds)
    stale_cutoff = now - timedelta(seconds=lease)
    recovered: set[str] = set()
    sessions = list(
        await session.scalars(
            select(AssistantSession).where(AssistantSession.active_run_id.is_not(None))
        )
    )
    for row in sessions:
        expires = _as_utc(row.active_run_expires_at)
        if expires is not None and expires >= now:
            continue
        if row.active_run_id:
            run = await session.get(AssistantRun, row.active_run_id)
            if run is not None and run.status == "running":
                run.status = "failed"
                run.error_message = "运行已中断（服务重启或超时），请重新发送。"
                run.completed_at = now
                recovered.add(run.id)
        row.active_run_id = None
        row.active_run_expires_at = None
    orphan_rows = list(
        await session.scalars(
            select(AssistantRun).where(
                AssistantRun.status == "running",
                AssistantRun.created_at < stale_cutoff,
            )
        )
    )
    for run in orphan_rows:
        if run.id in recovered:
            continue
        session_row = await session.get(AssistantSession, run.session_id)
        if session_row is not None and session_row.active_run_id == run.id:
            continue
        run.status = "failed"
        run.error_message = "运行已中断（服务重启或超时），请重新发送。"
        run.completed_at = now
        recovered.add(run.id)
    await session.commit()
    return len(recovered)


async def add_run_events(
    session: AsyncSession,
    *,
    run_id: str,
    tenant_id: str,
    events: list[tuple[int, dict[str, Any]]],
) -> None:
    if not events:
        return
    session.add_all(
        [
            AssistantRunEvent(
                run_id=run_id,
                tenant_id=tenant_id,
                seq=seq,
                type=str(payload.get("type") or "")[:30],
                payload=payload,
            )
            for seq, payload in events
        ]
    )
    await session.commit()


async def list_sessions(
    session: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    conditions = (
        AssistantSession.tenant_id == tenant_id,
        AssistantSession.user_id == user_id,
    )
    total = await session.scalar(
        select(func.count()).select_from(AssistantSession).where(*conditions)
    )
    rows = list(
        await session.scalars(
            select(AssistantSession)
            .where(*conditions)
            .order_by(
                AssistantSession.updated_at.desc(),
                AssistantSession.created_at.desc(),
                AssistantSession.id.desc(),
            )
            .limit(limit)
            .offset(offset)
        )
    )
    counts: dict[str, int] = {}
    if rows:
        count_rows = await session.execute(
            select(AssistantRun.session_id, func.count())
            .where(
                AssistantRun.session_id.in_([row.id for row in rows]),
                AssistantRun.compacted.is_(False),
            )
            .group_by(AssistantRun.session_id)
        )
        counts = {str(session_id): int(count) for session_id, count in count_rows}
    items = [
        {
            "id": row.id,
            "title": row.title or "未命名对话",
            "project": row.project,
            "forked_from_id": row.forked_from_id,
            "message_count": counts.get(row.id, 0),
            "created_at": _as_utc(row.created_at),
            "updated_at": _as_utc(row.updated_at),
        }
        for row in rows
    ]
    return items, int(total or 0)


async def runs_for_session(
    session: AsyncSession, session_id: str
) -> list[AssistantRun]:
    return list(
        await session.scalars(
            select(AssistantRun)
            .where(AssistantRun.session_id == session_id)
            .order_by(AssistantRun.created_at.asc(), AssistantRun.id.asc())
        )
    )


def run_to_messages(run: AssistantRun, index: int) -> list[dict[str, Any]]:
    """把一条运行还原成前端 Message[] 的两条消息（user + assistant）。"""
    user_id = index * 2 + 1
    assistant_id = index * 2 + 2
    messages: list[dict[str, Any]] = [
        {"id": user_id, "role": "user", "text": run.user_text}
    ]
    reply = run.reply if isinstance(run.reply, dict) else None
    assistant: dict[str, Any] = {
        "id": assistant_id,
        "role": "assistant",
        "text": "",
        "trace": run.trace or [],
    }
    if reply is not None:
        artifacts = reply.get("artifacts")
        if isinstance(artifacts, list):
            visible = [
                item
                for item in artifacts
                if isinstance(item, dict) and not is_legacy_answer_artifact(item)
            ]
            if visible:
                assistant["artifacts"] = visible
                assistant["reply"] = {**reply, "artifacts": visible}
            else:
                assistant["reply"] = {
                    key: value for key, value in reply.items() if key != "artifacts"
                }
        else:
            assistant["reply"] = reply
    if isinstance(run.usage, dict):
        assistant["usage"] = run.usage
    assistant["durationMs"] = int(run.duration_ms or 0)
    created_at = run.completed_at or run.created_at
    if isinstance(created_at, datetime):
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=UTC)
        assistant["createdAt"] = created_at.isoformat()
    if run.status == "cancelled":
        assistant["error"] = "本次运行已取消。"
    elif run.error_message:
        assistant["error"] = run.error_message
    elif run.status == "running":
        assistant["error"] = "上次运行未完成，请重新发送。"
    messages.append(assistant)
    return messages


async def session_detail(
    session: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    session_id: str,
) -> dict[str, Any]:
    row = await require_session(session, tenant_id, user_id, session_id)
    runs = await runs_for_session(session, row.id)
    messages: list[dict[str, Any]] = []
    if row.history_summary:
        messages.append(
            {
                "id": 0,
                "role": "assistant",
                "text": "",
                "reply": {
                    "title": "上下文已压缩",
                    "body": row.history_summary,
                    "actions": [],
                },
            }
        )
    visible_runs = [run for run in runs if not run.compacted]
    for index, run in enumerate(visible_runs):
        messages.extend(run_to_messages(run, index))
    return {
        "id": row.id,
        "title": row.title or "未命名对话",
        "project": row.project,
        "forked_from_id": row.forked_from_id,
        "created_at": _as_utc(row.created_at),
        "updated_at": _as_utc(row.updated_at),
        "history_summary": row.history_summary or "",
        "messages": messages,
    }


async def fork_session(
    session: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    source: AssistantSession,
    title: str | None = None,
) -> AssistantSession:
    """复制会话历史（含 trace/reply，不含原始事件流），生成独立的新会话。"""
    now = _now()
    row = AssistantSession(
        id=new_session_id(),
        tenant_id=tenant_id,
        user_id=user_id,
        title=(title or f"{source.title or '未命名对话'} · 副本")[:120],
        project=source.project,
        forked_from_id=source.id,
        history_summary=source.history_summary,
        created_at=now,
        updated_at=now,
    )
    session.add(row)
    runs = await runs_for_session(session, source.id)
    for index, source_run in enumerate(runs):
        session.add(
            AssistantRun(
                id=new_run_id(),
                session_id=row.id,
                tenant_id=tenant_id,
                user_id=user_id,
                status=source_run.status,
                engine=source_run.engine,
                model=source_run.model,
                permission_profile=source_run.permission_profile,
                intent=source_run.intent,
                num_turns=source_run.num_turns,
                duration_ms=source_run.duration_ms,
                user_text=source_run.user_text,
                reply=source_run.reply,
                trace=list(source_run.trace or []),
                error_message=source_run.error_message,
                usage=source_run.usage,
                compacted=source_run.compacted,
                created_at=now + timedelta(microseconds=index),
                completed_at=source_run.completed_at,
            )
        )
    await session.commit()
    await session.refresh(row)
    return row


async def delete_session(
    session: AsyncSession, *, tenant_id: str, user_id: str, session_id: str
) -> bool:
    row = await get_session_for_user(session, tenant_id, user_id, session_id)
    if row is None:
        return False
    run_ids = select(AssistantRun.id).where(AssistantRun.session_id == session_id)
    await session.execute(
        delete(AssistantRunEvent).where(AssistantRunEvent.run_id.in_(run_ids))
    )
    await session.execute(
        delete(AssistantRun).where(AssistantRun.session_id == session_id)
    )
    await session.delete(row)
    await session.commit()
    return True


async def get_run(
    session: AsyncSession, *, tenant_id: str, user_id: str, run_id: str
) -> AssistantRun | None:
    return await session.scalar(
        select(AssistantRun).where(
            AssistantRun.id == run_id,
            AssistantRun.tenant_id == tenant_id,
            AssistantRun.user_id == user_id,
        )
    )


async def run_events(
    session: AsyncSession, *, run_id: str, tenant_id: str
) -> list[AssistantRunEvent]:
    return list(
        await session.scalars(
            select(AssistantRunEvent)
            .where(
                AssistantRunEvent.run_id == run_id,
                AssistantRunEvent.tenant_id == tenant_id,
            )
            .order_by(AssistantRunEvent.seq.asc())
        )
    )


async def load_history_messages(
    session: AsyncSession,
    *,
    session_id: str,
    new_text: str,
    max_messages: int = MAX_HISTORY_MESSAGES,
    max_total_chars: int = MAX_TOTAL_CHARS,
) -> list[AssistantMessageIn]:
    """用已持久化会话组装 LLM 历史：按最近优先截断条数与总字数。"""
    turns: list[AssistantMessageIn] = []
    session_row = await session.get(AssistantSession, session_id)
    summary = (session_row.history_summary or "").strip() if session_row else ""
    if summary:
        turns.append(
            AssistantMessageIn(
                role="assistant",
                text=("此前对话的压缩摘要（仅作背景）：\n" + summary)[
                    :MAX_MESSAGE_CHARS
                ],
            )
        )
    runs = await runs_for_session(session, session_id)
    for run in runs:
        if run.compacted:
            continue
        user_text = (run.user_text or "").strip()
        if not user_text:
            continue
        turns.append(
            AssistantMessageIn(role="user", text=user_text[:MAX_MESSAGE_CHARS])
        )
        reply = run.reply if isinstance(run.reply, dict) else None
        answer = str(reply.get("body") or "").strip() if reply else ""
        if answer:
            turns.append(
                AssistantMessageIn(role="assistant", text=answer[:MAX_MESSAGE_CHARS])
            )
    budget = max(0, max_total_chars - len(new_text))
    picked: list[AssistantMessageIn] = []
    used = 0
    for item in reversed(turns):
        if len(picked) >= max_messages - 1:
            break
        room = budget - used
        if room <= 0:
            break
        text = item.text[:room]
        picked.append(AssistantMessageIn(role=item.role, text=text))
        used += len(text)
    picked.reverse()
    picked.append(AssistantMessageIn(role="user", text=new_text))
    return picked


def _tenant_ids_of_expired(
    rows: list[AssistantSession], run_counts: dict[str, int]
) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        counts[row.tenant_id] = counts.get(row.tenant_id, 0) + run_counts.get(row.id, 0)
    return counts


async def purge_sessions(
    session: AsyncSession, *, days: int, dry_run: bool = False, now: datetime | None = None
) -> dict[str, Any]:
    """按 updated_at 清理过期会话及其运行、事件；按租户写审计。"""
    from idca.platform.audit import AuditContext, record_audit

    if days <= 0:
        raise ValueError("--days 必须大于 0")
    cutoff = (now or _now()) - timedelta(days=days)
    rows = list(
        await session.scalars(
            select(AssistantSession).where(AssistantSession.updated_at < cutoff)
        )
    )
    session_ids = [row.id for row in rows]
    runs = 0
    events = 0
    if session_ids:
        runs = int(
            await session.scalar(
                select(func.count())
                .select_from(AssistantRun)
                .where(AssistantRun.session_id.in_(session_ids))
            )
            or 0
        )
        events = int(
            await session.scalar(
                select(func.count())
                .select_from(AssistantRunEvent)
                .where(
                    AssistantRunEvent.run_id.in_(
                        select(AssistantRun.id).where(
                            AssistantRun.session_id.in_(session_ids)
                        )
                    )
                )
            )
            or 0
        )
    per_tenant: dict[str, dict[str, int]] = {}
    for row in rows:
        bucket = per_tenant.setdefault(
            row.tenant_id, {"sessions": 0, "runs": 0, "events": 0}
        )
        bucket["sessions"] += 1
    if not dry_run and session_ids:
        run_counts: dict[str, int] = {}
        run_rows = await session.execute(
            select(AssistantRun.session_id, func.count())
            .where(AssistantRun.session_id.in_(session_ids))
            .group_by(AssistantRun.session_id)
        )
        for sid, count in run_rows:
            run_counts[str(sid)] = int(count)
        for row in rows:
            per_tenant[row.tenant_id]["runs"] += run_counts.get(row.id, 0)
        event_rows = await session.execute(
            select(AssistantRun.tenant_id, func.count())
            .select_from(AssistantRunEvent)
            .join(AssistantRun, AssistantRun.id == AssistantRunEvent.run_id)
            .where(AssistantRun.session_id.in_(session_ids))
            .group_by(AssistantRun.tenant_id)
        )
        for tenant_id, count in event_rows:
            bucket = per_tenant.get(str(tenant_id))
            if bucket is not None:
                bucket["events"] += int(count)
        await session.execute(
            delete(AssistantRunEvent).where(
                AssistantRunEvent.run_id.in_(
                    select(AssistantRun.id).where(
                        AssistantRun.session_id.in_(session_ids)
                    )
                )
            )
        )
        await session.execute(
            delete(AssistantRun).where(AssistantRun.session_id.in_(session_ids))
        )
        await session.execute(
            delete(AssistantSession).where(AssistantSession.id.in_(session_ids))
        )
        await session.commit()
        for tenant_id, bucket in per_tenant.items():
            await record_audit(
                session,
                event="assistant_sessions_purged",
                context=AuditContext(trace_id="ops-script"),
                tenant_id=tenant_id,
                actor_email="ops-script",
                detail={**bucket, "days": days},
            )
    return {
        "deleted": len(rows),
        "runs": runs,
        "events": events,
        "tenants": per_tenant if not dry_run else {},
        "dry_run": dry_run,
    }
