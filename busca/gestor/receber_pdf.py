"""Importa anexos locais indicados explicitamente, sem mover o original."""
import argparse,fcntl,hashlib,os,shutil,tempfile,sqlite3
from contextlib import closing
from pathlib import Path
import main,store,sync

BASE=Path(__file__).resolve().parents[2]/'desktop'/'Acervo pessoal'

def digest(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def receive(c,path,lang='pt',author='',title=''):
    path=Path(path).resolve(strict=True)
    if not path.is_file() or path.stat().st_size>sync.PERSONAL_MIB*1024**2:raise ValueError(f'Arquivo inválido ou maior que {sync.PERSONAL_MIB} MiB')
    name=(author+' - ' if author else '')+(title or path.stem)
    name=' '.join(name.split()).replace('/','∕')
    if not name or name.startswith('.') or len(name.encode())>240:raise ValueError('Defina um título mais curto e válido')
    if lang not in ('pt','en','la','es','fr','de','it','outro'):raise ValueError('Idioma inválido')
    root=BASE/lang
    root.mkdir(parents=True,exist_ok=True,mode=0o700)
    label='Acervo pessoal '+lang.upper()
    site='acervo-pessoal-'+lang
    with (BASE/'.receber.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        with tempfile.NamedTemporaryFile(dir=root,prefix='.') as tmp:
            with path.open('rb') as src:shutil.copyfileobj(src,tmp)
            tmp.flush()
            p=Path(tmp.name)
            if p.stat().st_size<10:raise ValueError('PDF vazio')
            with p.open('rb') as f:
                if f.read(5)!=b'%PDF-':raise ValueError('Não é PDF')
                f.seek(max(0,p.stat().st_size-16384))
                if b'%%EOF' not in f.read():raise ValueError('PDF incompleto')
            key=digest(p)
            for old in BASE.glob('*/*.pdf'):
                if not old.is_symlink() and old.stat().st_size==p.stat().st_size and digest(old)==key:
                    print('Já recebido:',old.name)
                    return old.parent.name
            dst=root/(name+'.pdf')
            if dst.exists():raise ValueError('Título já usado por outro PDF. Inclua edição ou volume.')
            row=c.execute('select * from bibliotecas where id=?',(site,)).fetchone()
            if row is None:
                main.register(c,label,'pasta',str(root),lang,'/')
                row=c.execute('select * from bibliotecas where id=?',(site,)).fetchone()
            if not row or row['origem']!=str(root) or row['tipo']!='pasta':raise ValueError('Cadastro incompatível')
            with closing(store.shard(site)) as db:sync.initialize(db,row)
            os.link(p,dst)
            print('Recebido:',dst.name)
            return lang

if __name__=='__main__':
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('arquivos',nargs='+')
    parser.add_argument('--autor',default='')
    parser.add_argument('--titulo',default='')
    parser.add_argument('--idioma',default='pt')
    args=parser.parse_args()
    if args.titulo and len(args.arquivos)>1:parser.error('Use --titulo com um único PDF')
    with closing(store.registry()) as c:
        for path in args.arquivos:
            lang=receive(c,path,args.idioma,args.autor,args.titulo)
            with c:c.execute("update ritmo set proxima=0 where site=?",('acervo-pessoal-'+lang,))
