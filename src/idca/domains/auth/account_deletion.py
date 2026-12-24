"""个人信息删除权：注销账号并清理个人数据。

保留租户/组织业务数据（文档、审查、DPIA、项目资料等）的完整性与合规留存；
将业务记录中的个人归属字段匿名化，清理纯账号级个人数据与本地对话文件。
"""

from __future__ import annotations

import secrets
import shutil
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from idca.domains.assistant.project_folders import (
    find_conversation_folder,
    recent_root_for,
)
from idca.platform.models import (
    ApiKey,
    ApiKeyUsage,
    AssistantCustomModel,
    AssistantMcpServer,
    AssistantPreferences,
    AssistantRun,
    AssistantRunEvent,
    AssistantSession,
    AssistantSkill,
    AssistantUsageDaily,
    AuditLog,
    ClassificationRuleVersion,
    CrossBorderAssessment,
    DataIncident,
    DataSource,
    DpiaAssessment,
    FindingDecision,
    KnowledgeBase,
    KnowledgeChunk,
    KnowledgeLocalBase,
    KnowledgeNote,
    KnowledgeNoteRevision,
    LawCorpusUpdate,
    LawQaRecord,
    LawQaSessionTitle,
    OpenApiRequestLog,
    ProductReview,
    PromptOptimizeUsage,
    RemediationAttachment,
    RemediationEvent,
    RemediationTask,
    Review,
    RevokedToken,
    User,
    UserAssistantPrefs,
    UserRole,
    UserUiPreferences,
)
from idca.platform.security import hash_password


