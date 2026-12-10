"""受信代理白名单：IP/CIDR 解析、启动校验与客户端 IP 解析回落。"""

from types import SimpleNamespace

import pytest
from conftest import auth_header
from pydantic import ValidationError

from idca.api.deps import client_ip
from idca.platform.config import Settings, get_settings, parse_trusted_networks


class _Request:
    """只带 client_ip 需要的两个属性的请求替身。"""

    def __init__(self, host: str | None, forwarded: str | None = None) -> None:
        self.client = None if host is None else SimpleNamespace(host=host)
        self.headers = {} if forwarded is None else {"x-forwarded-for": forwarded}


def _use(monkeypatch, raw: str) -> None:
    monkeypatch.setattr(get_settings(), "trusted_proxies", raw)


def test_parse_trusted_networks_accepts_ip_and_cidr():
    networks = parse_trusted_networks("127.0.0.1, 10.0.0.0/8 ,::1, 2001:db8::/32")
    assert len(networks) == 4
    # 裸地址按 /32、/128 归一；带主机位的 CIDR 按网络地址归一
    assert str(networks[0]) == "127.0.0.1/32"
    assert str(networks[1]) == "10.0.0.0/8"
    assert str(networks[2]) == "::1/128"
    assert parse_trusted_networks("10.1.2.3/8")[0] == networks[1]
    assert parse_trusted_networks("") == ()
    assert parse_trusted_networks(" , ") == ()


def test_parse_trusted_networks_rejects_invalid_entry():
    with pytest.raises(ValueError) as excinfo:
        parse_trusted_networks("127.0.0.1, proxy.internal")
    assert "proxy.internal" in str(excinfo.value)
    with pytest.raises(ValueError):
        parse_trusted_networks("10.0.0.0/33")
    with pytest.raises(ValueError):
        parse_trusted_networks("127.0.0.1:8000")


def test_settings_reject_invalid_trusted_proxies():
    with pytest.raises(ValidationError) as excinfo:
        Settings(_env_file=None, trusted_proxies="127.0.0.1, proxy.internal")
    assert "IDCA_TRUSTED_PROXIES" in str(excinfo.value)


def test_settings_accepts_cidr_whitelist():
    settings = Settings(_env_file=None, trusted_proxies="10.0.0.0/8,::1")
    assert settings.trusted_proxies == "10.0.0.0/8,::1"


def test_forwarded_ip_taken_when_direct_host_in_cidr(monkeypatch):
    _use(monkeypatch, "10.0.0.0/8")
    request = _Request("10.1.2.3", "203.0.113.7, 10.1.2.3")
    assert client_ip(request) == "203.0.113.7"


def test_forwarded_ip_ignored_when_host_untrusted(monkeypatch):
    _use(monkeypatch, "192.168.0.0/16")
    assert client_ip(_Request("10.1.2.3", "203.0.113.7")) == "10.1.2.3"


def test_invalid_forwarded_value_falls_back_to_host(monkeypatch):
    _use(monkeypatch, "10.0.0.0/8")
    assert client_ip(_Request("10.1.2.3", "unknown")) == "10.1.2.3"
    assert client_ip(_Request("10.1.2.3", "")) == "10.1.2.3"
    # 带端口的转发值不是合法 IP，按非法值回落，不写进审计
    assert client_ip(_Request("10.1.2.3", "203.0.113.7:8443")) == "10.1.2.3"


def test_ipv6_forwarded_value_normalized(monkeypatch):
    _use(monkeypatch, "::1/128")
    assert client_ip(_Request("::1", "2001:DB8::1")) == "2001:db8::1"


def test_address_family_mismatch_not_trusted(monkeypatch):
    _use(monkeypatch, "127.0.0.1")
    # 直连是 IPv6，白名单只有 IPv4：不命中、不抛异常
    assert client_ip(_Request("::1", "2001:db8::1")) == "::1"


def test_missing_client_returns_empty():
    assert client_ip(_Request(None)) == ""


async def test_cidr_trusted_proxy_end_to_end(client, tokens, monkeypatch):
    """白名单配成 CIDR 段后，登录审计仍按 X-Forwarded-For 记录真实来源。"""
    monkeypatch.setattr(get_settings(), "trusted_proxies", "127.0.0.0/8")
    login = await client.post(
        "/api/v1/auth/login",
        json={"email": "reviewer@idca.local", "password": "Reviewer#12345"},
        headers={"X-Forwarded-For": "198.51.100.23, 127.0.0.1"},
    )
    assert login.status_code == 200, login.text

    response = await client.get(
        "/api/v1/audit-logs",
        headers=auth_header(tokens["admin"]),
        params={
            "event": "login_success",
            "actor_email": "reviewer@idca.local",
            "limit": 100,
        },
    )
    assert response.status_code == 200, response.text
    items = response.json()["data"]["items"]
    assert any(item["ip"] == "198.51.100.23" for item in items)