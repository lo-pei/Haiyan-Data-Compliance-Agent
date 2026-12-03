from typing import Annotated

from fastapi import APIRouter, Query, Request

from idca.api.deps import LawReadUser, SessionDep
from idca.api.schemas import (
    ApiResponse,
    LawArticlePage,
    LawArticleRead,
    LawCatalogRead,
)
from idca.domains.law import service
from idca.platform.errors import NotFoundError

router = APIRouter(prefix="/law", tags=["law"])


@router.get("/articles", response_model=ApiResponse[LawArticlePage])
async def search_articles(
    request: Request,
    session: SessionDep,
    user: LawReadUser,
    q: str = "",
    law: str = "",
    article: str = "",
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApiResponse[LawArticlePage]:
    """按关键词 / 法规代码 / 条文号检索条文，按相关度排序。"""
    items, total = await service.search_articles(
        session,
        q=q,
        law_code=law,
        article_no=article,
        limit=limit,
        offset=offset,
    )
    return ApiResponse(
        data=LawArticlePage(
            items=[LawArticleRead.model_validate(item) for item in items],
            total=total,
            limit=limit,
            offset=offset,
        ),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.get("/laws", response_model=ApiResponse[list[LawCatalogRead]])
async def list_laws(
    request: Request, session: SessionDep, user: LawReadUser
) -> ApiResponse[list[LawCatalogRead]]:
    """已入库的法规清单与语料版本，语料未导入时返回空列表。"""
    items = await service.list_laws(session)
    return ApiResponse(
        data=[LawCatalogRead(**item) for item in items],
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.get("/articles/{article_id}", response_model=ApiResponse[LawArticleRead])
async def get_article(
    request: Request, session: SessionDep, user: LawReadUser, article_id: str
) -> ApiResponse[LawArticleRead]:
    item = await service.get_article(session, article_id)
    if item is None:
        raise NotFoundError("条文不存在")
    return ApiResponse(
        data=LawArticleRead.model_validate(item),
        trace_id=getattr(request.state, "trace_id", ""),
    )
