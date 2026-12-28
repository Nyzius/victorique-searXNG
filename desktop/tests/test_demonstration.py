import json
import pytest
from app.core import demonstration as d, inquiry, investigation
from app.models.events import TokenUsage

Q='Deduza a imortalidade da alma usando a Ars Magna de Ramon Lull.'
CLAUSE='Anima est de partibus, quæ concordant aliæ cum aliis'


def sources():
    def row(i,text):
        return dict(number=i,section=str(i)*24,title='Opera Omnia · Editio Moguntina · Tomo VI · Liber de Anima Rationali',
                    ref='Liber de Anima Rationali',author='Raimundo Lúlio',profile='works',
                    url=inquiry.BASE+'/#obra='+str(i)*24,excerpt=text)
    return [row(1,'1. Anima est immortalis per suam propriam naturam, in quantum non est creata de contrariis. 2. Aliud.'),
            row(2,'10. '+CLAUSE+': nulla substantia sine contrariis partibus, potest esse mortalis nec destrui; igitur Anima est immortalis.'),
            dict(row(3,'De unitate intellectus.'),ref='Quæstiones',title='Quæstiones')]


def selected():
    rows=sources()
    d.select(Q,rows)
    for i,r in enumerate(rows,1):r['number']=i
    return rows


def test_proof_and_original():
    rows=selected()
    assert len(rows)==2 and d.edition(Q,rows)
    assert rows[0]['section']=='2'*24
    answer=d.reading(rows)
    assert '> *'+CLAUSE+'* [1]' in answer and 'tradução livre' in answer
    assert 'figura T' in answer and 'aniquilar' in answer and 'sexta razão' not in answer
    assert 'Poupa-me' in answer and 'Prefiro' in answer
    assert not inquiry.problems(answer,rows,Q)
    assert inquiry.problems(answer.replace(CLAUSE,'Anima simpliciter est immortalis'),rows,Q)
    assert inquiry.problems(answer.replace('* [1]','* [2]',1),rows,Q)


@pytest.mark.parametrize('extra',[' pela sexta razão',' e compare com Tomás',' sem citar',' em duas linhas',' em inglês',' e comente todas as razões'])
def test_specific_requests_preserved(extra):
    rows=sources()
    d.select(Q+extra,rows)
    assert len(rows)==3 and not d.edition(Q+extra,selected())


def test_source_integrity():
    rows=selected()
    rows[0]['excerpt']=rows[0]['excerpt'].replace(CLAUSE,'Anima')
    assert not d.edition(Q,rows) and not d.reading(rows)
    assert not d.edition(Q,selected()[:1])
    assert not d.reading(selected()[:1])
    assert d.issues(Q,'Vamos analisar.\n1. Premissa [1]\n- Tese: X\n- Razões: Y\n- Objeção: Z',selected())
    assert not d.extract_example('A vontade foi criada por Lúlio [3].')


@pytest.mark.parametrize('partial',[True,False])
def test_commentary_in_chat(client,monkeypatch,partial):
    from app.core import assistant
    from app.main import settings
    monkeypatch.setattr(settings,'tts_enabled',False)
    async def collect(*args,**kwargs):
        return sources(),[]
    async def expand(self,q,opt,rows):
        self.stop=partial
    async def model(**kwargs):
        assert 'exemplo espirituoso' in kwargs['messages'][-1]['content']
        yield 'Queres ficar acordado e sabes que é tarde. Os atos do entendimento e da vontade não tornam os princípios inimigos.'
        yield TokenUsage(512,32)
    monkeypatch.setattr(investigation.Study,'expand',expand)
    monkeypatch.setattr(inquiry,'collect',collect)
    monkeypatch.setattr(assistant.ollama_client,'chat_stream',model)
    result=client.post('/api/chat',json=dict(message=Q,backend='ollama',personality_id='victorique',
                 reasoning_level='high',deep_thinking=True,research=dict(mode='works',memory=False,verify=False)))
    events=[json.loads(line[6:]) for line in result.text.splitlines() if line.startswith('data: ')]
    assert events[-1]['type']=='done'
    output=events[-1]['content']
    assert CLAUSE in output and 'Queres ficar acordado' in output and 'figura T' in output
    references=[evt for evt in events if evt['type']=='sources'][-1]['data']
    assert 'exemplo do modelo' in references[0]['steps'][-1]
    assert 'excerpt' not in references[0]


