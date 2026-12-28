import json
from contextlib import closing
from unittest.mock import AsyncMock
import pytest
from fastapi.testclient import TestClient
import server, videos, links, indices, parallel_bible
from lxml import html
from app.core import citations, gpu_priority

def test_video_ids():
    item=dict(engine='youtube',url='https://www.youtube.com/watch?v=_-123456789&other=1',author='Canal')
    rows=list(videos.cards([item,item,dict(item,url='https://other.net/watch?v=_-123456789'),dict(item,url='javascript:alert(1)')]))
    assert len(rows)==1 and rows[0]['url'].endswith('v=_-123456789')

def test_video_search(monkeypatch):
    response=list(videos.cards([dict(engine='youtube',url='https://www.youtube.com/watch?v=_-123456789')]))
    search=AsyncMock(return_value=(response,False))
    monkeypatch.setattr(videos,'search',search)
    monkeypatch.setattr(server,'searches',server.Recent(20))
    with TestClient(server.app,base_url=server.BASE,headers={'Origin':server.BASE}) as c:
        for page in [1,1,2]:
            data=c.post('/buscar',json=dict(q='x',profile='videos',page=page)).json()
            assert data['rows'][0]['preview'].startswith('/miniatura/')
        assert search.await_count==2

def test_compare_numeric_gaps():
    tree=html.fromstring('<title>São João 3 Bíblia Ave Maria</title><h1>São João, 3</h1><p>1. Um</p><p>3. Três</p><h2>Notas</h2><p>4. Nota</p>')
    assert parallel_bible.extract(tree,'Bíblia Ave Maria',3,'São João')=={1:'Um',3:'Três'}
    with pytest.raises(ValueError):parallel_bible.extract(tree,'Vulgata Clementina',3,'São João')
    with pytest.raises(ValueError):parallel_bible.compare('Gn 1,1-2,3','ave','matos')

def test_structural_verses():
    result=list(indices.edges('Lição 6','CaJohn.C3.L6','Lição 6\n\n16 Texto\n\n17. Mais\n\nAgostinho. Comentário'))
    assert ('Catena Aurea','jo',3,16,17,0) in result
    assert ('Comentário','gl',5,22,22,0) in list(indices.edges('L. 6 (5:22)','Gal.C5.L6',''))
    assert citations.references('compare Jo 3,16 com CIC § 458')==['Jo 3,16','CIC 458']

def test_direction():
    if not indices.GRAPH.exists():pytest.skip('índice ainda não gerado')
    out=links.graph('Jo 3,16')
    assert any(x['ref']=='CaJohn.C3.L6' for x in out['nodes'])
    assert any('Augustine' in x['author'] and x['relation']=='Comentário' for x in out['nodes'])
    assert not links.graph('Jo 3,16',comments=False)['nodes']
    catechism=links.graph('CIC 458')['nodes'][0]
    assert 'São João 3,16' in links.graph(section=catechism['section'])['references']

def test_no_empty_evidence(monkeypatch):
    generate=AsyncMock(return_value={'ok':True})
    monkeypatch.setattr(server,'generate',generate)
    def payload(src):
        text=json.dumps(dict(fontes=src))
        return dict(text=text,signature=server.sign(text))
    empty=dict(título='Título',trecho='',n=1)
    full=dict(título='Livro',trecho='Passagem lida',n=2)
    with TestClient(server.app,base_url=server.BASE,headers={'Origin':server.BASE}) as c:
        assert c.post('/resumir',json=payload([empty])).status_code==400
        assert not generate.called
        assert c.post('/resumir',json=payload([empty,full])).status_code==200
        assert generate.await_args.args[2]==[full]
        assert json.loads(generate.await_args.args[1])['fontes']==[full]

def test_priority(tmp_path,monkeypatch):
    monkeypatch.setattr(gpu_priority,'ROOT',tmp_path)
    monkeypatch.setattr(gpu_priority,'resources',lambda:(4000,20))
    with closing(gpu_priority.claim('pesquisa')):
        assert gpu_priority.defer()=='Prioridade da pesquisa'
        with closing(gpu_priority.claim('chat')):
            assert gpu_priority.defer()=='Prioridade do chat'
    assert not gpu_priority.defer()
    monkeypatch.setattr(gpu_priority,'resources',lambda:(700,10))
    assert gpu_priority.defer()

def test_fulltext():
    if not indices.FT.exists():pytest.skip('índice ainda não gerado')
    data=links.definitions('avareza','kai')
    assert data['rows'] and all(x['src']=='kai' and x['body'] for x in data['rows'])
    assert not links.definitions('"""')["rows"]
