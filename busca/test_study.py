from collections import Counter
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
import server
import study


@pytest.fixture
def client():
    with TestClient(server.app,base_url=server.BASE,headers={'Origin':server.BASE}) as c:
        yield c


def test_domain_and_candidates():
    dominant=[{'url':f'https://{i}.example.com.br/doc'} for i in range(30)]
    other=[{'url':f'https://example{i}.com.br/doc'} for i in range(20)]
    mixed=study.diversify(dominant+other)
    assert [x for x in mixed[:18] if x in dominant]==dominant[:3]
    assert sorted(x['url'] for x in mixed)==sorted(x['url'] for x in dominant+other)
    assert study.diversify(dominant)==dominant
    assert study.visible(dominant)==3
    assert study.visible(mixed[:18])==18
    assert study.visible(study.diversify(dominant+other[:2])[:18])==5


def test_shelf(client):
    item=dict(title='Obra',section='a'*24,kind='history')
    def add(**kwargs):
        r=client.post('/estudo/item',json={**item,**kwargs})
        assert r.status_code==200
        return r.json()
    def change(action,**kwargs):
        assert client.post('/estudo/alterar',json=dict(action=action,**kwargs)).is_success
    def entries():
        return client.get('/estudo').json()['items']
    assert not add()['saved'] and not entries()
    change('enable')
    add()
    add()
    assert len(entries())==1
    change('disable')
    change('clear')
    assert not entries() and not add()['saved']
    assert add(kind='favorite',folder='a')==add(kind='favorite',folder='a')
    add(kind='favorite',folder='b')
    change('rename',folder='a',value='c')
    assert {r['folder'] for r in entries()}=={'b','c'}
    change('move',id=entries()[0]['id'],value=entries()[1]['folder'])
    assert len(entries())==1
    key=add(kind='note',quote='Trecho selecionado',start=10)['id']
    change('edit',id=key,value='Comentário')
    annotations=client.post('/estudo/marcacoes',json=item).json()
    assert len(annotations['items'])==1 and annotations['items'][0]['note']=='Comentário'
    assert not annotations['history']
    change('delete',id=key)
    assert len(entries())==1
    assert client.post('/estudo/item',json=dict(title='link',kind='favorite',url='javascript:X')).status_code==400


def test_servers(client):
    names=['one','two','three']
    for _ in range(3):
        study.observe('first',names,Counter(),{'one':'captcha','two':'403','three':'timeout'})
        study.observe('second',names,Counter(three=1),{'one':'captcha'})
    health=study.health('first')
    assert health['recent']['alert'] and health['recent']['blocked']==6
    assert health['recurring']==['one']
    assert not study.health('second')['recent']['alert']
    assert not study.health(None)['recent']['alert']


def test_engine(client,monkeypatch):
    local=server.searx_local
    name='mwmbl'
    assert client.post('/motores/configurar',json=dict(name='missing',enabled=False)).status_code==400
    for state in [False,True]:
        assert client.post('/motores/configurar',json=dict(name=name,enabled=state)).is_success
        assert (name in local.DISABLED)==(not state)
        assert (name in study.init())==(not state)
        if not state:
            assert not local.ready(name)
            fake=AsyncMock()
            monkeypatch.setattr(local,'_request',fake)
            import asyncio
            assert asyncio.run(local.batch(None,{},[name],{}))==([],{})
            fake.assert_not_called()


def test_toc(client):
    first=client.post('/buscar',json=dict(q='ST.II-II.Q118.A1',profile='works')).json()['rows'][0]
    table=client.get('/sumario/'+first['section']).json()
    assert len(table)>3000 and table[0]['ref']=='ST.Pr'
    assert table[-1]['ref'].startswith('ST.IIISup.')
    assert client.get('/obras/'+table[0]['id']).json()['next']==table[1]['id']
    assert client.get('/obras/'+table[1]['id']).json()['prev']==table[0]['id']
    assert all(0<=s['done']<=s['total'] for s in client.get('/bibliotecas').json())


def test_question(client,monkeypatch):
    import json
    fake=AsyncMock(return_value=dict(answer='Teste [1]'))
    monkeypatch.setattr(server,'generate',fake)
    payload=dict(question='Compare',excerpts=['A'*3000,'B'*3000])
    assert client.post('/estudo/perguntar',json=payload,headers={'Origin':'https://example.com'}).status_code==403
    assert client.post('/estudo/perguntar',json=payload).is_success
    assert len(json.loads(fake.await_args.args[1])['fontes'][1]['trecho'])==2300