async def delete_personal_account(
    session: AsyncSession,
    user: User,
    settings: Any,
) -> dict[str, int]:
    """删除账号级个人数据并将账号匿名化（不可再登录/找回）。

    - 删除：对话会话/运行/事件、个人偏好、个人知识库、个人技能、自定义模型、
      个人用量、API Key 及其调用记录、吊销令牌、角色关联；
    - 匿名化：账号行（保留不可逆的停用占位以维系租户审计引用）、业务记录中的
      created_by / actor 字段；审计流水中的个人标识按删除处理；
    - 删除本地最近对话目录（不触碰用户选择的本地文件夹/项目资料）。
    """
    user_id = user.id
    tenant_id = user.tenant_id
    email = user.email
    identifiers = [user_id, email]

    session_ids = list(
        await session.scalars(
            select(AssistantSession.id).where(
                AssistantSession.user_id == user_id,
                AssistantSession.tenant_id == tenant_id,
            )
        )
    )
    run_ids = select(AssistantRun.id).where(
        AssistantRun.user_id == user_id,
        AssistantRun.tenant_id == tenant_id,
    )
    api_key_ids = list(
        await session.scalars(select(ApiKey.id).where(ApiKey.created_by == user_id))
    )

    # 明确属于个人账号的数据
    await session.execute(
        delete(AssistantRunEvent).where(AssistantRunEvent.run_id.in_(run_ids))
    )
    await session.execute(delete(AssistantRun).where(AssistantRun.user_id == user_id))
    await session.execute(
        delete(AssistantSession).where(AssistantSession.user_id == user_id)
    )
    for model in (
        AssistantUsageDaily,
        AssistantSkill,
        AssistantCustomModel,
        AssistantPreferences,
        UserAssistantPrefs,
        UserUiPreferences,
        PromptOptimizeUsage,
        KnowledgeLocalBase,
    ):
        await session.execute(delete(model).where(model.user_id == user_id))

    await session.execute(
        delete(KnowledgeChunk).where(KnowledgeChunk.user_id == user_id)
    )
    await session.execute(
        delete(KnowledgeNoteRevision).where(KnowledgeNoteRevision.user_id == user_id)
    )
    await session.execute(delete(KnowledgeNote).where(KnowledgeNote.user_id == user_id))
    await session.execute(
        delete(KnowledgeBase).where(KnowledgeBase.user_id == user_id)
    )

    if api_key_ids:
        await session.execute(
            delete(ApiKeyUsage).where(ApiKeyUsage.key_id.in_(api_key_ids))
        )
        await session.execute(
            delete(OpenApiRequestLog).where(OpenApiRequestLog.key_id.in_(api_key_ids))
        )
    await session.execute(delete(ApiKey).where(ApiKey.created_by == user_id))
    await session.execute(delete(RevokedToken).where(RevokedToken.user_id == user_id))
    await session.execute(delete(UserRole).where(UserRole.user_id == user_id))

    # 审计日志：清除该用户的个人标识；后续由路由写入一条不含 PII 的删除事件
    await session.execute(
        delete(AuditLog).where(
            (AuditLog.actor_id == user_id) | (AuditLog.actor_email == email)
        )
    )

    # 业务/组织数据保留，但去除个人归属信息
    await session.execute(
        update(FindingDecision)
        .where((FindingDecision.actor_id == user_id) | (FindingDecision.actor_email == email))
        .values(actor_id="deleted", actor_email="")
    )
    await session.execute(
        update(ClassificationRuleVersion)
        .where(
            (ClassificationRuleVersion.actor_id == user_id)
            | (ClassificationRuleVersion.actor_email == email)
        )
        .values(actor_id="deleted", actor_email="")
    )
    await session.execute(
        update(RemediationEvent)
        .where(RemediationEvent.actor_email == email)
        .values(actor_email="")
    )
    await session.execute(
        update(RemediationAttachment)
        .where(RemediationAttachment.uploaded_by.in_(identifiers))
        .values(uploaded_by="deleted")
    )
    await session.execute(
        update(LawCorpusUpdate)
        .where(
            (LawCorpusUpdate.created_by.in_(identifiers))
            | (LawCorpusUpdate.applied_by.in_(identifiers))
            | (LawCorpusUpdate.rolled_back_by.in_(identifiers))
            | (LawCorpusUpdate.rollback_requested_by.in_(identifiers))
        )
        .values(
            created_by="",
            applied_by="",
            rolled_back_by="",
            rollback_requested_by="",
        )
    )
    await session.execute(
        update(LawQaRecord)
        .where(LawQaRecord.feedback_by.in_(identifiers))
        .values(feedback_by="")
    )
    await session.execute(
        update(LawQaSessionTitle)
        .where(LawQaSessionTitle.updated_by.in_(identifiers))
        .values(updated_by="")
    )
    for model, column in (
        (AssistantMcpServer, AssistantMcpServer.created_by),
        (CrossBorderAssessment, CrossBorderAssessment.created_by),
        (DataIncident, DataIncident.created_by),
        (DataSource, DataSource.created_by),
        (DpiaAssessment, DpiaAssessment.created_by),
        (LawQaRecord, LawQaRecord.created_by),
        (ProductReview, ProductReview.created_by),
        (RemediationTask, RemediationTask.created_by),
        (Review, Review.created_by),
    ):
        await session.execute(
            update(model).where(column.in_(identifiers)).values(created_by="")
        )

    # 账号行匿名化：释放原邮箱、清除资料与密码、停用账号（不可登录）
    user.email = f"deleted-{user_id}@deleted.invalid"
    user.display_name = "已注销用户"
    user.avatar = ""
    user.phone = ""
    user.wechat = ""
    user.password_hash = hash_password(secrets.token_urlsafe(48))
    user.is_active = False
    user.is_superuser = False
    user.failed_attempts = 0
    user.locked_until = None
    await session.commit()

    # 清理该账号的本地“最近对话”目录（仅其本人会话；不触碰用户本地项目文件夹）
    removed_folders = 0
    try:
        root = recent_root_for(settings, tenant_id, user_id).resolve()
        for session_id in session_ids:
            folder = find_conversation_folder(settings, tenant_id, user_id, session_id)
            if folder is None:
                continue
            resolved = folder.resolve()
            if resolved.parent == root and resolved.is_dir():
                shutil.rmtree(resolved, ignore_errors=True)
                removed_folders += 1
    except OSError:
        pass

    return {
        "sessions_deleted": len(session_ids),
        "folders_deleted": removed_folders,
        "api_keys_deleted": len(api_key_ids),
    }
