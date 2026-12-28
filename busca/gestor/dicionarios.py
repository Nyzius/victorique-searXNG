"""Fila incremental dos dicionários, isolada da reconstrução do catálogo."""
import fcntl
import os
import sqlite3
import subprocess
import tempfile
import time
import zlib
from pathlib import Path
from app.rede import PROXY
from urllib.parse import urljoin, urlsplit, unquote
import httpx
from lxml import html
import ritmo
import lexicon as lex
from index_works import pdf

import dict_rate as pace
from concurrent.futures import ThreadPoolExecutor
from email.utils import parsedate_to_datetime
from dict_rate import GROUPS, LIMIT
DTC = lex.SOURCES['dtc'][3]
UA = 'VictoriqueAcervo/1.1 (personal offline dictionary)'
def totals(db):
    db.execute("""insert or replace into meta select src,count(*) from job
                  where kind='entry' group by src""")

def setup(db):
    db.executescript("""
    PRAGMA journal_mode=WAL;
    CREATE TABLE IF NOT EXISTS job(
      id INTEGER PRIMARY KEY, src TEXT, url TEXT UNIQUE, title TEXT, kind TEXT,
      due INTEGER DEFAULT 0, tries INTEGER DEFAULT 0, error TEXT, saved INTEGER, body BLOB);
    CREATE INDEX IF NOT EXISTS pending ON job(src,due,id) WHERE saved IS NULL;
    CREATE TABLE IF NOT EXISTS extra(id INTEGER PRIMARY KEY,src,title,k,body,url,label);
    CREATE TABLE IF NOT EXISTS aliases(k,src,rank,id);
    CREATE INDEX IF NOT EXISTS lookup ON aliases(k,src,rank,id);
    CREATE TABLE IF NOT EXISTS turn(src PRIMARY KEY,last);
    CREATE TABLE IF NOT EXISTS stats(src PRIMARY KEY,n INTEGER);
    CREATE TABLE IF NOT EXISTS meta(k PRIMARY KEY,v);
    """)
    ritmo.setup(db)
    pace.setup(db)
    stamp=str(lex.FILE.stat().st_mtime_ns)
    if db.execute("select 1 from meta where k='stamp' and v=?",(stamp,)).fetchone():
        return
    db.execute("attach database ? as catalog",(lex.FILE.as_uri()+'?mode=ro',))
    with db:
        db.execute("insert or ignore into job(src,url,title,kind) values('dtc',?, 'Índice','index')",(DTC,))
        db.execute("""insert or ignore into job(src,url,title,kind)
          select src,url,title,'entry' from catalog.entry where
          src in ('sep','iep','dtc','cee','enc','nova','lat','mario','aulete') and url!=''
          order by case when k in ('justica','justice','libertarismo','iustitia','justitia','aquisgrano','advertising','abduction','apologetique') then 0 else 1 end,id""")
        totals(db)
        db.execute("insert or replace into meta values('stamp',?)",(stamp,))
    db.execute('detach database catalog')

def discover(db,tree,kind):
    volumes=kind=='index'
    found=0
    for a in tree.xpath('//div[@id="mw-content-text"]//a[@href]'):
        u=urljoin(DTC,a.get('href')).split('#')[0]
        if not u.startswith(DTC+'/') or '?' in u: continue
        part=unquote(u[len(DTC)+1:])
        if part.startswith('Tome_')!=volumes or part.startswith('Liste_') or '/' in part:continue
        title=' '.join(a.text_content().split())
        if not lex.key(title):continue
        found+=1
        row=db.execute("insert or ignore into job(src,url,title,kind,due) values('dtc',?,?,?,?)",
                       (u,title,'volume' if volumes else 'entry',-1 if volumes else 0))
        if not row.rowcount or volumes:continue
        rid=1000000000+row.lastrowid
        k=lex.key(title)
        db.execute("insert into extra values(?,'dtc',?,?,null,?,'Wikisource')",(rid,title,k,u))
        keys={w:2 for w in k.split() if len(w)>=3}
        keys[k]=0
        db.executemany("insert into aliases values(?,'dtc',?,?)",[(w,v,rid) for w,v in keys.items()])
    if not volumes and not found and not tree.xpath('//div[@id="mw-content-text"]//a[@class="new"]'):
        raise ValueError('Tomo sem índice reconhecido')
    db.execute("insert or replace into meta select 'dtc',count(*) from job where src='dtc' and kind='entry'")
    if not found and volumes:raise ValueError('Índice sem links reconhecidos')

def endpoint(src,url):
    if src in lex.API:
        slug=urlsplit(url).path.rstrip('/').rsplit('/',1)[1]
        return lex.SOURCES[src][3]+'api/'+slug+'/data.html'
    return url

def download(client,src,url):
    url=endpoint(src,url)
    for _ in range(4):
        p=urlsplit(url)
        if p.scheme!='https' or p.netloc!=urlsplit(lex.SOURCES[src][3]).netloc:
            raise ValueError('Redirecionamento fora da origem')
        with client.stream('GET',url) as r:
            if r.is_redirect and r.headers.get('location'):
                url=urljoin(url,r.headers['location'])
                continue
            r.raise_for_status()
            data=bytearray()
            start=time.monotonic()
            for block in r.iter_bytes(65536):
                if time.monotonic()-start>90:raise ValueError('Transferência lenta')
                data.extend(block)
                if len(data)>24000000:raise ValueError('Documento muito grande')
            return bytes(data)
    raise ValueError('Redirecionamentos em excesso')

