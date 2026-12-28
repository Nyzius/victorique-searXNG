"""Persistent limits and weighted scheduling for the dictionary downloader."""
import sqlite3,time,json
from contextlib import closing
import lexicon as lex
from pydantic import BaseModel,Field
GROUPS={'sep':['sep'],'nova':['nova'],'dtc':['dtc'],'iep':['iep'],'cee':['cee'],'lirio':['mario','enc','lat','aulete']}
LIMIT={'sep':360,'nova':120,'dtc':240,'iep':180,'cee':120,'lirio':1200}
class Config(BaseModel):
    group:str
    ceiling:int=Field(ge=1,le=1200,strict=True)
    weights:list[int]

def setup(db):
    db.executescript("""
    create table if not exists pace(g text primary key,ceiling integer,rate integer,weights text,good integer);
    create table if not exists boost(id integer primary key,expires integer);
    create table if not exists credit(src text primary key,n integer);
    """)
    with db:
        for g,cap in LIMIT.items():
            db.execute('insert or ignore into pace values(?,?,?,?,0)',(g,cap,min(720,cap),json.dumps([60,25,10,5] if g=='lirio' else [1])))

def panel(cfg=None):
    with closing(sqlite3.connect(lex.OFFLINE.as_uri()+'?mode=rw',uri=True)) as db,db:
        if cfg:
            g=cfg.group
            if g not in LIMIT or cfg.ceiling>LIMIT[g] or len(cfg.weights)!=len(GROUPS[g]) or not all(1<=w<=100 for w in cfg.weights):
                raise ValueError('Limite ou pesos inválidos.')
            db.execute('update pace set ceiling=?,rate=min(rate,?),weights=?,good=0 where g=?',
                (cfg.ceiling,cfg.ceiling,json.dumps(cfg.weights),g))
            db.executemany('delete from credit where src=?',[(s,) for s in GROUPS[g]])
        out=[]
        for g,cap,rate,weights in db.execute('select g,ceiling,rate,weights from pace order by g="lirio" desc,g'):
            calls=db.execute('select count(*) from chamadas where site=? and inicio>unixepoch()-3600',(g,)).fetchone()[0]
            pause=db.execute('select pausa from ritmo where site=?',(g,)).fetchone()
            out.append(dict(group=g,ceiling=cap,rate=rate,maximum=LIMIT[g],calls=calls,pause=pause[0] if pause else 0,
                weights=json.loads(weights),names=[lex.SOURCES[s][0] for s in GROUPS[g]]))
        return out

def prioritize(data,text):
    urls=[(r['url'],) for r in data['rows'] if not r.get('offline') and lex.key(r['title'])==lex.key(text)]
    if not urls or not lex.OFFLINE.exists():return
    try:
        with closing(sqlite3.connect(lex.OFFLINE.as_uri()+'?mode=rw',uri=True,timeout=.15)) as db,db:
            db.executemany("""insert or replace into boost select id,unixepoch()+3600 from job
                where url=? and saved is null""",urls)
    except sqlite3.Error:pass

def choose(db,g,now):
    with db:
        db.execute('delete from boost where expires<=?',(now,)) if db.execute('select 1 from boost where expires<=? limit 1',(now,)).fetchone() else None
        sources=GROUPS[g]
        marks=','.join('?'*len(sources))
        hot=db.execute(f"""select j.id,j.src,j.url,j.kind,j.tries from boost b cross join job j on j.id=b.id
            where j.src in ({marks}) and j.saved is null and j.due<=? order by b.expires limit 1""",(*sources,now)).fetchone()
        if hot:return hot
        weights=json.loads(db.execute('select weights from pace where g=?',(g,)).fetchone()[0])
        credit=dict(db.execute('select src,n from credit'))
        jobs={}
        scores={}
        total=0
        for src,w in zip(sources,weights):
            for cond in ('due>0 and due<=?', 'due<=0 and due<=?'):
                row=db.execute(f'select id,src,url,kind,tries from job where src=? and saved is null and {cond} order by due,id limit 1',(src,now)).fetchone()
                if row:break
            if row:
                jobs[src]=row
                scores[src]=credit.get(src,0)+w
                total+=w
        if not jobs:return None
        winner=max(scores,key=scores.get)
        scores[winner]-=total
        if len(sources)>1:db.executemany('insert or replace into credit values(?,?)',scores.items())
        return jobs[winner]

def adjust(db,g,elapsed,error):
    """Use network feedback only. A negative streak records sustained latency."""
    with db:
        rate,cap,good=db.execute('select rate,ceiling,good from pace where g=?',(g,)).fetchone()
        if error.startswith(('HTTP 403','HTTP 429','HTTP 503')):
            rate,good=min(rate,max(30,rate//2)),0
        elif error.startswith(('ValueError','ParserError','HTTP 4','XMLSyntaxError','CalledProcessError')):
            return
        elif error or elapsed>max(6,3600/rate):
            good=min(0,good)-1
            if good<=-3:
                rate,good=min(rate,max(30,rate*3//4)),0
        else:
            good=max(0,good)+1
            if good>=min(60,max(3,rate//10)):
                rate,good=min(cap,rate+min(120,max(30,rate//2))),0
        db.execute('update pace set good=?,rate=min(ceiling,?) where g=?',(good,rate,g))
