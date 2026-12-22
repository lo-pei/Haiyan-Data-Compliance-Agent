"""统一异常与错误码。分段：1xxx 通用、2xxx 文档。"""

from fastapi import Request
from fastapi.responses import JSONResponse

from idca.platform.responses import UTF8JSONResponse


class AppError(Exception):
    code = 1000
    status_code = 400
    message = "请求错误"

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message or self.message)
        if message:
            self.message = message


class NotFoundError(AppError):
    code = 2001
    status_code = 404
    message = "资源不存在"


class UnsupportedFormatError(AppError):
    code = 2002
    status_code = 415
    message = "不支持的文档格式"


class PayloadTooLargeError(AppError):
    code = 2003
    status_code = 413
    message = "文件超出大小限制"


class TenantMissingError(AppError):
    code = 1003
    status_code = 400
    message = "缺少租户标识 X-Tenant-Id"


class UnauthorizedError(AppError):
    code = 1004
    status_code = 401
    message = "未认证或凭证已失效"


class ForbiddenError(AppError):
    code = 1005
    status_code = 403
    message = "无权执行该操作"


class ModelUnavailableError(AppError):
    code = 1006
    status_code = 503
    message = "语义模型未配置或调用失败"


class InvalidPayloadError(AppError):
    code = 1008
    status_code = 422
    message = "请求内容不合法"


class PdfRenderUnavailableError(AppError):
    code = 1009
    status_code = 503
    message = "PDF 中文字体未配置"


class RateLimitExceededError(AppError):
    """开放接口限流：429 + Retry-After，客户端据此退避。"""

    code = 1010
    status_code = 429
    message = "请求过于频繁"

    def __init__(self, message: str | None = None, *, retry_after: int | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class AssistantRunConflictError(AppError):
    """同一会话已有运行中的请求（CR-371）：409，客户端应等待或先停止。"""

    code = 1011
    status_code = 409
    message = "当前会话已有运行中的请求，请等待完成或先停止"


class KnowledgeConflictError(AppError):
    """知识库笔记版本冲突（expected_version 与当前版本不一致）：409，客户端应刷新后重试。"""

    code = 1012
    status_code = 409
    message = "笔记已被其他设备修改，请刷新后重试"


class KnowledgeSyncError(AppError):
    """本地分知识库手动同步失败：502，本地文件不回滚，sync_error 记录原因供重试。"""

    code = 1013
    status_code = 502
    message = "同步知识库到云端失败，请稍后重试"


async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    response = UTF8JSONResponse(
        status_code=exc.status_code,
        content={
            "code": exc.code,
            "message": exc.message,
            "data": None,
            "trace_id": getattr(request.state, "trace_id", ""),
        },
    )
    retry_after = getattr(exc, "retry_after", None)
    if retry_after is not None:
        response.headers["Retry-After"] = str(retry_after)
    return response
