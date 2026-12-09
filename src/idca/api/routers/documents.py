from typing import Annotated

from fastapi import APIRouter, File, Form, Query, Request, UploadFile, status

from idca.api.deps import DocumentReadUser, DocumentWriteUser, SessionDep, audit_context
from idca.api.schemas import ApiResponse, DocumentRead, SegmentRead
from idca.domains.documents.service import DocumentService
from idca.platform.audit import record_audit
from idca.platform.config import get_settings
from idca.platform.errors import PayloadTooLargeError

router = APIRouter(prefix="/documents", tags=["documents"])


def _trace(request: Request) -> str:
    return getattr(request.state, "trace_id", "")


@router.post("", status_code=status.HTTP_201_CREATED, response_model=ApiResponse[DocumentRead])
async def upload_document(
    request: Request,
    session: SessionDep,
    user: DocumentWriteUser,
    file: Annotated[UploadFile, File()],
    scope: Annotated[str, Form()] = "auto",
) -> ApiResponse[DocumentRead]:
    data = await file.read()
    if len(data) > get_settings().max_upload_mb * 1024 * 1024:
        raise PayloadTooLargeError()

    document = await DocumentService(session).ingest(
        tenant_id=user.tenant_id,
        filename=file.filename or "unnamed",
        content_type=file.content_type or "",
        data=data,
        declared_scope=scope,
    )
    response_data = DocumentRead.model_validate(document)
    await record_audit(
        session,
        event="document_uploaded",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "document_id": document.id,
            "filename": document.filename,
            "size_bytes": document.size_bytes,
            "declared_scope": document.declared_scope,
            "status": document.status,
        },
    )
    return ApiResponse(data=response_data, trace_id=_trace(request))


@router.get("", response_model=ApiResponse[list[DocumentRead]])
async def list_documents(
    request: Request,
    session: SessionDep,
    user: DocumentReadUser,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    keyword: Annotated[str | None, Query(max_length=100)] = None,
) -> ApiResponse[list[DocumentRead]]:
    documents = await DocumentService(session).list_documents(
        user.tenant_id, limit=limit, offset=offset, keyword=keyword
    )
    return ApiResponse(
        data=[DocumentRead.model_validate(document) for document in documents],
        trace_id=_trace(request),
    )


@router.get("/{document_id}", response_model=ApiResponse[DocumentRead])
async def get_document(
    request: Request, session: SessionDep, user: DocumentReadUser, document_id: str
) -> ApiResponse[DocumentRead]:
    document = await DocumentService(session).get(user.tenant_id, document_id)
    return ApiResponse(data=DocumentRead.model_validate(document), trace_id=_trace(request))


@router.get("/{document_id}/segments", response_model=ApiResponse[list[SegmentRead]])
async def list_segments(
    request: Request, session: SessionDep, user: DocumentReadUser, document_id: str
) -> ApiResponse[list[SegmentRead]]:
    segments = await DocumentService(session).segments(user.tenant_id, document_id)
    # 正文（段落）属于敏感内容：读取留痕，便于事后审计「谁看过哪份文档」
    await record_audit(
        session,
        event="document_content_viewed",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={"document_id": document_id, "segments": len(segments)},
    )
    return ApiResponse(
        data=[SegmentRead.model_validate(segment) for segment in segments],
        trace_id=_trace(request),
    )