def test_other_deductions_keep_the_voice_and_original_request():
    question='Demonstre a existência de Deus pela Ars de Lúlio'
    rows=[dict(number=1,excerpt="Aliquid est.",title="Alia",author="Raimundo Lúlio")]
    assert 'original' in d.guide(question,rows)
    assert 'Victorique' in d.literary_direction(question)
    assert 'original' not in d.guide(question+' sem citações',rows)
    assert not d.edition(question,selected())
    assert not d.guide('Liste as teses de cada fonte.',rows)
    assert d.issues(question,'Entendo que tu gostarias de saber sobre Lúlio.',rows)


def test_example_is_not_a_doctrinal_source():
    draft=('Queres continuar a ler, embora saibas que devias dormir. '
           'O ato de dormir é uma passagem temporária da vontade.')
    answer=d.reading(selected(),draft)
    assert 'Queres continuar a ler' in answer
    assert 'passagem temporária' not in answer
    assert 'conflito entre **atos**' in answer
    assert not d.extract_example('Queres dizer que a alma morre, embora saibas que o entendimento é mortal.')


def test_implicit_ars_magna_mixed_sources():
    question='deduza a imortalidade da alma usando a ars magna'
    rows=sources()+[dict(author='Bartmann',title='Dogmática',excerpt='imortalidade da alma')]
    assert d.witnesses(question,rows)==rows[:2]
    assert not d.witnesses(question,rows[1:])
    assert not d.witnesses(question+' e compare com Agostinho',rows)
    d.select(question,rows)
    assert d.edition(question,rows) and len(rows)==2


@pytest.mark.asyncio
async def test_local_evidence_before_nomic(monkeypatch):
    from app.tools.catalog import classify
    async def primary(q,opt,authors,limit):
        assert authors==['Raimundo Lúlio']
        return sources()
    monkeypatch.setattr(investigation,'primary',primary)
    study=investigation.Study('high',16384)
    q='deduza a imortalidade da alma usando a ars magna'
    rows,log=await inquiry.collect(q,classify(q),inquiry.Options(),['works','dictionary'],[],16384,budget=study.b,job=study)
    assert len(rows)==2 and study.rounds==1 and 'locais' in log[0]


LOOP=('Então, a conclusão é que a alma é imortal. Isso porque ela é de partes concordantes, '
      'o que a torna incorruptível e imortal. A morte é a aniquilação, que não é a corrupção natural da alma.')


def test_loop_split_across_tokens():
    for size in (1,11,1024):
        guard=d.RepetitionGuard()
        assert not guard.feed(LOOP+'\n\n')
        for i in range(0,len(LOOP),size):
            guard.feed(LOOP[i:i+size])
        assert guard.repeated
    assert not d.RepetitionGuard().feed(d.reading(selected()))


def test_loop_stops_before_review(client,monkeypatch):
    from app.core import assistant
    from app.main import settings
    monkeypatch.setattr(settings,'tts_enabled',False)
    async def collect(*args,**kwargs):
        return [dict(sources()[0],section='')],[]
    calls=[]
    async def model(**kwargs):
        calls.append(1)
        if len(calls)==1:
            for _ in range(8):
                yield LOOP+'\n\n'
            pytest.fail('repeated draft ran to completion')
        yield 'A ausência de contrariedade é uma premissa da prova [1]. Logo, é preciso justificá-la.'
    monkeypatch.setattr(inquiry,'collect',collect)
    monkeypatch.setattr(assistant.ollama_client,'chat_stream',model)
    result=client.post('/api/chat',json=dict(message=Q,backend='ollama',personality_id='victorique',
                 reasoning_level='medium',deep_thinking=False,research=dict(mode='works',memory=False,verify=False)))
    events=[json.loads(line[6:]) for line in result.text.splitlines() if line.startswith('data: ')]
    assert len(calls)==2 and 'justificá-la' in events[-1]['content']
    assert 'A morte é a aniquilação' not in result.text
