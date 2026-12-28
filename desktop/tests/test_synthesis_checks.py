import json
from app.core import inquiry as i

Q='A máteria prima tem algum ato entitativo?'
EXCERPT='La materia tiene un acto entitativo imperfecto y relativo.'
ROW=dict(number=1,author='Francisco Suárez',title='Disputaciones metafísicas',profile='works',
         url='http://127.0.0.1:8889/original/25b9aa81627cf5d0cda28e77#page=619',ocr=True,
         excerpt='Folio sin relación. '*160+EXCERPT+' Texto de otra sección. '*140)


def test_ocr_preserves_passage():
    window=i.passage_window(ROW['excerpt'],Q,1800)
    assert EXCERPT in window and len(window)<1900
    assert EXCERPT in i.fallback(Q,[dict(ROW,excerpt=window)])
    assert 'Folio' not in i.fallback(Q,[dict(ROW,excerpt='Folio sin relación.')])


async def test_no_semantic_verdict_on_fallback():
    fallback=await i.ground(None,'',Q,'Sin referencia',[ROW],8192,False)
    assert fallback.startswith(i.NO_SYNTHESIS)
    assert await i.review(None,'',fallback,[ROW],8192,False)==i.NO_REVIEW


def test_no_support_badge_after_rewrite_failure(client,monkeypatch):
    from app.core import assistant
    from app.main import settings
    monkeypatch.setattr(settings,'tts_enabled',False)
    async def collect(*args,**kw):return [dict(ROW)],[]
    calls=[]
    async def generate(**kw):
        calls.append(1)
        yield 'Segundo Agostinho, não há ato algum [1].'
    async def review(*args,**kwargs):
        raise AssertionError('Não se deve avaliar o aviso de falha')
    monkeypatch.setattr(assistant.ollama_client,'chat_stream',generate)
    monkeypatch.setattr(i,'collect',collect)
    monkeypatch.setattr(i,'review',review)
    result=client.post('/api/chat',json={'backend':'ollama','message':Q,'reasoning_level':'light',
                       'research':{'mode':'works','verify':True,'local_only':True}})
    events=[json.loads(l[6:]) for l in result.text.splitlines() if l.startswith('data: ')]
    assert len(calls)==2
    assert events[-1]['content'].startswith(i.NO_SYNTHESIS)
    assert EXCERPT in events[-1]['content']
    assert [e for e in events if e['type']=='sources'][-1]['data'][0]['checks']==[i.NO_REVIEW]


async def test_terms_are_distinct_from_original_and_verbatim_claims():
    class Model:
        def __init__(self,reply):self.reply=reply
        async def chat_stream(self,**kwargs):
            yield self.reply
    async def rewrite(reply):
        return await i.ground(Model(reply),'',Q,'“frase inexistente” [1]',[ROW],8192,False)
    answer=await rewrite('Suárez admite um “ato entitativo imperfeito e relativo” [1]. [expression:deduction] [gesture:page-turn]')
    assert 'expression:' not in answer and 'gesture:' not in answer
    assert '*ato entitativo imperfeito e relativo*' in answer
    assert '> *acto entitativo imperfecto y relativo* [1]' in answer
    assert not i.problems(answer,[ROW],Q)
    assert (await rewrite('Suárez diz literalmente: “ato entitativo imperfeito e relativo” [1].')).startswith(i.NO_SYNTHESIS)
    assert (await rewrite('Suárez disse “a matéria é tudo” [1].')).startswith(i.NO_SYNTHESIS)


def test_qualification_on_another_column():
    full=ROW['excerpt']+" Digo en tercer lugar que se dice que la materia es pura potencia respecto del acto informante."
    window=i.passage_window(full,Q,1800)
    assert EXCERPT in window and "respecto del acto informante" in window
    assert i.matter_distinction(Q,[dict(ROW,excerpt=window)])
    assert not i.matter_distinction(Q,[ROW])


def test_unverified_rewrite_not_streamed(client,monkeypatch):
    from app.core import assistant
    from app.main import settings
    monkeypatch.setattr(settings,'tts_enabled',False)
    async def collect(*args,**kw):return [dict(ROW)],[]
    calls=[]
    async def generate(**kw):
        calls.append(True)
        yield 'Rascunho sem referência.' if len(calls)==1 else 'A matéria possui um ato absoluto [1].'
    async def review(*args,**kwargs):
        return 'O modelo não encontrou apoio suficiente.'
    monkeypatch.setattr(assistant.ollama_client,'chat_stream',generate)
    monkeypatch.setattr(i,'collect',collect)
    monkeypatch.setattr(i,'review',review)
    result=client.post('/api/chat',json={'backend':'ollama','message':Q,'reasoning_level':'light',
                       'research':{'mode':'works','verify':True,'local_only':True}})
    assert 'ato absoluto' not in result.text and i.NO_SYNTHESIS in result.text
