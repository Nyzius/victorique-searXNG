"""Fila local de PDFs. Somente a publicação final usa a trava do gestor."""
from pathlib import Path
import os, json, time, zipfile, sqlite3, fcntl
from contextlib import closing
import store

def job(site):
    return store.HOME/'ocr'/(site+'.zip')

def stage(site,row,data,headers):
    path=job(site)
    path.parent.mkdir(mode=0o700,exist_ok=True)
    if path.exists():raise ValueError('Há um PDF aguardando extração')
    tmp=path.with_suffix('.tmp')
    meta={'row':dict(row),'headers':{k:headers.get(k) for k in ('etag','last-modified','version','content-type')}}
    with zipfile.ZipFile(tmp,'w') as bundle:
        bundle.writestr('meta',json.dumps(meta))
        bundle.writestr('document',data)
    tmp.replace(path)

def publish(lib,path):
    import sync
    site=lib['id']
    with zipfile.ZipFile(path) as bundle:
        meta=json.loads(bundle.read('meta'))
        data=bundle.read('document')
    row=meta['row']
    def progress(n,total):
        out=path.with_suffix('.progress')
        tmp=out.with_suffix('.part')
        tmp.write_text(json.dumps([n,total]))
        tmp.replace(out)
    error=''
    try:
        from sources import extract
        title=row['titulo'] or Path(sync.unquote(sync.urlsplit(row['url']).path)).stem
        parsed=extract(data,row['url'],title=title,progress=progress)
    except Exception as e:error=sync.describe(e)
    with (store.HOME/'gestor.lock').open('a') as guard:
        fcntl.flock(guard,fcntl.LOCK_EX)
        with closing(store.shard(site)) as db:
            old=db.execute('SELECT * FROM fila WHERE url=?',(row['url'],)).fetchone()
            if row['papel']=='local':
                src=Path(sync.unquote(sync.urlsplit(row['url']).path))
                try:
                    stat=src.stat()
                    valid=src.resolve()==src and src.is_relative_to(Path(lib['origem'])) and meta['headers']['version']==f'{stat.st_size}-{stat.st_mtime_ns}'
                except OSError:valid=False
                if not valid:old=None
            if old and all(old[k]==row[k] for k in ('hash','verificado','papel','titulo','autor')):
                if not error:
                    try:sync.complete(db,lib,old,(data,meta['headers']),parsed)
                    except Exception as e:error=sync.describe(e)
                with db:
                    if error:
                        db.execute('UPDATE fila SET tentativas=tentativas+1,erro=?,proxima=? WHERE url=?',
                                   (error,store.now()+86400,row['url']))
                    else:store.summarize(db,site)
                    db.execute('UPDATE central.bibliotecas SET estado=?,ultima=? WHERE id=?',
                               ('parcial' if error else 'ok',store.now(),site))
        path.unlink()
        path.with_suffix('.progress').unlink(missing_ok=True)
        print(site,'PDF',error or 'publicado',flush=True)

def worker():
    os.umask(0o077)
    while True:
        with closing(store.registry()) as c:
            libs=[dict(r) for r in c.execute("SELECT * FROM bibliotecas WHERE ativa=1")]
        ready=[lib for lib in libs if job(lib['id']).exists()]
        if ready:
            lib=min(ready,key=lambda l:job(l['id']).stat().st_mtime)
            publish(lib,job(lib['id']))
        else:time.sleep(8)

if __name__=='__main__':worker()
