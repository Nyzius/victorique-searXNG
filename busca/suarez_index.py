"""Conservative locator for the two Berton indices, Vivès edition only."""
from pathlib import Path
import sqlite3,re,os,tempfile
from collections import Counter,defaultdict
from contextlib import closing
from app.core import scholar, study_policy as policy
ROOT=Path(__file__).resolve().parent
DB=ROOT/'bibliotecas/acervo-pessoal-la.sqlite3'
INDEX=ROOT/'indices-berton.db'
SITE='acervo-pessoal-la'
ROM='I II III IV V VI VII VIII IX X XI XII XIII XIV XV XVI XVII XVIII XIX XX XXI XXII XXIII XXIV XXV XXVI XXVII XXVIII'.split()
REF=re.compile(r'(?<!\w)([IVXL]+)\s*,\s*(\d{1,4})\s*,\s*(\d{1,3})(?:[-–]\d+)?[. ;]')
FOLLOW=re.compile(r'(?<![\w,])(?:([IVXL]+)\s*,\s*)?(\d{1,4})\s*,\s*(\d{1,3})(?:[-–]\d+)?(?=[. ;])')
def build():
    fd,path=tempfile.mkstemp(dir=ROOT)
    os.close(fd)
    try:
        with closing(sqlite3.connect(DB.as_uri()+'?mode=ro',uri=True,timeout=12)) as src,closing(sqlite3.connect(path)) as out,out:
            out.executescript("""CREATE TABLE pages(vol,page,sid,PRIMARY KEY(vol,page));
                CREATE VIRTUAL TABLE refs USING fts5(entry,vol UNINDEXED,page UNINDEXED,paragraph UNINDEXED,idx UNINDEXED,origin UNINDEXED,inferred UNINDEXED);""")
            for vol in ROM:
                rows=src.execute("select ordem,id,texto from secoes where autor='Francisco Suárez' and livro like ? order by ordem",('Opera omnia · Vivès · Tomus '+vol+' ·%',)).fetchall()
                if vol not in ('XXVII','XXVIII'):
                    # Estimate local scan/print offsets from neighbouring headers.
                    anchors={}
                    for n,sid,b in rows:
                        m=re.match(r'^[^\w]{0,3}(\d{1,4})\s+[A-Z]',b)
                        if m and 0<=n-int(m[1])<=95:anchors[n]=n-int(m[1])
                    offsets=defaultdict(list)
                    for n,sid,b in rows:
                        votes=Counter(anchors[i] for i in range(n-14,n+15) if i in anchors)
                        if not votes:continue
                        off,k=votes.most_common(1)[0]
                        if k>=3 and k>sum(votes.values())/2 and n>off and anchors.get(n,off)==off:
                            offsets[n-off].append(sid)
                    out.executemany('insert into pages values(?,?,?)',((vol,p,v[0]) for p,v in offsets.items() if len(v)==1))
                    continue
                last=None
                for n,sid,b in rows:
                    if vol=='XXVII' and n<405:continue
                    body=' '.join(re.sub(r'(\w)-\s+([a-z])',r'\1\2',b).split())
                    prev=0
                    for m in (FOLLOW if vol=='XXVIII' else REF).finditer(body+' '):
                        entry=body[max(prev,m.start()-350):m.start()].strip()
                        prev=m.end()
                        if m[1]:last=(m[1],n)
                        if last and last[0] in ROM[:26] and n-last[1]<=2 and len(entry)>18:
                            out.execute('insert into refs values(?,?,?,?,?,?,?)',(entry,last[0],int(m[2]),int(m[3]),vol,sid,int(not m[1])))
                    if vol=='XXVII' and n<=425:
                        # Contents only. Do not infer page numbers from broken columns.
                        for part in re.split(r'(?=\b(?:Disp|Lib|Tractatus|Opusc)\.? [IVXL]+\.)',body):
                            if len(part)>22:out.execute('insert into refs values(?,?,?,?,?,?,?)',(part[:350],'',0,0,vol,sid,0))
            print(out.execute('select idx,count(*) from refs group by idx').fetchall(),out.execute('select count(*) from pages').fetchone())
        os.replace(path,INDEX)
    finally:Path(path).unlink(missing_ok=True)

def lookup(q,query):
    f=query.advanced
    if (not INDEX.exists() or query.source not in ('',SITE) or query.edition not in ('','la')
        or query.author not in ('','Francisco Suárez') or (f.sites and SITE not in f.sites)
        or (query.book and not query.book.startswith('Opera omnia · Vivès'))
        or f.mode!='all' or f.title or f.role or f.family or f.metadata or f.exclude or f.phrase or '"' in q
        or (not query.author and any(a!='Francisco Suárez' for a in scholar.author_scope(q)))):return []
    keys=scholar.concepts(q)
    terms=[]
    if f.translate:
        terms.extend(scholar.variants(q))
        terms.extend([policy.translations(q).get('la',''),scholar.dictionary_terms(q).get('la','')])
    simple=scholar.normalize(q).replace('francisco suarez','').replace('suarez','').strip()
    if len(simple.split())<=4:terms.append(simple)
    terms=list(dict.fromkeys(scholar.normalize(t) for t in terms if len(t)>=4))
    if not terms:return []
    expr=' OR '.join('"'+t+'"' for t in terms if t)
    hits={}
    try:
        with closing(sqlite3.connect(INDEX.as_uri()+'?mode=ro',uri=True,timeout=.3)) as db:
            db.execute('attach ? as src',(DB.as_uri()+'?mode=ro',))
            for v,p,paragraph,idx,origin,sid,inferred in db.execute("""select r.vol,r.page,r.paragraph,r.idx,r.origin,p.sid,r.inferred from refs r
                    join pages p on p.vol=r.vol and p.page=r.page where refs match ? order by r.inferred,rank limit 60""",(expr,)):
                if sid in hits:continue
                row=db.execute("select titulo,livro,texto from src.secoes where id=? and autor='Francisco Suárez'",(sid,)).fetchone()
                if not row or query.book and row[1]!=query.book:continue
                title,book,body=row
                s=scholar.normalize(body)
                at=scholar.locate(body,keys)
                if at is None:
                    at=next((s.find(t) for t in terms if t and ' '+t+' ' in ' '+s+' '),-1)
                if at<0:continue
                label=f'Índice {idx} → tomo {v}, p. {p}, § {paragraph} · conferir OCR'
                if inferred:label+=' · tomo inferido'
                hits[sid]=dict(section=sid,site=SITE,book=book,author='Francisco Suárez',title=title,
                    language='la',kind='PDF',source='Acervo pessoal LA',engine='Acervo pessoal LA',engines=['Acervo pessoal LA'],
                    url='',offset=at,snippet=body[max(0,at-140):at+320],marks=terms,ref=label,indexOrigin=origin)
                if len(hits)>=4:break
    except sqlite3.Error:return []
    return list(hits.values())
if __name__=='__main__':build()
