"""Dados locais da área de estudo e métricas agregadas da conexão."""
from collections import Counter
from contextlib import closing, contextmanager
from ctypes import CDLL, c_void_p, c_char_p
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
import os, re, sqlite3, time, json
import catecismo

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
import live_works as live

router = APIRouter()
FILE = Path(__file__).with_name('estudo.sqlite3')


@contextmanager
def db():
    with closing(sqlite3.connect(FILE, timeout=3)) as conn, conn:
        conn.row_factory = sqlite3.Row
        yield conn


def init():
    FILE.touch(mode=0o600, exist_ok=True)
    os.chmod(FILE, 0o600)
    with db() as c:
        c.executescript("""
        PRAGMA secure_delete=ON;
        CREATE TABLE IF NOT EXISTS config(k TEXT PRIMARY KEY, v TEXT);
        CREATE TABLE IF NOT EXISTS items(
            id INTEGER PRIMARY KEY, kind TEXT, folder TEXT, section TEXT, url TEXT,
            title TEXT, ref TEXT, start INTEGER, quote TEXT, note TEXT, stamp INTEGER);
        CREATE UNIQUE INDEX IF NOT EXISTS saved ON items(kind,folder,section,url)
            WHERE kind!='note';
        CREATE TABLE IF NOT EXISTS network(
            hour INTEGER, server TEXT, engine TEXT, calls INTEGER, hits INTEGER,
            empty INTEGER, blocked INTEGER, slow INTEGER, PRIMARY KEY(hour,server,engine));
        """)
        return {r[0][7:] for r in c.execute("SELECT k FROM config WHERE k LIKE 'engine:%'")}


def engine(name, enabled):
    with db() as c:
        c.execute("DELETE FROM config WHERE k=?", ('engine:'+name,))
        if not enabled:
            c.execute("INSERT INTO config VALUES(?, 'off')", ('engine:'+name,))


def recording(c):
    return bool(c.execute("SELECT 1 FROM config WHERE k='history'").fetchone())


@router.get('/estudo')
def shelf():
    with db() as c:
        return dict(history=recording(c), items=[dict(r) for r in c.execute(
            'SELECT * FROM items ORDER BY stamp DESC,id DESC')])


class Address(BaseModel):
    section: str = Field('',pattern='^([0-9a-f]{24})?$')
    url: str = Field('',max_length=4096)


@router.post('/estudo/marcacoes')
def annotations(place: Address):
    with db() as c:
        return dict(history=recording(c),items=[dict(r) for r in c.execute(
            "SELECT * FROM items WHERE kind='note' AND section=? AND url=? ORDER BY start",
            (place.section,'' if place.section else place.url))])


class Item(Address):
    kind: Literal['favorite','note','history']
    title: str = Field(min_length=1,max_length=1000)
    ref: str = Field('',max_length=2400)
    folder: str = Field('',max_length=80)
    start: int = Field(0,ge=0,le=100000000)
    quote: str = Field('',max_length=4000)
    note: str = Field('',max_length=3000)


@router.post('/estudo/item')
def save(item: Item):
    if not item.section:
        try:
            u=urlsplit(item.url)
            valid=u.scheme in ('https','http') and u.hostname and not u.username
        except ValueError:
            valid=False
        if not valid or not re.match('^https?://',item.url):
            raise HTTPException(400,'Endereço inválido.')
    if item.kind=='note' and not item.quote.strip():
        raise HTTPException(400,'Selecione a passagem.')
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        if item.kind=='history' and not recording(c):
            return {'saved':False}
        folder=(item.folder.strip() or 'Favoritos') if item.kind=='favorite' else ''
        url='' if item.section else item.url
        cur=c.execute("""INSERT INTO items(kind,folder,section,url,title,ref,start,quote,note,stamp)
          VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO UPDATE SET stamp=excluded.stamp,
          title=excluded.title,ref=excluded.ref,start=excluded.start RETURNING id""",
          (item.kind,folder,item.section,url,item.title,item.ref,item.start,
           item.quote if item.kind=='note' else '',item.note if item.kind=='note' else '',int(time.time())))
        key=cur.fetchone()[0]
        if item.kind=='history':
            c.execute("""DELETE FROM items WHERE id IN (SELECT id FROM items WHERE kind='history'
                ORDER BY stamp DESC,id DESC LIMIT -1 OFFSET 200)""")
        return dict(saved=True,id=key)


