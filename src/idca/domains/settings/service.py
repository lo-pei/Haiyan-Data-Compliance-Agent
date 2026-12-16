"""租户级平台配置：报告抬头与默认模板、分级矩阵与自定义规则、附件上限、
自动会签人、法规更新会签人、审批组、整改告警接收人与整改通知邮件模板。

读取时缺省回落全局 `IDCA_REPORT_*` / `IDCA_REMEDIATION_*` 配置，写入只保存租户覆盖值；
`report.py` 用它构造 `ReportBranding`，因此导出与页面看到的是同一份口径。
分模板覆盖只作用于对应模板，空值仍回落到租户通用配置。
整改通知邮件模板未覆盖时回落平台内置模板（`platform/email.DEFAULT_EMAIL_TEMPLATES`）。
"""

import logging

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.domains.compliance.incident_alerts import (
    DEFAULT_EMAIL_BODY as INCIDENT_DEFAULT_EMAIL_BODY,
)
from idca.domains.compliance.incident_alerts import (
    DEFAULT_EMAIL_SUBJECT as INCIDENT_DEFAULT_EMAIL_SUBJECT,
)
from idca.domains.compliance.remediation import (
    APPROVER_SEVERITIES,
    default_approvers,
    normalize_approvers,
)
from idca.domains.compliance.remediation_alerts import (
    ALERT_SEVERITIES,
    parse_recipients,
)
from idca.domains.law.updates import (
    LAW_APPROVER_DEFAULT_CODE,
    MAX_LAW_APPROVER_CODES,
    normalize_law_code_key,
)
from idca.domains.reviews.report import (
    TEMPLATES,
    WORD_LAYOUTS,
    ReportBranding,
    branding_from_settings,
)
from idca.knowledge.classification import MATRIX_IDS, normalize_matrix_id
from idca.platform.config import get_settings
from idca.platform.email import DEFAULT_EMAIL_TEMPLATES, TEMPLATE_EVENTS
from idca.platform.errors import AppError, NotFoundError
from idca.platform.models import ClassificationRuleVersion, TenantSettings

logger = logging.getLogger(__name__)

# 审批组：命名的一组会签人（成员上限与会签人一致，见 remediation.MAX_APPROVERS）
MAX_APPROVAL_GROUPS = 20
MAX_APPROVAL_GROUP_NAME = 60

# 报告封面附加文案：报送对象一行 + 附加说明（可多行）
MAX_COVER_RECIPIENT = 80
MAX_COVER_NOTE = 300


def normalize_report_cover(cover: dict | None) -> dict | None:
    """封面附加文案归一：去除首尾空白、逐行清理附加说明并丢弃空行。

    `None` 表示未配置；两项都为空同样视为未配置，返回 `None`。
    校验失败抛中文 `ValueError`；返回 `{"recipient": ..., "note": ...}`。
    """
    if cover is None:
        return None
    if not isinstance(cover, dict):
        raise ValueError("封面文案需为对象")
    recipient = str(cover.get("recipient") or "").strip()
    note = "\n".join(
        line.strip()
        for line in str(cover.get("note") or "").strip().splitlines()
        if line.strip()
    )
    if len(recipient) > MAX_COVER_RECIPIENT:
        raise ValueError(f"报送对象最多 {MAX_COVER_RECIPIENT} 个字符")
    if len(note) > MAX_COVER_NOTE:
        raise ValueError(f"附加说明最多 {MAX_COVER_NOTE} 个字符")
    if not recipient and not note:
        return None
    return {"recipient": recipient, "note": note}


