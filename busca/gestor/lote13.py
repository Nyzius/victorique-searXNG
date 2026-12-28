from pathlib import Path
import main,store,sync,sources,receber_pdf as recv,subprocess,time,shutil,os,sqlite3,hashlib,re,fcntl
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing,contextmanager
M='Mário Ferreira dos Santos'
A='Aristóteles'
L=Path(os.environ['IMPORT_DIR']).resolve(strict=True)
books=[
('pt',M,'Tratado de Esquematologia','Tratado de Esquematologia*'),
('pt',M,'Noologia Geral, a Ciência do Espírito','Noologia Geral*'),
('pt',M,'Tratado de Simbólica','Tratado de Simbólica*'),
('pt',M,'As três críticas de Kant','26.1*três críticas*'),
('pt','Porfírio','Isagoge · Tradução de Mário Ferreira dos Santos','Isagoge*Ferreira*'),
('pt',A,'Categorias · Tradução e comentários de Mário Ferreira dos Santos','Categorias*Transcrito*'),
('pt',A,'Organon · Guimarães','15.*Organon*'),
('en','Anthony Bonner','The Art and Logic of Ramon Llull','Anthony_Bonner*'),
('en','John Laures','The Political Economy of Juan de Mariana','The Political Economy of Juan*'),
('es','Luis de Molina','La teoría del justo precio','L. Molina*Justo*'),
('es','Salvador Bové','El sistema científico luliano · Ars Magna','El sistema cientifico*'),
('pt',M,'Filosofia Concreta · Volume 1','01.*Filosofia Concreta*'),
('es','Francisco Suárez','Disputaciones metafísicas','Francisco Suárez*Disputaciones*')]
os.umask(0o077)
base=recv.BASE
lock=(base/'.lote13.lock').open('a')
fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
def complete():
    total=0
    for lang in ('en','es','pt'):
        path=store.HOME/('acervo-pessoal-'+lang+'.sqlite3')
        if not path.exists():return False
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='lote_ocr'").fetchone():return False
            total+=db.execute('select count(*) from lote_ocr').fetchone()[0]
    return total==5313
if complete():raise SystemExit
c=store.registry()
@contextmanager
def exclusive():
    with (store.HOME/'gestor.lock').open('a') as f:
        fcntl.flock(f,fcntl.LOCK_EX)
        yield

def stage(lang,a,b,glob):
    root=base/lang
    root.mkdir(exist_ok=True)
    dest=root/(a+' - '+b+'.pdf')
    site='acervo-pessoal-'+lang
    part=root/('.'+dest.name)
    if not dest.exists():
        src,=L.glob(glob)
        shutil.copyfile(src,part)
        assert recv.digest(src)==recv.digest(part)
    path=dest if dest.exists() else part
    key=recv.digest(path)
    raw=subprocess.check_output(sources.sandbox(path)+['/usr/bin/pdftotext','-enc','UTF-8','/input.pdf','-'],stderr=subprocess.DEVNULL,timeout=110)
    pages=raw.decode('utf8','replace').split('\f')
    if not pages[-1].strip():pages.pop()
    with exclusive():
        lib=c.execute('select * from bibliotecas where id=?',(site,)).fetchone()
        if not lib:
            assert main.register(c,'Acervo pessoal '+lang.upper(),'pasta',str(root),lang,'/')==site
            lib=c.execute('select * from bibliotecas where id=?',(site,)).fetchone()
        assert lib['origem']==str(root)
        if not dest.exists():part.rename(dest)
        url=dest.as_uri()
        with closing(store.shard(site)) as db:
            sync.initialize(db,lib)
            sync.local_files(db,lib)
            stamp=f'{dest.stat().st_size}-{dest.stat().st_mtime_ns}'
            with db:
                db.execute("update fila set hash=?,versao=?,verificado=?,proxima=?,erro=null where url=?",(key,stamp,store.now(),store.now()+604800,url))
                store.catalog(db,site,url,b,a,lang,note='PDF')
                db.execute('create table if not exists lote_ocr(hash text,n int,chars int,primary key(hash,n))')
                seen={x[0] for x in db.execute('select n from lote_ocr where hash=?',(key,))}
                missing=[]
                for n,pg in enumerate(pages,1):
                    if n in seen:continue
                    if len(pg.strip())<36:missing.append(n)
                    else:save(db,site,url,b,a,lang,key,n,pg,False)
                store.summarize(db,site)
    print(b,len(pages),'OCR',len(missing),flush=True)
    return (site,dest,url,b,a,lang,key,missing)

def save(db,site,url,b,a,lang,key,n,pg,ocr):
    body=sources.clean(re.sub(r'(?<=\w)-\n(?=\w)','',pg))
    if len(body)>35:
        store.section(db,site,url,b,a,lang,'PDF',n,'Página '+str(n)+(' · OCR' if ocr else ''),body,url+'#page='+str(n))
    db.execute('insert or replace into lote_ocr values(?,?,?)',(key,n,len(body)))

def recognize(t):
    path,n,lang=t
    model={'pt':'por','es':'spa','en':'eng'}[lang]
    cmd=sources.sandbox(path)
    if model!='eng':
        cmd+=['--ro-bind',str(store.ROOT/'tessdata'/f'{model}.traineddata'),'/lang/'+model+'.traineddata','--setenv','TESSDATA_PREFIX','/lang']
    cmd+=['--setenv','OMP_THREAD_LIMIT','1','/usr/bin/sh','-ec',
          '/usr/bin/pdftoppm -singlefile -gray -scale-to "$3" -f "$1" -l "$1" /input.pdf /tmp/p; exec /usr/bin/tesseract /tmp/p.pgm stdout -l "$2"','ocr',str(n),model,'3200' if path.stat().st_size>100000000 else '2200']
    return n,subprocess.check_output(cmd,timeout=70,stderr=subprocess.DEVNULL).decode('utf8','replace')
jobs=[stage(*r) for r in books]
with ThreadPoolExecutor(4) as pool:
    for site,dest,url,b,a,lang,key,missing in sorted(jobs,key=lambda j:('Filosofia Concreta' not in j[3],len(j[-1]))):
        for i in range(0,len(missing),12):
            batch=list(pool.map(recognize,[(dest,n,lang) for n in missing[i:i+12]]))
            with exclusive(),closing(store.shard(site)) as db,db:
                assert db.execute('select hash from fila where url=?',(url,)).fetchone()[0]==key
                for n,pg in batch:save(db,site,url,b,a,lang,key,n,pg,True)
                store.summarize(db,site)
            print(b,'OCR',i+len(batch),'/',len(missing),flush=True)
