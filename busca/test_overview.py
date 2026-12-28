import pytest,semantic,server,json
from unittest.mock import AsyncMock
@pytest.mark.asyncio
async def test_rerank_query_cache(monkeypatch):
    monkeypatch.setattr(semantic,'query_cache',semantic.OrderedDict())
    emb=AsyncMock(side_effect=lambda inputs:[[1.,0.] for x in inputs])
    monkeypatch.setattr(semantic,'embed',emb)
    rows=[dict(title=t,snippet=t) for t in ['texto','segundo']]
    for i in range(2):await semantic.rerank('teste',rows)
    assert [len(c.args[0]) for c in emb.await_args_list]==[3,2]
@pytest.mark.asyncio
async def test_follow(monkeypatch):
    fn=AsyncMock()
    monkeypatch.setattr(server,'generate',fn)
    t=json.dumps(dict(pergunta='Hoppe',fontes=[dict(n=3,trecho='Discurso')]))
    await server.summarize(server.Evidence(text=t,signature=server.sign(t),followup='Por quê?',context='Antes'))
    data=json.loads(fn.await_args.args[1])
    assert data['seguimento']=='Por quê?' and data['pergunta']=='Hoppe' and data['fontes'][0]['n']==3

@pytest.mark.asyncio
async def test_replace_overview(monkeypatch):
    import asyncio
    started=asyncio.Event()
    cleanup=asyncio.Event()
    release=asyncio.Event()
    order=[]
    monkeypatch.setattr(server,'generating',asyncio.Lock())
    async def fake(n):
        async with server.generating:
            order.append(n)
            if n==1:
                started.set()
                try:await asyncio.Future()
                finally:
                    cleanup.set()
                    await release.wait()
                    order.append('closed')
            return n
    monkeypatch.setattr(server,'generate',fake)
    first=asyncio.create_task(server.request_generation(True,1))
    await started.wait()
    second=asyncio.create_task(server.request_generation(True,2))
    await cleanup.wait()
    last=asyncio.create_task(server.request_generation(True,3))
    await asyncio.sleep(0)
    release.set()
    for t in (first,second):
        with pytest.raises(server.HTTPException) as err:await t
        assert err.value.status_code==409
    assert await last==3 and order==[1,'closed',3]
    assert server.active_request is None
