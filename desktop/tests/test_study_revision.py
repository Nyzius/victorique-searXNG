import httpx,json,pytest
from app.core import inquiry as i
from app.tools.catalog import classify

@pytest.mark.parametrize("q,term",[("Use só a biblioteca local para pesquisar potência e ato","potencia e ato"),("Pesquise apenas no acervo local sobre analogia do ente","analogia do ente")])
def test_privacy_modes(q,term):
    assert i.topic(q)==term
    for mode in ("auto","deep","chat","works","dictionary",*i.NETWORK):
        for web in (True,False):
            p=i.plan(q,classify(q),i.Options(mode=mode),web)
            assert not i.NETWORK.intersection(p)
            if mode in ("auto","deep"):assert "works" in p

@pytest.mark.parametrize("phrase,author",[("MFS","Mário Ferreira dos Santos"),("Losada","Luis de Lossada"),("Llull","Raimundo Lúlio"),("Suárez","Francisco Suárez")])
def test_authors(phrase,author):
    assert i.extract_authors([{"author":author}],phrase)==[author]
    text="O que diz "+phrase+" sobre o ser?"
    assert "works" in i.plan(text,classify(text),i.Options(),True)

async def test_compare_follow_and_local(monkeypatch):
    calls=[]
    catalog=[dict(author=name) for name in ("São Tomás de Aquino","Francisco Suárez")]
    def respond(req):
        if req.url.path=="/obras":return httpx.Response(200,json=catalog)
        if req.url.path.startswith("/obras/"):return httpx.Response(200,json={"body":"analogia do ente"})
        assert req.url.path=="/buscar"
        opts=json.loads(req.content)
        assert opts["profile"] in ("works","dictionary") and opts["local_only"]
        calls.append(opts)
        name=opts.get("author")
        rows=[] if not name else [dict(section=("d" if "Tomás" in name else "e")*24,title="Página 90",author=name,kind="PDF")]
        return httpx.Response(200,json={"rows":rows})
    monkeypatch.setattr(i,"client",lambda:httpx.AsyncClient(base_url=i.BASE,transport=httpx.MockTransport(respond)))
    q="Compare Suárez e Santo Tomás sobre a analogia do ente"
    opt=i.Options(memory=True,local_only=True,remote_dictionary=True,parallel="matos")
    rows,_=await i.collect(q,classify(q),opt,["works","dictionary","web"],[],8192,True,True)
    assert [r["author"] for r in rows]==["Francisco Suárez","São Tomás de Aquino"]
    assert all(o["q"]=="analogia do ente" for o in calls)
    q="E segundo Suárez?"
    rows,_=await i.collect(q,classify(q),opt,["works"],[dict(role="assistant",sources=rows)],8192)
    assert calls[-1]["q"]=="analogia do ente" and calls[-1]["author"]=="Francisco Suárez"

async def test_verse_identity(monkeypatch):
    async def fetch(*args):
        return [dict(profile="works",url=i.BASE+"/#obra=abc",section="abc",ref="Jo 3,"+str(n),offset=n,excerpt="texto") for n in (16,17,16)],{}
    monkeypatch.setattr(i,"retrieve",fetch)
    q="Jo 3,16 e Jo 3,17"
    rows,_=await i.collect(q,classify(q),i.Options(),["works"],[],4096)
    assert [r["offset"] for r in rows]==[16,17]

def test_import_and_cards(client,monkeypatch):
    def respond(req):
        assert req.url.path=="/continuar/abrir"
        return httpx.Response(200,json=dict(q="Analogia",local_only=True,style="academic",history=[["Analogia","Texto [1]"]],
            sources=[dict(number=1,url=i.BASE+"/#obra=abc",title="Livro",profile="works",excerpt="Texto")]))
    monkeypatch.setattr(i,"client",lambda:httpx.AsyncClient(base_url=i.BASE,transport=httpx.MockTransport(respond)))
    conv=client.post("/api/research/import",json={}).json()["id"]
    path="/api/conversations/"+conv+"/bibliography"
    row=client.get(path).json()[0]
    assert row["excerpt"]=="Texto"
    payload=dict(number=1,note="ideia pessoal",category="Conceito",subject="Analogia")
    assert client.post(path+"/"+row["message_id"],json=payload).is_success
    assert "ideia pessoal" in i.recall("analogia",i.Options())
    assert "ideia pessoal" not in i.recall("potência",i.Options())
    payload["category"]=""
    assert client.post(path+"/"+row["message_id"],json=payload).is_success
    assert not i.recall("analogia",i.Options())
