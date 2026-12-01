from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request

from idca import __version__
from idca.api.routers import documents, health
from idca.platform.config import get_settings
from idca.platform.db import init_db
from idca.platform.errors import AppError, app_error_handler


@asynccontextmanager
async def lifespan(app: FastAPI):
    get_settings().storage_root.mkdir(parents=True, exist_ok=True)
    await init_db()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title=settings.app_name, version=__version__, lifespan=lifespan)
    app.add_exception_handler(AppError, app_error_handler)

    @app.middleware("http")
    async def attach_trace_id(request: Request, call_next):
        trace_id = request.headers.get("X-Trace-Id") or uuid4().hex
        request.state.trace_id = trace_id
        response = await call_next(request)
        response.headers["X-Trace-Id"] = trace_id
        return response

    app.include_router(health.router)
    app.include_router(documents.router, prefix="/api/v1")
    return app


app = create_app()
