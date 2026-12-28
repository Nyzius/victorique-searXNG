"""Offline catalogue and panel checks."""
import asyncio
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient
import httpx
import pytest

import server
import books
from app.tools import searx_local as local


@pytest.fixture(autouse=True)
def reset(monkeypatch):
    monkeypatch.setattr(local,"STATS",{name:local.fresh() for name in local.STATS})
    monkeypatch.setattr(server,"searches",server.Recent(8))
    monkeypatch.setattr(server,"connection_stamp",lambda:None)
    monkeypatch.setattr(server,"stamp",None)


def test_isbn():
    assert books.isbn("ISBN-13: 978-0-451-52493-5")=="9780451524935"
    assert books.isbn("0-451-52493-4")=="0451524934"
    assert books.isbn("080442957X")=="080442957X"
    assert not books.isbn("9780451524930")
    assert not books.isbn("1984")
    assert asyncio.run(books.collect("9780451524930","pt-BR",{}))[1]["warning"]


def test_catalogue_fields():
    assert not books.archive({"title":"book","identifier":"../foo"},"")


def test_scoped():
    def result(url,group):
        return books.scoped(dict(url=url,title="Dom Casmurro",snippet="",engine="yahoo"),group,"")
    assert result("https://www.gutenberg.org/ebooks/55752","classics")["access"]=="Leitura gratuita"
    assert not result("https://gutenberg.org/ebooks/author/23","classics")
    assert not result("https://gutenberg.org.other.org/ebooks/55752","classics")
    assert not result("https://www.gutenberg.org/ebooks/55752","catalogs")
    assert result("https://books.google.com/books/about/name?id=abcdef","catalogs")["source"]=="Google Livros"
    assert not result("https://books.scielo.org/id/abc/pdf/name-9781234567890-01.pdf","academic")
    assert result("https://library.oapen.org/handle/20.500.12657/123","academic")["source"]=="OAPEN"


def test_selection():
    rows=[books.entry("Dom Casmurro","https://archive.org/details/"+str(i),books.IA,"Machado de Assis",year)
          for i,year in enumerate(["1900","1900","1980"])]
    rows.append(books.entry("Book about Rio","https://example.org/book","yahoo",snippet="Dom Casmurro"))
    result=books.select([rows],"Dom Casmurro","","pt-BR",None)
    assert len(result)==2 and {r["meta"] for r in result}=={"1900","1980"}


def test_proxy_and_isolation(monkeypatch):
    clients=[]
    def handle(req):
        assert req.url.host=="archive.org"
        assert "Casmurro" in req.url.params["q"]
        return httpx.Response(200,json={"response":{"docs":[{"identifier":"dom-casmurro","title":"Dom Casmurro"}]}})
    cls=httpx.AsyncClient
    def factory(**options):
        clients.append(options)
        return cls(transport=httpx.MockTransport(handle))
    monkeypatch.setattr(books.httpx,"AsyncClient",factory)
    rows,info=asyncio.run(books.collect("Dom Casmurro","pt-BR",{},"archive"))
    assert rows[0]["source"]==books.IA and not info["partial"]
    assert clients[1]["proxy"]=="http://127.0.0.1:8118"
    assert all(not c["trust_env"] and not c["follow_redirects"] for c in clients)


def test_panel(monkeypatch):
    rows=[books.entry("Dom Casmurro","https://archive.org/details/"+str(i),books.IA,
                      cover="https://archive.org/services/img/"+str(i)) for i in range(24)]
    get=AsyncMock(return_value=(rows,{"partial":False}))
    monkeypatch.setattr(books,"collect",get)
    monkeypatch.setattr(server.semantic,"rerank",AsyncMock(return_value=rows[::-1]))
    with TestClient(server.app,base_url=server.BASE,headers={"Origin":server.BASE}) as c:
        def run(**args):
            return c.post("/buscar",json={"profile":"books","q":"Dom Casmurro",**args})
        assert run(source="filosofia").status_code==400
        a,b=run().json(),run(page=2).json()
        assert len(a["rows"])==18 and len(b["rows"])==6 and b["cached"]
        assert a["more"] and not b["more"] and a["academic"] is None
        assert a["rows"][0]["preview"].startswith("/miniatura/") and "cover" not in a["rows"][0]
        assert run(semantic=True).json()["rows"][0]["url"]==rows[-1]["url"]
        assert get.await_count==1
        assert not run(source="classics").json()["cached"]


def test_scholarly_books():
    doc=dict(title="The Political Philosophy of Refuge",type="book",id="https://openalex.org/W1234",
             publication_year=2019,authorships=[{"author":{"display_name":"Author"}}],
             open_access={"is_oa":True,"oa_url":"http://repository.example/record"})
    book=books.scholarly(doc)
    assert book["url"]==doc["id"] and book["author"]=="Author"
    assert not books.scholarly(dict(doc,type="article"))
    assert not books.scholarly(dict(doc,open_access={"is_oa":False}))
    assert books.params(books.OA,"economia","pt-BR","")["filter"]=="type:book,is_oa:true"

def test_book_repetition_uses_author_and_work_instead_of_domain():
    first=dict(title='O ente e a essência',author='São Tomás de Aquino',source='Aquinas.cc')
    duplicate=dict(title='O Ente e a Essência',author='Santo Tomás de Aquino',source='Portal Conservador')
    others=[dict(first,title=f'Tratado {i}') for i in range(18)]
    namesake=dict(first,author='Outro autor')
    assert books.distinct_first([first,duplicate,*others,namesake])==[first,*others,namesake,duplicate]
