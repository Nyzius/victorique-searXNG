import tempfile, os, sqlite3, sys, fcntl, subprocess
from pathlib import Path
from contextlib import closing
import archive_backup as backup
sys.path.insert(0,str(backup.ROOT/'gestor'))
import store
def convert(path,dest):
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as src,closing(store.open_db(dest)) as db:
        src.backup(db)
        if db.execute("SELECT type FROM sqlite_master WHERE name='trechos'").fetchone()[0]=='view':return
        db.executescript("""DROP TRIGGER incluir; DROP TRIGGER excluir;
            ALTER TABLE trechos RENAME TO antigos;"""+store.SCHEMA)
        with db:
            db.execute('INSERT INTO fragmentos(id,secao,inicio,tamanho) SELECT id,secao,inicio,length(texto) FROM antigos')
            if db.execute('''SELECT 1 FROM antigos a JOIN trechos t USING(id) WHERE
                a.texto IS NOT t.texto OR a.titulo IS NOT t.titulo OR a.metadados IS NOT t.metadados LIMIT 1''').fetchone():
                raise ValueError('Campos divergentes '+path.name)
            db.execute('DROP TABLE antigos')
        db.execute('VACUUM')
        print(path.name,db.execute('select count(*) from fragmentos').fetchone()[0],flush=True)

if __name__=='__main__':
    os.umask(0o077)
    home=backup.HOME
    trial='--test' in sys.argv
    with (home/'gestor.lock').open('a') as lock,tempfile.TemporaryDirectory(dir=home) as tmp:
        if not trial:
            fcntl.flock(lock,fcntl.LOCK_EX)
            backup.snapshot('original',True)
        files=[p for p in home.glob('*.sqlite3') if p.name!='catalogo.sqlite3']
        for path in files:convert(path,Path(tmp)/path.name)
        if not trial:
            for path in files:os.replace(Path(tmp)/path.name,path)
            subprocess.run(['systemctl','--user','restart','victorique-acervo.service'],check=True)
