import sqlite3
from pathlib import Path
import httpx
import pytest
import lexicon as lex

@pytest.fixture()
def worker(monkeypatch,tmp_path):
    monkeypatch.syspath_prepend(str(Path(__file__).parent/'gestor'))
    import dicionarios as w
    monkeypatch.setattr(lex,'OFFLINE',tmp_path/'queue.db')
    monkeypatch.setattr(lex,'FILE',tmp_path/'base.db')
    with sqlite3.connect(lex.FILE) as c:
        c.executescript("""
        create table entry(id integer primary key,src,title,k,body,url,label);
        create table terms(k,src,rank,id);
        create table gloss(k,lang,dst,word,target);
        create table counts(src,n);
        insert into counts values('dtc',0);
        insert into terms values('amor','mario',0,1);
        """)
        c.execute("insert into entry values(1,'mario','Amor','amor',NULL,?,'')",(lex.SOURCES['mario'][3]+'view/amor/',))
    db=sqlite3.connect(lex.OFFLINE,uri=True)
    db.row_factory=sqlite3.Row
    w.setup(db)
    yield w,db
    db.close()

def test_resume_and_read(worker):
    w,db=worker
    def reply(req):
        assert str(req.url).endswith('/api/amor/data.html')
        return httpx.Response(200,text='<p>Definição</p><script>ignorar()</script>')
    with httpx.Client(transport=httpx.MockTransport(reply)) as c:
        w.tick(db,c,'lirio')
    w.setup(db)
    r=lex.search('amor','mario',expand=False)['rows'][0]
    assert r['body']=='Definição' and not r['remote'] and r['offline']
    assert lex.read(1)['body']==r['body']
    assert db.execute("select count(*) from job where saved is not null").fetchone()[0]==1

def test_wiki_discovery(worker):
    w,db=worker
    tree=w.html.fromstring(f'<div id="mw-content-text"><a href="{w.DTC}/Aaron">Aaron</a><a href="/w/index.php?redlink=1">Ausente</a></div>')
    with db:
        for _ in range(2):w.discover(db,tree,'volume')
    result=lex.search('aaron','dtc',expand=False)
    assert len(result['rows'])==1 and result['rows'][0]['url'].endswith('/Aaron')
    assert not lex.search('ausente','dtc',expand=False)['rows']

def test_pause_on_rate_limit(worker):
    w,db=worker
    with httpx.Client(transport=httpx.MockTransport(lambda r:httpx.Response(429,headers={'Retry-After':'3600'}))) as c:
        w.tick(db,c,'lirio')
        w.tick(db,c,'lirio')
    assert db.execute('select count(*) from chamadas').fetchone()[0]==1
    assert db.execute("select pausa from ritmo where site='lirio'").fetchone()[0]>w.time.time()+3500
    assert not lex.read(1)['offline']

def test_block_cross_origin(worker):
    w,_=worker
    with httpx.Client(transport=httpx.MockTransport(lambda r:httpx.Response(302,headers={'location':'https://other.invalid/'}))) as c:
        with pytest.raises(ValueError):w.download(c,'sep',lex.SOURCES['sep'][3])