def normalize_approval_groups(groups: list | None) -> list[dict]:
    """审批组整表归一：名称去空白、忽略大小写去重；成员走会签人归一（小写去重、≤10）。

    校验失败抛中文 `ValueError`；返回 `[{"name": ..., "members": [...]}]`。
    """
    if not isinstance(groups, list):
        raise ValueError("审批组需为数组")
    if len(groups) > MAX_APPROVAL_GROUPS:
        raise ValueError(f"最多配置 {MAX_APPROVAL_GROUPS} 个审批组")
    result: list[dict] = []
    seen: set[str] = set()
    for raw in groups:
        if not isinstance(raw, dict):
            raise ValueError("审批组条目需为对象")
        name = str(raw.get("name") or "").strip()
        if not name:
            raise ValueError("审批组名称不能为空")
        if len(name) > MAX_APPROVAL_GROUP_NAME:
            raise ValueError(f"审批组名称最多 {MAX_APPROVAL_GROUP_NAME} 个字符")
        marker = name.casefold()
        if marker in seen:
            raise ValueError(f"审批组名称「{name}」重复")
        seen.add(marker)
        raw_members = raw.get("members") or []
        # 与法规会签人配置的宽容解析一致：单字符串按逗号分隔
        if isinstance(raw_members, str):
            raw_members = raw_members.split(",")
        if not isinstance(raw_members, list):
            raise ValueError(f"审批组「{name}」成员需为数组")
        try:
            members = normalize_approvers([str(item) for item in raw_members])
        except ValueError as exc:
            raise ValueError(f"审批组「{name}」{exc}") from exc
        if not members:
            raise ValueError(f"审批组「{name}」至少需要一位成员")
        result.append({"name": name, "members": members})
    return result


def _normalize_rule(rule: dict) -> dict:
    """补齐可选字段的默认值：历史规则没有 `enabled` 时按启用处理，避免误判为变更。"""
    return {
        "id": str(rule.get("id", "")),
        "name": str(rule.get("name", "")),
        "category": str(rule.get("category", "")),
        "level": str(rule.get("level", "")),
        "confidence": float(rule.get("confidence", 0.9)),
        "regex": str(rule.get("regex", "")),
        "keywords": [str(item) for item in rule.get("keywords") or []],
        "enabled": bool(rule.get("enabled", True)),
    }


def _rule_index(rules: list[dict]) -> dict[str, dict]:
    """按规则 id 建索引：自定义规则 id 唯一，由接口层校验。"""
    index: dict[str, dict] = {}
    for item in rules:
        normalized = _normalize_rule(item)
        index[normalized["id"]] = normalized
    return index


def diff_rules(previous: list[dict], current: list[dict]) -> list[dict]:
    """比较两版规则，输出「新增 / 修改 / 删除」摘要；无变化返回空列表。"""
    old, new = _rule_index(previous), _rule_index(current)
    changes: list[dict] = []
    for rule_id, rule in new.items():
        if rule_id not in old:
            changes.append(
                {"action": "added", "id": rule_id, "name": str(rule.get("name", ""))}
            )
        elif old[rule_id] != rule:
            changes.append(
                {"action": "changed", "id": rule_id, "name": str(rule.get("name", ""))}
            )
    for rule_id, rule in old.items():
        if rule_id not in new:
            changes.append(
                {"action": "removed", "id": rule_id, "name": str(rule.get("name", ""))}
            )
    return changes


