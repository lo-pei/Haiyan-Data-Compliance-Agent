"""对话助手技能（CR-382）：内置技能启停、用户自定义技能与运行时自动匹配。

- 内置技能定义在 `BUILTIN_SKILLS`，默认停用；用户的 enabled 选择通过
  `assistant_skills` 中 `builtin=True` 的覆盖行持久化。
- 用户自定义技能可选择「上传云端」：云端技能进入 `assistant_skills`（cloud=True）；
  不上传的技能只在浏览器 localStorage，服务端不感知。
- 运行时读取用户已启用的技能，按最新用户消息与 triggers 的命中分数选择最匹配
  的一项；模型规划器会把已启用技能摘要与选中的技能注入 system prompt。
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.platform.models import AssistantSkill


_IMPORTED_SKILLS_DIR = Path(__file__).resolve().parent / "builtin_skills"


def _skill_markdown_body(text: str) -> str:
    """去掉 SKILL.md 的 YAML frontmatter，保留完整技能正文。"""
    cleaned = text.lstrip("\ufeff")
    if cleaned.startswith("---"):
        parts = cleaned.split("---", 2)
        if len(parts) == 3:
            return parts[2].strip()
    return cleaned.strip()


@lru_cache(maxsize=1)
def _load_imported_skills() -> tuple[dict[str, Any], ...]:
    """读取随包存放的 Codex 技能包（CR-411）：统一放在 builtin_skills/ 目录。"""
    manifest_path = _IMPORTED_SKILLS_DIR / "manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ()
    skills: list[dict[str, Any]] = []
    for item in manifest:
        folder = str(item.get("folder") or "").strip()
        if not folder or "/" in folder or "\\" in folder or folder.startswith("."):
            continue
        skill_file = _IMPORTED_SKILLS_DIR / folder / "SKILL.md"
        try:
            prompt = _skill_markdown_body(skill_file.read_text(encoding="utf-8"))
        except OSError:
            continue
        if not prompt:
            continue
        skills.append(
            {
                "id": str(item.get("id") or f"builtin-{folder}"),
                "key": str(item.get("key") or folder.replace("-", "_")),
                "name": str(item.get("name") or folder),
                "description": str(item.get("description") or ""),
                "prompt": prompt,
                "triggers": list(item.get("triggers") or []),
            }
        )
    return tuple(skills)


BUILTIN_SKILLS: tuple[dict[str, Any], ...] = (
    {
        "id": "builtin-doc-review",
        "key": "doc_review",
        "name": "文档审查",
        "description": "隐私政策 / 协议合规审查，逐条给出法律依据与整改建议",
        "prompt": (
            "请以合规专员的视角审查一份隐私政策文档，"
            "列出高风险条款并逐条说明法律依据和整改建议。"
        ),
        "triggers": ["文档审查", "隐私政策", "协议", "审查", "复核", "风险条款"],
    },
    {
        "id": "builtin-law-qa",
        "key": "law_qa",
        "name": "法规检索与问答",
        "description": "基于三部法律 210 条条文检索、引用与问答",
        "prompt": "请依据《个人信息保护法》及相关条文回答问题，并注明法条依据与适用条件：",
        "triggers": [
            "法规检索",
            "法规问答",
            "法条",
            "条文",
            "个人信息保护法",
            "个保法",
            "数据安全法",
            "网络安全法",
            "法律依据",
        ],
    },
    {
        "id": "builtin-dpia",
        "key": "dpia",
        "name": "影响评估（DPIA）",
        "description": "个人信息保护影响评估要点与风险项",
        "prompt": "请梳理一次个人信息保护影响评估（DPIA）需要评估的要点与风险项：",
        "triggers": ["影响评估", "dpia", "pia"],
    },
    {
        "id": "builtin-cross-border",
        "key": "cross_border",
        "name": "数据出境评估",
        "description": "出境路径与义务清单",
        "prompt": "请评估以下数据出境场景应走的合规路径（安全评估 / 标准合同备案或认证 / 豁免）：",
        "triggers": ["数据出境", "出境", "跨境", "境外", "标准合同", "安全评估"],
    },
    {
        "id": "builtin-product-review",
        "key": "product_review",
        "name": "产品合规审查",
        "description": "网站 / App 隐私合规要点审查",
        "prompt": "请审查以下产品的隐私合规要点（隐私政策、权限索取、第三方共享）：",
        "triggers": ["产品合规", "产品审查", "隐私合规", "网站", "网页", "小程序", "app"],
    },
)
BUILTIN_SKILLS = BUILTIN_SKILLS + _load_imported_skills()

_BUILTIN_BY_ID = {item["id"]: item for item in BUILTIN_SKILLS}
_BUILTIN_BY_KEY = {item["key"]: item for item in BUILTIN_SKILLS}
TRIGGER_MAX = 24
TRIGGER_LENGTH = 40


def _normalize_triggers(raw: list[str] | tuple[str, ...] | None) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in raw or []:
        text = str(value).strip()
        if not text or text in seen:
            continue
        seen.add(text)
        result.append(text[:TRIGGER_LENGTH])
        if len(result) >= TRIGGER_MAX:
            break
    return result


def _row_to_public(row: AssistantSkill) -> dict[str, Any]:
    return {
        "id": row.id,
        "key": row.key,
        "name": row.name,
        "description": row.description or "",
        "prompt": row.prompt or "",
        "triggers": list(row.triggers or []),
        "builtin": bool(row.builtin),
        "enabled": bool(row.enabled),
        "cloud": bool(row.cloud),
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def _builtin_public(item: dict[str, Any], row: AssistantSkill | None) -> dict[str, Any]:
    return {
        "id": row.id if row is not None else item["id"],
        "key": item["key"],
        "name": item["name"],
        "description": item["description"],
        "prompt": item["prompt"],
        "triggers": list(item["triggers"]),
        "builtin": True,
        "enabled": bool(row.enabled) if row is not None else False,
        "cloud": True,
        "created_at": row.created_at if row is not None else None,
        "updated_at": row.updated_at if row is not None else None,
    }


async def _rows_for_user(
    session: AsyncSession, tenant_id: str, user_id: str
) -> list[AssistantSkill]:
    result = await session.execute(
        select(AssistantSkill)
        .where(
            AssistantSkill.tenant_id == tenant_id,
            AssistantSkill.user_id == user_id,
        )
        .order_by(AssistantSkill.created_at, AssistantSkill.id)
    )
    return list(result.scalars().all())


async def list_skills(
    session: AsyncSession, tenant_id: str, user_id: str
) -> list[dict[str, Any]]:
    """内置技能（含启停状态）+ 用户上传云端的自定义技能。"""
    rows = await _rows_for_user(session, tenant_id, user_id)
    by_key = {row.key: row for row in rows if row.builtin}
    custom = [row for row in rows if not row.builtin]
    skills = [_builtin_public(item, by_key.get(item["key"])) for item in BUILTIN_SKILLS]
    skills.extend(_row_to_public(row) for row in custom)
    return skills


async def enabled_skills_for_runtime(
    session: AsyncSession, tenant_id: str, user_id: str
) -> list[dict[str, Any]]:
    """运行时快照：只拿走用户已启用的内置/云端自定义技能。"""
    rows = await _rows_for_user(session, tenant_id, user_id)
    by_key = {row.key: row for row in rows if row.builtin}
    result: list[dict[str, Any]] = []
    for item in BUILTIN_SKILLS:
        row = by_key.get(item["key"])
        if row is not None and row.enabled:
            result.append(
                {
                    "id": row.id,
                    "key": item["key"],
                    "name": item["name"],
                    "description": item["description"],
                    "prompt": item["prompt"],
                    "triggers": list(item["triggers"]),
                    "builtin": True,
                }
            )
    for row in rows:
        if row.builtin or not row.enabled:
            continue
        result.append(
            {
                "id": row.id,
                "key": row.key,
                "name": row.name,
                "description": row.description or "",
                "prompt": row.prompt or "",
                "triggers": list(row.triggers or []),
                "builtin": False,
            }
        )
    return result


def select_skill(
    text: str, skills: list[dict[str, Any]] | tuple[dict[str, Any], ...]
) -> dict[str, Any] | None:
    """按用户消息与 triggers 的命中数量选出最匹配的技能；0 命中返回 None。"""
    lowered = (text or "").lower()
    best: dict[str, Any] | None = None
    best_score = 0
    for skill in skills:
        triggers = skill.get("triggers") or []
        score = sum(
            1
            for trigger in triggers
            if isinstance(trigger, str) and trigger.strip() and trigger.lower() in lowered
        )
        if score > best_score:
            best_score = score
            best = skill
    return best


async def _unique_key(session: AsyncSession, user_id: str, name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")[:40] or "custom"
    existing = {
        row.key
        for row in (
            await session.execute(
                select(AssistantSkill).where(AssistantSkill.user_id == user_id)
            )
        )
        .scalars()
        .all()
    }
    candidate = base
    while candidate in existing:
        candidate = f"{base[:35]}-{uuid4().hex[:6]}"
    return candidate


async def create_custom_skill(
    session: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    name: str,
    description: str,
    prompt: str,
    triggers: list[str] | tuple[str, ...] | None,
    enabled: bool = True,
) -> dict[str, Any]:
    key = await _unique_key(session, user_id, name)
    row = AssistantSkill(
        tenant_id=tenant_id,
        user_id=user_id,
        key=key,
        name=name.strip(),
        description=(description or "").strip()[:500],
        prompt=prompt.strip(),
        triggers=_normalize_triggers(triggers),
        builtin=False,
        enabled=bool(enabled),
        cloud=True,
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return _row_to_public(row)


async def update_skill(
    session: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    skill_id: str,
    fields: dict[str, Any],
) -> dict[str, Any] | None:
    """更新启停/自定义技能字段。内置技能只能改 enabled；不存在返回 None。"""
    row = (
        await session.execute(
            select(AssistantSkill).where(
                AssistantSkill.id == skill_id,
                AssistantSkill.tenant_id == tenant_id,
                AssistantSkill.user_id == user_id,
            )
        )
    ).scalar_one_or_none()
    builtin = _BUILTIN_BY_ID.get(skill_id)
    if row is None:
        if builtin is None:
            return None
        row = AssistantSkill(
            id=builtin["id"],
            tenant_id=tenant_id,
            user_id=user_id,
            key=builtin["key"],
            name=builtin["name"],
            description=builtin["description"],
            prompt=builtin["prompt"],
            triggers=list(builtin["triggers"]),
            builtin=True,
            enabled=False,
            cloud=True,
        )
        session.add(row)
        await session.flush()
    if row.builtin:
        provided = [key for key, value in fields.items() if value is not None]
        if any(key != "enabled" for key in provided):
            raise ValueError("内置技能仅支持启用 / 停用")
        if fields.get("enabled") is not None:
            row.enabled = bool(fields["enabled"])
    else:
        if fields.get("name") is not None:
            name = str(fields["name"]).strip()
            if not name:
                raise ValueError("技能名称不能为空")
            row.name = name
        if fields.get("description") is not None:
            row.description = str(fields["description"]).strip()[:500]
        if fields.get("prompt") is not None:
            prompt = str(fields["prompt"]).strip()
            if not prompt:
                raise ValueError("技能提示词不能为空")
            row.prompt = prompt
        if fields.get("triggers") is not None:
            row.triggers = _normalize_triggers(fields["triggers"])
        if fields.get("enabled") is not None:
            row.enabled = bool(fields["enabled"])
    await session.commit()
    await session.refresh(row)
    return _row_to_public(row)


async def delete_skill(
    session: AsyncSession, *, tenant_id: str, user_id: str, skill_id: str
) -> bool:
    if skill_id in _BUILTIN_BY_ID:
        raise ValueError("内置技能不可删除，只能停用")
    row = (
        await session.execute(
            select(AssistantSkill).where(
                AssistantSkill.id == skill_id,
                AssistantSkill.tenant_id == tenant_id,
                AssistantSkill.user_id == user_id,
                AssistantSkill.builtin.is_(False),
            )
        )
    ).scalar_one_or_none()
    if row is None:
        return False
    await session.delete(row)
    await session.commit()
    return True
