from types import SimpleNamespace
from app.core import arts, inquiry, investigation as v
from app.tools.catalog import classify
from app.models.events import TokenUsage

def test_ars():
    assert len(arts.PAIRS)==36 and len(arts.COLUMNS)==84
    assert len(arts.evacuate("BC"))==12
    for col in arts.COLUMNS:
        assert len(set(arts.table(col)))==20
        for code in arts.table(col):
            assert len(arts.chamber(code))==3
    assert arts.chamber('BCTD')==('bondade','grandeza','contrariedade')
    assert 'BCTD' in arts.framework('deduza a imortalidade da alma usando a ars magna de Ramon Lull','natural')

def test_cases():
    assert len(set(arts.CROSS))==50
    for q in ('deduza a imortalidade da alma usando a ars magna de ramon lull',
              'a matéria prima possui algum ato entitativa?',
              'Qual a diferença entre conceito formal e objetivo?',
              'Faça uma análise decadialética da liberdade humana.',
              'Analise pentadialeticamente o direito de propriedade.',
              'Examine a ética argumentativa hoppeana pela filosofia concreta.'):
        assert 'works' in inquiry.plan(q,classify(q),inquiry.Options())
    assert arts.modes('Examine a ética argumentativa hoppeana pela filosofia concreta')==(False,True,True)
    assert not arts.framework('oi','natural')
    assert 'objeção' in arts.voice('Conteste sua própria demonstração anterior.')

def test_limits():
    assert [b.read for b in v.LEVELS.values()]==[4000,12000,32000,80000]
    assert [b.sources for b in v.LEVELS.values()]==[3,6,12,24]
    assert [b.rounds for b in v.LEVELS.values()]==[1,3,6,12]
    assert [b.think for b in v.LEVELS.values()]==[2000,8000,24000,64000]
    assert v.Study('maximum',16384).ctx==16384

class Model:
    def __init__(self):self.requests=[]
    async def chat_stream(self,**kwargs):
        self.requests.append(kwargs)
        assert not kwargs['tools']
        yield 'Tese em análise [1].'
        yield TokenUsage(50,15)

async def test_multiple_passes():
    q='Faça uma análise penta/decadialética da liberdade humana.'
    job=v.Study('high',8192)
    rows=[dict(excerpt='Liberdade. '*2300,profile='works',number=1)]
    try:
        model=Model()
        events=[ev async for ev in job.investigate(rows,q,inquiry.Options(),model,'test',False,True)]
        assert 0<job.read<=job.b.read and job.spent<=job.b.think
        batches=[r for r in model.requests if "Aplique o método" in r["system_prompt"]]
        assert len(batches)==1 and "Pentadialética" in batches[0]["system_prompt"] and "Decadialética" in batches[0]["system_prompt"]
        assert job.notes and len(set(job.notes))==len(job.notes)
        assert any("lote" in e["stage"] for e in events)
        assert len(model.requests)==len({r["messages"][0]["content"] for r in model.requests})
        assert len(rows[0]['excerpt'])<10000
    finally:v.ACTIVE.pop(job.id,None)

async def test_partial():
    job=v.Study('maximum',16384)
    rows=[dict(excerpt='Texto de fonte. '*2000)]
    async for e in job.investigate(rows,'Ars',inquiry.Options(),Model(),'test',False,True):
        v.ACTIVE[e['ticket']].stop=True
    assert 'parcial' in job.summary() and not job.spent
    v.ACTIVE.pop(job.id,None)

def test_voice_and_quotes():
    rows=[dict(number=1,excerpt='A alma é espiritual.',author='Raimundo Lúlio')]
    assert not inquiry.problems('A alma é espiritual [1].',rows)
    assert inquiry.problems('> Um texto inventado.\n[1]',rows)
    assert 'Meu juízo' not in inquiry.philosophical_guidance()

def test_browser(monkeypatch):
    import pytest
    pytest.importorskip('PySide6')
    from app.mascot.plasma import open_reference
    from PySide6.QtCore import QUrl, QProcess
    import shutil
    calls=[]
    monkeypatch.setattr(shutil,'which',lambda x:'/usr/bin/librewolf')
    monkeypatch.setattr(QProcess,'startDetached',lambda exe,args:calls.append((exe,args)) or (True,1))
    for url in ['file:///etc/passwd','javascript:alert(1)','http://127.0.0.1:9000','http://127.0.0.1:8889/original/abc#page=672']:
        open_reference(SimpleNamespace(requestedUrl=lambda:QUrl(url),isUserInitiated=lambda:True))
    assert calls==[('/usr/bin/librewolf',['--new-tab','http://127.0.0.1:8889/original/abc#page=672'])]

def test_llull_regression():
    book='Opera Omnia · Editio Moguntina · Tomo VI'
    assert v.work_title(book,672)=='Liber de Anima Rationali'
    assert v.work_title(book,727)=='Liber de Homine'
    assert v.logical_work('Consulte o Liber de Anima Rationali')[1:]==(664,727)
    q='Deduza a imortalidade da alma usando a Ars Magna de Ramon Lull'
    rows=[dict(number=1,excerpt='Anima est immortalis',author='Raimundo Lúlio')]
    assert inquiry.problems('Pela Regula de B (sobre magnitude), logo é imortal. [1]',rows,q)
    assert not inquiry.problems('Há concordância, logo não se corrompe por essa contrariedade [1].',rows,q)

def test_refutation_is_not_an_unrelated_search():
    q='Conteste sua própria demonstração anterior.'
    assert inquiry.plan(q,classify(q),inquiry.Options())==[]

async def test_request_partial_and_finish(client):
    job=v.Study('high',16384)
    v.ACTIVE[job.id]=job
    try:
        assert client.post('/api/research/conclude/'+job.id).status_code==200
        assert job.stop
    finally:v.ACTIVE.pop(job.id,None)
    assert client.post('/api/research/conclude/'+job.id).status_code==404

async def test_small_budget_sources(monkeypatch):
    async def fetch(*args):
        return [dict(profile='works',url=inquiry.BASE+'/#obra='+str(i),excerpt='texto',title=str(i)) for i in range(14)],{}
    monkeypatch.setattr(inquiry,'retrieve',fetch)
    q='CIC 2536'
    rows,_=await inquiry.collect(q,classify(q),inquiry.Options(),['works'],[],8192,budget=v.LEVELS['light'])
    assert len(rows)==3

def test_table_is_not_evidence():
    q="Deduza a imortalidade da alma usando a Ars de Lúlio"
    rows=[dict(number=1,excerpt='Anima est immortalis',author='Raimundo Lúlio')]
    assert inquiry.problems('Logo a diferença divina é recebida sem contrariedade [1].',rows,q)
    assert 'BCTD' not in arts.art('Use a Ars Demonstrativa')
