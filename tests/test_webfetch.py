"""安全抓取器：SSRF 防护、快照与上限（全部经 MockTransport/注入解析器，零外网）。"""

import gzip
import hashlib

import httpx
import pytest

from idca.platform.webfetch import FetchError, ensure_public_url, fetch_page

PUBLIC_IP = "93.184.216.34"
HTML = (
    "<html><head><title>示例产品</title></head><body>"
    "<p>隐私政策内容说明</p><a href='/privacy'>隐私政策</a></body></html>"
)


async def _public_resolver(host: str) -> list[str]:
    return [PUBLIC_IP]


async def _private_resolver(host: str) -> list[str]:
    return ["10.0.0.5"]


async def _broken_resolver(host: str) -> list[str]:
    raise OSError("dns down")


async def test_ensure_public_url_rejects_bad_targets():
    for url in (
        "ftp://example.com/",
        "file:///etc/passwd",
        "http://user:pass@example.com/",
        "http://example.com:8080/",
        "http://127.0.0.1/",
        "http://[::1]/",
        "http://10.1.2.3/",
        "http://169.254.169.254/",
        "",
    ):
        with pytest.raises(FetchError):
            await ensure_public_url(url, resolver=_public_resolver)
    with pytest.raises(FetchError):
        await ensure_public_url("https://internal.example/", resolver=_private_resolver)
    with pytest.raises(FetchError):
        await ensure_public_url("https://unresolvable.example/", resolver=_broken_resolver)
    assert await ensure_public_url("https://example.com/", resolver=_public_resolver)


async def test_fetch_page_snapshot_fields():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["user-agent"].startswith("IDCA-Product-Review")
        assert "cookie" not in request.headers
        return httpx.Response(
            200, headers={"content-type": "text/html; charset=utf-8"}, content=HTML.encode()
        )

    page = await fetch_page(
        "https://example.com/",
        transport=httpx.MockTransport(handler),
        resolver=_public_resolver,
    )
    body = HTML.encode()
    assert page.http_status == 200
    assert page.final_url == "https://example.com/"
    assert page.sha256 == hashlib.sha256(body).hexdigest()
    assert gzip.decompress(page.gzip_bytes) == body
    assert "隐私政策内容说明" in page.text
    assert page.facts.title == "示例产品"
    assert page.facts.policy_candidates == ["https://example.com/privacy"]


async def test_fetch_page_follows_redirects_with_per_hop_checks():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/":
            return httpx.Response(302, headers={"location": "/next"})
        if request.url.path == "/next":
            return httpx.Response(302, headers={"location": "https://final.example.org/p"})
        return httpx.Response(200, content=b"<p>ok</p>", headers={"content-type": "text/html"})

    page = await fetch_page(
        "https://example.com/",
        transport=httpx.MockTransport(handler),
        resolver=_public_resolver,
    )
    assert page.final_url == "https://final.example.org/p"
    assert page.redirects == ["https://example.com/next", "https://final.example.org/p"]


async def test_fetch_page_rejects_redirect_to_private_host():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "http://10.0.0.5/"})

    with pytest.raises(FetchError):
        await fetch_page(
            "https://example.com/",
            transport=httpx.MockTransport(handler),
            resolver=_public_resolver,
        )


async def test_fetch_page_redirect_limit():
    def handler(request: httpx.Request) -> httpx.Response:
        index = int(request.url.path.strip("/") or "0")
        return httpx.Response(302, headers={"location": f"/{index + 1}"})

    with pytest.raises(FetchError, match="重定向次数过多"):
        await fetch_page(
            "https://example.com/0",
            transport=httpx.MockTransport(handler),
            resolver=_public_resolver,
            max_redirects=2,
        )


async def test_fetch_page_rejects_bad_content_type_and_status():
    def image_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "image/png"}, content=b"png")

    with pytest.raises(FetchError, match="内容类型"):
        await fetch_page(
            "https://example.com/",
            transport=httpx.MockTransport(image_handler),
            resolver=_public_resolver,
        )

    def missing_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, headers={"content-type": "text/html"}, content=b"nope")

    with pytest.raises(FetchError, match="HTTP 404"):
        await fetch_page(
            "https://example.com/",
            transport=httpx.MockTransport(missing_handler),
            resolver=_public_resolver,
        )


async def test_fetch_page_body_size_limit():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "text/html"}, content=b"0123456789")

    with pytest.raises(FetchError, match="上限"):
        await fetch_page(
            "https://example.com/",
            transport=httpx.MockTransport(handler),
            resolver=_public_resolver,
            max_bytes=5,
        )


async def test_fetch_page_wraps_network_errors():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timeout")

    with pytest.raises(FetchError, match="网络请求失败"):
        await fetch_page(
            "https://example.com/",
            transport=httpx.MockTransport(handler),
            resolver=_public_resolver,
        )