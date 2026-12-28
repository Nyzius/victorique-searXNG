import asyncio
import sqlite3
import pytest
from fastapi.testclient import TestClient
import server,lexicon as lex,academic_translation as tr


def test_titles_and_language():
    assert lex.key("λόγος")==lex.key("ΛΟΓΟΣ")==lex.greek("logos")
    assert lex.key("justiça")==lex.key("Justica")
    assert len(lex.sources())==20 and sum(bool(d['n']) for d in lex.sources())==18
    assert lex.search("iustitia","lewis")['rows'][0]['title']=="justitia"
    assert lex.search("virtude","lsj")['rows'][0]['title']=="ἀρετή"
    assert lex.search("libertarismo","nova")['rows'][0]['url'].endswith('/libertarismo/')
    assert lex.search("democracia","politica")['rows'][0]['label']=="OCR"
    assert lex.search("logos","lsj")['rows'][0]['title']=="λόγος"


def test_glossary_priority(monkeypatch):
    assert lex.english('justiça')=='justice'
    assert not lex.english('liberdade')
    assert not lex.english('amor')
    assert not lex.english('a justiça')
    assert asyncio.run(tr.translate('justiça'))['method']=='Wikcionário · Kaikki'
    assert asyncio.run(tr.translate('ética argumentativa'))['method']=='glossário'
    monkeypatch.setattr(lex,'FILE',lex.FILE.parent/'missing.test')
    assert lex.english('justiça')==''


def test_dictionary_routes(monkeypatch):
    async def offline(*a,**kw):raise AssertionError('rede')
    monkeypatch.setattr(lex,'fetch',offline)
    with TestClient(server.app,base_url=server.BASE,headers={'Origin':server.BASE}) as c:
        params=dict(q='justiça',profile='dictionary')
        data=c.post('/buscar',json=params).json()
        assert data['rows'][0]['src']=='mario'
        assert any(item['src']=='sep' for item in data['rows'])
        assert any(item.get('edition') for item in data['rows'])
        exact=c.post('/buscar',json=dict(params,equivalents=False)).json()
        assert all(r['match']!='translated' for r in exact['rows'])
        doc=next(r for r in data['rows'] if r['src']=='politica')
        assert c.get('/dicionarios/'+str(doc['id'])).json()['body'].startswith(doc['body'][:90])
        assert c.get('/dicionarios/0').status_code==404
        assert c.post('/buscar',json=dict(params,source='https://example.com')).status_code==400


def test_gluetun_only(monkeypatch):
    import httpx
    original=httpx.AsyncClient
    def handler(req):
        assert req.url.host=='www.liriocatolico.com.br'
        assert req.url.path.endswith('/api/justica/data.html')
        return httpx.Response(200,text='<p>Definição</p><script>nunca</script>')
    def client(**kwargs):
        assert kwargs.pop('proxy')=='http://127.0.0.1:8118'
        assert not kwargs['follow_redirects'] and not kwargs['trust_env']
        return original(transport=httpx.MockTransport(handler),**kwargs)
    monkeypatch.setattr(httpx,'AsyncClient',client)
    item=lex.search("justiça","mario")['rows'][0]
    assert asyncio.run(lex.fetch(item=item))[0]['body']=='Definição'
