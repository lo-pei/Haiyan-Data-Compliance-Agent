"""审查报告渲染：实时导出与冻结快照共用同一套生成逻辑。

同一份审查状态、模板与格式下，实时下载与冻结得到相同的输入与生成函数；
冻结只是把当时生成的完整字节落库，不再回读后续变化的审查数据。
"""

from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.domains.reviews.report import TEMPLATES, build_docx, build_markdown, build_pdf
from idca.domains.reviews.revision_report import confirmed_checks_for_report
from idca.domains.settings.service import SettingsService
from idca.platform.errors import AppError
from idca.platform.models import RemediationTask, Review

REPORT_FORMATS: tuple[str, ...] = ("md", "docx", "pdf")

MEDIA_TYPES: dict[str, str] = {
    "md": "text/markdown; charset=utf-8",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf": "application/pdf",
}

# 报告版本列表/快照元数据使用的短标签；下载文件名沿用 report.TEMPLATES 的完整模板名
TEMPLATE_LABELS: dict[str, str] = {
    "standard": "标准报告",
    "executive": "管理层摘要",
    "audit": "监管举证",
}

FILENAME_MAX_LENGTH = 255


def report_filename(stem: str, template: str, format: str) -> str:
    """生成下载文件名：限制在 filename 列长度内，并保留模板名与扩展名。"""
    suffix = f"-{TEMPLATES[template]}.{format}"
    room = max(FILENAME_MAX_LENGTH - len(suffix), 1)
    return f"{stem[:room]}{suffix}"


def content_disposition(filename: str) -> str:
    """附件下载头：RFC 5987 编码保存的文件名，中文与空格均可正确还原。"""
    return f"attachment; filename*=UTF-8''{quote(filename, safe='')}"


@dataclass(frozen=True)
class RenderedReport:
    """一次报告渲染结果：完整字节与随附元数据。"""

    content: bytes
    format: str
    template: str
    template_label: str
    filename: str
    media_type: str
    # 本次 DOCX 实际使用的版式；非 DOCX 为空串
    word_layout: str = ""

    @property
    def content_disposition(self) -> str:
        return content_disposition(self.filename)


async def render_report(
    session: AsyncSession,
    tenant_id: str,
    review: Review,
    *,
    format: str = "md",
    template: str | None = None,
) -> RenderedReport:
    """按租户当前模板/抬头/Word 版式渲染审查报告，实时导出与冻结共用。

    `template` 为空（None 或空串）时使用租户默认模板；无效格式/模板抛 AppError（400）。
    """
    if format not in REPORT_FORMATS:
        raise AppError("不支持的报告格式，可选 md、docx 或 pdf")
    settings_service = SettingsService(session)
    chosen = template or await settings_service.default_template(tenant_id)
    if chosen not in TEMPLATES:
        raise AppError(
            f"不支持的报告模板：{chosen}，可选 standard / executive / audit"
        )
    branding = await settings_service.branding(tenant_id, chosen)
    # 报告附「整改跟踪」：只取由本审查结论生成的整改任务，按创建时间正序
    remediation_tasks = list(
        await session.scalars(
            select(RemediationTask)
            .where(
                RemediationTask.tenant_id == tenant_id,
                RemediationTask.source == "review",
                RemediationTask.source_id == review.id,
            )
            .order_by(RemediationTask.created_at)
        )
    )
    # 只纳入当前原审查下已经人工确认且仍可比较的修订稿复查；
    # 未确认 / 待完成 / 新审查失败时不传入，报告内容与既有输出一致
    revision_checks = await confirmed_checks_for_report(session, tenant_id, review)

    word_layout_key = ""
    if format == "md":
        content = build_markdown(
            review,
            template=chosen,
            branding=branding,
            remediation_tasks=remediation_tasks,
            revision_checks=revision_checks,
        ).encode("utf-8")
    elif format == "docx":
        # Word 版式只作用于 DOCX；md / pdf 不受影响
        _, word_layout_key = await settings_service.report_word_layout(tenant_id)
        content = build_docx(
            review,
            template=chosen,
            branding=branding,
            layout=word_layout_key,
            remediation_tasks=remediation_tasks,
            revision_checks=revision_checks,
        )
    else:
        content = build_pdf(
            review,
            template=chosen,
            branding=branding,
            remediation_tasks=remediation_tasks,
            revision_checks=revision_checks,
        )

    stem = Path(review.document_filename or "report").stem or "report"
    return RenderedReport(
        content=content,
        format=format,
        template=chosen,
        template_label=TEMPLATE_LABELS[chosen],
        filename=report_filename(stem, chosen, format),
        media_type=MEDIA_TYPES[format],
        word_layout=word_layout_key,
    )
