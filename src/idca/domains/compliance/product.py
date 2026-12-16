"""产品/平台合规审查：抓取取证 → 页面观测 → 隐私政策内容审查（复用审查流水线）→ 报告。

政策/粘贴正文通过 `DocumentService.create_from_text` 建档，再用 `ReviewService.create`
入队到既有 worker；产品级结论在关联审查终态后「惰性定稿」（条件更新，幂等）。
独立复核意见（只出意见、不改结论）由复核通道写入 `product_reviewer_notes`（CR-192）。

口径：报告结论基于公开可观测信息与隐私政策文本，不构成法律意见；页面观测是
启发式的，不等于产品实际的数据处理行为。
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from idca.domains.compliance.product_observations import (
    VERDICT_LABELS,
    PageEvidence,
    derive_verdict,
    observe,
)
from idca.domains.documents.service import DocumentService
from idca.domains.reviews.report import (
    ReportBranding,
    add_docx_cover,
    add_docx_page_footer,
    apply_docx_layout,
    word_layout,
)
from idca.domains.reviews.service import ReviewService
from idca.knowledge.profile import is_coverage_gap
from idca.llm.product_reviewer import PROMPT_VERSION as REVIEWER_PROMPT_VERSION
from idca.llm.product_reviewer import ProductReviewerChannel
from idca.platform.config import get_settings
from idca.platform.errors import InvalidPayloadError, ModelUnavailableError, NotFoundError
from idca.platform.models import (
    Document,
    ProductObservation,
    ProductReview,
    ProductReviewerNote,
    Review,
    new_id,
)
from idca.platform.pdf import add_pdf_cover, make_pdf
from idca.platform.webfetch import FetchedPage, FetchError, fetch_page

Fetcher = Callable[[str], Awaitable[FetchedPage]]

SEVERITY_LABELS = {"high": "高", "medium": "中", "low": "低"}
SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}
OBS_STATUS_LABELS = {
    "present": "已观察到",
    "absent": "未观察到",
    "warning": "异常",
    "unknown": "无法观测",
}
SOURCE_LABELS = {"rule": "规则通道", "llm": "语义通道", "both": "规则 + 语义"}
DECISION_LABELS = {"pending": "待复核", "accepted": "已采纳", "rejected": "已驳回"}
STANCE_LABELS = {"support": "支持", "question": "质疑", "supplement": "补充"}
FETCH_LABELS = {"ok": "抓取成功", "failed": "抓取失败", "skipped": "未抓取"}
REVIEW_STATUS_LABELS = {
    "pending": "排队中",
    "running": "审查中",
    "completed": "已完成",
    "failed": "失败",
}

DISCLAIMER_LINES = (
    "本报告基于用户提供的网址/正文与抓取时点的公开可观测信息生成：",
    "（1）静态抓取不执行 JavaScript，页面动态渲染的链接、同意组件与表单可能未被观测到；",
    "（2）页面观测是启发式的，只描述「页面上能看到什么」，不等于产品的实际数据处理行为；",
    "（3）隐私政策内容审查基于内置规则集（关键词级）+ 语义通道（可选），需人工复核兜底；",
    "（4）本报告不构成法律意见，最终合规判断由合规人员或专业机构作出。",
)


@dataclass
class ProductDetail:
    product: ProductReview
    observations: list[ProductObservation]
    review: Review | None
    reviewer_notes: list[ProductReviewerNote]


@dataclass
class ReviewerRun:
    run_id: str
    model: str
    prompt_version: str
    notes: list[ProductReviewerNote]


@dataclass
class _Evidence:
    """一次取证的结果：抓取、政策发现与页面观测（创建与重试共用）。"""

    page: FetchedPage | None
    fetch_status: str
    fetch_error: str
    policy_url: str
    policy_status: str
    policy_text: str
    policy_sha: str
    policy_at: datetime | None
    observations: list[dict]
    content_warning: str


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")


# ---------- 留存清理 ----------


async def purge_products(session: AsyncSession, *, days: int, dry_run: bool = False) -> int:
    """清理创建时间早于保留期的产品审查（连带观测与复核意见）。

    关联的文档与审查记录**不动**：它们由审查留存策略单独管理，避免一次清理
    误删仍在使用的审查证据。
    """
    if days <= 0:
        raise ValueError("保留天数必须大于 0")
    cutoff = datetime.now(UTC) - timedelta(days=days)
    ids = list(
        await session.scalars(
            select(ProductReview.id).where(ProductReview.created_at < cutoff)
        )
    )
    if not ids or dry_run:
        return len(ids)
    await session.execute(
        delete(ProductReviewerNote).where(ProductReviewerNote.product_review_id.in_(ids))
    )
    await session.execute(
        delete(ProductObservation).where(ProductObservation.product_review_id.in_(ids))
    )
    await session.execute(delete(ProductReview).where(ProductReview.id.in_(ids)))
    await session.commit()
    return len(ids)


def _safe_filename(value: str, limit: int = 60) -> str:
    """标题进文件名前清洗路径分隔符与控制字符，避免存储层路径注入。"""
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", value or "").strip().strip(".")
    return (cleaned or "product")[:limit]


def _observation_counts(observations) -> dict[str, int]:
    """观测严重度计数：同时支持 ORM 行与 `observe()` 返回的 dict（CR-323）。

    创建路径拿到的观测是 dict，`getattr(dict, "severity")` 恒得默认值会把
    全部观测记成 info，导致无政策路径的 verdict_basis 计数失真。
    """
    counts = {"high": 0, "medium": 0, "low": 0, "info": 0}
    for item in observations:
        if isinstance(item, dict):
            severity = item.get("severity") or "info"
        else:
            severity = getattr(item, "severity", "info")
        counts[severity] = counts.get(severity, 0) + 1
    return counts


def review_summary(detail: ProductDetail) -> dict | None:
    """内容审查摘要（数量、缺口、语义状态），供详情接口与报告复用。"""
    review = detail.review
    if review is None:
        return None
    counts = {"high": 0, "medium": 0, "low": 0}
    profile = review.document_profile or {}
    gap_count = 0
    for finding in review.findings:
        counts[finding.severity] = counts.get(finding.severity, 0) + 1
        if is_coverage_gap(finding.category, profile):
            gap_count += 1
    return {
        "review_id": review.id,
        "status": review.status,
        "findings_count": review.findings_count,
        "high": counts["high"],
        "medium": counts["medium"],
        "low": counts["low"],
        "gap_count": gap_count,
        "semantic_status": review.semantic_status,
        "rule_set_version": review.rule_set_version,
        "error": review.error,
    }


def build_reviewer_material(detail: ProductDetail) -> tuple[str, dict[str, set[str]]]:
    """组装独立复核的输入材料与可引用 key 清单（白名单以文字形式告知模型）。"""
    product = detail.product
    findings = _sorted_findings(detail)[:20]
    finding_keys = sorted({finding.rule_id for finding in findings})
    observation_keys = [item.key for item in detail.observations[:15]]
    lines: list[str] = [
        f"产品/平台：{product.title}",
        f"产品级结论：{_verdict_label(product)}",
        "",
        "可引用 target_key 清单：",
        "- conclusion: verdict",
        f"- observation: {'、'.join(observation_keys) or '（无）'}",
        f"- finding: {'、'.join(finding_keys) or '（无）'}",
        "- report: draft",
        "",
        "一、页面观测（启发式证据，非实际数据处理行为）：",
    ]
    for item in detail.observations[:15]:
        evidence = " ".join((item.evidence or "").split())[:200]
        lines.append(
            f"- {item.key}（{item.label}）：{OBS_STATUS_LABELS.get(item.status, item.status)}，"
            f"严重度 {item.severity}；证据：{evidence or '—'}"
        )
    lines += ["", "二、内容审查结论摘要："]
    if not findings:
        lines.append("- （无可引用的结论条目）")
    for finding in findings:
        quote = finding.evidences[0].quote if finding.evidences else ""
        quote = " ".join(quote.split())[:200]
        lines.append(
            f"- {finding.rule_id}（{finding.rule_name}）：严重度 {finding.severity}，"
            f"{finding.law}·{finding.article}；依据：{quote or '—'}"
        )
    lines += ["", "三、报告草稿（截取前 4000 字）：", "", report_markdown(detail)[:4000]]
    material = "\n".join(lines)
    allowed = {
        "conclusion": {"verdict"},
        "observation": set(observation_keys),
        "finding": set(finding_keys),
        "report": {"draft"},
    }
    return material, allowed


class ProductService:
    def __init__(
        self,
        session: AsyncSession,
        *,
        fetcher: Fetcher | None = None,
    ) -> None:
        self.session = session
        self.fetcher: Fetcher = fetcher or fetch_page

    # ---------- 创建 ----------

    async def create(
        self,
        tenant_id: str,
        created_by: str,
        *,
        title: str,
        created_by_id: str = "",
        url: str = "",
        pasted_text: str = "",
    ) -> str:
        settings = get_settings()
        title = (title or "").strip()
        if not title:
            raise InvalidPayloadError("产品名称不能为空")
        if len(title) > 200:
            raise InvalidPayloadError("产品名称不能超过 200 字")
        url = (url or "").strip()
        pasted = (pasted_text or "").strip()
        if len(pasted) > settings.product_pasted_max_chars:
            raise InvalidPayloadError(
                f"粘贴正文过长（上限 {settings.product_pasted_max_chars} 字符）"
            )
        if not url and not pasted:
            raise InvalidPayloadError("请提供产品网址，或粘贴页面正文/产品描述")
        if url and not url.startswith(("http://", "https://")):
            raise InvalidPayloadError("网址需以 http:// 或 https:// 开头")

        ev = await self._collect_evidence(url=url, pasted=pasted)
        product = ProductReview(
            tenant_id=tenant_id,
            title=title,
            input_url=url[:1024],
            status="pending",
            verdict="",
            verdict_basis={},
            reviewer_status="none",
            created_by=created_by[:120],
        )
        self.session.add(product)
        await self.session.flush()
        self._assign_evidence(product, ev, url=url)
        await self._sync_observations(product, tenant_id, ev.observations)
        self.session.add(product)
        await self._ingest_and_enqueue(
            product,
            tenant_id,
            title=title,
            review_text=ev.policy_text or pasted,
            is_policy=bool(ev.policy_text),
            observations=ev.observations,
            created_by=created_by,
            created_by_id=created_by_id,
        )
        await self.session.commit()
        return product.id

    async def _collect_evidence(self, *, url: str, pasted: str) -> _Evidence:
        """抓取 + 政策发现 + 观测：创建与重试共用同一条取证管线。"""
        page: FetchedPage | None = None
        fetch_status = "skipped"
        fetch_error = ""
        if url:
            try:
                page = await self.fetcher(url)
                fetch_status = "ok"
            except FetchError as exc:
                fetch_status, fetch_error = "failed", str(exc)[:500]
                if not pasted:
                    raise InvalidPayloadError(
                        f"网页抓取失败：{exc}。可粘贴页面正文后重试。"
                    ) from exc
            except Exception as exc:  # 抓取器之外的意外异常一律按失败处理
                fetch_status, fetch_error = "failed", str(exc)[:500]
                if not pasted:
                    raise InvalidPayloadError("网页抓取失败，可粘贴页面正文后重试。") from exc

        policy_url = ""
        policy_status = "unknown"
        policy_text = ""
        policy_sha = ""
        policy_at: datetime | None = None
        if page is not None:
            candidates = page.facts.policy_candidates
            if candidates:
                policy_url = candidates[0][:1024]
                try:
                    policy_page = await self.fetcher(candidates[0])
                    if len(policy_page.text.strip()) >= 500:
                        policy_status = "fetched"
                        policy_text = policy_page.text
                        policy_sha = policy_page.sha256
                        policy_at = policy_page.fetched_at
                    else:
                        policy_status = "failed"
                except FetchError:
                    policy_status = "failed"
                except Exception:  # 政策页抓取的意外异常按「不可达」处理，不影响主流程
                    policy_status = "failed"
            else:
                policy_status = "absent"

        evidence = PageEvidence(
            final_url=page.final_url if page else "",
            text=page.text if page else pasted,
            facts=page.facts if page else None,
            policy_status=policy_status if page else "unknown",
            policy_url=policy_url,
            pasted=page is None,
        )
        content_warning = ""
        if page is not None and len(page.text.strip()) < 200:
            content_warning = "页面正文过短，可能为 SPA 或需登录，建议粘贴页面正文后重试"
        return _Evidence(
            page=page,
            fetch_status=fetch_status,
            fetch_error=fetch_error,
            policy_url=policy_url,
            policy_status=policy_status if page else "unknown",
            policy_text=policy_text,
            policy_sha=policy_sha,
            policy_at=policy_at,
            observations=observe(evidence),
            content_warning=content_warning,
        )

    def _assign_evidence(self, product: ProductReview, ev: _Evidence, *, url: str) -> None:
        page = ev.page
        product.input_url = url[:1024]
        product.final_url = (page.final_url if page else "")[:1024]
        product.source_kind = "url" if page else "pasted"
        product.fetch_status = ev.fetch_status
        product.fetch_error = ev.fetch_error
        product.http_status = page.http_status if page else 0
        product.fetched_at = page.fetched_at if page else None
        product.html_sha256 = page.sha256 if page else ""
        product.snapshot_gzip = page.gzip_bytes if page else None
        product.snapshot_bytes = len(page.body) if page else 0
        product.fetch_meta = (
            {
                "redirects": page.redirects,
                "content_type": page.content_type,
                "charset": page.charset,
                "elapsed_ms": page.elapsed_ms,
            }
            if page
            else {}
        )
        product.page_title = (page.facts.title if page else "")[:255]
        product.page_text_chars = len(page.text) if page else 0
        product.policy_found = bool(ev.policy_url)
        product.policy_url = ev.policy_url
        product.policy_status = ev.policy_status
        product.policy_sha256 = ev.policy_sha
        product.policy_fetched_at = ev.policy_at
        product.content_warning = ev.content_warning

    async def _sync_observations(
        self, product: ProductReview, tenant_id: str, observations: list[dict]
    ) -> None:
        """重试时替换旧观测：先删后插，保证观测集合与本次取证一致。"""
        await self.session.execute(
            delete(ProductObservation).where(
                ProductObservation.product_review_id == product.id
            )
        )
        for item in observations:
            self.session.add(
                ProductObservation(
                    tenant_id=tenant_id,
                    product_review_id=product.id,
                    key=item["key"],
                    label=item["label"],
                    status=item["status"],
                    severity=item["severity"],
                    evidence=item["evidence"],
                    detail=item["detail"],
                    heuristic=item["heuristic"],
                    false_positive_hint=item["false_positive_hint"],
                )
            )

    async def _ingest_and_enqueue(
        self,
        product: ProductReview,
        tenant_id: str,
        *,
        title: str,
        review_text: str,
        is_policy: bool,
        observations: list[dict],
        created_by: str,
        created_by_id: str,
    ) -> None:
        product.verdict = ""
        product.verdict_basis = {}
        if review_text.strip():
            filename = f"{_safe_filename(title)}-{'隐私政策' if is_policy else '页面正文'}.md"
            document = await DocumentService(self.session).create_from_text(
                tenant_id,
                filename,
                review_text,
                "full" if is_policy else "fragment",
            )
            if document.status != "parsed":
                product.status = "failed"
                product.fetch_error = f"正文解析失败：{document.error or '未知原因'}"
            else:
                review = await ReviewService(self.session).create(
                    tenant_id,
                    document.id,
                    created_by=created_by_id or created_by[:36],
                    enqueue=True,
                )
                product.document_id = document.id
                product.review_id = review.id
                product.status = "running"
        else:
            product.verdict = derive_verdict(observations, [])
            product.verdict_basis = {
                "generated_at": datetime.now(UTC).isoformat(),
                "findings": {},
                "observations": _observation_counts(observations),
                "policy_status": product.policy_status,
                "note": "未发现可审查的隐私政策文本，结论仅基于页面观测",
            }
            product.status = "completed"

    async def retry(
        self,
        tenant_id: str,
        product_id: str,
        *,
        created_by: str,
        created_by_id: str = "",
    ) -> str:
        """重试失败的产品审查：优先复用已解析文档重建审查，否则重新取证。"""
        product = await self._row(tenant_id, product_id)
        if product.status != "failed":
            raise InvalidPayloadError("仅失败的产品审查可重试")
        # 分支一：内容审查失败且原文档仍可用 → 只重建审查
        if product.review_id and product.document_id:
            review = await self.session.get(Review, product.review_id)
            document = await self.session.get(Document, product.document_id)
            if (
                (review is None or review.status == "failed")
                and document is not None
                and document.status == "parsed"
                and document.segments
            ):
                new_review = await ReviewService(self.session).create(
                    tenant_id,
                    document.id,
                    created_by=created_by_id or created_by[:36],
                    enqueue=True,
                )
                product.review_id = new_review.id
                product.status = "running"
                product.fetch_error = ""
                product.verdict = ""
                product.verdict_basis = {}
                await self.session.commit()
                return product.id
        # 分支二：有网址 → 重新抓取取证（粘贴正文不落库，无法复用）
        if product.input_url:
            product.status = "pending"
            product.fetch_error = ""
            ev = await self._collect_evidence(url=product.input_url, pasted="")
            self._assign_evidence(product, ev, url=product.input_url)
            await self._sync_observations(product, tenant_id, ev.observations)
            await self._ingest_and_enqueue(
                product,
                tenant_id,
                title=product.title,
                review_text=ev.policy_text,
                is_policy=bool(ev.policy_text),
                observations=ev.observations,
                created_by=created_by,
                created_by_id=created_by_id,
            )
            await self.session.commit()
            return product.id
        raise InvalidPayloadError("该产品审查没有可重试的网址或可复用正文，请重新发起")

    # ---------- 查询与惰性定稿 ----------

    async def _with_observations(self, product: ProductReview) -> ProductReview:
        """确保观测关系已加载（identity map 命中时 selectin 不会自动补载）。"""
        from sqlalchemy import inspect as sa_inspect

        if "observations" in sa_inspect(product).unloaded:
            await self.session.refresh(product, ["observations"])
        return product

    async def _row(self, tenant_id: str, product_id: str) -> ProductReview:
        product = await self.session.get(ProductReview, product_id)
        if product is None or product.tenant_id != tenant_id:
            raise NotFoundError("产品审查不存在")
        return await self._with_observations(product)

    async def list_products(
        self,
        tenant_id: str,
        *,
        status: str | None = None,
        keyword: str | None = None,
        verdict: str | None = None,
        fetch_status: str | None = None,
        reviewer_status: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[ProductReview], int]:
        conditions = [ProductReview.tenant_id == tenant_id]
        if status:
            conditions.append(ProductReview.status == status)
        text = (keyword or "").strip()
        if text:
            conditions.append(ProductReview.title.ilike(f"%{text}%"))
        # verdict 用 is not None 判断：空串代表「结论未定稿」，需要精确命中
        if verdict is not None:
            conditions.append(ProductReview.verdict == verdict)
        if fetch_status:
            conditions.append(ProductReview.fetch_status == fetch_status)
        if reviewer_status:
            conditions.append(ProductReview.reviewer_status == reviewer_status)
        total = await self.session.scalar(
            select(func.count()).select_from(ProductReview).where(*conditions)
        )
        rows = list(
            await self.session.scalars(
                select(ProductReview)
                .where(*conditions)
                .order_by(ProductReview.created_at.desc())
                .limit(limit)
                .offset(offset)
            )
        )
        return rows, int(total or 0)

    async def get(self, tenant_id: str, product_id: str) -> ProductDetail:
        await self._finalize_if_needed(tenant_id, product_id)
        product = await self._row(tenant_id, product_id)
        review: Review | None = None
        if product.review_id:
            review = await self.session.get(Review, product.review_id)
            if review is not None and review.tenant_id != tenant_id:
                review = None
        notes = list(
            await self.session.scalars(
                select(ProductReviewerNote)
                .where(
                    ProductReviewerNote.product_review_id == product.id,
                    ProductReviewerNote.tenant_id == tenant_id,
                )
                .order_by(ProductReviewerNote.created_at.desc())
            )
        )
        return ProductDetail(
            product=product,
            observations=list(product.observations),
            review=review,
            reviewer_notes=notes,
        )

    async def _finalize_if_needed(self, tenant_id: str, product_id: str) -> None:
        product = await self.session.get(ProductReview, product_id)
        if product is None or product.tenant_id != tenant_id:
            return
        if product.status != "running" or not product.review_id:
            return
        product = await self._with_observations(product)
        review = await self.session.get(Review, product.review_id)
        if review is None or review.tenant_id != tenant_id:
            return
        if review.status == "completed":
            observations = list(product.observations)
            severities = [finding.severity for finding in review.findings]
            verdict = derive_verdict(
                [{"severity": item.severity} for item in observations], severities
            )
            basis = self._basis(review, observations)
            await self.session.execute(
                update(ProductReview)
                .where(
                    ProductReview.id == product.id,
                    ProductReview.tenant_id == tenant_id,
                    ProductReview.status == "running",
                    ProductReview.verdict == "",
                )
                .values(
                    status="completed",
                    verdict=verdict,
                    verdict_basis=basis,
                    updated_at=func.now(),
                )
            )
            await self.session.commit()
        elif review.status == "failed":
            await self.session.execute(
                update(ProductReview)
                .where(
                    ProductReview.id == product.id,
                    ProductReview.tenant_id == tenant_id,
                    ProductReview.status == "running",
                )
                .values(
                    status="failed",
                    fetch_error=f"内容审查失败：{review.error or '未知原因'}",
                    updated_at=func.now(),
                )
            )
            await self.session.commit()

    @staticmethod
    def _basis(review: Review, observations) -> dict:
        findings = {"high": 0, "medium": 0, "low": 0}
        for finding in review.findings:
            findings[finding.severity] = findings.get(finding.severity, 0) + 1
        return {
            "generated_at": datetime.now(UTC).isoformat(),
            "findings": findings,
            "observations": _observation_counts(observations),
            "semantic_status": review.semantic_status,
            "rule_set_version": review.rule_set_version,
        }


# ---------- 独立复核（只出意见，不改主结论） ----------

    async def run_reviewer(
        self,
        tenant_id: str,
        product_id: str,
        *,
        channel: ProductReviewerChannel,
    ) -> ReviewerRun:
        detail = await self.get(tenant_id, product_id)
        product = detail.product
        if product.status != "completed":
            raise InvalidPayloadError("内容审查尚未完成，暂不能发起独立复核")
        material, allowed = build_reviewer_material(detail)
        try:
            notes = await channel.review(material=material, allowed_keys=allowed)
        except Exception as exc:  # LLM 错误或输出结构不合法：记录失败，不落意见
            product.reviewer_status = "failed"
            product.reviewer_error = str(exc)[:500]
            product.reviewer_model = (channel.model or "")[:120]
            product.reviewer_prompt_version = REVIEWER_PROMPT_VERSION
            await self.session.commit()
            raise ModelUnavailableError("独立复核调用失败，请稍后重试") from exc

        run_id = new_id()
        now = datetime.now(UTC)
        for note in notes:
            self.session.add(
                ProductReviewerNote(
                    tenant_id=tenant_id,
                    product_review_id=product.id,
                    run_id=run_id,
                    model=(channel.model or "")[:120],
                    prompt_version=REVIEWER_PROMPT_VERSION,
                    target_type=note.target_type,
                    target_key=note.target_key,
                    stance=note.stance,
                    comment=note.comment,
                    quote=note.quote,
                )
            )
        product.reviewer_status = "ok"
        product.reviewer_error = ""
        product.reviewer_model = (channel.model or "")[:120]
        product.reviewer_prompt_version = REVIEWER_PROMPT_VERSION
        product.reviewer_reviewed_at = now
        await self.session.commit()
        rows = list(
            await self.session.scalars(
                select(ProductReviewerNote)
                .where(
                    ProductReviewerNote.product_review_id == product.id,
                    ProductReviewerNote.run_id == run_id,
                )
                .order_by(ProductReviewerNote.id)
            )
        )
        return ReviewerRun(
            run_id=run_id,
            model=channel.model or "",
            prompt_version=REVIEWER_PROMPT_VERSION,
            notes=rows,
        )


    async def acknowledge_note(
        self,
        tenant_id: str,
        product_id: str,
        note_id: str,
        *,
        actor_email: str,
        reason: str = "",
    ) -> ProductReviewerNote:
        """把一条复核意见标记为「已处理」（幂等；只留痕，不改结论）。"""
        note = await self.session.get(ProductReviewerNote, note_id)
        if (
            note is None
            or note.tenant_id != tenant_id
            or note.product_review_id != product_id
        ):
            raise NotFoundError("复核意见不存在")
        if note.acknowledged_at is None:
            note.acknowledged_at = datetime.now(UTC)
            note.acknowledged_by = (actor_email or "")[:120]
            note.acknowledged_reason = (reason or "").strip()[:200]
            await self.session.commit()
        return note

    async def acknowledge_notes(
        self,
        tenant_id: str,
        product_id: str,
        note_ids: list[str],
        *,
        actor_email: str,
        reason: str = "",
    ) -> list[ProductReviewerNote]:
        """批量标记复核意见为「已处理」：整批校验后一次提交，已处理的按幂等跳过。"""
        wanted = list(dict.fromkeys(note_ids))
        if not wanted:
            raise ValueError("至少选择一条复核意见")
        rows = list(
            await self.session.scalars(
                select(ProductReviewerNote).where(
                    ProductReviewerNote.id.in_(wanted),
                    ProductReviewerNote.tenant_id == tenant_id,
                    ProductReviewerNote.product_review_id == product_id,
                )
            )
        )
        by_id = {item.id: item for item in rows}
        if len(by_id) != len(wanted):
            raise NotFoundError("复核意见不存在")
        now = datetime.now(UTC)
        updated: list[ProductReviewerNote] = []
        for note_id in wanted:
            note = by_id[note_id]
            if note.acknowledged_at is None:
                note.acknowledged_at = now
                note.acknowledged_by = (actor_email or "")[:120]
                note.acknowledged_reason = (reason or "").strip()[:200]
            updated.append(note)
        await self.session.commit()
        return updated

    async def ignore_notes(
        self,
        tenant_id: str,
        product_id: str,
        note_ids: list[str],
        *,
        actor_email: str,
        reason: str = "",
    ) -> list[ProductReviewerNote]:
        """批量标记复核意见为「忽略」：整批校验后一次提交，已忽略的幂等跳过。"""
        wanted = list(dict.fromkeys(note_ids))
        if not wanted:
            raise ValueError("至少选择一条复核意见")
        rows = list(
            await self.session.scalars(
                select(ProductReviewerNote).where(
                    ProductReviewerNote.id.in_(wanted),
                    ProductReviewerNote.tenant_id == tenant_id,
                    ProductReviewerNote.product_review_id == product_id,
                )
            )
        )
        by_id = {item.id: item for item in rows}
        if len(by_id) != len(wanted):
            raise NotFoundError("复核意见不存在")
        now = datetime.now(UTC)
        updated: list[ProductReviewerNote] = []
        for note_id in wanted:
            note = by_id[note_id]
            if note.ignored_at is None:
                note.ignored_at = now
                note.ignored_by = (actor_email or "")[:120]
                note.ignored_reason = (reason or "").strip()[:200]
            updated.append(note)
        await self.session.commit()
        return updated

    async def unignore_notes(
        self,
        tenant_id: str,
        product_id: str,
        note_ids: list[str],
    ) -> list[ProductReviewerNote]:
        """撤销「忽略」：整批校验后一次提交，未忽略的按幂等跳过。

        撤销只清空忽略标记（行上不留撤销人，操作留痕见审计
        `product_reviewer_notes_unignored`）；「已处理」标记互不影响。
        """
        wanted = list(dict.fromkeys(note_ids))
        if not wanted:
            raise ValueError("至少选择一条复核意见")
        rows = list(
            await self.session.scalars(
                select(ProductReviewerNote).where(
                    ProductReviewerNote.id.in_(wanted),
                    ProductReviewerNote.tenant_id == tenant_id,
                    ProductReviewerNote.product_review_id == product_id,
                )
            )
        )
        by_id = {item.id: item for item in rows}
        if len(by_id) != len(wanted):
            raise NotFoundError("复核意见不存在")
        updated: list[ProductReviewerNote] = []
        for note_id in wanted:
            note = by_id[note_id]
            if note.ignored_at is not None:
                note.ignored_at = None
                note.ignored_by = ""
                note.ignored_reason = ""
            updated.append(note)
        await self.session.commit()
        return updated

    async def unacknowledge_notes(
        self,
        tenant_id: str,
        product_id: str,
        note_ids: list[str],
    ) -> list[ProductReviewerNote]:
        """撤销「已处理」：整批校验后一次提交，未处理的按幂等跳过。

        撤销只清空处理标记（行上不留撤销人，操作留痕见审计
        `product_reviewer_notes_unacknowledged`）；「忽略」标记互不影响。
        """
        wanted = list(dict.fromkeys(note_ids))
        if not wanted:
            raise ValueError("至少选择一条复核意见")
        rows = list(
            await self.session.scalars(
                select(ProductReviewerNote).where(
                    ProductReviewerNote.id.in_(wanted),
                    ProductReviewerNote.tenant_id == tenant_id,
                    ProductReviewerNote.product_review_id == product_id,
                )
            )
        )
        by_id = {item.id: item for item in rows}
        if len(by_id) != len(wanted):
            raise NotFoundError("复核意见不存在")
        updated: list[ProductReviewerNote] = []
        for note_id in wanted:
            note = by_id[note_id]
            if note.acknowledged_at is not None:
                note.acknowledged_at = None
                note.acknowledged_by = ""
                note.acknowledged_reason = ""
            updated.append(note)
        await self.session.commit()
        return updated


# ---------- 报告生成 ----------


def _verdict_label(product: ProductReview) -> str:
    return VERDICT_LABELS.get(product.verdict, "未定稿")


def _sorted_findings(detail: ProductDetail):
    if detail.review is None:
        return []
    return sorted(
        detail.review.findings,
        key=lambda finding: (SEVERITY_ORDER.get(finding.severity, 9), finding.rule_id),
    )


def _basic_rows(detail: ProductDetail) -> list[tuple[str, str]]:
    product = detail.product
    source = "在线抓取" if product.source_kind == "url" else "粘贴正文"
    if product.source_kind == "pasted" and product.fetch_status == "failed":
        source = "粘贴正文（网页抓取失败）"
    fetched_at = (
        product.fetched_at.strftime("%Y-%m-%d %H:%M UTC") if product.fetched_at else "—"
    )
    rows = [
        ("审查编号", product.id),
        ("产品/平台", product.title),
        ("输入网址", product.input_url or "—"),
        ("最终网址", product.final_url or "—"),
        ("证据来源", source),
        ("抓取状态", FETCH_LABELS.get(product.fetch_status, product.fetch_status)),
        ("抓取时间", fetched_at),
        ("HTTP 状态", str(product.http_status) if product.http_status else "—"),
        ("快照 SHA-256", product.html_sha256 or "—"),
        ("快照大小", f"{product.snapshot_bytes} 字节" if product.snapshot_bytes else "—"),
        ("页面标题", product.page_title or "—"),
        ("页面正文长度", f"{product.page_text_chars} 字符"),
        ("隐私政策地址", product.policy_url or "—"),
        ("隐私政策状态", product.policy_status),
        ("生成时间", _now()),
    ]
    if product.content_warning:
        rows.append(("内容提示", product.content_warning))
    return rows


def _conclusion_lines(detail: ProductDetail) -> list[str]:
    product = detail.product
    basis = product.verdict_basis or {}
    lines = [f"产品级结论：{_verdict_label(product)}"]
    note = basis.get("note")
    if note:
        lines.append(str(note))
    findings = basis.get("findings") or {}
    if findings:
        lines.append(
            "内容审查计数：高 {}/中 {}/低 {}".format(
                findings.get("high", 0), findings.get("medium", 0), findings.get("low", 0)
            )
        )
    observations = basis.get("observations") or {}
    if observations:
        lines.append(
            "观测计数：高 {}/中 {}/低 {}/提示 {}".format(
                observations.get("high", 0),
                observations.get("medium", 0),
                observations.get("low", 0),
                observations.get("info", 0),
            )
        )
    lines.append("该结论不宣称法律定性；「未发现明显问题」不代表合规。")
    return lines


def _review_section_lines(detail: ProductDetail) -> list[str]:
    if detail.review is None:
        return [
            "未发现可审查的隐私政策文本，内容审查未执行。",
            "建议在被审查产品页面补充公开发布的隐私政策后重新发起审查。",
        ]
    review = detail.review
    summary = review_summary(detail) or {}
    lines = [
        "规则集 {} · 语义通道 {} · 结论 {} 条（高 {}/中 {}/低 {}，缺口 {}）".format(
            review.rule_set_version or "—",
            {"disabled": "未启用", "ok": "已启用", "failed": "调用失败已降级"}.get(
                review.semantic_status, review.semantic_status or "—"
            ),
            summary.get("findings_count", 0),
            summary.get("high", 0),
            summary.get("medium", 0),
            summary.get("low", 0),
            summary.get("gap_count", 0),
        )
    ]
    if review.status == "failed":
        lines.append(f"内容审查失败：{review.error or '未知原因'}；可重试后重新导出。")
    return lines


def _reviewer_section_lines(detail: ProductDetail) -> list[str]:
    if not detail.reviewer_notes:
        return ["尚未执行独立复核。"]
    product = detail.product
    model = product.reviewer_model or "—"
    prompt_version = product.reviewer_prompt_version or "—"
    acked_count = sum(
        1
        for note in detail.reviewer_notes
        if note.acknowledged_at and not note.ignored_at
    )
    ignored_count = sum(1 for note in detail.reviewer_notes if note.ignored_at)
    lines = [
        f"复核模型：{model}（Prompt {prompt_version}）",
        "复核意见由 AI 生成，仅供参考，不改变主结论；最终裁决人为合规人员。",
        f"意见处理：已处理 {acked_count} / 已忽略 {ignored_count} / "
        f"共 {len(detail.reviewer_notes)} 条。",
        "",
    ]
    for note in detail.reviewer_notes:
        if note.ignored_at:
            handled = (
                f"已忽略 · {note.ignored_by or '—'} · "
                f"{note.ignored_at.strftime('%Y-%m-%d %H:%M UTC')}"
            )
            if note.ignored_reason:
                handled += f" · 原因：{note.ignored_reason}"
        elif note.acknowledged_at:
            handled = (
                f"已处理 · {note.acknowledged_by or '—'} · "
                f"{note.acknowledged_at.strftime('%Y-%m-%d %H:%M UTC')}"
            )
            if note.acknowledged_reason:
                handled += f" · 原因：{note.acknowledged_reason}"
        else:
            handled = "未处理"
        lines.append(
            f"- [{STANCE_LABELS.get(note.stance, note.stance)}] "
            f"（{note.target_type}:{note.target_key}）{note.comment}（{handled}）"
        )
    return lines


def _suggestion_lines(detail: ProductDetail) -> list[str]:
    if detail.review is None:
        return ["—"]
    suggestions: list[str] = []
    for finding in _sorted_findings(detail):
        if finding.suggestion and finding.suggestion not in suggestions:
            suggestions.append(finding.suggestion)
        if len(suggestions) >= 10:
            break
    return suggestions or ["—"]


def report_markdown(detail: ProductDetail) -> str:
    """Markdown 版产品审查报告：证据来源、口径、结论、观测、内容审查、复核意见。"""
    product = detail.product
    lines = [
        f"# 产品/平台个人信息保护合规审查报告 · {product.title}",
        "",
        "## 一、基本信息与证据来源",
        "",
        "| 项 | 值 |",
        "| --- | --- |",
    ]
    lines += [f"| {label} | {value} |" for label, value in _basic_rows(detail)]
    lines += ["", "## 二、口径与免责声明", ""]
    lines += [f"- {line}" for line in DISCLAIMER_LINES]
    lines += ["", "## 三、产品级结论", ""]
    lines += [f"- {line}" for line in _conclusion_lines(detail)]
    lines += ["", "## 四、页面可观测事实", ""]
    lines += ["| 观测项 | 结果 | 严重度 | 证据 |", "| --- | --- | --- | --- |"]
    for item in detail.observations:
        lines.append(
            f"| {item.label} | {OBS_STATUS_LABELS.get(item.status, item.status)} "
            f"| {SEVERITY_LABELS.get(item.severity, item.severity)} | "
            f"{item.evidence or '—'} |"
        )
    lines += ["", "观测方法与误报提示：", ""]
    for item in detail.observations:
        lines.append(
            f"- {item.label}：启发式＝{item.heuristic}；误报提示＝{item.false_positive_hint}"
        )
    lines += ["", "## 五、隐私政策内容审查", ""]
    lines += [f"- {line}" for line in _review_section_lines(detail)]
    findings = _sorted_findings(detail)
    if findings:
        lines += [
            "",
            "| 严重度 | 分类 | 规则 | 法条 | 判定来源 | 复核状态 | 原文引用 |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
        for finding in findings:
            quote = finding.evidences[0].quote if finding.evidences else ""
            quote = " ".join(quote.split())[:80]
            lines.append(
                f"| {SEVERITY_LABELS.get(finding.severity, finding.severity)} "
                f"| {finding.category} | {finding.rule_id} | {finding.law}·{finding.article} "
                f"| {SOURCE_LABELS.get(finding.source, finding.source)} "
                f"| {DECISION_LABELS.get(finding.status, finding.status)} | {quote or '—'} |"
            )
    lines += ["", "## 六、独立复核意见", ""]
    # 意见行自带「- 」前缀，只给不带前缀的元信息行补项目符号，避免「- - 」（CR-323）
    lines += [
        line if not line or line.startswith("- ") else f"- {line}"
        for line in _reviewer_section_lines(detail)
    ]
    lines += ["", "## 七、建议与后续", ""]
    lines += [f"- {line}" for line in _suggestion_lines(detail)]
    lines += ["", "## 附录：报告局限", ""]
    lines += [
        "- 快照仅代表抓取时点的页面状态；页面改版后需重新发起审查。",
        "- 观测项只覆盖页面可静态观测的事实，Cookie/同意组件、动态加载的表单与脚本可能漏检。",
        "- 报告不包含对产品后台数据处理行为的核查，如需结论性判断请结合技术检测与法务意见。",
    ]
    return "\n".join(lines)


def report_docx(
    detail: ProductDetail,
    *,
    branding: ReportBranding | None = None,
    layout: str = "classic",
) -> bytes:
    """Word 版产品审查报告：封面 + 与 Markdown 同构的章节。"""
    from io import BytesIO

    from docx import Document as DocxDocument

    brand = branding or ReportBranding()
    product = detail.product
    document = DocxDocument()
    apply_docx_layout(document, word_layout(layout))
    section = document.sections[0]
    section.different_first_page_header_footer = True
    section.header.paragraphs[0].text = brand.footer
    add_docx_page_footer(section.footer.paragraphs[0], brand)
    add_docx_cover(
        document,
        brand,
        title="产品/平台个人信息保护合规审查报告",
        subtitle=product.title,
        meta_lines=[f"结论：{_verdict_label(product)}　生成时间：{_now()}"],
    )
    document.add_page_break()
    document.add_heading(f"产品/平台个人信息保护合规审查报告 · {product.title}", level=0)

    document.add_heading("一、基本信息与证据来源", level=1)
    overview = document.add_table(rows=0, cols=2)
    overview.style = "Table Grid"
    for label, value in _basic_rows(detail):
        cells = overview.add_row().cells
        cells[0].text = label
        cells[1].text = value

    document.add_heading("二、口径与免责声明", level=1)
    for line in DISCLAIMER_LINES:
        document.add_paragraph(line, style="List Bullet")

    document.add_heading("三、产品级结论", level=1)
    for line in _conclusion_lines(detail):
        document.add_paragraph(line, style="List Bullet")

    document.add_heading("四、页面可观测事实", level=1)
    obs_table = document.add_table(rows=1, cols=4)
    obs_table.style = "Table Grid"
    header = obs_table.rows[0].cells
    for index, text in enumerate(("观测项", "结果", "严重度", "证据")):
        header[index].text = text
    for item in detail.observations:
        cells = obs_table.add_row().cells
        cells[0].text = item.label
        cells[1].text = OBS_STATUS_LABELS.get(item.status, item.status)
        cells[2].text = SEVERITY_LABELS.get(item.severity, item.severity)
        cells[3].text = item.evidence or "—"
    document.add_paragraph("观测方法与误报提示：")
    for item in detail.observations:
        document.add_paragraph(
            f"{item.label}：启发式＝{item.heuristic}；误报提示＝{item.false_positive_hint}",
            style="List Bullet",
        )

    document.add_heading("五、隐私政策内容审查", level=1)
    for line in _review_section_lines(detail):
        document.add_paragraph(line, style="List Bullet")
    findings = _sorted_findings(detail)
    if findings:
        table = document.add_table(rows=1, cols=7)
        table.style = "Table Grid"
        header = table.rows[0].cells
        for index, text in enumerate(
            ("严重度", "分类", "规则", "法条", "判定来源", "复核状态", "原文引用")
        ):
            header[index].text = text
        for finding in findings:
            quote = finding.evidences[0].quote if finding.evidences else ""
            quote = " ".join(quote.split())[:80]
            cells = table.add_row().cells
            cells[0].text = SEVERITY_LABELS.get(finding.severity, finding.severity)
            cells[1].text = finding.category
            cells[2].text = finding.rule_id
            cells[3].text = f"{finding.law}·{finding.article}"
            cells[4].text = SOURCE_LABELS.get(finding.source, finding.source)
            cells[5].text = DECISION_LABELS.get(finding.status, finding.status)
            cells[6].text = quote or "—"

    document.add_heading("六、独立复核意见", level=1)
    for line in _reviewer_section_lines(detail):
        if line:
            document.add_paragraph(line, style="List Bullet")

    document.add_heading("七、建议与后续", level=1)
    for line in _suggestion_lines(detail):
        document.add_paragraph(line, style="List Bullet")

    document.add_heading("附录：报告局限", level=1)
    for line in (
        "快照仅代表抓取时点的页面状态；页面改版后需重新发起审查。",
        "观测项只覆盖页面可静态观测的事实，动态加载内容可能漏检。",
        "报告不包含对产品后台数据处理行为的核查。",
    ):
        document.add_paragraph(line, style="List Bullet")

    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def report_pdf(
    detail: ProductDetail, *, branding: ReportBranding | None = None
) -> bytes:
    """PDF 版产品审查报告：结构与 Word 版一致；字体不可用时不生成文件。"""
    brand = branding or ReportBranding()
    product = detail.product

    pdf = make_pdf(brand.footer, cover=True)
    add_pdf_cover(
        pdf,
        org_name=brand.org_name,
        title="产品/平台个人信息保护合规审查报告",
        subtitle=product.title,
        meta_lines=[f"结论：{_verdict_label(product)}　生成时间：{_now()}"],
        confidential=brand.confidential,
        recipient=brand.recipient,
        note=brand.note,
    )
    pdf.add_page()

    def section_title(text: str) -> None:
        pdf.set_font("cjk", size=12)
        pdf.multi_cell(0, 7, text, new_x="LMARGIN", new_y="NEXT")

    def body(text: str, size: int = 9) -> None:
        pdf.set_font("cjk", size=size)
        pdf.multi_cell(0, 6, text, new_x="LMARGIN", new_y="NEXT")

    section_title("一、基本信息与证据来源")
    with pdf.table(col_widths=(1, 2), first_row_as_headings=False) as table:
        for label, value in _basic_rows(detail):
            row = table.row()
            row.cell(label)
            row.cell(value)
    pdf.ln(3)

    section_title("二、口径与免责声明")
    for line in DISCLAIMER_LINES:
        body(f"· {line}")
    pdf.ln(2)

    section_title("三、产品级结论")
    for line in _conclusion_lines(detail):
        body(f"· {line}")
    pdf.ln(2)

    section_title("四、页面可观测事实")
    with pdf.table(col_widths=(2, 1, 1, 4), first_row_as_headings=False) as table:
        row = table.row()
        for text in ("观测项", "结果", "严重度", "证据"):
            row.cell(text)
        for item in detail.observations:
            row = table.row()
            row.cell(item.label)
            row.cell(OBS_STATUS_LABELS.get(item.status, item.status))
            row.cell(SEVERITY_LABELS.get(item.severity, item.severity))
            row.cell(item.evidence or "—")
    pdf.ln(2)
    for item in detail.observations:
        body(f"· {item.label}：启发式＝{item.heuristic}；误报提示＝{item.false_positive_hint}")
    pdf.ln(2)

    section_title("五、隐私政策内容审查")
    for line in _review_section_lines(detail):
        body(f"· {line}")
    findings = _sorted_findings(detail)
    if findings:
        with pdf.table(col_widths=(1, 2, 2, 3, 2, 2), first_row_as_headings=False) as table:
            row = table.row()
            for text in ("严重度", "分类", "规则", "法条", "来源", "复核"):
                row.cell(text)
            for finding in findings:
                row = table.row()
                row.cell(SEVERITY_LABELS.get(finding.severity, finding.severity))
                row.cell(finding.category)
                row.cell(finding.rule_id)
                row.cell(f"{finding.law}·{finding.article}")
                row.cell(SOURCE_LABELS.get(finding.source, finding.source))
                row.cell(DECISION_LABELS.get(finding.status, finding.status))
    pdf.ln(3)

    section_title("六、独立复核意见")
    for line in _reviewer_section_lines(detail):
        if line:
            body(f"· {line}")
    pdf.ln(2)

    section_title("七、建议与后续")
    for line in _suggestion_lines(detail):
        body(f"· {line}")
    pdf.ln(2)

    section_title("附录：报告局限")
    body("· 快照仅代表抓取时点的页面状态；页面改版后需重新发起审查。")
    body("· 观测项只覆盖页面可静态观测的事实，动态加载内容可能漏检。")
    body("· 报告不包含对产品后台数据处理行为的核查。")

    return bytes(pdf.output())