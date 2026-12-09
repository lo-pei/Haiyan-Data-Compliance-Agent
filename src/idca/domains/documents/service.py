from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.knowledge import parser, segmenter
from idca.platform.errors import AppError, NotFoundError
from idca.platform.models import Document, Segment
from idca.platform.storage import LocalStorage, sha256_of

SCOPES = {"auto", "full", "fragment"}


class DocumentService:
    def __init__(self, session: AsyncSession, storage: LocalStorage | None = None) -> None:
        self.session = session
        self.storage = storage or LocalStorage()

    async def ingest(
        self,
        tenant_id: str,
        filename: str,
        content_type: str,
        data: bytes,
        declared_scope: str = "auto",
    ) -> Document:
        if declared_scope not in SCOPES:
            raise AppError("文档类型无效，可选 auto、full 或 fragment")
        document = Document(
            tenant_id=tenant_id,
            filename=filename,
            content_type=content_type,
            size_bytes=len(data),
            sha256=sha256_of(data),
            declared_scope=declared_scope,
        )
        self.session.add(document)
        await self.session.flush()

        document.storage_path = str(self.storage.save(tenant_id, document.id, filename, data))

        try:
            parsed = parser.parse(data, filename)
        except Exception as exc:  # 解析失败不阻断上传，落库为 failed 供人工排查
            document.status = "failed"
            document.error = str(exc)
            await self.session.commit()
            await self.session.refresh(document)
            return document

        for draft in segmenter.split(parsed.text):
            self.session.add(
                Segment(
                    tenant_id=tenant_id,
                    document_id=document.id,
                    index=draft.index,
                    heading=draft.heading,
                    text=draft.text,
                    char_start=draft.char_start,
                    char_end=draft.char_end,
                )
            )

        document.status = "parsed"
        document.page_count = parsed.page_count
        document.char_count = len(parsed.text)
        await self.session.commit()
        await self.session.refresh(document)
        return document

    async def create_from_text(
        self,
        tenant_id: str,
        filename: str,
        text: str,
        declared_scope: str = "auto",
    ) -> Document:
        """把已抓取/粘贴的纯文本按 Markdown 建档，走与上传一致的解析/切分/状态流程。"""
        payload = (text or "").replace("\r\n", "\n")
        if not payload.strip():
            raise AppError("正文为空，无法建档")
        return await self.ingest(
            tenant_id,
            filename,
            "text/markdown; charset=utf-8",
            payload.encode("utf-8"),
            declared_scope,
        )

    async def get(self, tenant_id: str, document_id: str) -> Document:
        result = await self.session.execute(
            select(Document).where(Document.id == document_id, Document.tenant_id == tenant_id)
        )
        document = result.scalar_one_or_none()
        if document is None:
            raise NotFoundError("文档不存在")
        return document

    async def list_documents(
        self,
        tenant_id: str,
        limit: int = 20,
        offset: int = 0,
        keyword: str | None = None,
    ) -> list[Document]:
        """最近文档列表；keyword 按文件名模糊匹配（大小写不敏感）。"""
        statement = select(Document).where(Document.tenant_id == tenant_id)
        cleaned = (keyword or "").strip()
        if cleaned:
            statement = statement.where(Document.filename.ilike(f"%{cleaned}%"))
        documents = await self.session.scalars(
            statement.order_by(Document.created_at.desc()).limit(limit).offset(offset)
        )
        return list(documents)

    async def segments(self, tenant_id: str, document_id: str) -> list[Segment]:
        document = await self.get(tenant_id, document_id)
        return list(document.segments)