class Change(BaseModel):
    action: Literal['delete','edit','enable','disable','clear','rename','move']
    id: int = 0
    value: str = Field('',max_length=3000)
    folder: str = Field('',max_length=80)


@router.post('/estudo/alterar')
def change(x: Change):
    with db() as c:
        if x.action=='delete':
            c.execute('DELETE FROM items WHERE id=?',(x.id,))
        elif x.action=='edit':
            c.execute("UPDATE items SET note=? WHERE kind='note' AND id=?",(x.value,x.id))
        elif x.action in ('rename','move'):
            name=x.value.strip()
            if not name or len(name)>80:
                raise HTTPException(400,'Use de 1 a 80 caracteres.')
            where, key=('folder',x.folder) if x.action=='rename' else ('id',x.id)
            c.execute(f"UPDATE OR REPLACE items SET folder=? WHERE kind='favorite' AND {where}=?",(name,key))
        elif x.action=='clear':
            c.execute("DELETE FROM items WHERE kind='history'")
        elif x.action=='enable':
            c.execute("INSERT OR IGNORE INTO config VALUES('history','on')")
        else:
            c.execute("DELETE FROM config WHERE k='history'")
    return dict(ok=True)


@router.get('/sumario/{key}')
def toc(key: str):
    for item in live.revision():
        with live.sections(item) as c:
            row=c.execute('SELECT original,book,author,lang FROM sections WHERE id=?',(key,)).fetchone()
            if row and item[0]=='vaticano' and row['original']==catecismo.BOOK and live.has_cic(c):
                entries=[]
                first=1
                for r in c.execute("""SELECT id,title,seq,ref,caminho,substr(body,1,105) AS preview,
                    json_extract(dados,'$.other') AS other
                    FROM sections LEFT JOIN cic ON secao=id
                    WHERE original=? AND book=? AND author=? AND lang=? ORDER BY seq,id""",tuple(row)):
                    entry=dict(r)
                    entry['path']=json.loads(entry.pop('caminho') or '[]')
                    entry['preview']=re.sub(r'^\d+[. –-]+','',entry['preview']).strip()
                    other=entry.pop('other')
                    if other is not None:
                        count=len(json.loads(other))
                        if count:entry['extra']=[first,entry['seq'],count]
                        first=entry['seq']+1
                    entries.append(entry)
                return entries
            if row and item[0]=='aq' and row['original'] in live.SUMMA:
                return [dict(r) for volume in live.SUMMA for r in c.execute(
                    """SELECT id,title,seq,ref FROM sections WHERE original=? AND author=? AND lang=?
                       ORDER BY seq,id""",(volume,row['author'],row['lang']))]
            if row:
                return [dict(r) for r in c.execute("""SELECT id,title,seq,ref FROM sections
                  WHERE original=? AND book=? AND author=? AND lang=? ORDER BY seq,id""",tuple(row))]
    raise HTTPException(404,'Edição indisponível.')


@router.get('/bibliotecas')
def progress():
    now=int(time.time())
    with closing(live.open_ro(live.HOME/'catalogo.sqlite3')) as c:
        data={r['id']:dict(r,done=0,total=0,errors=0,sections=0) for r in c.execute("""
          SELECT b.id,b.nome,b.ativa,b.estado,b.ultima,r.pausa,r.proxima,
          COALESCE((SELECT tarefas FROM limites WHERE site=b.id),CASE WHEN b.tipo='pasta' THEN 100 ELSE 12 END) limite,
          (SELECT count(*) FROM chamadas WHERE site=b.id AND inicio>?) calls,
          (SELECT count(*) FROM obras WHERE site=b.id) books
          FROM bibliotecas b LEFT JOIN ritmo r ON b.id=r.site ORDER BY b.nome""",(now-3600,))}
    for site,_,path,*_ in live.revision():
        if site not in data:
            continue
        ocr=live.HOME/'ocr'/(site+'.progress')
        try:data[site]['ocr']=ocr.read_text().strip('[]').replace(', ',' / ')
        except OSError:
            if ocr.with_suffix('.zip').exists():data[site]['ocr']='na fila'
        with closing(live.open_ro(path)) as c:
            data[site].update(c.execute("""SELECT count(*) total,count(*) FILTER(WHERE verificado>0) done,
              count(*) FILTER(WHERE erro IS NOT NULL AND erro!='') errors,
              (SELECT count(*) FROM fragmentos) fragments,(SELECT count(*) FROM secoes) sections
              FROM fila WHERE papel NOT IN ('legado','reserva')""").fetchone())
    return list(data.values())


