from datetime import datetime
from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict

T = TypeVar("T")


class ApiResponse(BaseModel, Generic[T]):
    """统一响应包，错误同样使用该结构。"""

    code: int = 0
    message: str = "ok"
    data: T | None = None
    trace_id: str = ""


class DocumentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    tenant_id: str
    filename: str
    content_type: str
    size_bytes: int
    sha256: str
    status: str
    page_count: int
    char_count: int
    error: str | None = None
    created_at: datetime


class SegmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    index: int
    heading: str
    text: str
    char_start: int
    char_end: int


class HealthRead(BaseModel):
    status: str
    version: str
    edition: str
    env: str
