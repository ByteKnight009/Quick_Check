from app.core.waf_session import _build_playwright_proxy


def test_build_playwright_proxy_none_and_blank() -> None:
    assert _build_playwright_proxy(None) is None
    assert _build_playwright_proxy("   ") is None


def test_build_playwright_proxy_with_auth() -> None:
    cfg = _build_playwright_proxy("http://user%401:p%3Ass@proxy.example.com:8080")
    assert cfg == {
        "server": "http://proxy.example.com:8080",
        "username": "user@1",
        "password": "p:ss",
    }


def test_build_playwright_proxy_normalizes_socks5h() -> None:
    cfg = _build_playwright_proxy("socks5h://127.0.0.1:1055")
    assert cfg == {"server": "socks5://127.0.0.1:1055"}