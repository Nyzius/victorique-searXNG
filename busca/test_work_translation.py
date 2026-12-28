import asyncio
from unittest.mock import AsyncMock
import numpy as np
from fastapi.testclient import TestClient
import pytest
import server, research, work_translation as wt


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(server,'translations',server.Recent(20))
    monkeypatch.setattr(server,'searches',server.Recent(20))
    monkeypatch.setattr(server,'generate',AsyncMock(side_effect=AssertionError('Qwen')))
    monkeypatch.setattr(server,'lookup',AsyncMock(side_effect=AssertionError('Rede')))
    monkeypatch.setattr(research,'cache',research.OrderedDict())
    with TestClient(server.app,base_url=server.BASE,headers={'Origin':server.BASE}) as c:
        yield c
    server.generate.assert_not_awaited()
    server.lookup.assert_not_awaited()


def search(c,q,**kwargs):
    r=c.post('/buscar',json=dict(profile='works',q=q,**kwargs))
    assert r.is_success,r.text[:160]
    return r.json()


def test_two_titles_and_author_navigation(client,monkeypatch):
    model=AsyncMock(side_effect=AssertionError())
    monkeypatch.setattr(wt.academic_translation,'translate',model)
    res=search(client,'Ação Humana',advanced={'view':'books'})
    assert [r['title'] for r in res['rows']][:2]==['Ação Humana','Human Action']
    assert res['translation']['english']=='human action'
    pt=search(client,'Ação Humana',advanced={'view':'books','translate':False})
    assert not pt['translation'] and all(x['language']=='pt' for x in pt['rows'])
    assert not search(client,'Hoppe e Rothbard',advanced={'view':'books'})['translation']
    assert not search(client,'ST.II-II.Q118.A1',semantic=True)['translation']
    assert not search(client,'divisão do trabalho',advanced={'mode':'exact'})['translation']
    model.assert_not_called()


def test_translation_cache_scope_and_fallback(client,monkeypatch):
    model=AsyncMock(return_value={'english':'division of labour','method':'MarianMT'})
    monkeypatch.setattr(wt.academic_translation,'translate',model)
    q='organização das tarefas produtivas'
    base=dict(edition='en',advanced={'sites':['fc']})
    res=search(client,q,**base)
    assert res['rows'] and all(r['source']=='FreeCapitalists' and r['language']=='en' for r in res['rows'])
    assert len({r['section'] for r in res['rows']})==len(res['rows'])
    assert not search(client,q,edition='en',advanced={'sites':['fc'],'translate':False})['rows']
    blocked=search(client,q,edition='en',advanced={'sites':['fc'],'exclude':'labor labour'})
    assert not blocked['rows']
    assert model.await_count==1
    assert client.post('/limpar',json={}).is_success
    assert not server.translations.items
    model.side_effect=RuntimeError()
    fallback=search(client,'justiça')
    assert fallback['translation']['warning'] and fallback['rows']


def test_vector_batch_and_cache(monkeypatch):
    cache=research.OrderedDict()
    monkeypatch.setattr(research,'cache',cache)
    model=AsyncMock(return_value=np.eye(2,768))
    monkeypatch.setattr(research.semantic,'embed',model)
    async def run():
        for _ in range(2):
            arr=await research.embeddings(['conhecimento','knowledge'])
            assert arr.shape==(2,768)
            assert np.allclose(arr,np.eye(2,768))
    asyncio.run(run())
    model.assert_awaited_once_with(['search_query: conhecimento','search_query: knowledge'])


def test_semantic_second_language(client,monkeypatch):
    model=AsyncMock(return_value=np.eye(2,768))
    monkeypatch.setattr(research.semantic,'embed',model)
    search(client,'livre arbítrio',semantic=True,advanced={'sites':['fc']})
    model.assert_awaited_once_with(['search_query: livre arbítrio','search_query: free will'])
