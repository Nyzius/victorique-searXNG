"""Consenso entre motores sem consultas de rede."""

import asyncio
from unittest.mock import AsyncMock

import server  # noqa: F401  Sets the Victorique application path.
from app.tools import searx_local as local


def hit(engine, url, snippet="", engines=None):
    return dict(engine=engine, engines=engines or [engine], url=url, title=engine, snippet=snippet)


def test_merge_reserve_before_limit(monkeypatch):
    monkeypatch.setattr(local, "STATS", {k: local.fresh() for k in local.STATS})
    main = [
        hit("yahoo", "https://first.example/"),
        hit("yahoo", "https://topic.example/page/?utm_source=x#start"),
    ]
    extra = [hit("wiby", "https://topic.example/page", "Trecho da reserva")]
    request = AsyncMock(side_effect=[(main, {}), (extra, {})])
    monkeypatch.setattr(local, "_request", request)
    result = asyncio.run(local.lookup("topic", limit=1, observations={}))
    assert request.await_count == 2
    assert result[0]["engines"] == ["wiby", "yahoo"]
    assert result[0]["snippet"] == "Trecho da reserva"
    assert result[0]["url"] == "https://topic.example/page"


def test_dedup_providers_and_fill_snippet():
    link = "https://topic.example/page"
    base = hit("yahoo", link, engines=["yahoo", "google cse"])
    rows = [base, hit("wiby", link + "#part", "Descrição", ["google cse", "wiby"]), hit("wiby", link)]
    result = local.rank(rows, "web", 18)
    assert len(result) == 1
    assert result[0]["engines"] == ["yahoo", "google cse", "wiby"]
    assert result[0]["snippet"] == "Descrição"
    assert base["engines"] == ["yahoo", "google cse"]
    assert local._consensus_score(5, result[0], 2) == 3


def test_no_double_bonus_for_native_consensus_or_two_ddg_variants():
    rows = [
        hit("yahoo", "https://one.example/"),
        hit("duckduckgo", "https://two.example/", engines=["duckduckgo", "mwmbl"]),
        hit("duckduckgo web", "https://two.example/"),
    ]
    result = local.rank(rows, "web", 2)
    assert result[0]["engine"] == "yahoo"
    assert result[1]["engines"] == ["duckduckgo", "mwmbl", "duckduckgo web"]


def test_do_not_merge_different_pages_or_unsafe_urls():
    u = "https://example.org/?id=1"
    rows = [hit("yahoo", u), hit("wiby", u + "/"), hit("mwmbl", "http://example.org/?id=1")]
    assert [r["engines"] for r in local.rank(rows, "web", 18)] == [["yahoo"], ["wiby"]]


def test_images_merge_by_file():
    rows = [
        dict(hit(name, url), image=pic)
        for name, url, pic in [
            ("bing images", "https://a.example/", "https://cdn.example/file.jpg"),
            ("openverse", "https://b.example/", "https://cdn.example/file.jpg"),
            ("openverse", "https://b.example/", "https://cdn.example/other.jpg"),
        ]
    ]
    result = local.rank(rows, "images", 18)
    assert len(result) == 2
    assert result[0]["engines"] == ["bing images", "openverse"]
