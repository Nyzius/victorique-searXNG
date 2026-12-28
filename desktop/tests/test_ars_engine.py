import json
import pytest
from app.core import ars_engine as e, arts, investigation, inquiry
from app.models.events import TokenUsage


def test_evacuations_and_regulae():
    assert len(e.DEFINITIONS)==18
    assert len(e.SPECIES['H'])==len(e.SPECIES['I'])==15
    assert len(list(e.mix('bondade','C')))==17*4
    assert len(e.multiply('BC')['questions'])==24
    for column in arts.COLUMNS:
        data=e.multiply(column)
        assert len(set(data['conditions']))==6
        assert len(set(data['propositions']))==30
        assert len(set(data['questions']))==90
        assert len(e.rank(column,'q','x'))==20
    assert arts.selection("Como conhecer pela Ars?")[1]=='K1'
    assert arts.selection("Com que age o intelecto pela Ars?")[1]=='K2'


def test_model_operators():
    s=e.Session()
    assert s.accept('```json\n{"chamadas":[["camara","BDTC"],["regra",["K1"]]]}\n```')
    assert 'duração' in s.records[0]
    assert not s.accept('{"chamadas":[["camara",["BDTC"]]]}')
    for bad in ('null','[]','{}','invalid','{"chamadas":[["open","/tmp"],["camara","ZZZZ"],["evacuar",{}]]}'):
        assert not s.accept(bad)
    assert len(s.records)==2
    assert e.operation('correlativos',['intelecto'])[1]=='inteligível'
    assert e.operation('sujeito',['E'])=='homem'
    assert 'resistência' in e.operation('definir',['contrariedade'])
    assert e.operation('contrariedade',[True,True,False]).startswith('contrariedade não')
    with pytest.raises(ValueError):e.operation('equiparar',['B','D','homem'])


def test_consequence():
    rules=[['B','C'],['A','B']]
    assert e.verify(['A'],rules,'C')['regras aplicadas']==[2,1]
    assert e.verify(['A'],rules,'C')['resultado']=='consequência condicional'
    assert e.verify(['A','!C'],rules,'C')['resultado']=='inconsistente'
    assert e.verify(['C'],rules,'C')['resultado']=='conclusão pressuposta'
    assert e.verify([],[['B','C'],['C','B']],'C')['resultado']=='não estabelecida'
    assert e.verify(['A'],[['A','!C']],'C')['resultado']=='negação derivada'
    assert e.verify(['A'],[['A','B','C']],'C')['resultado']=='não estabelecida'


async def test_budget_and_feedback():
    class Client:
        count=0
        async def chat_stream(self,**kw):
            self.count+=1
            assert kw['tools'] is None
            if self.count==1:
                yield '{"chamadas":[["definir","fim"]]}'
                yield TokenUsage(510,11)
            else:
                assert 'repousa' in kw['messages'][0]['content']
                yield '{"chamadas":[]}'
    client=Client()
    j=investigation.Study('high',16384)
    rows=[dict(number=1,excerpt='Texto')]
    events=[p async for p in j.operate(rows,'Use a Ars de Lúlio',client,'model',True,True)]
    assert len(events)==3 and client.count==2 and j.estimated
    assert j.spent==16
    assert 'repousa' in j.art_report


def test_draft_and_operators_in_chat(client,monkeypatch):
    from app.core import assistant
    from app.main import settings
    monkeypatch.setattr(settings,'tts_enabled',False)
    async def collect(*args,**kwargs):
        return [dict(number=1,title='Liber de Anima Rationali',profile='works',url=inquiry.BASE+'/#obra='+'d'*24,
            excerpt='Anima est de partibus ... sine contrariis partibus, potest esse mortalis nec destrui.')],[]
    async def model(**kwargs):
        assert 'consequência condicional' in kwargs['system_prompt']
        yield 'A concordância das partes exclui a oposição em questão [1]. '
        yield 'Logo, admitida a premissa, segue-se a conclusão.'
        yield TokenUsage(512,32)
    monkeypatch.setattr(inquiry,'collect',collect)
    monkeypatch.setattr(assistant.ollama_client,'chat_stream',model)
    r=client.post('/api/chat',json=dict(message='Deduza a imortalidade da alma pela Ars Magna de Ramon Lull',
                  backend='ollama',reasoning_level='high',deep_thinking=True,
                  research=dict(mode='works',memory=False,verify=False)))
    events=[json.loads(line[6:]) for line in r.text.splitlines() if line.startswith('data: ')]
    drafts=[evt for evt in events if evt['type']=='draft_progress']
    assert drafts and all('content' not in evt for evt in drafts)
    assert any(evt['type']=='sources' and evt['data'][0]['operations'] for evt in events)
    assert events[-1]['type']=='done' and 'concordância' in events[-1]['content']
    assert not investigation.ACTIVE
