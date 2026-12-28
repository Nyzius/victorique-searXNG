import json
import pytest
from app.core import research_drafts as rd, inquiry as i, assistant, investigation
from app.memory.database import get_connection

Q="Faça uma análise pentadialética e uma decadialética sobre a beleza"
ROW=dict(number=1,author='Juan José Urráburu',title='Institutiones',profile='works',section='a'*24,
         url='http://127.0.0.1:8889/#obra='+'a'*24,excerpt='Pulchritudo in rebus.')
def events(response):
    return [json.loads(l[6:]) for l in response.text.splitlines() if l.startswith('data: ')]


def test_reject_resume_and_delete(client,monkeypatch):
    from app.main import settings
    monkeypatch.setattr(settings,'tts_enabled',False)
    async def collect(*a,**kw):return [dict(ROW)],[]
    async def investigate(self,*a):
        self.stop=True
        yield self.status(1,'Teste')
    monkeypatch.setattr(i,'collect',collect)
    monkeypatch.setattr(investigation.Study,'investigate',investigate)
    calls=[]
    async def generate(**kw):
        calls.append(kw)
        yield 'Tentativa com referência inválida [95].' if len(calls)<3 else 'Há beleza nas coisas [1].'
    async def review(*a):
        return 'O modelo encontrou apoio nos trechos.'
    monkeypatch.setattr(i,'review',review)
    monkeypatch.setattr(assistant.ollama_client,'chat_stream',generate)
    req=dict(message=Q,backend='ollama',research=dict(mode='works',local_only=True,verify=True))
    response=client.post('/api/chat',json=req)
    e=events(response)
    assert e[-1]['content'].startswith(i.NO_SYNTHESIS)
    assert 'Tentativa com' not in response.text
    cid=e[-1]['conversation_id']
    mid=next(s['message_id'] for s in e if s['type']=='user_message')
    path='/api/conversations/'+cid
    assert e[-1]['draft_info']['partial']
    assert 'Referência inexistente' in str(e[-1]['draft_info']['reasons'])
    assert 'Tentativa com' not in client.get(path+'/messages').text
    assert client.get('/api/conversations/Wrong/drafts/'+mid).status_code==404
    saved=client.get(path+'/drafts/'+mid).json()
    assert saved['draft'].startswith('Tentativa com') and saved['revision']
    async def reopen(saved,job):return [dict(ROW)]
    monkeypatch.setattr(i,'resume_sources',reopen)
    resumed=events(client.post('/api/chat',json=dict(req,conversation_id=cid,resume_research=mid)))
    assert 'Tentativa com' in calls[-1]['system_prompt']
    assert 'Síntese parcial' in resumed[-1]['content'] and 'Há beleza' in resumed[-1]['content']
    with get_connection() as db:db.execute("delete from conversations where id=?",(cid,))
    with get_connection() as db:assert not db.execute("select 1 from research_drafts where mid=?",(mid,)).fetchone()


@pytest.mark.asyncio
@pytest.mark.parametrize("sep",[" ","\n\n"])
async def test_repair_preserves_paragraphs(sep):
    class Client:
        async def chat_stream(self,**kwargs):
            assert 'apenas este parágrafo' in kwargs['messages'][0]['content']
            yield 'Parte corrigida [1].'
    class Trace:
        def save(self,**kwargs):pass
    good='Parte que deve ficar intacta [1].'
    text=good+sep+'Outra parte [9].'
    result=await i.repair(Client(),'m','Pergunta',text,[ROW],8192,False,600,'','',i.problems(text,[ROW]),'',Trace(),False)
    assert result==good+sep+'Parte corrigida [1].'


def test_partial_keeps_citation_checks():
    assert i.problems('Beleza [1].',[ROW],Q)
    assert not i.problems('Beleza [1].',[ROW],Q,partial=True)
    assert i.problems('Beleza [99].',[ROW],Q,partial=True)
