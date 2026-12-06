"""开放接口版本标识与弃用响应头（RFC 8594）。

每个 /open/v1 响应都携带 X-API-Version；弃用开关打开后叠加 Deprecation: true
与 Sunset（HTTP-date）。配置在请求时实时读取，支持运行期切换与测试覆盖。
"""

from datetime import UTC, datetime
from email.utils import format_datetime

from idca.platform.config import get_settings

# 当前对外版本：与路径前缀 /open/v1 保持一致，仅在不兼容变更时升版
OPEN_API_VERSION = "v1"


def _parse_sunset_at(raw: str) -> datetime | None:
    """解析配置的 ISO 8601 日期/日期时间；无时区按 UTC 理解，非法返回 None。"""
    try:
        parsed = datetime.fromisoformat((raw or "").strip())
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def sunset_http_date() -> str:
    """把 open_api_sunset_at 转成 RFC 1123 HTTP-date；未配置或非法时返回空串。"""
    parsed = _parse_sunset_at(get_settings().open_api_sunset_at)
    if parsed is None:
        return ""
    return format_datetime(parsed.astimezone(UTC), usegmt=True)


def version_headers() -> dict[str, str]:
    """每个 /open/v1 响应都应携带的版本头；弃用时追加 Deprecation 与 Sunset。"""
    headers = {"X-API-Version": OPEN_API_VERSION}
    settings = get_settings()
    if settings.open_api_deprecated:
        headers["Deprecation"] = "true"
        sunset = sunset_http_date()
        if sunset:
            headers["Sunset"] = sunset
    return headers