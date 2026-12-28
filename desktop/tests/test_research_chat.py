import json
import httpx
import pytest
from app.core import inquiry as lib
from app.tools.catalog import classify


@pytest.mark.parametrize("query,mode,web,profiles",[
    ("avareza","chat",True,[]),
    ("O que significa essentia?","auto",False,["dictionary"]),
    ("CIC 2536","auto",False,["works"]),
    ("O que é a avareza?","auto",False,["works","dictionary"]),
    ("notícias do Vaticano","auto",True,["news"]),
    ("artigos sobre Locke","auto",False,["works"]),
    ("artigos sobre Locke","auto",True,["papers"]),
    ("sem internet, propriedade","deep",True,["dictionary","works"]),
    ("meu CPF","web",True,[]),
    ("propriedade privada","deep",False,["dictionary","works","papers","web","books"]),
])
def test_plan(query,mode,web,profiles):
    assert lib.plan(query,classify(query),lib.Options(mode=mode),web)==profiles


def test_quote_and_number_validation():
    evidence=[dict(number=1,ref="CIC 2536",excerpt="O décimo mandamento condena a avidez.")]
    for marker in ["[CIC § 2536]","[2536]","CIC 2536"]:
        assert "[1]" in lib.fix_references(marker,evidence)
    assert lib.fix_references("[8000]",evidence)=="[8000]"
    assert lib.check('"Uma frase sem apoio" [8]',evidence)
    assert not lib.check('"O décimo mandamento condena a avidez." [1]',evidence)


async def test_bounded_followup_and_isolation(monkeypatch):
    calls=[]
    def respond(req):
        assert req.url.host=="127.0.0.1" and req.url.port==8889
        if req.url.path=="/obras":return httpx.Response(200,json=[dict(author="Ludwig von Mises")])
        if req.url.path.startswith("/obras/"):return httpx.Response(200,json=dict(body="Texto da obra"))
        data=json.loads(req.content)
        calls.append(data)
        return httpx.Response(200,json=dict(rows=[dict(title="Livro",section="d"*24,url="",author="Ludwig von Mises")]))
    monkeypatch.setattr(lib,"client",lambda:httpx.AsyncClient(base_url=lib.BASE,transport=httpx.MockTransport(respond)))
    history=[dict(role="assistant",sources=[dict(url="https://example.org/",profile="works",excerpt="texto anterior",
             title="Texto",topic="propriedade privada",number=1,note="privado")])]
    q="E o que Mises diria sobre isso?"
    opt=lib.Options(mode="works",memory=True)
    rows,_=await lib.collect(q,classify(q),opt,["works"],history,8192)
    assert calls[0]["q"]=="propriedade privada" and calls[0]["author"]=="Ludwig von Mises"
    assert len(rows)==2 and rows[0]["url"].startswith(lib.BASE+"/#obra=")
    assert "privado" not in lib.prompt(rows)
    opt.memory=False
    rows,_=await lib.collect(q,classify(q),opt,["works"],history,8192)
    assert len(rows)==1 and "propriedade privada" not in calls[-1]["q"]


def test_chat_study_and_notes(client,monkeypatch):
    from app.core import assistant
    from app.main import settings
    monkeypatch.setattr(settings,"tts_enabled",False)
    async def fetch(*args,**kwargs):
        return [dict(number=1,title="Catecismo",ref="CIC 2536",profile="works",url=lib.BASE+"/#obra="+"d"*24,
                     excerpt="O décimo mandamento condena a avidez.",topic="avareza")],["Obras"]
    async def model(**kwargs):
        assert "O décimo mandamento" in kwargs["system_prompt"]
        yield "O CIC 2536 condena a avidez. [2536]"
    monkeypatch.setattr(lib,"collect",fetch)
    monkeypatch.setattr(assistant.ollama_client,"chat_stream",model)
    for remember in [False,True]:
        payload=dict(message="CIC 2536",backend="ollama",research=dict(mode="works",memory=remember,verify=False))
        r=client.post("/api/chat",json=payload)
        events=[json.loads(l[6:]) for l in r.text.splitlines() if l.startswith("data: ")]
        done=events[-1]
        assert "[1]" in done["content"]
        path="/api/conversations/"+done["conversation_id"]+"/bibliography"
        sources=client.get(path).json()
        assert ("excerpt" in sources[0])==remember
        p=path+"/"+done["message_id"]
        assert client.post(p,json=dict(number=1,note="nota",favorite=True)).is_success
        assert client.get(path).json()[0]["note"]=="nota"
        assert client.post(p,json=dict(number=2,note="outra")).status_code==404
        from app.memory.conversation_store import conversation_store
        other=conversation_store.create_conversation()["id"]
        other_path="/api/conversations/"+other+"/bibliography"
        assert client.get(other_path).json()==[]
        assert client.post(other_path+"/"+done["message_id"],json=dict(number=1,note="outra")).status_code==404
        assert client.get(path).json()[0]["note"]=="nota"

async def test_research_scope_and_external_dictionary(monkeypatch):
    def respond(req):
        assert req.url.path=="/buscar"
        assert json.loads(req.content)["source"]=="sep"
        return httpx.Response(200,json={"rows":[dict(title="Justice",url="https://example.org/justice",name="SEP")]})
    monkeypatch.setattr(lib,"client",lambda:httpx.AsyncClient(base_url=lib.BASE,transport=httpx.MockTransport(respond)))
    history=[dict(role="assistant",sources=[dict(url="https://example.org/other",profile="dictionary",
             excerpt="outro",title="Texto",topic="virtude",number=1,scope=[[],"","","mario"])])]
    q="E sobre justiça?"
    opt=lib.Options(mode="dictionary",memory=True,dictionary="sep")
    rows,_=await lib.collect(q,classify(q),opt,["dictionary"],history,8192)
    assert len(rows)==1 and rows[0]["metadata_only"]
    opt.dictionary="faria"
    rows,log=await lib.collect(q,classify(q),opt,["dictionary"],history,8192)
    assert not rows and "ative verbetes externos" in log[0]

async def test_slow_engine_keeps_other_sources(monkeypatch):
    import asyncio
    async def respond(req):
        if json.loads(req.content)["profile"]=="papers":
            await asyncio.sleep(5)
        return httpx.Response(200,json={"rows":[dict(title="Resultado",url="https://example.org/ok")]})
    monkeypatch.setattr(lib,"SEARCH_BUDGET",0.1)
    monkeypatch.setattr(lib,"client",lambda:httpx.AsyncClient(base_url=lib.BASE,transport=httpx.MockTransport(respond)))
    q="propriedade privada"
    rows,log=await lib.collect(q,classify(q),lib.Options(mode="deep"),["web","papers"],[],8192)
    assert [row["profile"] for row in rows]==["web"]
    assert "Artigos · tempo esgotado" in log
