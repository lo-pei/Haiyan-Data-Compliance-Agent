"""审查结果的读模型装配：内部路由与开放接口共用，保证两处口径一致。"""

from idca.api.schemas import FindingRead, ReviewRead
from idca.knowledge.profile import is_coverage_gap
from idca.platform.models import Review


def findings_read(
    review: Review,
    remediation: dict[str, tuple[str, str]] | None = None,
) -> list[FindingRead]:
    """逐条标注是否为覆盖缺口，并装配由该结论生成的整改任务（如有）。

    后端与报告共用同一口径；开放接口不传 `remediation`，不暴露整改内部状态。
    """
    profile = review.document_profile or {}
    items: list[FindingRead] = []
    for finding in review.findings:
        item = FindingRead.model_validate(finding)
        item.is_gap = is_coverage_gap(finding.category, profile)
        linked = (remediation or {}).get(finding.id)
        if linked is not None:
            item.remediation_task_id, item.remediation_status = linked
        items.append(item)
    return items


def review_read(
    review: Review,
    remediation: dict[str, tuple[str, str]] | None = None,
) -> ReviewRead:
    findings = findings_read(review, remediation)
    data = ReviewRead.model_validate(review)
    data.findings = findings
    data.gap_count = sum(1 for item in findings if item.is_gap)
    return data
