import asyncio
import json
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
import server
from app.tools import searx_local as local
from app.tools.search_relevance import focus, weight

QUERY = "um guia para entender a ética argumentativa"


@pytest.fixture(autouse=True)
def reset(monkeypatch):
    monkeypatch.setattr(local, "STATS", {k: local.fresh() for k in local.STATS})
    monkeypatch.setattr(server, "searches", server.Recent(64))


def hit(i, title, engine="yahoo", snippet=""):
    return dict(title=title, url=f"https://domain{i}.example/doc", engine=engine, snippet=snippet)


def test_terms():
    assert focus(QUERY)[0] == ["etica", "argumentativa"]
    assert focus("guia")[0] == ["guia"]
    assert "guia" in focus('"guia" de música')[0]
    assert focus('site:example.com "C++" ou C#')[0] == ["c++", "c#"]


def test_genuine_match_over_generic_without_hiding():
    rows = [
        hit(0, "Um guia semicientífico para curar a ressaca", "mwmbl"),
        hit(1, "Sobre ética e animais"),
        hit(2, "Etica argumentativa de Hoppe"),
    ]
    ranked = local.rank(rows, "web", 18, QUERY)
    assert [r["url"] for r in ranked] == [rows[i]["url"] for i in (2, 1, 0)]


def test_weights_applied_only_to_profile_and_language():
    rows = [hit(0, "Um guia sobre jogos", "mwmbl"), hit(1, "Ética argumentativa de Hoppe")]
    status = {
        "mwmbl": "Respondeu",
        "yahoo": "Respondeu",
        "duckduckgo": "CAPTCHA",
        "google cse": "Sem resultados",
    }
    for _ in range(32):
        local.rank(rows, "web", 18, QUERY, "pt-BR", status)

    def factor(name, group="web", language="pt-BR"):
        return weight(local.STATS, name, group, language)

    assert 0.75 <= factor("duckduckgo") < factor("mwmbl") < 1 < factor("yahoo") <= 1.25
    assert factor("google cse") == factor("mwmbl", "web", "en") == factor("mwmbl", "code") == 1
    tie = [hit(0, "Rust", "mwmbl"), hit(1, "Rust", "yahoo")]
    assert local.rank(tie, "web", 18, "rust")[0]["engine"] == "yahoo"
    assert local.rank(tie, "web", 18, "rust", "en")[0]["engine"] == "mwmbl"
    local.new_connection()
    assert factor("mwmbl") == 1


def test_measure_once_after_reserves(monkeypatch):
    request = AsyncMock(side_effect=[([hit(1, "Linux")], {}), ([hit(2, "Linux", "wiby")], {})])
    monkeypatch.setattr(local, "_request", request)
    asyncio.run(local.lookup("linux", observations={}))
    assert request.await_count == 2
    assert weight(local.STATS, "yahoo", "web", "pt-BR") == pytest.approx(1.032)
    assert weight(local.STATS, "wiby", "web", "pt-BR") == pytest.approx(1.032)


def test_window_and_cache(monkeypatch):
    rows = [hit(i, "Linux " + str(i)) for i in range(80)]
    request = AsyncMock(return_value=(rows, {}))
    monkeypatch.setattr(local, "_request", request)
    model = AsyncMock(side_effect=lambda q, rows: list(reversed(rows)))
    monkeypatch.setattr(server.semantic, "rerank", model)
    with TestClient(server.app, base_url=server.BASE, headers={"Origin": server.BASE}) as client:

        def run(semantic):
            return client.post("/buscar", json={"q": "Linux", "semantic": semantic}).json()

        first = run(False)
        assert first["candidates"] == 54 and len(first["rows"]) == 18 and not first["alternatives"]
        assert model.await_count == 0
        w = weight(local.STATS, "yahoo", "web", "pt-BR")
        second = run(True)
        assert second["ranked"] and second["cached"] and len(second["rows"]) == 18
        assert second["rows"][0]["url"] == rows[53]["url"]
        assert len(model.await_args.args[1]) == 54
        assert json.loads(second["evidence"]["text"])["fontes"][0]["título"] == "Linux 53"
        assert run(False)["rows"] == first["rows"] and run(True)["rows"] == second["rows"]
        assert model.await_count == 1 and request.await_count == 2
        assert w == weight(local.STATS, "yahoo", "web", "pt-BR")


def test_model_error_shows_18(monkeypatch):
    lookup = AsyncMock(return_value=[hit(i, "page") for i in range(54)])
    monkeypatch.setattr(server, "lookup", lookup)
    monkeypatch.setattr(server.semantic, "rerank", AsyncMock(side_effect=TimeoutError))
    with TestClient(server.app, base_url=server.BASE, headers={"Origin": server.BASE}) as client:
        result = client.post("/buscar", json={"q": "page", "semantic": True}).json()
        assert len(result["rows"]) == 18 and result["warning"] and not result["ranked"]


