import pytest
import server, works, books, index_works
from fastapi.testclient import TestClient
from unittest.mock import AsyncMock

@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(server,"searches",server.Recent(20))
    monkeypatch.setattr(server,"lookup",AsyncMock(side_effect=AssertionError("unexpected network")))
    monkeypatch.setattr(server.semantic,"rerank",AsyncMock(side_effect=AssertionError("unexpected model")))
    with TestClient(server.app,base_url=server.BASE,headers={"Origin":server.BASE}) as c:
        yield c

def search(client,q,profile="works",**args):
    response=client.post("/buscar",json=dict(q=q,profile=profile,**args))
    assert response.status_code==200
    return response.json()

def test_aquinas(client):
    result=search(client,"o vício da avareza")
    assert result["rows"][0]["ref"]=="ST.II-II.Q118.A7"
    article=search(client,"ST.II-II.Q118.A1")["rows"][0]
    assert article['url']=="https://aquinas.cc/la/pt/~ST.II-II.Q118.A1"
    assert article['snippet'].startswith('Resposta de Tomás')
    r=client.get('/obras/'+article['section']).json()
    assert 'Objeção 1' in r['body'] and 'Resposta à objeção 1' in r['body']
    assert client.get('/obras/'+r["prev"]).json()['ref']=='ST.II-II.Q118'
    assert client.get('/obras/'+r['next']).json()['ref']=='ST.II-II.Q118.A2'
    assert client.get('/obras/000').status_code==404

def test_hoppe(client):
    j=search(client,"ética argumentativa hoppeana")
    assert j["rows"][0]["author"]=="Hans-Hermann Hoppe"
    assert j["rows"][0]["kind"]=="EPUB"
    assert j["rows"][0]["language"]=="pt"
    assert not j["ranked"]
    assert not search(client,"ética argumentativa hoppeana",source="aq")["rows"]

def test_format_filters_and_pagination(client):
    j=search(client,"*",book="Ação Humana",edition="pt",source="irb")
    assert len(j["rows"])==18 and j["more"]
    k=search(client,"*",book="Ação Humana",edition="pt",source="irb",page=2)
    assert k["cached"] and k["rows"][0]["section"]!=j["rows"][0]["section"]
    assert not search(client,"*",book="Ação Humana",edition="en",source="irb")["rows"]
    assert not search(client,"*",author="Nonexistent")['rows']
    assert search(client,"capítulo 2",book="Ação Humana")['rows'][0]['title'].startswith("Capítulo 2")
    pdf=search(client,"estado",book="A Anatomia do Estado")["rows"][0]
    assert pdf["kind"]=="PDF" and ".pdf#page=" in pdf['url']
    assert client.get('/obras/'+pdf['section']).json()['body']
    html=search(client,"*",book="Anatomy of the State")["rows"][0]
    assert html["kind"]=="HTML" and "/read/" in html["url"]

def test_sources(client):
    assert 'openlibrary' not in books.SOURCES
    assert client.post("/buscar",json=dict(q="Hoppe",profile="books",source="openlibrary")).status_code==400
    for site,term in [('irb','Rothbard'),('imb','Mises'),('ih','Kirzner'),('fc','Hoppe'),('la','Hoppe')]:
        rows=search(client,term,"books",source=site)["rows"]
        assert rows and all(r["source"]==works.SOURCES[site] for r in rows)
    r=search(client,'ética argumentativa hoppeana','papers',source='fc')['rows']
    assert len(r)>=2 and all('#article-' in a['url'] for a in r)

def test_mirror():
    one=dict(source='FreeCapitalists',url='https://freecapitalists.org/books/human-action/',title='Human Action')
    two=dict(source='mises.org',url='https://mises.org/online-book/human-action',title='Human Action | Mises Institute')
    assert server.distinct_editions([two,one])==[one]

def test_safe_terms_and_unknown_filters(client):
    assert search(client,'") OR *')["rows"]==[]
    assert client.post('/buscar',json=dict(q="avareza",profile="works",source="archive")).status_code==400
    assert len(client.get('/obras').json())>100


def test_aquinas_live_collection(client):
    rows=[r for r in client.get('/obras').json() if r['site']=='aq']
    titles={r['book'] for r in rows}
    assert len(titles)>=139
    assert {'Questões disputadas sobre a alma','Sentença do livro De anima','O ente e a essência'} <= titles
    for ref in ('QDeVer.Q1.A1','DeEnte.C1','SCG1.C1'):
        result=search(client,ref,source='aq')['rows'][0]
        assert result['url'].endswith('~'+ref)
        data=client.get('/obras/'+result['section']).json()
        assert data['body'] and data['ref']==ref
        assert client.get('/obras/'+data['next']).json()['book']==result['book']


def test_automatic_refresh(client,monkeypatch,tmp_path):
    import sqlite3
    import live_works
    from contextlib import closing
    monkeypatch.setattr(live_works,'HOME',tmp_path)
    with closing(sqlite3.connect(tmp_path/'catalogo.sqlite3')) as cat:
        cat.executescript("CREATE TABLE bibliotecas(id,nome); INSERT INTO bibliotecas VALUES('novo','Exemplo');")
    with closing(sqlite3.connect(tmp_path/'novo.sqlite3')) as db:
        db.executescript("""CREATE TABLE secoes(id,origem,livro,autor,idioma,tipo,ordem,titulo,texto,url,referencia,licenca);
            CREATE TABLE trechos(id INTEGER PRIMARY KEY,secao,inicio,texto);
            CREATE VIRTUAL TABLE busca USING fts5(titulo,texto,metadados);""")
        def publish(n):
            key=f'{n:024x}'
            db.execute("INSERT INTO secoes VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (key,'site','Obra '+str(n),'Autor','pt','Texto',0,'Exemplo','essência','https://example.org/','',''))
            db.execute("INSERT INTO trechos VALUES(?,?,0,'essência')",(n,key))
            db.execute("INSERT INTO busca(rowid,titulo,texto,metadados) VALUES(?,'Exemplo','essência','Autor')",(n,))
            db.commit()
        publish(1)
        assert len(client.get('/obras').json())==1
        assert len(search(client,'essência',source='novo')['rows'])==1
        assert search(client,'essência',source='novo')['cached']
        publish(2)
        assert len(client.get('/obras').json())==2
        after=search(client,'essência',source='novo')
        assert not after['cached'] and len(after['rows'])==2

def test_display_modes(client):
    mode={'view':'books'}
    multiple=search(client,'Hoppe e Rothbard',advanced=mode)
    assert multiple['visible']==len(multiple['rows'])==18
    assert {r['author'] for r in multiple['rows']}=={'Murray N. Rothbard','Hans-Hermann Hoppe'}
    assert all(r['volume'] for r in multiple['rows'])
    assert len({(r['author'],r['book'],r['language']) for r in multiple['rows']})==18
    thomas=search(client,'Santo Tomás de Aquino',advanced=mode)
    assert thomas['candidates']>54
    title=search(client,'O ente e a essência',advanced=mode)['rows']
    assert len(title)==1 and title[0]['source']=='Aquinas.cc'
    assert len(client.get('/sumario/'+title[0]['section']).json())==8
    assert not search(client,'ST.II-II.Q118.A1',advanced=mode)['rows'][0].get('volume')
    assert search(client,'avareza',advanced=mode)['rows'][0]['volume']
    assert not search(client,'avareza',advanced={'view':'global'})['rows'][0].get('volume')
    inside=search(client,'avareza',advanced=mode,book='Suma Teológica',source='aq')
    assert inside['rows'] and all(not r.get('volume') and r['ref'].startswith('ST.') for r in inside['rows'])
