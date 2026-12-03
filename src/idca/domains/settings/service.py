"""租户级报告配置。

读取时缺省回落全局 `IDCA_REPORT_*` 配置，写入只保存租户覆盖值；
`report.py` 用它构造 `ReportBranding`，因此导出与页面看到的是同一份口径。
分模板覆盖只作用于对应模板，空值仍回落到租户通用配置。
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.domains.reviews.report import TEMPLATES, ReportBranding, branding_from_settings
from idca.knowledge.classification import MATRIX_IDS, normalize_matrix_id
from idca.platform.errors import AppError
from idca.platform.models import TenantSettings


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
        return ReportBranding(
            org_name=row.report_org_name or base.org_name,
            title=title,
            confidential=confidential,
        )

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
    ) -> tuple[str, list[dict]]:
        """保存矩阵与自定义规则；`custom_rules=None` 表示保留原规则不动。"""
        matrix_id = matrix_id.strip()
        if matrix_id not in MATRIX_IDS:
            raise AppError(f"不支持的分级矩阵：{matrix_id}")
        row = await self._row(tenant_id)
        if row is None:
            row = TenantSettings(tenant_id=tenant_id)
            self.session.add(row)
        row.classification_matrix = matrix_id
        if custom_rules is not None:
            row.classification_custom_rules = custom_rules
        row.updated_by = actor_email
        await self.session.commit()
        return matrix_id, list(row.classification_custom_rules or [])

    async def update_classification_matrix(
        self, tenant_id: str, actor_email: str, matrix_id: str
    ) -> str:
        matrix, _ = await self.update_classification(tenant_id, actor_email, matrix_id)
        return matrix
