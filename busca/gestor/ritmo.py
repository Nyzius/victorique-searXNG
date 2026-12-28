"""Persistent rolling admission and feedback for each library."""
import time
from contextlib import closing
import sqlite3
from store import now,shard

def setup(c):
    c.executescript("""
      CREATE TABLE IF NOT EXISTS ritmo(site TEXT PRIMARY KEY,proxima INTEGER,espera REAL,limite INTEGER,pausa INTEGER);
      CREATE TABLE IF NOT EXISTS chamadas(site TEXT,inicio INTEGER);
      CREATE INDEX IF NOT EXISTS por_hora ON chamadas(site,inicio);
    """)

def remaining(c,site,cap,t):
    return max(0,cap-c.execute('SELECT count(*) FROM chamadas WHERE site=? AND inicio>?',(site,t-3600)).fetchone()[0])

def charge(c,site):
    with c:
        c.execute('DELETE FROM chamadas WHERE inicio<=?',(now()-3600,))
        c.execute('INSERT INTO chamadas VALUES(?,?)',(site,now()))

def feedback(c,site,cap,elapsed,error,retry=0):
    t=now()
    base=3600/cap
    row=c.execute('SELECT espera,limite FROM ritmo WHERE site=?',(site,)).fetchone()
    wait=max(base,row[0]) if row and row[1]!=cap else (row[0] if row else base)
    if error and (error.startswith(('HTTP 5','HTTP 429','HTTP 403')) or any(k in error for k in ('Timeout','Connect','Proxy','Network','ReadError'))):
        wait=min(max(base,900),max(base,wait*2))
    elif elapsed>12:
        wait=min(max(base,900),wait*1.3)
    else:wait=max(base if site in ("fc","biblia","na") else .95*base,wait*.8)
    pause=max(retry,900 if error in ('HTTP 429','HTTP 503') else 3600 if error=='HTTP 403' else 0)
    with c:
        c.execute('INSERT OR REPLACE INTO ritmo VALUES(?,?,?,?,?)',
                  (site,t+max(2,int(wait-elapsed)),wait,cap,t+pause))

def due(c,lib,cap):
    import pdf_jobs
    if pdf_jobs.job(lib['id']).exists():return False
    t=now()
    site=lib['id']
    entry=c.execute('SELECT proxima,limite,pausa FROM ritmo WHERE site=?',(site,)).fetchone()
    if entry and (entry[2]>t or (entry[1]==cap and entry[0]>t)):return False
    if lib['tipo']=='pasta':return True
    if not remaining(c,site,cap,t):return False
    with closing(shard(site)) as db:
        if not db.execute("SELECT 1 FROM meta WHERE chave='fila'").fetchone():return True
        if site=='aq':
            last=db.execute("SELECT valor FROM meta WHERE chave='descoberta'").fetchone()
            if not last or int(last[0])<=t-86400:return True
        return bool(db.execute("SELECT 1 FROM fila WHERE papel NOT IN ('legado','reserva') AND proxima<=? LIMIT 1",(t,)).fetchone())

def worker(c,exclusive,limit,run):
    import pdf_jobs
    setup(c)
    with exclusive(),c:
        c.execute("UPDATE execucoes SET fim=?,detalhe='interrompida' WHERE fim IS NULL",(now(),))
        c.execute("UPDATE bibliotecas SET estado='interrompida' WHERE estado='em andamento'")
    while True:
        for lib in c.execute('SELECT * FROM bibliotecas WHERE ativa=1 ORDER BY id').fetchall():
            site=lib['id']
            try:
                cap=limit(c,lib)
                with exclusive():
                    if not due(c,lib,cap):continue
                    if lib['tipo']=='pasta':
                        run(c,lib,cap,background=True)
                        # A staged PDF blocks only its own collection until OCR finishes.
                        delay=3 if pdf_jobs.job(site).exists() else 3600
                        with c:c.execute('INSERT OR REPLACE INTO ritmo VALUES(?,?,?,?,?)',(site,now()+delay,delay,cap,0))
                    else:
                        run(c,lib,1,automatic=cap)
            except (ValueError,OSError,sqlite3.Error) as e:
                if 'em andamento' not in str(e):print(site,type(e).__name__,str(e)[:100],flush=True)
        time.sleep(.5)
