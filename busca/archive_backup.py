"""Snapshots SQLite locais por blocos, restaurados em uma pasta nova."""
from pathlib import Path
from contextlib import closing
import fcntl, json, hashlib, sqlite3, tempfile, time, zlib, os, shutil, sys

ROOT=Path(__file__).resolve().parent
BASE=ROOT/'copias-acervo'
HOME=ROOT/'bibliotecas'

def block_id(raw):
    return hashlib.sha256(raw).hexdigest()

def snapshot(label='auto',locked=False):
    os.umask(0o077)
    blocks=BASE/'blocos'
    blocks.mkdir(parents=True,exist_ok=True)
    with (BASE/'lock').open('a') as lock,(HOME/'gestor.lock').open('a') as gate,tempfile.TemporaryDirectory(dir=BASE) as tmp:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if not locked:fcntl.flock(gate,fcntl.LOCK_EX)
        files={}
        for path in [*sorted(HOME.glob('*.sqlite3')),ROOT/'estudo.sqlite3',ROOT/'fichas.sqlite3',ROOT/'dicionarios-offline.sqlite3']:
            if not path.exists() or path.is_symlink():continue
            if shutil.disk_usage(BASE).free<3*1024**3+2*path.stat().st_size:raise OSError('Pouco espaço')
            copy=Path(tmp)/'snapshot'
            with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as src,closing(sqlite3.connect(copy)) as dst:
                src.backup(dst,pages=512)
            keys=files[str(path.relative_to(ROOT))]=[]
            with copy.open('rb') as stream:
                while data:=stream.read(131072):
                    key=block_id(data)
                    keys.append(key)
                    if not (blocks/key).exists():
                        p=Path(tmp)/'chunk'
                        p.write_bytes(zlib.compress(data,1))
                        p.replace(blocks/key)
            copy.unlink()
        name=time.strftime('%Y%m%d-%H%M%S')+'-'+label+'.json'
        tmpfile=Path(tmp)/'manifest'
        tmpfile.write_text(json.dumps(files))
        tmpfile.replace(BASE/name)
        for old in sorted(BASE.glob('*-auto.json'))[:-14]:old.unlink()
        keep={k for manifest in BASE.glob('*.json') for keys in json.loads(manifest.read_text()).values() for k in keys}
        for file in blocks.iterdir():
            if file.name not in keep:file.unlink()
        print(name,flush=True)

def restore(name,folder):
    os.umask(0o077)
    dest=Path(folder)
    dest.mkdir(exist_ok=False)
    with (BASE/'lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_SH)
        for rel,keys in json.loads((BASE/Path(name).name).read_text()).items():
            path=dest/rel
            if not path.resolve().is_relative_to(dest.resolve()):raise ValueError(rel)
            path.parent.mkdir(exist_ok=True)
            with path.open('xb') as stream:
                for key in keys:
                    data=zlib.decompress((BASE/'blocos'/key).read_bytes())
                    if block_id(data)!=key:raise ValueError(key)
                    stream.write(data)

if __name__=='__main__':
    if len(sys.argv)==1:snapshot()
    elif sys.argv[1]=='restaurar':restore(*sys.argv[2:])