def test_diagnostic_does_not_train(monkeypatch):
    monkeypatch.setattr(local, "_request", AsyncMock(return_value=([hit(1, "Linux kernel")], {})))
    asyncio.run(local.diagnose("web"))
    assert weight(local.STATS, "yahoo", "web", "pt-BR") == 1


def facebook_post(host="www.facebook.com"):
    row = hit(0, "Senado Federal - Facebook", "google cse",
              "Nota-se que não vão ensinar nada sobre ética argumentativa hoppeana.")
    return dict(row, url=f"https://{host}/senado/posts/123", engines=["google cse", "yahoo", "duckduckgo"])


def test_comment_only_facebook_before_semantic_and_evidence(monkeypatch):
    post = facebook_post()
    rows = [post, *[hit(i, "Artigo " + str(i)) for i in range(54)]]
    monkeypatch.setattr(local, "_request", AsyncMock(return_value=(rows, {})))
    model = AsyncMock(side_effect=lambda q, rows: sorted(rows, key=lambda row: row["url"] != post["url"]))
    monkeypatch.setattr(server.semantic, "rerank", model)
    with TestClient(server.app, base_url=server.BASE, headers={"Origin": server.BASE}) as client:
        for semantic in (False, True):
            data = client.post("/buscar", json={"q": QUERY, "semantic": semantic}).json()
            assert data["candidates"] == 54 and len(data["rows"]) == 18
            assert data["ranked"] == semantic
            assert "facebook.com" not in json.dumps(data)
    assert all(row["url"] != post["url"] for row in model.await_args.args[1])


def test_comment_only_scope(monkeypatch):
    post = facebook_post("m.facebook.com")
    assert not local.rank([post], "web", 18, QUERY)
    assert local.rank([dict(post, title="A ética argumentativa de Hoppe")], "web", 18, QUERY)
    assert local.rank([post], "web", 18, "site:facebook.com " + QUERY)
    assert local.rank([post], "web", 18, "senado Facebook")
    assert local.rank([facebook_post("notfacebook.com")], "web", 18, QUERY)
    assert local.rank([dict(post, image="https://img.example/file")], "images", 36, QUERY)
    monkeypatch.setattr(local, "_request", AsyncMock(return_value=([post], {})))
    assert asyncio.run(local.lookup(QUERY, page=2))[0]["url"] == post["url"]


@pytest.mark.parametrize("domain", ["br.pinterest.com", "pinterest.com.br", "www.pinterest.com.br"])
def test_neutral_pinterest(domain):
    first = dict(hit(0, "Arte"), url=f"https://{domain}/pin/1")
    neutral = hit(1, "Arte")
    # Compare like regions. The generic PT-BR bonus applies to both .br sites.
    second = dict(neutral, url="https://arte.example.com.br/page")
    assert local.rank([neutral, first], "web", 18, "arte","all")[0]["url"] == neutral["url"]
    assert local.rank([first, neutral], "web", 18, "arte","all")[0]["url"] == first["url"]
    assert local.rank([neutral, first], "web", 18, "arte","pt-BR")[0]["url"] == first["url"]
    assert local.rank([first, second], "web", 18, "arte")[0]["url"] == first["url"]
    assert local.rank([second, first], "web", 18, "arte")[0]["url"] == second["url"]


def test_keep_other_host_priorities_until_native_update(monkeypatch, tmp_path):
    config = tmp_path / "settings.yml"
    monkeypatch.setattr(local, "CORE_SETTINGS", config)
    legacy = r"""
hostnames:
  high_priority:
    - '(^|.*\.)docs\.python\.org$'
    - '(^|.*\.)docs\.searxng\.org$'
    - '(^|.*\.)wiki\.archlinux\.org$'
    - '(^|.*\.)developer\.mozilla\.org$'
  low_priority:
    - '(^|.*\.)pinterest\.com(\.br)?$'
    - '(^|.*\.)quora\.com$'
"""
    config.write_text(legacy)
    hosts = ["quora.com", "br.pinterest.com", "example.org", "docs.python.org"]
    rows = [dict(hit(i, h), url="https://" + h) for i, h in enumerate(hosts)]
    req = AsyncMock(return_value=(rows, {}))
    monkeypatch.setattr(local, "_request", req)
    result, _ = asyncio.run(local.batch(None, {}, ["yahoo"], {}))
    assert req.await_args.args[1]["disabled_plugins"] == "hostnames"
    assert [r["title"] for r in result] == [hosts[3], hosts[1], hosts[2], hosts[0]]
    for text in (legacy.replace("pinterest", "other"), legacy + "  remove: []\n"):
        config.write_text(text)
        asyncio.run(local.batch(None, {}, ["yahoo"], {}))
        assert "disabled_plugins" not in req.await_args.args[1]
