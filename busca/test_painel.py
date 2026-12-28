"""Testes do painel que não consultam a internet nem iniciam modelos."""

import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

import server
from app.tools import searx_local as local, vpn_reader as reader, web_search


def test_rank():
    assert server.semantic.hybrid(["x", "y"], [[0, 1], [1, 0], [0, 2]]) == ["y", "x"]
    rows = [
        dict(title="Paper", snippet="", engine="arxiv", url=url)
        for url in ("http://arxiv.org/abs/123", "http://arxiv.org.evil.example/abs/123", "http://go/v1/abc")
    ]
    assert [r["url"] for r in local.rank(rows, "papers", 5)] == ["https://arxiv.org/abs/123"]


def test_stats(monkeypatch):
    clock = SimpleNamespace(monotonic=lambda: 10)
    monkeypatch.setattr(local, "time", clock)
    monkeypatch.setattr(local, "STATS", {k: local.fresh() for k in local.STATS})
    local.observe(
        ["google cse", "mwmbl", "yahoo"], [], {"google cse": "demasiadas solicitações", "mwmbl": "CAPTCHA"}, 1
    )
    assert local.STATS["google cse"]["until"] == 3610
    assert local.STATS["mwmbl"]["until"] == 3610
    assert local.STATS["yahoo"]["until"] == 0
    tested = []

    async def sample(client, params):
        tested.append(params["engines"])
        return [dict(title="Teste", url="https://example.org/", engine="yahoo", snippet="")], {}

    monkeypatch.setattr(local, "_request", sample)
    asyncio.run(local.lookup("example"))
    assert "google cse" not in tested[0] and "encyclosearch" in tested[0]
    clock.monotonic = lambda: 3611
    asyncio.run(local.lookup("example"))
    assert "google cse" in tested[1]


def test_reader_redirect(monkeypatch):
    proxy = MagicMock()
    conn = proxy.return_value
    response = conn.getresponse.return_value.__enter__.return_value
    response.status = 302
    response.getheader.return_value = "http://127.0.0.1:8765/api/backups"
    monkeypatch.setattr(reader.http.client, "HTTPConnection", proxy)
    monkeypatch.setattr(reader, "TLS", MagicMock())
    monkeypatch.setattr(reader, "resolve", lambda host: ["93.184.216.34"])
    result = asyncio.run(web_search.read_url("https://public.example/"))
    assert result["status"] == "error" and "redirecionou" in result["error"]
    proxy.assert_called_once_with("127.0.0.1", 8118, timeout=7)
    conn.set_tunnel.assert_called_once_with("93.184.216.34", 443)
    conn.close.assert_called_once()


def test_reader_no_direct(monkeypatch):
    proxy = MagicMock(side_effect=ConnectionRefusedError)
    monkeypatch.setattr(reader.http.client, "HTTPConnection", proxy)
    monkeypatch.setattr(reader, "resolve", lambda host: ["93.184.216.34"])
    assert asyncio.run(web_search.read_url("https://example.org/"))["status"] == "error"
    proxy.assert_called_once_with("127.0.0.1", 8118, timeout=7)


def test_reader_html():
    title, body = reader.extract(
        "https://example.org/",
        "text/html",
        b"<title>A</title><nav>X</nav><aside><article><p>Texto</p><script>Y</script></article></aside>",
        None,
    )
    assert title == "A" and body == "Texto"


def test_cache(monkeypatch):
    store = server.Recent(1)
    store.put("a", 1, 30)
    store.put("b", 2, 30)
    assert store.get("a") is None and store.get("b") == 2
    store.put("a", 3, -1)
    assert store.get("a") is None
    calls = []

    async def search(q, category, *args):
        calls.append(q)
        if category == "images":
            return [
                dict(
                    title=str(i),
                    url="https://example.org/",
                    image="https://example.org/full",
                    thumb="https://example.org/thumb",
                    snippet="",
                )
                for i in range(48)
            ]
        return [dict(title="Teste", url="https://example.org/", snippet="")]

    monkeypatch.setattr(server, "lookup", search)
    with TestClient(server.app, base_url=server.BASE, headers={"Origin": server.BASE}) as c:
        assert c.post("/buscar", json={"q": " "}).status_code == 400
        assert (
            c.post("/buscar", json={"q": "teste"}, headers={"Origin": "https://example.org"}).status_code
            == 403
        )
        query = {"q": "abc"}
        first = c.post("/buscar", json=query).json()
        assert not first["cached"] and c.post("/buscar", json=query).json()["cached"]
        assert len(calls) == 1
        assert not c.post("/buscar", json=dict(query, refresh=True)).json()["cached"]
        assert len(calls) == 2
        images = c.post("/buscar", json=dict(query, profile="images")).json()
        assert len(images["rows"]) == 36 and len(images["alternatives"]) == 12
        assert images["rows"][0]["preview"].startswith("/miniatura/")
        assert c.post("/limpar", json={}).is_success
        assert c.get("/motores").json()["entries"] == 0
        assert c.post("/ler", json={"key": first["rows"][0]["reader"]}).status_code == 410
