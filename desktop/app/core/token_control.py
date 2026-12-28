"""Local research accounting and bounded, content-addressed derived data."""
from contextlib import aclosing,closing
from contextvars import ContextVar
import hashlib
import functools
import json
import os
from pathlib import Path
import re
import sqlite3
import time
from app.config import DATA_DIR
from app.models.events import TokenUsage,ReasoningDelta,FinishReason

meter=ContextVar("victorique_turn_costs",default=None)

class Costs:
    def __init__(self):
        self.phase="Pesquisa"
        self.calls={}
        self.hits={}
        self.unsupported=[]
        self.started=time.monotonic()
        self.stats=[]
        self.loops=0
    def dashboard(self):
        from .observatory import hardware
        return dict(phases=self.calls,cache=self.hits,gpu=hardware(int(time.monotonic()/4)),
                    elapsed=round(time.monotonic()-self.started,1),loops=self.loops,
                    speeds=self.stats)
    def add(self,stage,received,generated,seconds,estimate):
        row=self.calls.setdefault(stage,[0,0,0,0,False])
        for i,n in enumerate((1,received,generated,seconds)):row[i]+=n
        row[4]|=estimate
    def report(self):
        return [f"{stage} · {n} chamada(s) · {'≈' if estimated else ''}{a} entrada / {b} saída · {t:.1f} s"
                for stage,(n,a,b,t,estimated) in self.calls.items()]+[
                    f"Cache local · {k} · {n} reutilizações" for k,n in self.hits.items()]

def metered(fn):
    @functools.wraps(fn)
    async def stream(*args,**kwargs):
        costs=meter.get()
        phase=costs.phase if costs else ''
        start=time.monotonic()
        if phase=="Pesquisa" and kwargs.get("tools") is None:phase="Análise de fontes"
        from .observatory import active
        ident=object()
        if costs:
            limit=kwargs.get("max_tokens") or 0
            history=costs.calls.get(phase)
            target=min(limit,history[2]/history[0]) if history else limit
            live=dict(start=start,first=None,last=start,phase=phase,units=0,goal=target,
                      ceiling=not history,ctx=kwargs.get("num_ctx"))
            active[ident]=live
        usage=None
        chars=0
        try:
            async with aclosing(fn(*args,**kwargs)) as source:
                async for part in source:
                    if isinstance(part,TokenUsage):usage=part
                    elif isinstance(part,ReasoningDelta):chars+=len(part.text)
                    elif isinstance(part,str):chars+=len(part)
                    if costs and isinstance(part,(ReasoningDelta,str)):
                        live["first"]=live["first"] or time.monotonic()
                        live["last"]=time.monotonic()
                        live["units"]=chars/3
                    yield part
        finally:
            if costs:
                active.pop(ident,None)
                if live["first"]:
                    duration=time.monotonic()-live["first"]
                    if duration>.5:
                        costs.stats.append([phase,round(live["first"]-start,1),
                          round((usage.output_tokens if usage else chars/3)/duration,1),not bool(usage)])
                incoming=usage.input_tokens if usage else (len(kwargs.get('system_prompt') or '')+len(str(kwargs.get('messages',[]))))//3
                costs.add(phase,incoming,usage.output_tokens if usage else (chars+2)//3,time.monotonic()-start,usage is None)
    return stream

def key(*parts):
    return hashlib.sha256(json.dumps(parts,sort_keys=True,ensure_ascii=False,default=str).encode()).hexdigest()

def cached(kind,identity,value=None):
    """Bounded local cache. No user prompts, conversation transcripts or reasoning logs."""
    if os.getenv('VICTORIQUE_RESEARCH_CACHE','1')=='0':return None
    try:
        root=Path(DATA_DIR)/'derived'
        root.mkdir(mode=0o700,exist_ok=True)
        file=root/'research.sqlite3'
        if not file.exists():file.touch(mode=0o600,exist_ok=True)
        now=int(time.time())
        with closing(sqlite3.connect(file,timeout=.15)) as db,db:
            db.execute('CREATE TABLE IF NOT EXISTS cache(k TEXT PRIMARY KEY, kind TEXT, result TEXT, stamp INTEGER)')
            db.execute('CREATE INDEX IF NOT EXISTS age ON cache(stamp)')
            ident=key('v2',kind,identity)
            if value is None:
                row=db.execute('SELECT result FROM cache WHERE k=? AND stamp>?',(ident,now-30*86400)).fetchone()
                if row:
                    hit=json.loads(row[0])
                    costs=meter.get()
                    if costs:costs.hits[kind]=costs.hits.get(kind,0)+1
                    return hit
            else:
                data=json.dumps(value,ensure_ascii=False)
                if len(data)>(2000000 if kind=="Estrutura" else 12000):return None
                db.execute('INSERT OR REPLACE INTO cache VALUES(?,?,?,?)',(ident,kind,data,now))
                db.execute('DELETE FROM cache WHERE stamp<?',(now-30*86400,))
                db.execute('DELETE FROM cache WHERE k IN (SELECT k FROM cache ORDER BY stamp DESC LIMIT -1 OFFSET 4096)')
    except (OSError,sqlite3.Error,ValueError):pass
    return None

class LoopGuard:
    """Compare separated token runs within one call, never store the generated text on disk."""
    def __init__(self):
        self.tail=''
        self.next=900
    def feed(self,delta):
        self.tail=(self.tail+delta)[-6000:]
        self.next-=len(delta)
        if self.next>0:return False
        self.next=100
        words=re.findall(r'\w+',self.tail.lower())
        if len(words)<120:return False
        phrase=' '+' '.join(words[-32:])+' '
        loop=len(set(words[-32:]))>10 and (' '+' '.join(words)+' ').count(phrase)>=3
        if loop and meter.get():meter.get().loops+=1
        return loop

def compact(text):
    seen=set()
    lines=[]
    for line in text.splitlines():
        k=line.strip()
        if len(k)>50 and k in seen:continue
        seen.add(k)
        lines.append(line)
    return '\n'.join(lines)
