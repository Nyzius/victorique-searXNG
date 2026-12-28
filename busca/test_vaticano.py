import asyncio
import sqlite3
from unittest.mock import AsyncMock
from fastapi.testclient import TestClient
import server,works,vatican_news as feed

def test_news_without_index(monkeypatch):
    rss=b"""<rss><channel><item><title>A paz</title><description>Noticia</description>
    <link>https://www.vaticannews.va/pt/papa/news/x.html</link>
    <pubDate>Tue, 15 Dec 2026 08:00:00 +0000</pubDate></item>
    <item><title>Outra</title><link>https://www.vaticannews.va.fake/pt/x</link>
    <pubDate>Tue, 15 Dec 2026 08:00:00 +0000</pubDate></item></channel></rss>"""
    rows=feed.parse(rss)
    assert len(rows)==1
    mocked=AsyncMock(return_value=rows)
    monkeypatch.setattr(feed,'download',mocked)
    for name,value in [('expires',0),('last_ok',0),('stories',[])]:monkeypatch.setattr(feed,name,value)
    monkeypatch.setattr(server,'searches',server.Recent(10))
    monkeypatch.setattr(server,'lookup',AsyncMock(side_effect=AssertionError('no external engine')))
    with TestClient(server.app,base_url=server.BASE,headers={'Origin':server.BASE}) as c:
        for q in ('*','paz','guerra'):
            r=c.post('/buscar',json=dict(profile='news',source='vnews',q=q))
            assert r.status_code==200
            assert len(r.json()['rows'])==int(q!='guerra')
        assert mocked.await_count==1
    with works.live.open_ro(works.live.HOME/'catalogo.sqlite3') as db:
        for table in ['bibliotecas','catalogo','obras']:
            assert db.execute('select count(*) from '+table+' where '+('id' if table=='bibliotecas' else 'site')+'=?',('vnews',)).fetchone()[0]==0

def test_vatican_sections():
    assert works.vatican_articles('CIC 2536','pt-BR')[0]['ref']=='CIC 2536'
    assert works.search('§ 2536','pt-BR')[0]['ref']=='CIC 2536'
    assert works.vatican_articles('Laudato si','pt-BR')[0]['url'].startswith('https://www.vatican.va/')
    assert works.catalogue('Confissões','na')
    assert works.catalogue('Confissões','portal')
