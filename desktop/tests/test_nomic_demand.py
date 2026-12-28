import pytest
from app.core import inquiry as i, investigation as v, passage_selection as ps
from app.tools.catalog import classify


@pytest.mark.asyncio
@pytest.mark.parametrize("n,enabled,calls",[(2,True,[False]),(1,True,[False,True]),(0,False,[False])])
async def test_demand_and_scope(monkeypatch,n,enabled,calls):
    q="prudência política"
    seen=[]
    opt=i.Options(mode="works",local_only=True,book="Tratado",semantic=enabled,sites=["aq"])
    async def mock(c,profile,terms,opts,remote,author):
        assert opts.local_only and opts.sites==["aq"] and opts.book=="Tratado" and not remote
        seen.append(opts.semantic)
        rows=[dict(profile="works",section=str(j),url="url"+str(j),excerpt=q,book="Tratado")
              for j in range(10 if opts.semantic else n)]
        return rows,dict(ranked=opts.semantic)
    async def empty(*args):return []
    monkeypatch.setattr(i,"retrieve",mock)
    monkeypatch.setattr(v,"primary",empty)
    job=v.Study("light",8192)
    rows,log=await i.collect(q,classify(q),opt,["works"],[],8192,budget=job.b,job=job)
    assert seen==calls
    assert len(rows)==(3 if True in seen else n)
    assert any("sob demanda" in line for line in log)==(True in seen)


def test_missing_author_and_repeated_hits():
    row=dict(section="1",author="A",excerpt="O conceito formal e o conceito objetivo")
    q="conceito formal e objetivo"
    assert ps.demand(q,[row,row],[],3)[0]
    assert ps.demand(q,[row,dict(row,section="2")],["A","B"],3)[1]=="B"
    assert not ps.demand(q,[row,dict(row,section="2")],["A"],3)[0]


def test_original_only_for_cited_page():
    original="> *acto entitativo relativo* [2]"
    assert i.with_original("Resposta [1]",original)=="Resposta [1]"
    answer=i.with_original("Resposta [2]",original)
    assert answer.endswith(original)
    assert i.with_original(answer,original)==answer


def test_voice_on_revision(client,monkeypatch):
    from app.core import assistant
    from app.main import settings
    monkeypatch.setattr(settings,'tts_enabled',False)
    prompts=[]
    async def collect(*args,**kw):
        return [dict(profile='works',number=1,author='Francisco Suárez',title='Disputaciones',
                     url='http://127.0.0.1:8889/#obra=abc',excerpt='La materia es un acto entitativo relativo.')],[]
    async def chat(**kw):
        prompts.append(kw["system_prompt"])
        yield "Sem referência." if len(prompts)==1 else "A matéria tem ato entitativo relativo [1]."
    monkeypatch.setattr(i,'collect',collect)
    monkeypatch.setattr(assistant.ollama_client,'chat_stream',chat)
    client.post('/api/chat',json=dict(backend='ollama',personality_id='victorique',
            message='A matéria prima tem algum ato entitativo?',reasoning_level='light',
            research=dict(mode='works',verify=False,local_only=True)))
    assert len(prompts)==2
    assert all('Voz de Victorique' in x and 'pequeno enigma' in x for x in prompts)


async def test_indirect_hypothesis_and_literal_claim():
    q='A matéria prima tem algum ato entitativo?'
    row=dict(number=1,title="Disputaciones",profile="works",excerpt="La materia es un acto entitativo relativo.")
    class Model:
        async def chat_stream(self,**kwargs):
            yield self.answer
    model=Model()
    async def revise(text):
        model.answer=text
        return await i.ground(model,'',q,'',[row],8192,False,issues=['Citação literal'])
    result=await revise('Se trocasses o sentido por “sem qualquer ato”, perderias a distinção [1].')
    assert '*sem qualquer ato*' in result
    assert (await revise('Suárez escreve “sem qualquer ato” [1].')).startswith(i.NO_SYNTHESIS)


@pytest.mark.parametrize('supported',[True,False])
async def test_personal_gloss_checked(monkeypatch,supported):
    answer='A realidade do sujeito permite a recepção de uma forma. A distinção diz respeito à potência da matéria quanto à forma que pode receber [1].'
    line='Eu guardaria a dificuldade para o sentido em que se diz potência.'
    class Model:
        async def chat_stream(self,**kw):
            yield line
    calls=[]
    async def check(client,model,text,*args):
        calls.append(text)
        if not supported and line in text:return 'Apoio parcial.'
        return 'O modelo encontrou apoio nos trechos.'
    monkeypatch.setattr(i,'review',check)
    result,_=await i.voiced_review(Model(),'m',answer,[dict(number=1,excerpt=answer)],8192,False,'A matéria é potência?',True)
    assert line in calls[0]
    assert (line in result)==supported
    assert calls[-1]==result


def test_relative_potency():
    row=dict(number=1,excerpt="La materia es pura potencia respecto del acto informante.")
    q="A matéria tem ato entitativo?"
    assert i.problems("Quanto à existência, ela está em pura potência [1].",[row],q)
    assert not i.problems("A matéria não está em pura potência quanto à existência [1].",[row],q)


@pytest.mark.asyncio
async def test_full_pool_is_not_a_stop_condition(monkeypatch):
    q='Compare essa visão com a de Lull e de Mario Ferreira dos Santos'
    history=[dict(role='user',content='O que diz Urráburu sobre a beleza objetiva, então?'),
             dict(role='assistant',content='Assunto falso'),dict(role='user',content=q)]
    authors=['Raimundo Lúlio','Mário Ferreira dos Santos','Juan José Urráburu']
    class Catalog:
        async def __aenter__(self):return self
        async def __aexit__(self,*a):pass
        async def get(self,*a,**kw):return self
        def raise_for_status(self):return self
        def json(self):return [dict(author=a) for a in authors]
    seen=[]
    async def retrieve(c,profile,terms,opt,remote,author):
        assert opt.local_only and not remote
        if opt.semantic:seen.append((author,terms))
        excerpt='beleza objetiva' if opt.semantic else 'denominações sem qualquer relação'
        return [dict(profile='works',author=author,section=f'{author}{j}{opt.semantic}',url='url',excerpt=excerpt)
                for j in range(4)],dict(ranked=opt.semantic)
    async def empty(*args):return []
    monkeypatch.setattr(i,'client',Catalog)
    monkeypatch.setattr(i,'retrieve',retrieve)
    monkeypatch.setattr(v,'primary',empty)
    opt=i.Options(mode="works",local_only=True,priority=False)
    job=v.Study('high',16384)
    rows,log=await i.collect(q,classify(q),opt,['works'],history,16384,budget=job.b,job=job)
    assert job.subject=='beleza objetiva'
    assert {a for a,t in seen}==set(authors)
    assert job.rounds<=job.b.rounds and len(seen)==3
    assert {r['author'] for r in rows}==set(authors)
    assert all(r['excerpt']=='beleza objetiva' for r in rows)
