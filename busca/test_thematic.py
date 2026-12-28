import asyncio
import sqlite3
from unittest.mock import AsyncMock
import pytest
from fastapi.testclient import TestClient

import server
import thematic as theme
import subject_index as idx
import topics
import academic_translation as tr


def row(url="https://rothbardbrasil.com/topic", title="A autopropriedade"):
    return dict(title=title, snippet="Teoria da autopropriedade", url=url,engine="yahoo",engines=["yahoo"])


@pytest.fixture(autouse=True)
def reset(monkeypatch):
    monkeypatch.setattr(server,"searches",server.Recent(8))
    monkeypatch.setattr(server,"connection_stamp",lambda:None)
    monkeypatch.setattr(server,"stamp",None)


@pytest.mark.parametrize("query,topic",[
    ("Ética argumentativa de Hoppe","argumentação"),
    ("escola austríaca","escola austríaca"),
    ("por que a moeda perde valor?","moeda"),
    ("Adam Smith","liberalismo"),
    ("autopropriedade","libertarianismo"),
    ("como instalar Arch Linux?",""),
    ("liberdade",""),
    ("site:example.org mises","")])
def test_classifier(query,topic):
    assert topics.classify(query)[0]==topic


def test_glossary_and_model(monkeypatch):
    assert tr.glossary("ética argumentativa hoppeana")=="argumentation ethics Hoppe"
    assert tr.glossary("ciclos econômicos")=="business cycles"
    assert tr.glossary("teoria austríaca dos ciclos econômicos")=="Austrian business cycle theory"
    def unavailable(*a,**kw):
        pytest.fail("translation tried to launch a subprocess")
    monkeypatch.setattr(asyncio,"create_subprocess_exec",unavailable)
    translation=asyncio.run(tr.translate("efeitos do crédito no crescimento econômico"))
    assert "credit" in translation["english"].lower() and translation["method"]=="MarianMT"


def test_local(tmp_path,monkeypatch):
    db=tmp_path/"index.sqlite3"
    monkeypatch.setattr(idx,"DB",db)
    with sqlite3.connect(db) as con:
        idx.init(con)
        for host in ["rothbardbrasil.com","institutohoppe.com"]:
            idx.save(con,host,"https://"+host+"/livros/um","A ação humana")
        idx.save(con,"institutohoppe.com","https://example.org/url","A ação humana")
        idx.save(con,"rothbardbrasil.com","https://rothbardbrasil.com/livros/um","A ação humana","Texto atualizado e praxeologia",level=1)
    assert theme.stats()["records"]==2
    assert theme.stats()["texts"]==1
    assert len(theme.local_search("acao humana","web"))==2
    assert len(theme.local_search("praxeologia","web"))==1
    assert not theme.local_search("praxeologia","news")


def test_profile_isolation():
    assert not theme.eligible("Mises","images","",1)
    assert not theme.eligible("Mises","code","",1)
    assert not theme.eligible("Hoppe","books","openlibrary",1)
    assert not theme.eligible("10.1234/123","papers","",1)
    assert not theme.eligible("Mises","web","",2)
    assert not theme.scope_ok(row(),"books")
    assert theme.scope_ok(row("https://mises.org/library/title"),"books")


def test_merge_and_bound():
    rows=[row("https://site.example/"+str(i)) for i in range(54)]
    new=dict(row(),engine="Índice local",engines=["Índice local"])
    merged=theme.combine(rows,[new,new],"autopropriedade","web","pt-BR","libertarianismo")
    assert len(merged)==54 and len(set(r["url"] for r in merged))==54
    assert new["url"] in [r["url"] for r in merged[:18]]


def test_parallel_only_for_matching_queries(monkeypatch):
    ready=asyncio.Event()
    async def mocked_lookup(*args):
        if args[0]=="autopropriedade":
            await asyncio.wait_for(ready.wait(),1)
        return [row()]
    async def supplement(*args):
        ready.set()
        return [row("https://mises.org/different")],False
    extra=AsyncMock(side_effect=supplement)
    monkeypatch.setattr(theme,"extra",extra)
    monkeypatch.setattr(server,"lookup",mocked_lookup)
    monkeypatch.setattr(topics,"infer",AsyncMock(side_effect=AssertionError("unexpected Nomic")))
    with TestClient(server.app,base_url=server.BASE,headers={"Origin":server.BASE}) as c:
        assert not c.post("/buscar",json={"q":"Instalar Arch Linux"}).json()["subject"]
        assert extra.await_count==0
        result=c.post("/buscar",json={"q":"autopropriedade"}).json()
        assert result["subject"]["topic"]=="libertarianismo" and len(result["rows"])==2
        assert c.post("/buscar",json={"q":"autopropriedade"}).json()["cached"]
        assert extra.await_count==1


def test_nomic_only_on_request(monkeypatch):
    monkeypatch.setattr(server,"lookup",AsyncMock(return_value=[row()]))
    infer=AsyncMock(return_value="libertarianismo")
    monkeypatch.setattr(topics,"infer",infer)
    monkeypatch.setattr(theme,"extra",AsyncMock(return_value=([row("https://mises.org/different")],False)))
    monkeypatch.setattr(server.semantic,"rerank",AsyncMock(side_effect=lambda q,r:r))
    with TestClient(server.app,base_url=server.BASE,headers={"Origin":server.BASE}) as c:
        def search(semantic):
            return c.post("/buscar",json={"q":"quem é dono do meu corpo","semantic":semantic}).json()
        assert len(search(False)["rows"])==1 and infer.await_count==0
        assert search(True)["subject"]["inferred"] and len(search(True)["rows"])==2
        assert len(search(False)["rows"])==1 and infer.await_count==1


def test_partial_fallback(monkeypatch):
    monkeypatch.setattr(server,"lookup",AsyncMock(side_effect=TimeoutError))
    monkeypatch.setattr(theme,"extra",AsyncMock(return_value=([row()],True)))
    with TestClient(server.app,base_url=server.BASE,headers={"Origin":server.BASE}) as c:
        result=c.post("/buscar",json={"q":"autopropriedade"}).json()
        assert result["rows"] and result["warning"]


def test_feed_prefix_keeps_only_complete_entries():
    xml=b"<rss><channel><item><title>First</title></item><item><title>Second</title></item></channel></rss>"
    for options in ({"limit":1},{"byte_limit":xml.index(b"Second")}):
        root=asyncio.run(idx.feed_prefix(idx.httpx.Response(200,content=xml),**options))
        assert root.xpath("//title/text()")==["First"]
    atom=b'<feed xmlns="urn:atom"><entry><title>First</title></entry></feed>'
    root=asyncio.run(idx.feed_prefix(idx.httpx.Response(200,content=atom)))
    assert len(root)==1
