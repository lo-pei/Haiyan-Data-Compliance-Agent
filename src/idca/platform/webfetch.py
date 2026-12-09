"""产品审查用的安全网页抓取器。

只做「单页静态抓取」：不执行 JS、不携带 Cookie、不自动重试。对用户输入的
URL 做 SSRF 加固——scheme 白名单、拒绝登录信息与非标准端口、解析结果必须是
公网地址、逐跳重定向重新校验、响应体上限与 Content-Type 白名单。原始响应体
按 gzip 压缩随快照留存，SHA-256 作为证据指纹。

已知残留：DNS rebinding 的 TOCTOU 窗口未彻底消除（校验与连接之间解析结果
理论上可变化），部署侧建议配合出口白名单/代理使用。
"""

from __future__ import annotations

import asyncio
import gzip
import hashlib
import ipaddress
import socket
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from urllib.parse import urljoin, urlsplit

import httpx

from idca.knowledge.html_facts import HtmlFacts, extract_facts
from idca.platform.config import get_settings

USER_AGENT = "IDCA-Product-Review/1.0 (+user-initiated compliance check)"
ALLOWED_SCHEMES = {"http", "https"}
ALLOWED_PORTS = {80, 443}
ALLOWED_CONTENT_TYPES = ("text/html", "application/xhtml+xml", "text/plain")
REQUEST_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,text/plain",
}

Resolver = Callable[[str], Awaitable[list[str]]]


class FetchError(Exception):
    """抓取失败；message 面向用户可读，可直接展示或写入失败原因。"""


@dataclass
class FetchedPage:
    """一次抓取的快照与抽取结果。"""

    requested_url: str
    final_url: str
    http_status: int
    content_type: str
    charset: str
    fetched_at: datetime
    body: bytes
    sha256: str
    gzip_bytes: bytes
    redirects: list[str] = field(default_factory=list)
    elapsed_ms: int = 0
    text: str = ""
    facts: HtmlFacts = field(default_factory=HtmlFacts)


async def _default_resolver(host: str) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.run_in_executor(None, socket.getaddrinfo, host, None)
    addresses: list[str] = []
    for info in infos:
        address = info[4][0]
        if address not in addresses:
            addresses.append(address)
    return addresses


def _parse_target_url(url: str):
    """校验并拆解目标 URL；非法输入抛 FetchError。"""
    candidate = (url or "").strip()
    if not candidate:
        raise FetchError("网址为空")
    if len(candidate) > 1024:
        raise FetchError("网址过长（上限 1024 字符）")
    parts = urlsplit(candidate)
    if parts.scheme not in ALLOWED_SCHEMES:
        raise FetchError("仅支持 http/https 网址")
    if parts.username or parts.password:
        raise FetchError("网址不能包含登录信息（user:pass@）")
    if not parts.hostname:
        raise FetchError("网址缺少主机名")
    try:
        port = parts.port
    except ValueError as exc:
        raise FetchError("网址端口无效") from exc
    if port is not None and port not in ALLOWED_PORTS:
        raise FetchError("仅支持 80/443 端口")
    return parts


def _check_public_ip(address: str) -> None:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError as exc:
        raise FetchError(f"无法识别的 IP 地址：{address}") from exc
    if not ip.is_global:
        raise FetchError("目标地址不是公网地址，已拒绝抓取")


async def ensure_public_url(url: str, resolver: Resolver | None = None) -> str:
    """校验 URL 且其解析结果全部为公网地址；返回原始 URL。"""
    parts = _parse_target_url(url)
    host = (parts.hostname or "").lower()
    try:
        ipaddress.ip_address(host.strip("[]"))
        _check_public_ip(host.strip("[]"))
        return url
    except ValueError:
        pass
    resolve = resolver or _default_resolver
    try:
        addresses = await resolve(host)
    except FetchError:
        raise
    except Exception as exc:  # 解析失败统一转用户可读错误
        raise FetchError(f"域名解析失败：{host}") from exc
    if not addresses:
        raise FetchError(f"域名解析失败：{host}")
    for address in addresses:
        _check_public_ip(address)
    return url


def _decode_body(body: bytes, declared_charset: str) -> tuple[str, str]:
    """按声明字符集解码；未声明时依次尝试 utf-8 / gb18030。"""
    candidates: list[str] = []
    if declared_charset:
        candidates.append(declared_charset.lower())
    candidates += ["utf-8", "gb18030"]
    for charset in candidates:
        try:
            return body.decode(charset), charset
        except (LookupError, UnicodeDecodeError):
            continue
    return body.decode("utf-8", errors="replace"), "utf-8"


async def fetch_page(
    url: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    resolver: Resolver | None = None,
    timeout: float | None = None,
    max_bytes: int | None = None,
    max_redirects: int | None = None,
) -> FetchedPage:
    """抓取单页并生成快照；失败抛 FetchError（message 可展示给用户）。"""
    settings = get_settings()
    timeout = timeout if timeout is not None else settings.product_fetch_timeout_seconds
    max_bytes = (
        max_bytes if max_bytes is not None else settings.product_fetch_max_bytes
    )
    max_redirects = (
        max_redirects
        if max_redirects is not None
        else settings.product_fetch_max_redirects
    )

    requested_url = (url or "").strip()
    current = requested_url
    redirects: list[str] = []
    started = time.perf_counter()

    async with httpx.AsyncClient(
        timeout=httpx.Timeout(timeout),
        follow_redirects=False,
        transport=transport,
    ) as client:
        while True:
            current = await ensure_public_url(current, resolver=resolver)
            try:
                async with client.stream("GET", current, headers=REQUEST_HEADERS) as response:
                    status = response.status_code
                    if 300 <= status < 400:
                        location = response.headers.get("location", "").strip()
                        if not location:
                            raise FetchError("重定向缺少 Location")
                        if len(redirects) >= max_redirects:
                            raise FetchError("重定向次数过多，已中止")
                        redirected = urljoin(current, location)
                        _parse_target_url(redirected)
                        redirects.append(redirected)
                        current = redirected
                        continue

                    if status >= 400:
                        raise FetchError(f"抓取失败：HTTP {status}")

                    content_type_raw = response.headers.get("content-type", "")
                    content_type = content_type_raw.split(";")[0].strip().lower()
                    if content_type and content_type not in ALLOWED_CONTENT_TYPES:
                        raise FetchError(f"不支持的内容类型：{content_type}")

                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        body.extend(chunk)
                        if len(body) > max_bytes:
                            raise FetchError(
                                f"页面超过 {max_bytes // (1024 * 1024)} MB 上限，已中止抓取"
                            )

                    charset = response.charset_encoding or ""
                    text, used_charset = _decode_body(bytes(body), charset)
                    fetched_at = datetime.now(UTC)
                    return FetchedPage(
                        requested_url=requested_url,
                        final_url=current,
                        http_status=status,
                        content_type=content_type or "text/html",
                        charset=used_charset,
                        fetched_at=fetched_at,
                        body=bytes(body),
                        sha256=hashlib.sha256(bytes(body)).hexdigest(),
                        gzip_bytes=gzip.compress(bytes(body), mtime=0),
                        redirects=redirects,
                        elapsed_ms=int((time.perf_counter() - started) * 1000),
                        text=text,
                        facts=extract_facts(text, current),
                    )
            except FetchError:
                raise
            except httpx.HTTPError as exc:
                raise FetchError(f"网络请求失败：{exc.__class__.__name__}") from exc