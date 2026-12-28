"""Academic search checks with a simulated metasearch response and translator."""
import asyncio
import json
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

import server
import papers
from app.tools import searx_local as local

TOPIC = "ética argumentativa hoppeana"
ENGLISH = "argumentation ethics Hoppe"
EN = {"english":ENGLISH, "author":"Hoppe", "field":"philosophy"}


def hit(i, title, engine="openalex", snippet="", url=""):
    return dict(title=title, snippet=snippet, engine=engine, url=url or f"https://paper.example/{i}")


@pytest.fixture(autouse=True)
def fixtures(monkeypatch):
    monkeypatch.setattr(local, "STATS", {name:local.fresh() for name in local.STATS})
    monkeypatch.setattr(server, "searches", server.Recent(10))
    monkeypatch.setattr(server, "connection_stamp", lambda: None)
    monkeypatch.setattr(server, "stamp", None)
    monkeypatch.setattr(papers.academic_translation, "translate", AsyncMock(return_value=EN))


def test_required_concept_and_name():
    plan = papers.make_plan(TOPIC,EN)
    assert plan.authors == {"hoppe"}
    assert plan.quality(hit(1,"Argumentation Ethics",snippet="A critique of Hoppe"))
    assert plan.quality(hit(2,"Ética Argumentativa Hoppeana"))
    assert not plan.quality(hit(3,"Ethics and AI"))
    assert not plan.quality(hit(4,"Ética argumentativa de Aristóteles"))
    assert not plan.quality(hit(5,"Asymptotic results on Hoppe trees"))
    assert not plan.quality(hit(6,"Hoppe on trade",snippet="See also argumentation ethics"),True)
    assert not plan.quality(hit(7,"Hoppe on ethics"))
    assert not plan.quality(hit(8,"argumentation ethics Hopperson"))


def test_ground_names_and_glossary():
    plan = papers.make_plan("justiça como equidade de John Rawls",
                            {"english":"justice as equity John Rawls","author":"Kant"})
    assert plan.authors == {"rawls"} and plan.english == "justice as fairness Rawls"
    assert plan.quality(hit(1,"Justice as fairness",snippet="Rawls"))
    assert not plan.quality(hit(1,"Justice as fairness"))
    assert not papers.make_plan("ética",{"english":"site:example.com unrelated"}).english
    assert not papers.make_plan("inflation",{"english":"inflation"}).english


def test_venues():
    for url,scope in [("https://philpapers.org.evil.example/rec/PAPER","filosofia"),
                      ("https://philpapers.org/s/search","filosofia"),
                      ("https://journals.publishing.umich.edu/ergo/issue/13","revistas de filosofia"),
                      ("https://scielo.br/j/rbe/a/123/","revistas de filosofia"),
                      ("https://ideas.repec.org/s/list","economia")]:
        assert not papers.scoped_source(url,scope)
    assert papers.scoped_source("https://www.scielo.br/j/kr/a/123","revistas de filosofia") == "Kriterion · SciELO"
    assert papers.scoped_source("https://ideas.repec.org/p/foo/one","economia") == "IDEAS/RePEc"


def test_reserve_and_empty_slots(monkeypatch):
    calls=[]
    async def fetch(_,params):
        calls.append(params)
        if "crossref" in params["engines"]:
            return [hit(1,"Hoppe on argumentation ethics","crossref")],{}
        return [hit(i,"Ethics",name) for i,name in enumerate(params["engines"].split(","))],{}
    monkeypatch.setattr(local,"_request",fetch)
    rows,info = asyncio.run(papers.collect(TOPIC,"pt-BR",{}))
    assert info["reserve"] and len(rows) == 1
    assert {r["q"] for r in calls if "openalex" in r["engines"]} == {TOPIC,ENGLISH}
    assert any(r["pageno"]=="2" and r["engines"]=="crossref" for r in calls)
    assert not any("!" in r["q"] for r in calls)


def test_scoped_source_and_no_unrelated(monkeypatch):
    rows = [hit(1,ENGLISH,"yahoo",url="https://philarchive.org/rec/XYZ"),
            hit(2,ENGLISH,"yahoo",url="https://elsewhere.example/rec/XYZ"),
            hit(3,"Hoppe on banking","yahoo","Argumentation ethics",url="https://philpapers.org/rec/A")]
    request=AsyncMock(return_value=(rows,{}))
    monkeypatch.setattr(local,"_request",request)
    answers,info = asyncio.run(papers.collect(TOPIC,"pt-BR",{},"filosofia"))
    assert len(answers)==1 and answers[0]["source"]=="PhilArchive"
    assert not info["reserve"]
    assert all("site:philarchive.org/rec/" in c.args[1]["q"] for c in request.await_args_list)


def test_page_limit_cache_english_and_nomic(monkeypatch):
    async def fetch(_,params):
        if "openalex" not in params["engines"]:
            return [],{}
        return [hit(params["pageno"]+str(i),ENGLISH) for i in range(25)],{}
    request = AsyncMock(side_effect=fetch)
    monkeypatch.setattr(local,"_request",request)
    model=AsyncMock(side_effect=lambda q,rows:list(reversed(rows)))
    monkeypatch.setattr(server.semantic,"rerank",model)
    with TestClient(server.app,base_url=server.BASE,headers={"Origin":server.BASE}) as client:
        def page(n,semantic=False):
            return client.post("/buscar",json={"profile":"papers","q":TOPIC,"page":n,"semantic":semantic}).json()
        first = page(1)
        assert first["candidates"]==54 and first["more"] and not first["academic"]["reserve"]
        calls=request.await_count
        third = page(3)
        assert third["cached"] and len(third["rows"])==18 and not third["more"]
        assert not {r["url"] for r in third["rows"]} & {r["url"] for r in first["rows"]}
        assert json.loads(third["evidence"]["text"])["fontes"][0]["título"] == ENGLISH
        assert page(1,True)["rows"][0]["url"] == third["rows"][-1]["url"]
        assert model.await_count == 1 and ENGLISH in model.await_args.args[0]
        assert request.await_count==calls and papers.academic_translation.translate.await_count==1
        assert client.post("/buscar",json={"q":TOPIC,"profile":"papers","source":"other"}).status_code==400


def test_translator_failure(monkeypatch):
    monkeypatch.setattr(papers.academic_translation,"translate",AsyncMock(side_effect=TimeoutError))
    plan=asyncio.run(papers.prepare("agricultura urbana"))
    assert plan.warning and not plan.english and plan.quality(hit(0,"Agricultura urbana"))
