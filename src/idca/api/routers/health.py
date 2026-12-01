from fastapi import APIRouter, Request

from idca import __version__
from idca.api.schemas import ApiResponse, HealthRead
from idca.platform.config import get_settings

router = APIRouter(tags=["health"])


@router.get("/healthz", response_model=ApiResponse[HealthRead])
async def healthz(request: Request) -> ApiResponse[HealthRead]:
    settings = get_settings()
    return ApiResponse(
        data=HealthRead(
            status="ok",
            version=__version__,
            edition=settings.edition,
            env=settings.env,
        ),
        trace_id=getattr(request.state, "trace_id", ""),
    )
