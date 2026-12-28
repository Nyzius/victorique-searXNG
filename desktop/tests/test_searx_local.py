import httpx
import pytest
from app.tools import searx_local as local, web_search


def test_parse_local():
    p = local.ResultsParser()
    p.feed('<article class="result"><h3><a href="https://example.com/">A <span>B</span></a></h3>'
           '<p class="content">Um &amp; dois</p><div class="engines"><span>web</span>'
           '<a>cache</a></div></article>')
    assert p.rows == [dict(title="A B", snippet="Um & dois", engine="web", url="https://example.com/")]


@pytest.mark.parametrize("url", ["http://go/v1/abc", "https://go/v1/abc", "https://127.0.0.1/",
    "https://localhost/", "javascript:evil()", "https://site.local/", "https://user:password@example.com",
    "https://search.brave.com/go/v1/abc", "/go/v1/abc", "https://example.com:bad/"])
def test_invalid(url):
    assert local.clean_url(url) is None


def test_rank():
    rows = [dict(title="Título", url=u, engine="web", snippet="") for u in
            ["https://x.com/x?utm_source=z&a=%2B", "https://x.com/x?a=%2B", "https://docs.python.org/3/"]]
    assert [r["url"] for r in local.rank(rows, "web", 5)] == ["https://docs.python.org/3/", "https://x.com/x?a=%2B"]


@pytest.mark.parametrize("status", [302, 403, 503])
async def test_no_fallback(monkeypatch, status):
    calls = []
    def endpoint(req):
        calls.append(str(req.url))
        assert req.method == "POST"
        return httpx.Response(status, headers={"location": "https://example.org"})
    original = httpx.AsyncClient
    monkeypatch.setattr(local.httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(endpoint), **kw))
    assert (await web_search.search_web("linux"))["results"] == []
    assert calls == ["http://127.0.0.1:8889/buscar"]

async def test_empty_then_recover(monkeypatch):
    calls = []
    def endpoint(req):
        calls.append(str(req.url))
        body = "" if len(calls) == 1 else '<article class="result"><h3><a href="https://example.org/">OK</a></h3></article>'
        return httpx.Response(200, text=body, headers={"content-type": "text/html"})
    original = httpx.AsyncClient
    monkeypatch.setattr(local.httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(endpoint), **kw))
    result = await local.lookup("linux")
    assert result[0]["title"] == "OK"
    assert calls == [local.ENDPOINT, local.ENDPOINT]


@pytest.mark.parametrize("html_only", [False, True])
async def test_native_json_and_legacy_html(monkeypatch, html_only):
    from urllib.parse import parse_qs
    calls = []
    def endpoint(req):
        assert str(req.url) == local.ENDPOINT
        fmt = parse_qs(req.content.decode())["format"][0]
        calls.append(fmt)
        if html_only:
            if fmt == "json":
                return httpx.Response(403, headers={"content-type":"text/html"})
            return httpx.Response(200, html='<article class="result"><h3><a href="https://example.org/">Teste</a></h3></article>')
        return httpx.Response(200, json={"results":[None, {"url":"http://go/v1/x","title":"Inútil"},
               {"url":"https://example.org/?utm_source=foo","title":"Teste","engine":"google cse","content":"Trecho"}]})
    original = httpx.AsyncClient
    monkeypatch.setattr(local.httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(endpoint), **kw))
    rows = await local.lookup("teste")
    assert [r["url"] for r in rows] == ["https://example.org/"]
    assert calls == (["json","html"] if html_only else ["json"])
    if not html_only:
        assert rows[0]["snippet"]=="Trecho"

@pytest.mark.parametrize("profile", ["web", "code", "news"])
async def test_independent_fallback(monkeypatch, profile):
    from urllib.parse import parse_qs
    engines = []
    def endpoint(req):
        assert str(req.url) == local.ENDPOINT
        params = parse_qs(req.content.decode())
        engines.append(set(params["engines"][0].split(",")))
        if len(engines) == 1:
            return httpx.Response(200, json={"results": [], "unresponsive_engines":[["google cse","rate limit"]]})
        return httpx.Response(200, json={"results": [{"title":"OK", "url":"https://example.com/"}]})
    original = httpx.AsyncClient
    monkeypatch.setattr(local.httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(endpoint), **kw))
    assert (await local.lookup("linux", profile))[0]["title"] == "OK"
    assert len(engines) == 2 and engines[0].isdisjoint(engines[1])
    assert not any("brave" in group for group in engines)
