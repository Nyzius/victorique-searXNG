import asyncio
from unittest.mock import AsyncMock
import pytest
from fastapi.testclient import TestClient
import server
from app.tools import searx_local as local


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setattr(local, "STATS", {k: local.fresh() for k in local.STATS})
    monkeypatch.setattr(server, "test_after", {})
    monkeypatch.setattr(server, "searches", server.Recent(5))
    monkeypatch.setattr(server, "stamp", None)
    monkeypatch.setattr(server, "connection_stamp", lambda: None)


def row(name):
    return dict(title=name, url="https://example.org/" + name, engine=name, snippet="")


def test_partial(monkeypatch):
    fake = AsyncMock(
        side_effect=[
            ([row("yahoo"), row("mwmbl")], {"google cse": "tempo esgotado", "duckduckgo": "CAPTCHA"}),
            ([row("wiby")], {}),
        ]
    )
    monkeypatch.setattr(local, "_request", fake)
    obs = {}
    answers = asyncio.run(local.lookup("linux", observations=obs))
    assert {x["engine"] for x in answers} == {"yahoo", "wiby", "mwmbl"}
    assert "duckduckgo" in fake.await_args_list[0].args[1]["engines"].split(",")
    assert "duckduckgo web" not in fake.await_args_list[1].args[1]["engines"]
    assert obs["duckduckgo"] == "CAPTCHA" and obs["google cse"] == "Tempo esgotado"


def test_aggregate(monkeypatch):
    fake = AsyncMock(return_value=([dict(row("yahoo"), engines=["yahoo", "duckduckgo", "google cse"])], {}))
    monkeypatch.setattr(local, "_request", fake)
    obs = {}
    result = asyncio.run(local.lookup("linux", observations=obs))
    assert len(result[0]["engines"]) == 3 and fake.await_count == 1
    assert obs["mwmbl"] == "Sem resultados"


def test_route(monkeypatch):
    local.observe(["yahoo", "duckduckgo"], [], {"yahoo": "timeout", "duckduckgo": "CAPTCHA"}, 3)
    server.searches.put("abc", "cached", 30)
    monkeypatch.setattr(server, "connection_stamp", lambda: 2)
    server.sync_connection()
    assert not server.searches.items and not local.STATS["yahoo"]["until"]
    assert local.STATS["duckduckgo"]["until"] > 0
    assert not local.STATS["duckduckgo"]["calls"]


def test_manual(monkeypatch):
    fake = AsyncMock(return_value=([row("yahoo")], {}))
    monkeypatch.setattr(local, "_request", fake)
    path = "/motores/testar"
    with TestClient(server.app, base_url=server.BASE, headers={"Origin": server.BASE}) as c:
        assert c.post(path, json={"profile": "bogus"}).status_code == 400
        assert (
            c.post(path, json={"profile": "web"}, headers={"origin": "https://example.org"}).status_code
            == 403
        )
        obs = c.post(path, json={"profile": "web"}).json()["observations"]
        assert len(obs) == 7
        assert c.post(path, json={"profile": "web"}).status_code == 429
        assert all(x.args[1]["q"] == "linux kernel" for x in fake.await_args_list)
        assert not server.searches.items


def test_timeout_across_variants(monkeypatch):
    from types import SimpleNamespace
    clock = SimpleNamespace(monotonic=lambda: 100)
    monkeypatch.setattr(local, "time", clock)
    engine = "openalex"
    state = local.STATS[engine]
    for start in (95, 96):
        local.observe([engine], [], {engine:"tempo esgotado"}, 4, started=start)
    assert state["until"] == 110 and state["streak"] == 1
    for wait in (20, 40, 80, 120, 120):
        now = state["until"] + 5
        clock.monotonic = lambda: now
        local.observe([engine], [], {engine:"timeout"}, 4, started=now-4)
        assert state["until"] == now + wait
    now += 130
    local.observe([engine], [row(engine)], {}, 2, started=now-2)
    local.observe([engine], [], {engine:"timeout"}, 4, started=now-4)
    assert state["until"] == 0 and state["streak"] == 0
    assert state["errors"] == 8 and state["success"] == 1


def test_server_block_survives_late_reply():
    engine="semantic scholar"
    local.observe([engine], [], {engine:"HTTP 429"}, 3)
    previous=local.STATS[engine]["until"]
    local.observe([engine], [], {engine:"timeout"}, 4)
    local.observe([engine], [row(engine)], {}, 5)
    assert local.STATS[engine]["until"] == previous
    assert local.STATS[engine]["last"] == "Limite de consultas"