psl=CDLL('libpsl.so.5')
psl.psl_builtin.restype=c_void_p
psl.psl_registrable_domain.argtypes=[c_void_p,c_char_p]
psl.psl_registrable_domain.restype=c_char_p
suffixes=psl.psl_builtin()


def domain(row):
    try:
        host=(urlsplit(row.get('url','')).hostname or '').rstrip('.').encode('idna').lower()
    except (ValueError,UnicodeError):
        host=b''
    return psl.psl_registrable_domain(suffixes,host) or host or row.get('source','')


def diversify(rows, size=18):
    """Preserve order within domains. Relax the limit only to fill a page."""
    pool=[(domain(r),r) for r in rows]
    out=[]
    while pool:
        counts=Counter()
        for _ in range(min(size,len(pool))):
            i=next((i for i,(k,_) in enumerate(pool) if counts[k]<3),None)
            if i is None:
                i=min(range(len(pool)),key=lambda n:counts[pool[n][0]])
            k,r=pool.pop(i)
            counts[k]+=1
            out.append(r)
    return out


def visible(rows):
    # Diversification has already exhausted the other domains before a fourth hit.
    counts=Counter()
    for i,row in enumerate(rows):
        key=domain(row)
        counts[key]+=1
        if counts[key]>3:
            return i
    return len(rows)


def observe(server, names, counts, errors):
    if not server:
        return
    hour=int(time.time()//3600)
    records=[]
    for name in names:
        hit=bool(counts[name])
        err='' if hit else str(errors.get(name,'')).lower()
        blocked=bool(re.search('captcha|limite|429|too many|rate limit|403|negado|denied|forbidden|demasiad|muitas solicita',err))
        slow=bool(re.search('timeout|timed out|esgotado',err))
        records.append((hour,server,name,1,hit,not hit and not err,blocked,slow))
    with db() as c:
        c.execute('DELETE FROM network WHERE hour<=?',(hour-336,))
        c.executemany("""INSERT INTO network VALUES(?,?,?,?,?,?,?,?) ON CONFLICT DO UPDATE SET
         calls=calls+1,hits=hits+excluded.hits,empty=empty+excluded.empty,
         blocked=blocked+excluded.blocked,slow=slow+excluded.slow""",records)


def health(active):
    hour=int(time.time()//3600)
    with db() as c:
        stats=[dict(r) for r in c.execute("""SELECT server,sum(calls) n,sum(hits) hits,
            sum(empty) empty,sum(blocked) blocked,sum(slow) slow,count(distinct engine) engines,
            sum(hits+empty)*100.0/sum(calls) rate FROM network WHERE hour>?
            GROUP BY server ORDER BY rate DESC,n DESC""",(hour-336,))]
        recent=dict(c.execute("""SELECT coalesce(sum(calls),0) n,coalesce(sum(slow),0) slow,
          coalesce(sum(blocked),0) blocked, count(distinct engine) engines,
          count(distinct CASE WHEN calls>hits+empty THEN engine END) failed,
          coalesce(sum(hits+empty),0) replies FROM network WHERE server=? AND hour>?""",(active,hour-3)).fetchone())
        recurring=[r[0] for r in c.execute("""
          WITH failures AS (
            SELECT engine,server FROM network WHERE hour>?
            GROUP BY engine,server HAVING sum(calls)>=3 AND sum(hits+empty)*2<sum(calls)
          ) SELECT engine FROM failures GROUP BY engine HAVING count(*)>=2 AND max(server=?)=1
          ORDER BY engine""",(hour-336,active))]
    recent['alert']=recent['n']>=8 and recent['failed']>=3 and recent['replies']*2<=recent['n']
    return dict(recent=recent,stats=stats,recurring=recurring)
