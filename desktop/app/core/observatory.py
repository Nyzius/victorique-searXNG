"""Read-only process and library telemetry. No prompts, answers or reasoning."""
from pathlib import Path
from contextlib import closing
import re,time,sqlite3,subprocess,os
from functools import lru_cache
from app.config import DATA_DIR

BASE=Path(__file__).resolve().parents[3]/'busca'
active={}

@lru_cache(1)
def hardware(bucket):
    data={}
    try:
        line=subprocess.run(['nvidia-smi','-i','0','--query-gpu=memory.used,memory.total,utilization.gpu',
                 '--format=csv,noheader,nounits'],timeout=1.8,text=True,capture_output=True,check=True).stdout
        used,total,load=map(int,line.strip().split(','))
        data.update(used=used,total=total,load=load)
    except (OSError,ValueError,subprocess.SubprocessError):pass
    try:
        mem={k:int(n)//1024 for k,n in re.findall(r'(MemTotal|MemAvailable):\s+(\d+)',Path('/proc/meminfo').read_text())}
        data['ram']=mem['MemTotal']-mem['MemAvailable']
        data['ramTotal']=mem['MemTotal']
    except (KeyError,OSError):pass
    try:
        with open(Path(DATA_DIR)/'llama-server.log','rb') as f:
            f.seek(max(0,os.fstat(f.fileno()).st_size-2000000))
            content=f.read().decode(errors='ignore')
        layers=re.findall(r'offloaded (\d+/\d+) layers to GPU',content)
        if layers:data['layers']=layers[-1]
    except OSError:pass
    return data

def snapshot():
    result=dict(hardware(int(time.monotonic()/4)))
    if active:
        current=max(list(active.values()),key=lambda d:d['start'],default=None)
        if current:
            elapsed=time.monotonic()-current['start']
            decoding=time.monotonic()-(current['first'] or time.monotonic())
            result.update(stage=current['phase'],seconds=int(elapsed),context=current['ctx'])
            if decoding>3 and current['units']>10:
                rate=current['units']/decoding
                result['speed']=round(rate,1)
                result['eta']=int(max(0,current['goal']-current['units'])/rate)
                result['ceiling']=current['ceiling']
            if time.monotonic()-current['last']>45:
                result['idle']=int(time.monotonic()-current['last'])
    return result

@lru_cache(1)
def coverage(bucket):
    result=[]
    root=BASE/'bibliotecas'
    if not (root/'catalogo.sqlite3').exists():return []
    with closing(sqlite3.connect((root/'catalogo.sqlite3').as_uri()+'?mode=ro',uri=True,timeout=2)) as c:
        sites=c.execute('select id,nome from bibliotecas order by nome').fetchall()
    for site,name in sites:
        if not re.fullmatch('[a-z0-9-]+',site):continue
        path=root/(site+'.sqlite3')
        if not path.is_file():continue
        rows=dict(site=site,name=name,total=None,indexed=None)
        try:
            with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=.3)) as db:
                db.execute('pragma query_only=on')
                rows['total']=db.execute("select count(*) from fragmentos").fetchone()[0]
                vec=list((BASE/'vetores').glob(site+'-v1-*.db'))
                if len(vec)==1:
                    db.execute('attach ? as v',(vec[0].as_uri()+'?mode=ro',))
                    rows['indexed']=db.execute('select count(*) from v.vectors v join fragmentos f on f.id=v.id and f.secao=v.section').fetchone()[0]
                elif not vec:rows['indexed']=0
        except sqlite3.Error:pass
        result.append(rows)
    return result
