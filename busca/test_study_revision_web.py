import asyncio,json,pytest,httpx
import server as s
from unittest.mock import AsyncMock

@pytest.mark.asyncio
async def test_offline_boundary(monkeypatch):
    blocked=AsyncMock(side_effect=AssertionError("network"))
    monkeypatch.setattr(s,"lookup",blocked)
    for profile in ("web","papers","books","news","images","videos","dictionary"):
        with pytest.raises(s.HTTPException) as err:
            await s.search(s.Query(q="pesquise só no acervo local sobre o ente",profile=profile,source="faria" if profile=="dictionary" else ""))
        assert err.value.status_code==400
    assert not blocked.called

@pytest.mark.asyncio
async def test_handoff_and_proof(monkeypatch):
    monkeypatch.setattr(s,"sessions",s.Recent(4))
    monkeypatch.setattr(s,"handoffs",s.Recent(1))
    row=dict(section="a"*24,title="Página 93 · OCR",kind="PDF",author="Mário Ferreira dos Santos",book="Simbólica",snippet="Estudo do esquema")
    proof=s.evidence_for(1,row,"works")
    assert "Mário" in proof["título"] and "Simbólica" in proof["título"] and proof["ocr"]
    key="a"*40
    s.sessions.put(key,("esquema","works",[row],[proof],True),300)
    await s.transfer(s.Transfer(key=key,selected=[1]))
    hand=await s.receive()
    assert hand["sources"][0]["page"]==93 and hand["sources"][0]["selected"]
    with pytest.raises(s.HTTPException):await s.receive()

@pytest.mark.asyncio
async def test_stream_think_boundaries():
    def simulate(req):
        parts=["<thi","nk>análise","</think>","texto"," [4]"]
        return httpx.Response(200,text="".join("data: "+json.dumps({"choices":[{"delta":{"content":x}}]})+"\n" for x in parts)+"data: [DONE]\n")
    chunks=[]
    tok=s.emitter.set(chunks.append)
    try:
        async with httpx.AsyncClient(transport=httpx.MockTransport(simulate)) as c:await s.completion(c,{})
        assert "".join(x["delta"] for x in chunks)=="texto [4]"
    finally:s.emitter.reset(tok)

@pytest.mark.asyncio
async def test_first_sources_before_slow(monkeypatch):
    local=s.searx_local
    monkeypatch.setattr(local,"STATS",{k:local.fresh() for k in local.STATS})
    monkeypatch.setattr(local,"DISABLED",{"mwmbl"})
    delivered=asyncio.Event()
    seen=[]
    async def batch(client,params,names,obs):
        seen.extend(names)
        if "yahoo" in names:await asyncio.wait_for(delivered.wait(),2)
        return [dict(url="https://example.org/"+name.replace(" ","_"),engine=name,title="Exemplo",snippet="Texto") for name in names],{}
    monkeypatch.setattr(local,"batch",batch)
    token=local.preview.set(lambda data:delivered.set())
    try:
        rows=await local.lookup("exemplo",observations={})
        assert delivered.is_set() and rows and "mwmbl" not in seen and len(seen)==len(set(seen))
    finally:local.preview.reset(token)
