import httpx
import pytest
from app.core import inquiry as lib,citations
from app.tools.catalog import classify

@pytest.mark.parametrize('q,ref',[
    ('Compare Jo 3,16 com CIC 458','Jo 3,16; CIC 458'),
    ('Quais são os frutos em Gl 5,22-23?','Gl 5,22-23'),
    ('1 Cor 13,4-7','1 Cor 13,4-7'),
    ('Suma Teológica II-II, q. 118, a. 1','ST.II-II.Q118.A1')
])
def test_routing(q,ref):
    assert lib.plan(q,classify(q),lib.Options(),False)==['works']
    assert lib.topic(q)==ref

def test_book_identity():
    assert [i['book'] for i in citations.passages("Jo 3,16; Jó 2,1; I Jo 4,9")]==['São João','Jó','I São João']
    assert not list(citations.passages('Jo 22,1'))
    assert 'Hoppe' in citations.expand('ética argumentativa hoppeana')

async def test_link_without_evidence():
    assert await lib.source(None,'works',dict(external_bible=True,title='São João',snippet='Abrir no site')) is None
    src=await lib.source(None,'web',dict(title='Sem prova',url='https://example.org/'))
    assert src['metadata_only'] and 'Sem prova' not in lib.prompt([src])

async def test_explicit_parallel(monkeypatch):
    calls=[]
    def response(req):
        calls.append(req.url.path)
        if req.url.path=='/paralelo':
            return httpx.Response(200,json={'columns':[dict(name='Versão',url='https://example.org/',lines=['Texto'])],'start':16})
        return httpx.Response(200,json=dict(rows=[]))
    monkeypatch.setattr(lib,'client',lambda:httpx.AsyncClient(base_url=lib.BASE,transport=httpx.MockTransport(response)))
    opt=lib.Options(mode="works",parallel="matos")
    for enabled in [False,True]:
        q="Jo 3,16"
        rows,_=await lib.collect(q,classify(q),opt,['works'],[],8192,allow_parallel=enabled)
        assert bool(rows)==enabled
    assert calls.count('/paralelo')==1
