"""工作台只读汇总路由。

只做登录鉴权与响应封装；按权限/本人过滤、租户隔离与时间归一在领域层
`idca.domains.workbench_next` 完成。本接口只读，不写审计。
"""

from fastapi import APIRouter, Request

from idca.api.deps import CurrentUser, SessionDep
from idca.api.schemas import (
    ApiResponse,
    WorkbenchContinueItemRead,
    WorkbenchContinueRead,
)
from idca.domains.workbench_next import ContinueItem, collect_continue_items

router = APIRouter(prefix="/workbench", tags=["workbench"])


def _read(item: ContinueItem) -> WorkbenchContinueItemRead:
    return WorkbenchContinueItemRead(
        kind=item.kind,
        target_id=item.target_id,
        title=item.title,
        detail=item.detail,
        href=item.href,
        badge=item.badge,
        timestamp=item.timestamp,
    )


@router.get("/continue", response_model=ApiResponse[WorkbenchContinueRead])
async def get_workbench_continue(
    request: Request, user: CurrentUser, session: SessionDep
) -> ApiResponse[WorkbenchContinueRead]:
    """返回当前用户最多 3 项可继续处理事项（review → remediation → assistant）。"""
    items = await collect_continue_items(session, user=user)
    return ApiResponse(
        data=WorkbenchContinueRead(items=[_read(item) for item in items]),
        trace_id=getattr(request.state, "trace_id", ""),
    )