class SettingsService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def _row(self, tenant_id: str) -> TenantSettings | None:
        return await self.session.scalar(
            select(TenantSettings).where(TenantSettings.tenant_id == tenant_id)
        )

    async def get_report(self, tenant_id: str) -> TenantSettings:
        """返回租户配置；尚未保存过时返回内存中的空配置，不落库。"""
        row = await self._row(tenant_id)
        return row or TenantSettings(tenant_id=tenant_id, default_template="standard")

    async def update_report(
        self,
        tenant_id: str,
        actor_email: str,
        *,
        report_org_name: str,
        report_title: str,
        report_confidential: str,
        default_template: str,
        template_branding: dict[str, dict[str, str]] | None = None,
    ) -> TenantSettings:
        if default_template not in TEMPLATES:
            raise AppError(f"不支持的报告模板：{default_template}")
        cleaned: dict[str, dict[str, str]] = {}
        for template, override in (template_branding or {}).items():
            if template not in TEMPLATES:
                raise AppError(f"不支持的报告模板：{template}")
            title = (override.get("title") or "").strip()
            confidential = (override.get("confidential") or "").strip()
            # 全空的分模板配置不落库，保持「空值回落」的单一语义
            if title or confidential:
                cleaned[template] = {"title": title, "confidential": confidential}
        row = await self._row(tenant_id)
        if row is None:
            row = TenantSettings(tenant_id=tenant_id)
            self.session.add(row)
        row.report_org_name = report_org_name.strip()
        row.report_title = report_title.strip()
        row.report_confidential = report_confidential.strip()
        row.report_template_branding = cleaned
        row.default_template = default_template
        row.updated_by = actor_email
        await self.session.commit()
        await self.session.refresh(row)
        return row

    async def branding(self, tenant_id: str, template: str = "") -> ReportBranding:
        """租户覆盖优先，空值回落全局配置，再回落内置默认。

        指定 `template` 时先套用该模板的标题/保密声明覆盖；机构名称始终共用。
        """
        row = await self._row(tenant_id)
        base = branding_from_settings()
        if row is None:
            return base
        title = row.report_title or base.title
        confidential = row.report_confidential or base.confidential
        overrides = row.report_template_branding or {}
        override = overrides.get(template) if template else None
        if isinstance(override, dict):
            title = override.get("title") or title
            confidential = override.get("confidential") or confidential
        try:
            cover = normalize_report_cover(row.report_cover)
        except ValueError as exc:
            # 脏数据不阻断导出：按未配置封面文案处理
            logger.warning("租户封面文案配置无效：%s", exc)
            cover = None
        return ReportBranding(
            org_name=row.report_org_name or base.org_name,
            title=title,
            confidential=confidential,
            recipient=(cover or {}).get("recipient", ""),
            note=(cover or {}).get("note", ""),
        )

    async def report_cover(self, tenant_id: str) -> tuple[dict | None, dict]:
        """封面附加文案：返回租户覆盖（归一后）与生效值；`None` 表示未配置。

        脏数据（非对象、超长）按未配置处理并告警，不阻断设置页读取。
        """
        row = await self._row(tenant_id)
        try:
            cleaned = normalize_report_cover(
                row.report_cover if row is not None else None
            )
        except ValueError as exc:
            logger.warning("租户封面文案配置无效：%s", exc)
            cleaned = None
        return (cleaned, cleaned or {"recipient": "", "note": ""})

    async def update_report_cover(
        self, tenant_id: str, actor_email: str, *, cover: dict | None
    ) -> TenantSettings:
        """保存封面附加文案；`None` 或两项都为空表示清除配置。"""
        cleaned = normalize_report_cover(cover)
        row = await self._row(tenant_id)
        if row is None:
            row = TenantSettings(tenant_id=tenant_id)
            self.session.add(row)
        row.report_cover = cleaned
        row.updated_by = actor_email
        await self.session.commit()
        await self.session.refresh(row)
        return row

    async def report_word_layout(self, tenant_id: str) -> tuple[str | None, str]:
        """Word 导出报告版式：返回租户覆盖（`None` 表示未配置）与生效值。

        库中未知值按未配置处理并告警，不阻断设置页读取与报告导出。
        """
        row = await self._row(tenant_id)
        stored = (row.report_word_layout if row is not None else "") or ""
        if not stored:
            return (None, "classic")
        if stored not in WORD_LAYOUTS:
            logger.warning("租户 Word 版式配置无效：%s", stored)
            return (None, "classic")
        return (stored, stored)

    async def update_report_word_layout(
        self, tenant_id: str, actor_email: str, *, layout: str | None
    ) -> TenantSettings:
        """保存 Word 版式；`None` 或空串表示清除配置（回落经典版式）。"""
        key = (layout or "").strip()
        if key and key not in WORD_LAYOUTS:
            raise ValueError("Word 版式需为 classic / formal / business 之一")
        row = await self._row(tenant_id)
        if row is None:
            row = TenantSettings(tenant_id=tenant_id)
            self.session.add(row)
        row.report_word_layout = key
        row.updated_by = actor_email
        await self.session.commit()
        await self.session.refresh(row)
        return row

    async def attachment_limits(
        self, tenant_id: str
    ) -> tuple[int | None, int | None, int, int]:
        """整改附件上限：返回租户覆盖原始值、全局默认与生效值。

        覆盖值为 `None` 表示未配置、回落全局；0 表示不限制。
        """
        row = await self._row(tenant_id)
        defaults = get_settings()
        global_quota = defaults.remediation_attachment_quota_mb
        global_limit = defaults.remediation_attachment_limit
        quota = row.attachment_quota_mb if row is not None else None
        limit = row.attachment_limit if row is not None else None
        return (
            quota,
            limit,
            quota if quota is not None else global_quota,
            limit if limit is not None else global_limit,
        )

    async def update_attachment_limits(
        self,
        tenant_id: str,
        actor_email: str,
        *,
        quota_mb: int | None,
        limit: int | None,
    ) -> TenantSettings:
        """保存租户级附件上限；`None` 表示清除覆盖、回落全局配置。"""
        row = await self._row(tenant_id)
        if row is None:
            row = TenantSettings(tenant_id=tenant_id)
            self.session.add(row)
        row.attachment_quota_mb = quota_mb
        row.attachment_limit = limit
        row.updated_by = actor_email
        await self.session.commit()
        await self.session.refresh(row)
        return row

    async def remediation_approvers(
        self, tenant_id: str
    ) -> tuple[dict | None, dict, dict]:
        """自动会签人：返回租户覆盖原始值、生效映射与全局映射（按 high/medium/low）。

        覆盖值为 `None` 表示未配置、回落全局；非 `None`（含空对象）时整表替换全局：
        缺失的严重度不自动带出。
        """
        row = await self._row(tenant_id)
        global_map = {
            severity: default_approvers(severity)
            for severity in APPROVER_SEVERITIES
        }
        raw = row.remediation_approvers_by_severity if row is not None else None
        if not isinstance(raw, dict):
            return (None, global_map, global_map)
        effective: dict[str, list[str]] = {}
        for severity in APPROVER_SEVERITIES:
            value = raw.get(severity) or []
            # 与 remediation._auto_approvers 相同的宽容解析：单字符串按逗号分隔
            if isinstance(value, str):
                value = value.split(",")
            if not isinstance(value, list):
                logger.warning("租户自动会签人的 %s 取值需为数组", severity)
                effective[severity] = []
                continue
            try:
                effective[severity] = normalize_approvers(
                    [str(item) for item in value]
                )
            except ValueError as exc:
                logger.warning("租户自动会签人配置无效：%s", exc)
                effective[severity] = []
        override = {
            severity: emails for severity, emails in effective.items() if emails
        }
        return (override, effective, global_map)

    async def update_remediation_approvers(
        self,
        tenant_id: str,
        actor_email: str,
        *,
        by_severity: dict | None,
    ) -> TenantSettings:
        """保存租户级自动会签人；`None` 表示清除覆盖、回落全局配置。

        非 `None` 时整表替换：只保留非空列表，缺失的严重度不自动带出。
        """
        if by_severity is not None:
            cleaned: dict[str, list[str]] = {}
            for severity in APPROVER_SEVERITIES:
                emails = normalize_approvers(
                    [str(item) for item in by_severity.get(severity) or []]
                )
                if emails:
                    cleaned[severity] = emails
            by_severity = cleaned
        row = await self._row(tenant_id)
        if row is None:
            row = TenantSettings(tenant_id=tenant_id)
            self.session.add(row)
        row.remediation_approvers_by_severity = by_severity
        row.updated_by = actor_email
        await self.session.commit()
        await self.session.refresh(row)
        return row

    async def law_approvers(self, tenant_id: str) -> tuple[dict | None, dict]:
        """法规更新会签人：返回租户覆盖原始值（清理后）与生效映射。

        覆盖值为 `None` 表示未配置——提交更新单时不自动带出；非 `None`
        （含空对象）时整表替换。键统一转大写，`"*"` 为未命中法规的默认组；
        脏数据（键不合法、取值非数组、单法规超限）读取时告警并跳过。
        """
        row = await self._row(tenant_id)
        raw = row.law_approvers_by_code if row is not None else None
        if not isinstance(raw, dict):
            return (None, {})
        effective: dict[str, list[str]] = {}
        for key, value in raw.items():
            try:
                code = normalize_law_code_key(str(key))
            except ValueError as exc:
                logger.warning("租户法规会签人配置无效：%s", exc)
                continue
            # 与 remediation 的宽容解析一致：单字符串按逗号分隔
            if isinstance(value, str):
                value = value.split(",")
            if not isinstance(value, list):
                logger.warning("租户法规会签人 %s 取值需为数组", code)
                continue
            try:
                emails = normalize_approvers([str(item) for item in value])
            except ValueError as exc:
                logger.warning("租户法规会签人 %s 配置无效：%s", code, exc)
                continue
            if emails:
                effective[code] = emails
        if len(effective) > MAX_LAW_APPROVER_CODES:
            logger.warning(
                "租户法规会签人配置了 %s 个法规，超过上限 %s，仅保留前 %s 个",
                len(effective),
                MAX_LAW_APPROVER_CODES,
                MAX_LAW_APPROVER_CODES,
            )
            effective = dict(list(effective.items())[:MAX_LAW_APPROVER_CODES])
        return (effective, effective)

    async def update_law_approvers(
        self,
        tenant_id: str,
        actor_email: str,
        *,
        by_law: dict | None,
    ) -> TenantSettings:
        """保存租户级法规会签人；`None` 表示清除覆盖。

        非 `None` 时整表替换：键转大写、邮箱去重小写，空列表不落库；
        超过法规数或单法规人数上限抛中文 ValueError。
        """
        if by_law is not None:
            if len(by_law) > MAX_LAW_APPROVER_CODES:
                raise ValueError(
                    f"最多配置 {MAX_LAW_APPROVER_CODES} 个法规的会签人"
                )
            cleaned: dict[str, list[str]] = {}
            for key, value in by_law.items():
                code = normalize_law_code_key(str(key))
                emails = normalize_approvers([str(item) for item in value or []])
                if emails:
                    cleaned[code] = emails
            by_law = cleaned
        row = await self._row(tenant_id)
        if row is None:
            row = TenantSettings(tenant_id=tenant_id)
            self.session.add(row)
        row.law_approvers_by_code = by_law
        row.updated_by = actor_email
        await self.session.commit()
        await self.session.refresh(row)
        return row

    async def law_approvers_for(self, tenant_id: str, law_code: str) -> list[str]:
        """按法规代码取生效会签人：先精确匹配，未命中用默认组 `"*"`。"""
        _, effective = await self.law_approvers(tenant_id)
        try:
            code = normalize_law_code_key(law_code)
        except ValueError:
            code = ""
        return (
            effective.get(code)
            or effective.get(LAW_APPROVER_DEFAULT_CODE)
            or []
        )

    async def approval_groups(
        self, tenant_id: str
    ) -> tuple[list[dict] | None, list[dict]]:
        """租户审批组：返回覆盖原始值（清理后）与生效列表；`None` 表示未配置。

        脏数据逐组跳过并告警；名称忽略大小写去重，超过上限截断。
        """
        row = await self._row(tenant_id)
        raw = row.approval_groups if row is not None else None
        if not isinstance(raw, list):
            return (None, [])
        cleaned: list[dict] = []
        seen: set[str] = set()
        for item in raw:
            try:
                single = normalize_approval_groups([item])
            except ValueError as exc:
                logger.warning("租户审批组配置无效：%s", exc)
                continue
            group = single[0]
            marker = group["name"].casefold()
            if marker in seen:
                continue
            seen.add(marker)
            cleaned.append(group)
            if len(cleaned) >= MAX_APPROVAL_GROUPS:
                break
        return (cleaned, cleaned)

    async def update_approval_groups(
        self,
        tenant_id: str,
        actor_email: str,
        *,
        groups: list | None,
    ) -> TenantSettings:
        """保存租户审批组；`None` 表示清空（不配置审批组），非 `None` 整表替换。"""
        cleaned = None if groups is None else normalize_approval_groups(groups)
        row = await self._row(tenant_id)
        if row is None:
            row = TenantSettings(tenant_id=tenant_id)
            self.session.add(row)
        row.approval_groups = cleaned
        row.updated_by = actor_email
        await self.session.commit()
        await self.session.refresh(row)
        return row

    async def approval_group_members(
        self, tenant_id: str, name: str
    ) -> list[str] | None:
        """按名称取审批组成员：忽略首尾空白与大小写；未命中返回 `None`。"""
        _, groups = await self.approval_groups(tenant_id)
        marker = (name or "").strip().casefold()
        if not marker:
            return None
        for group in groups:
            if group["name"].casefold() == marker:
                return list(group["members"])
        return None

    async def remediation_alert_recipients(
        self, tenant_id: str
    ) -> tuple[dict | None, dict, dict]:
        """整改告警接收人：返回租户覆盖原始值、生效映射与全局映射（按 high/medium/low）。

        覆盖值为 `None` 表示未配置、回落全局 `IDCA_REMEDIATION_ALERT_RECIPIENTS`
        （全局配置不分档，三档相同）；非 `None`（含空对象）时整表替换全局：
        缺失的严重度没有接收人、不回落。
        """
        row = await self._row(tenant_id)
        global_list = parse_recipients(get_settings().remediation_alert_recipients)
        global_map = {severity: list(global_list) for severity in ALERT_SEVERITIES}
        raw = row.remediation_alert_recipients_by_severity if row is not None else None
        if not isinstance(raw, dict):
            return (None, global_map, global_map)
        effective: dict[str, list[str]] = {}
        for severity in ALERT_SEVERITIES:
            value = raw.get(severity) or []
            # 与自动会签人相同的宽容解析：单字符串按逗号分隔
            if isinstance(value, str):
                value = value.split(",")
            if not isinstance(value, list):
                logger.warning("租户整改告警接收人的 %s 取值需为数组", severity)
                effective[severity] = []
                continue
            try:
                effective[severity] = normalize_approvers(
                    [str(item) for item in value]
                )
            except ValueError as exc:
                logger.warning("租户整改告警接收人配置无效：%s", exc)
                effective[severity] = []
        override = {
            severity: emails for severity, emails in effective.items() if emails
        }
        return (override, effective, global_map)

    async def update_remediation_alert_recipients(
        self,
        tenant_id: str,
        actor_email: str,
        *,
        by_severity: dict | None,
    ) -> TenantSettings:
        """保存租户级整改告警接收人；`None` 表示清除覆盖、回落全局配置。

        非 `None` 时整表替换：只保留非空列表，缺失的严重度不回落全局。
        """
        if by_severity is not None:
            cleaned: dict[str, list[str]] = {}
            for severity in ALERT_SEVERITIES:
                emails = normalize_approvers(
                    [str(item) for item in by_severity.get(severity) or []]
                )
                if emails:
                    cleaned[severity] = emails
            by_severity = cleaned
        row = await self._row(tenant_id)
        if row is None:
            row = TenantSettings(tenant_id=tenant_id)
            self.session.add(row)
        row.remediation_alert_recipients_by_severity = by_severity
        row.updated_by = actor_email
        await self.session.commit()
        await self.session.refresh(row)
        return row

    async def alert_recipients_for(self, tenant_id: str, severity: str) -> list[str]:
        """该任务严重度下生效的整改告警接收人：租户覆盖优先，未覆盖回落全局。"""
        override, effective, global_map = await self.remediation_alert_recipients(
            tenant_id
        )
        if override is None:
            return list(global_map.get(severity) or [])
        return list(effective.get(severity) or [])

    async def remediation_reopen_limit(
        self, tenant_id: str
    ) -> tuple[int | None, int, int]:
        """整改任务重开次数上限：返回租户覆盖原始值、生效值与全局值。

        覆盖值为 `None` 表示未配置、回落全局；0 表示不限制。
        """
        row = await self._row(tenant_id)
        global_limit = get_settings().remediation_reopen_limit
        limit = row.remediation_reopen_limit if row is not None else None
        return (limit, limit if limit is not None else global_limit, global_limit)

    async def update_remediation_reopen_limit(
        self, tenant_id: str, actor_email: str, *, limit: int | None
    ) -> TenantSettings:
        """保存租户级重开次数上限；`None` 表示清除覆盖、回落全局配置。"""
        row = await self._row(tenant_id)
        if row is None:
            row = TenantSettings(tenant_id=tenant_id)
            self.session.add(row)
        row.remediation_reopen_limit = limit
        row.updated_by = actor_email
        await self.session.commit()
        await self.session.refresh(row)
        return row

    async def remediation_reopen_approval(
        self, tenant_id: str
    ) -> tuple[bool | None, bool, bool]:
        """重开审批开关：返回租户覆盖原始值、生效值与全局值。

        覆盖值为 `None` 表示未配置、回落全局；True 需审批，False 直接重开。
        """
        row = await self._row(tenant_id)
        global_required = get_settings().remediation_reopen_approval
        required = row.remediation_reopen_approval if row is not None else None
        return (
            required,
            required if required is not None else global_required,
            global_required,
        )

    async def update_remediation_reopen_approval(
        self, tenant_id: str, actor_email: str, *, required: bool | None
    ) -> TenantSettings:
        """保存租户级重开审批开关；`None` 表示清除覆盖、回落全局配置。"""
        row = await self._row(tenant_id)
        if row is None:
            row = TenantSettings(tenant_id=tenant_id)
            self.session.add(row)
        row.remediation_reopen_approval = required
        row.updated_by = actor_email
        await self.session.commit()
        await self.session.refresh(row)
        return row

    async def remediation_email_templates(
        self, tenant_id: str
    ) -> tuple[dict | None, dict, dict]:
        """整改通知邮件模板：返回租户覆盖原始值、生效模板与内置默认模板。

        覆盖值为 `None` 表示未配置、整体回落内置默认；非 `None` 时按事件合并：
        列出的事件用租户模板，未列出的事件（或历史脏数据）仍按内置默认。
        """
        row = await self._row(tenant_id)
        defaults = {
            event: dict(DEFAULT_EMAIL_TEMPLATES[event]) for event in TEMPLATE_EVENTS
        }
        raw = row.remediation_email_templates if row is not None else None
        if not isinstance(raw, dict):
            return (None, defaults, defaults)
        effective = {event: dict(template) for event, template in defaults.items()}
        override: dict[str, dict[str, str]] = {}
        for event in TEMPLATE_EVENTS:
            value = raw.get(event)
            if not isinstance(value, dict):
                continue
            subject = str(value.get("subject") or "").strip()
            body = str(value.get("body") or "").strip()
            if not subject or not body:
                logger.warning(
                    "租户整改邮件模板 %s 缺少主题或正文，按默认模板处理", event
                )
                continue
            override[event] = {"subject": subject, "body": body}
            effective[event] = {"subject": subject, "body": body}
        if not override:
            return (None, effective, defaults)
        return (override, effective, defaults)

    async def update_remediation_email_templates(
        self, tenant_id: str, actor_email: str, *, templates: dict | None
    ) -> TenantSettings:
        """保存租户级整改通知邮件模板；`None` 表示清除覆盖、整体回落内置默认。"""
        row = await self._row(tenant_id)
        if row is None:
            row = TenantSettings(tenant_id=tenant_id)
            self.session.add(row)
        row.remediation_email_templates = templates
        row.updated_by = actor_email
        await self.session.commit()
        await self.session.refresh(row)
        return row

    async def incident_email_template(
        self, tenant_id: str
    ) -> tuple[dict | None, dict]:
        """安全事件通知邮件模板：返回租户覆盖原始值与生效模板。

        未覆盖或历史脏数据（缺主题/正文）时回落平台内置默认模板。
        """
        row = await self._row(tenant_id)
        default = {
            "subject": INCIDENT_DEFAULT_EMAIL_SUBJECT,
            "body": INCIDENT_DEFAULT_EMAIL_BODY,
        }
        raw = row.incident_email_template if row is not None else None
        if not isinstance(raw, dict):
            return None, default
        subject = str(raw.get("subject") or "").strip()
        body = str(raw.get("body") or "").strip()
        if not subject or not body:
            logger.warning("租户安全事件邮件模板缺少主题或正文，按默认模板处理")
            return None, default
        override = {"subject": subject, "body": body}
        return override, override

    async def update_incident_email_template(
        self, tenant_id: str, actor_email: str, *, template: dict | None
    ) -> TenantSettings:
        """保存租户级安全事件通知邮件模板；`None` 表示清除覆盖、回落内置默认。"""
        row = await self._row(tenant_id)
        if row is None:
            row = TenantSettings(tenant_id=tenant_id)
            self.session.add(row)
        row.incident_email_template = template
        row.updated_by = actor_email
        await self.session.commit()
        await self.session.refresh(row)
        return row

    async def default_template(self, tenant_id: str) -> str:
        row = await self._row(tenant_id)
        template = (row.default_template if row else "") or "standard"
        return template if template in TEMPLATES else "standard"

    async def classification_matrix(self, tenant_id: str) -> str:
        """当前生效的分级矩阵模板；未配置或历史非法值回落默认模板。"""
        row = await self._row(tenant_id)
        return normalize_matrix_id(row.classification_matrix if row else "")

    async def classification_custom_rules(self, tenant_id: str) -> list[dict]:
        """租户自定义识别规则；未配置返回空列表。"""
        row = await self._row(tenant_id)
        return list(row.classification_custom_rules or []) if row else []

    async def update_classification(
        self,
        tenant_id: str,
        actor_email: str,
        matrix_id: str,
        custom_rules: list[dict] | None = None,
        *,
        actor_id: str = "",
    ) -> tuple[str, list[dict]]:
        """保存矩阵与自定义规则；`custom_rules=None` 表示保留原规则不动。

        规则内容实际发生变化时追加一版快照（含变更摘要），矩阵切换不单独记版本。
        """
        matrix_id = matrix_id.strip()
        if matrix_id not in MATRIX_IDS:
            raise AppError(f"不支持的分级矩阵：{matrix_id}")
        row = await self._row(tenant_id)
        if row is None:
            row = TenantSettings(tenant_id=tenant_id)
            self.session.add(row)
        previous_rules = list(row.classification_custom_rules or [])
        row.classification_matrix = matrix_id
        if custom_rules is not None:
            row.classification_custom_rules = custom_rules
            changes = diff_rules(previous_rules, custom_rules)
            if changes:
                latest = await self.session.scalar(
                    select(func.max(ClassificationRuleVersion.version)).where(
                        ClassificationRuleVersion.tenant_id == tenant_id
                    )
                )
                self.session.add(
                    ClassificationRuleVersion(
                        tenant_id=tenant_id,
                        version=int(latest or 0) + 1,
                        matrix_id=matrix_id,
                        rules=list(custom_rules),
                        changes=changes,
                        actor_id=actor_id,
                        actor_email=actor_email,
                    )
                )
        row.updated_by = actor_email
        await self.session.commit()
        return matrix_id, list(row.classification_custom_rules or [])

    async def classification_rule_versions(
        self, tenant_id: str, *, limit: int = 10, offset: int = 0
    ) -> tuple[list[ClassificationRuleVersion], int]:
        """按时间倒序返回规则变更快照与总数；只含本租户。"""
        conditions = (ClassificationRuleVersion.tenant_id == tenant_id,)
        total = await self.session.scalar(
            select(func.count()).select_from(ClassificationRuleVersion).where(*conditions)
        )
        rows = await self.session.scalars(
            select(ClassificationRuleVersion)
            .where(*conditions)
            .order_by(
                ClassificationRuleVersion.created_at.desc(),
                ClassificationRuleVersion.version.desc(),
            )
            .limit(limit)
            .offset(offset)
        )
        return list(rows), int(total or 0)

    async def preview_classification_restore(
        self, tenant_id: str, version: int
    ) -> dict:
        """恢复预览：当前规则 → 目标快照的差异，不写任何数据。"""
        snapshot = await self.session.scalar(
            select(ClassificationRuleVersion).where(
                ClassificationRuleVersion.tenant_id == tenant_id,
                ClassificationRuleVersion.version == version,
            )
        )
        if snapshot is None:
            raise NotFoundError("规则版本不存在")
        row = await self._row(tenant_id)
        current_rules = list(row.classification_custom_rules or []) if row else []
        current_matrix = normalize_matrix_id(row.classification_matrix if row else "")
        target_rules = list(snapshot.rules or [])
        return {
            "version": snapshot.version,
            "current_matrix_id": current_matrix,
            "target_matrix_id": snapshot.matrix_id or "",
            "matrix_changed": (snapshot.matrix_id or "") != current_matrix,
            "current_rule_count": len(current_rules),
            "target_rule_count": len(target_rules),
            "changes": diff_rules(current_rules, target_rules),
        }

    async def restore_classification_rules(
        self,
        tenant_id: str,
        actor_email: str,
        version: int,
        *,
        actor_id: str = "",
    ) -> tuple[str, list[dict]]:
        """把某一版规则快照恢复为当前配置；恢复本身也按变更追加一版。"""
        snapshot = await self.session.scalar(
            select(ClassificationRuleVersion).where(
                ClassificationRuleVersion.tenant_id == tenant_id,
                ClassificationRuleVersion.version == version,
            )
        )
        if snapshot is None:
            raise NotFoundError("规则版本不存在")
        row = await self._row(tenant_id)
        matrix_id = normalize_matrix_id(row.classification_matrix if row else "")
        return await self.update_classification(
            tenant_id,
            actor_email,
            matrix_id,
            list(snapshot.rules or []),
            actor_id=actor_id,
        )

    async def update_classification_matrix(
        self, tenant_id: str, actor_email: str, matrix_id: str
    ) -> str:
        matrix, _ = await self.update_classification(tenant_id, actor_email, matrix_id)
        return matrix
