import asyncio
from unittest.mock import AsyncMock
from urllib.parse import urlsplit
import pytest
from fastapi.testclient import TestClient
import server, books, papers
from app.tools import searx_local as local
from app.tools.search_relevance import portuguese_bonus, prefer_portuguese


@pytest.fixture(autouse=True)
def reset(monkeypatch):
    monkeypatch.setattr(local, "STATS", {k:local.fresh() for k in local.STATS})
    monkeypatch.setattr(server, "searches",server.Recent(8))
    monkeypatch.setattr(server,"connection_stamp",lambda:None)
    monkeypatch.setattr(server,"stamp",None)


def hit(host,lang="",title="Linux"):
    return dict(title=title,url="https://"+host+"/a",snippet="",engine="yahoo",
                image="https://"+host+"/photo.jpg",language=lang)


@pytest.mark.parametrize("profile",["web","images","papers","code","news"])
def test_priority(profile):
    rows=[hit("site.com","en"),hit("site.com.br","pt-BR")]
    for lang,index in (("pt-BR",1),("all",0),("en",0)):
        result=local.rank(rows,profile,18,"Linux",lang)
        assert result[0]["url"]==rows[index]["url"] and len(result)==2
        assert prefer_portuguese(rows,lang)[0]==rows[index]


def test_language():
    assert portuguese_bonus(hit("example.com",title="Uma introdução à ciência"),"pt-BR")>0
    assert portuguese_bonus(hit("example.com",title="A guide to programming"),"pt-BR")==0
    assert portuguese_bonus(hit("example.com.br.evil.example"),"pt-BR")==0
    assert portuguese_bonus(hit("example.com","pt_BR"),"pt-BR")==7
    assert portuguese_bonus(hit("example.com.br","en"),"pt-BR")<2
    ordinary=books.archive({"identifier":"abook","title":"A book","year":2018},"")
    assert portuguese_bonus(ordinary,"pt-BR")==0


def test_order_books():
    en=books.entry("Linux","https://site.com/en",books.IA,language="eng")
    br=books.entry("Linux","https://site.com/br",books.IA,language="por")
    br["author"]="Machado"
    assert books.select([[en,br]],"Linux","","pt-BR",None)[0]["url"]==br["url"]
    assert books.select([[en,br]],"Linux","","all",None)[0]["url"]==en["url"]


def test_genesis(monkeypatch):
    item=dict(hit("libgen.rs",title="Dom Casmurro"),url="http://libgen.rs/book/index.php?md5=123",engine=books.LG)
    mock=AsyncMock(return_value=([item],{}))
    monkeypatch.setattr(local,"_request",mock)
    obs={}
    rows,info=asyncio.run(books.collect("Dom Casmurro","pt-BR",obs,"libgen"))
    assert len(rows)==1 and rows[0]["url"].startswith("https://libgen.rs/")
    assert mock.await_args.args[1]["engines"]==books.LG and obs[books.LG]=="Respondeu"
    assert not books.genesis_record(dict(item,url="https://bad.example/book/index.php?md5=123"),"")


def test_timeout(monkeypatch):
    monkeypatch.setattr(local,"_request",AsyncMock(side_effect=TimeoutError))
    obs={}
    rows,info=asyncio.run(books.collect("Dom Casmurro","pt-BR",obs,"libgen"))
    assert not rows and info["partial"] and "Tempo esgotado" in info["warning"]
    assert local.STATS[books.LG]["until"]>0


def test_zlibrary(monkeypatch):
    row=dict(hit("z-library.sk",title="Dom Casmurro"),url="https://z-library.sk/book/123/abcd/title.html")
    other=dict(row,url="https://z-library.sk.evil.example/book/123/abcd/title.html")
    mock=AsyncMock(return_value=([row,other],{}))
    monkeypatch.setattr(local,"_request",mock)
    result,info=asyncio.run(books.collect("Dom Casmurro","pt-BR",{},"zlibrary"))
    assert len(result)==1 and result[0]["source"]=="Z-Library"
    assert "site:z-library.sk/book/" in mock.await_args.args[1]["q"]
    assert urlsplit(books.shortcuts("a/b?x=1#tag","zlibrary")[0][1]).path.endswith("a%2Fb%3Fx%3D1%23tag")


def test_doi():
    assert papers.article_doi("https://oadoi.org/10.1234/abc.12")=="10.1234/abc.12"
    assert papers.article_doi("https://journals.example/doi/abs/10.1234/abc.12?a=3")=="10.1234/abc.12"
    for value in ["10.1234/../abc","https://notdoi.org/10.1234/no","10.1234/bad ?","abc"]:
        assert not papers.article_doi(value)
    with TestClient(server.app,base_url=server.BASE,headers={"Origin":server.BASE}) as c:
        result=c.post("/buscar",json={"profile":"papers","q":"doi:10.1038/171737a0"}).json()
        assert result["academic"]["links"][1][1]=="https://sci-hub.ru/10.1038/171737a0"
        assert not result["rows"] and not result["observations"]


def test_doi_in_metadata(monkeypatch):
    row=dict(hit("publisher.example"),doi="10.1234/abc")
    monkeypatch.setattr(local,"_request",AsyncMock(return_value=([row],{})))
    monkeypatch.setattr(papers.academic_translation,"translate",AsyncMock(return_value={"english":"Linux"}))
    rows,_=asyncio.run(papers.collect("Linux","pt-BR",{}))
    assert rows[0]["sci_hub"]=="https://sci-hub.ru/10.1234/abc"