def extract(src,data):
    if src=='nova' and data.startswith(b'%PDF'):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'artigo.pdf'
            path.write_bytes(data)
            return '\n\n'.join(body for _,_,body in pdf(path))
    tree=html.fromstring(data,parser=html.HTMLParser(no_network=True,encoding='utf-8'))
    if src in lex.API:
        if tree.xpath('//title|//nav'):raise ValueError('Resposta inesperada')
        nodes=[tree]
    else:
        selector={'sep':'//*[@id="article-content"]','enc':'//article//*[@class="article-content"]',
                  'iep':'//article//*[@class="entry-content"]','nova':'//article//*[@class="entry-content"]',
                  'cee':'//article//*[@class="article"]','dtc':'//*[@class="prp-pages-output"]'}[src]
        nodes=tree.xpath(selector)
    if src=='enc' and nodes:
        pt=nodes[0].xpath('.//*[@class="content-pt"]')
        en=nodes[0].xpath('.//*[@class="content-en"]')
        if pt and en:
            def section(blocks):
                return '\n\n'.join(' '.join(b.text_content().split()) for b in blocks)
            return section(pt)+'\n\nEnglish\n\n'+section(en)
    parts=[]
    if src=='sep' and nodes:
        parts.extend(' '.join(n.text_content().split()) for n in tree.xpath('//*[@id="article-copyright"]'))
    for node in nodes:
        for el in node.xpath('.//script|.//style|.//nav|.//noscript|.//*[@class="pagenum"]'):
            el.drop_tree()
        for el in node.iter('p','li','h1','h2','h3','h4','h5','dd','dt','tr','pre'):
            if el.tag in ('li','tr','dd') and el.xpath('.//p|.//li'):continue
            parts.append(' '.join(el.text_content().split()))
        if not any(parts):parts.append(' '.join(node.text_content().split()))
    return '\n\n'.join(filter(None,parts))

def save(db,job,data):
    src=job['src']
    body=None
    if job['kind']!='entry':
        discover(db,html.fromstring(data,parser=html.HTMLParser(encoding='utf-8',no_network=True)),job['kind'])
    else:
        text=extract(src,data)
        if len(text)<(2 if src in lex.API else 45) or '�' in text[:200]:
            raise ValueError('Texto ausente ou codificação inválida')
        body=zlib.compress(text.encode(),5)
        if not db.execute('select body is not null from job where id=?',(job['id'],)).fetchone()[0]:
            db.execute('insert into stats values(?,1) on conflict(src) do update set n=n+1',(src,))
    db.execute('update job set body=?,saved=?,error=null where id=?',(body,int(time.time()),job['id']))

def tick(db,client,group,pool=None):
    now=int(time.time())
    cap,ceiling=db.execute('select rate,ceiling from pace where g=?',(group,)).fetchone()
    state=db.execute('select proxima,pausa from ritmo where site=?',(group,)).fetchone()
    if state and max(state)>now or not ritmo.remaining(db,group,ceiling,now):return
    job=pace.choose(db,group,now)
    if not job:return
    src=job['src']
    start=time.monotonic()
    ritmo.charge(db,group)
    error=''
    retry=0
    network=None
    try:
        data=download(client,src,job['url'])
        network=time.monotonic()-start
        if pool:
            def process():
                with sqlite3.connect(lex.OFFLINE,timeout=20) as dest:
                    save(dest,job,data)
            pool.submit(process).result()
        else:
            with db:save(db,job,data)
    except (httpx.HTTPError,ValueError,subprocess.SubprocessError,html.etree.LxmlError) as exc:
        error=type(exc).__name__+' '+str(exc)[:120]
        if isinstance(exc,httpx.HTTPStatusError):
            error='HTTP '+str(exc.response.status_code)
            wait=exc.response.headers.get('retry-after','')
            if wait.isdigit():retry=int(wait)
            elif wait:
                try:retry=max(0,int(parsedate_to_datetime(wait).timestamp()-time.time())+1)
                except (ValueError,TypeError,OverflowError):pass
        with db:
            db.execute('update job set due=?,tries=tries+1,error=? where id=?',
                       (now+max(retry,min(604800,600*2**min(10,job['tries']))),error,job['id']))
    with db:db.execute('insert or replace into turn values(?,?)',(src,now))
    elapsed=time.monotonic()-start
    duration=elapsed if network is None else network
    ritmo.feedback(db,group,cap,duration,error,retry)
    pace.adjust(db,group,duration,error)
    with db:db.execute('delete from boost where id=?',(job['id'],))
    if error or job['kind']!='entry':print(src,job['id'],error or 'índice atualizado',flush=True)
    return 3600/cap-elapsed

if __name__=='__main__':
    os.umask(0o077)
    lock=lex.OFFLINE.with_suffix('.lock').open('a')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    db=sqlite3.connect(lex.OFFLINE,uri=True,timeout=15)
    db.row_factory=sqlite3.Row
    setup(db)
    with httpx.Client(proxy=PROXY,trust_env=False,timeout=18,
                      headers={'User-Agent':UA},follow_redirects=False) as client:
        def run(group):
            conn=sqlite3.connect(lex.OFFLINE,timeout=20)
            conn.row_factory=sqlite3.Row
            while True:
                delay=tick(conn,client,group,processing)
                time.sleep(max(.25,min(5,delay)) if delay is not None else .75)
        from concurrent.futures import wait,FIRST_COMPLETED
        with ThreadPoolExecutor(2) as processing:
            workers=ThreadPoolExecutor(len(GROUPS))
            done,_=wait([workers.submit(run,g) for g in GROUPS],return_when=FIRST_COMPLETED)
            import traceback
            traceback.print_exception(next(iter(done)).exception())
            os._exit(1)
