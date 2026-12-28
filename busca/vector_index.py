"""Índice derivado, isolado por biblioteca. IDs de fragmento nunca são reutilizados."""
from contextlib import closing,contextmanager
from functools import lru_cache
import hashlib, time, socket, subprocess, secrets, os, sqlite3, shutil, json
from pathlib import Path
import httpx
import numpy as np
import live_works as live
import semantic
from app.core import gpu_priority

ROOT=Path(__file__).resolve().parent
BASE=ROOT/'vetores'
PAUSE=BASE/'qwen'
try:
    VERSION='v1-'+semantic.model_path().name[-24:]
except FileNotFoundError:
    VERSION='sem-modelo'
STATUS=BASE/'estado.json'

def path(site):
    return BASE/(site+'-'+VERSION+'.db')

def setup(site):
    BASE.mkdir(mode=0o700,exist_ok=True)
    conn=sqlite3.connect(path(site),timeout=5,uri=True)
    conn.executescript("""PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS vectors(id INTEGER PRIMARY KEY,section TEXT,vec BLOB);
        CREATE TABLE IF NOT EXISTS pending(id INTEGER PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS state(last INTEGER);
        INSERT INTO state SELECT 0 WHERE NOT EXISTS(SELECT 1 FROM state);""")
    return conn

def status(**values):
    tmp=STATUS.with_suffix('.tmp')
    tmp.write_text(json.dumps(dict(at=time.time(),**values)))
    tmp.replace(STATUS)

def paused():
    if gpu_priority.defer():return True
    if PAUSE.exists() and time.time()-PAUSE.stat().st_mtime<280:return True
    # /props reports sleep without waking llama.cpp. The desktop keeps the
    # listening socket open after releasing its GPU allocations.
    try:
        with httpx.Client(trust_env=False,timeout=.5) as client:
            props=client.get('http://127.0.0.1:8899/props').raise_for_status().json()
            return not isinstance(props,dict) or props.get('is_sleeping') is not True
    except httpx.ConnectError:
        return False
    except (httpx.HTTPError,ValueError):
        return True

@contextmanager
def backend():
    with socket.socket() as s:
        s.bind(('127.0.0.1',0))
        port=s.getsockname()[1]
    key=secrets.token_hex(32)
    args=[str(semantic.BINARY),"-lv","4",'-m',str(semantic.model_path()),'--embedding','--pooling','mean',
          '--device','Vulkan0','-ngl','99','--host','127.0.0.1','--port',str(port),
          '--no-ui','--threads','2','--ctx-size','8192','--parallel','1','-b','8192','-ub','8192','--api-key',key]
    with (BASE/'gpu.log').open('w') as log,httpx.Client(base_url='http://127.0.0.1:'+str(port),
          trust_env=False,timeout=45,headers={'Authorization':'Bearer '+key}) as client:
        proc=subprocess.Popen(args,stdout=log,stderr=log)
        try:
            for _ in range(200):
                if proc.poll() is not None:raise RuntimeError('Nomic não iniciou')
                try:
                    if client.get('/health').is_success:break
                except httpx.HTTPError:pass
                time.sleep(.15)
            else:raise TimeoutError()
            yield client
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:proc.wait(5)
                except subprocess.TimeoutExpired:proc.kill();proc.wait()

def encode(client,strings):
    r=client.post('/v1/embeddings',json={'input':strings})
    if r.status_code in (400,413,500) and len(strings)>1:
        cut=len(strings)//2
        return encode(client,strings[:cut])+encode(client,strings[cut:])
    r.raise_for_status()
    v=np.asarray([x['embedding'] for x in sorted(r.json()['data'],key=lambda x:x['index'])],dtype=np.float32)
    if v.shape!=(len(strings),768) or not np.isfinite(v).all():raise ValueError('vetor')
    return [np.rint(x/max(np.linalg.norm(x),1e-9)*256).clip(-127,127).astype(np.int8).tobytes() for x in v]

def step(item,client=None,limit=60):
    for attempt in range(3):
        try:return _step(item,client,limit)
        except sqlite3.OperationalError as exc:
            if not any(k in str(exc).lower() for k in ("busy","locked")):raise
            if attempt==2:
                status(state="Aguardando publicação",site=item[0])
                return 0
            if paused():return 0
            time.sleep(.25*(attempt+1))

def _step(item,client=None,limit=60):
    site,_,dbpath,*_=item
    with closing(setup(site)) as db:
        db.execute('ATTACH ? AS src',(dbpath.as_uri()+'?mode=ro',))
        last=db.execute('SELECT last FROM state').fetchone()[0]
        top=db.execute('SELECT coalesce(max(id),0) FROM src.fragmentos').fetchone()[0]
        if last<top:
            with db:
                db.execute('INSERT OR IGNORE INTO pending SELECT id FROM src.fragmentos WHERE id>?',(last,))
                db.execute('UPDATE state SET last=?',(top,))
        if client is None:
            with db:
                for table in ['vectors','pending']:
                    db.execute(f'DELETE FROM {table} WHERE id NOT IN (SELECT id FROM src.fragmentos)')
            return db.execute('SELECT count(*) FROM pending').fetchone()[0]
        rows=db.execute("""SELECT p.id,t.secao,t.titulo,t.texto FROM
          (SELECT id FROM pending ORDER BY id LIMIT ?) p JOIN src.trechos t ON t.id=p.id""",(limit,)).fetchall()
        info=gpu_priority.resources()
        batch=4 if info and (info[0]<2200 or info[1]>=55) else 10
        for i in range(0,len(rows),batch):
            if paused():break
            chunk=rows[i:i+batch]
            vectors=encode(client,['search_document: '+t[:120]+' '+text for _,_,t,text in chunk])
            with db:
                db.executemany('INSERT OR REPLACE INTO vectors VALUES(?,?,?)',
                               [(row[0],row[1],v) for row,v in zip(chunk,vectors,strict=True)])
                db.executemany('DELETE FROM pending WHERE id=?',[(r[0],) for r in chunk])
            time.sleep(.12)
        return len(rows)

@contextmanager
def contextmanager_lease():
    handle=gpu_priority.claim('fundo')
    try:yield
    finally:
        if handle:handle.close()

def worker():
    os.umask(0o077)
    BASE.mkdir(exist_ok=True)
    while True:
        try:items=live.revision()
        except sqlite3.OperationalError as exc:
            if not any(k in str(exc).lower() for k in ("busy","locked")):raise
            time.sleep(2)
            continue
        todo=[i for i in items if step(i)]
        if not todo or paused() or shutil.disk_usage(BASE).free<4*1024**3:
            status(state=(gpu_priority.defer() or 'Aguardando') if todo else 'Atualizado')
            time.sleep(20)
            continue
        with contextmanager_lease(),backend() as client:
            for _ in range(24):
                for item in todo:
                    if paused():break
                    status(state='Nomic · GPU Vulkan',site=item[0])
                    step(item,client)
                if paused():break
        time.sleep(4)

if __name__=='__main__':worker()
