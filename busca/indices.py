"""Rebuildable local indexes. Text remains in the owner's SQLite files."""
from pathlib import Path
import sys,os,sqlite3,zlib,re,hashlib
from contextlib import closing
import lexicon as lex
import live_works as live
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'desktop'))
from app.core import citations as refs
ROOT=Path(__file__).resolve().parent
FT=ROOT/'definicoes.sqlite3'
GRAPH=ROOT/'relacoes.sqlite3'

def definitions():
    with closing(sqlite3.connect(FT)) as db,closing(lex.connect()) as src:
        db.executescript("""
        pragma journal_mode=wal;
        create table if not exists meta(k primary key,v);
        create table if not exists ids(url text primary key,id integer);
        create virtual table if not exists definitions using fts5(src,title,body,content='',contentless_delete=1,tokenize='unicode61 remove_diacritics 2');
        """)
        stamp=lex.FILE.stat().st_mtime_ns
        if not db.execute("select 1 from meta where k='base' and v=?",(stamp,)).fetchone():
            with db:
                db.execute("insert into definitions(definitions) values('delete-all')")
                db.execute('delete from ids')
                for start in range(0,src.execute('select max(id) from main.entry').fetchone()[0],10000):
                    rows=src.execute("select id,src,title,body,url from main.entry where id>? and id<=?",(start,start+10000)).fetchall()
                    db.executemany('insert or ignore into ids values(?,?)',((r[4],r[0]) for r in rows if r[4] and r[1] in ('dtc','mario','enc','lat','aulete','sep','nova','cee','iep')))
                    db.executemany("insert into definitions(rowid,src,title,body) values(?,?,?,?)",((i,s,t,zlib.decompress(b).decode()) for i,s,t,b,u in rows if b))
                db.execute("insert or replace into meta values('base',?)",(stamp,))
                db.execute("delete from meta where k='last'")
        if lex.attached(src):
            last=db.execute("select coalesce(max(v),0) from meta where k='last'").fetchone()[0]
            with db:
                for i,s,t,b,u,at in src.execute("select id,src,title,body,url,saved from offline.job where saved>=? and body is not null",(last,)):
                    rid=db.execute('select id from ids where url=?',(u,)).fetchone()
                    if not rid and s!='dtc':continue
                    db.execute('insert or replace into definitions(rowid,src,title,body) values(?,?,?,?)',(rid[0] if rid else 1000000000+i,s,t,zlib.decompress(b).decode()))
                    last=max(last,at)
                db.execute("insert or replace into meta values('last',?)",(last,))

COMMENTS={'Ioan':'jo','Matt':'mt','Gal':'gl','Eph':'ef','Col':'cl','1Cor':'1cor','2Cor':'2cor',
          'Titus':'tt','1Tim':'1tm','2Tim':'2tm','1Thess':'1ts','2Thess':'2ts','Heb':'hb','Rom':'rm',
          'Job':'job','Lam':'lm','Jerem':'jr','Philip':'fl','Philemon':'fm'}
CONCEPTS={
 'Avareza':'avareza|avarice|avaritia','Ética argumentativa':'ética argumentativa|argumentation ethics|ética da argumentação',
 'Propriedade privada':'propriedade privada|private property','Autopropriedade':'autopropriedade|self-ownership',
 'Escola Austríaca':'escola austríaca|austrian school','Direito natural':'direito natural|natural law|ius naturale',
 'Lei natural':'lei natural|lex naturalis','Bem comum':'bem comum|common good|bonum commune',
 'Livre-arbítrio':'livre-arbítrio|livre arbítrio|free will|liberum arbitrium',
 'Justiça distributiva':'justiça distributiva|distributive justice','Graça divina':'graça divina|divine grace',
 'Princípio da não agressão':'princípio da não agressão|non-aggression principle',
 'Valor subjetivo':'valor subjetivo|subjective value','Preferência temporal':'preferência temporal|time preference',
 'Praxeologia':'praxeologia|praxeology','Ato e potência':'ato e potência|act and potency',
 'Transubstanciação':'transubstanciação|transubstantiation','Trindade':'trindade|trinity|trinitas',
 'Caridade':'caridade|caritas|charity','Usura':'usura|usury','Pecado original':'pecado original|original sin'}
VOCAB={word:name for name,words in CONCEPTS.items() for word in words.split('|')}
MENTION=re.compile(r'\b(?:'+'|'.join(map(re.escape,VOCAB))+r')\b',re.I)
def edges(title,ref,body):
    prefix=(ref or '').partition('.')[0]
    if prefix in COMMENTS and '.Pr' not in ref:
        for m in re.finditer(r'\((\d+):(\d+)[abc]?(?:[-–](\d+))?',title):
            yield 'Comentário',COMMENTS[prefix],int(m[1]),int(m[2]),int(m[3] or m[2]),0
    for pos,name in refs.scholastic(body):
        if name!=ref:yield 'Referência',name,0,0,0,pos
    for m in MENTION.finditer(body):
        name=VOCAB.get(m[0].lower())
        if name:yield 'Conceito',name,0,0,0,m.start()

    cat=re.fullmatch(r'Ca(Matt|John|Luke|Mark)\.C(\d+)\.L(\d+)',ref or '')
    if cat:
        gospel={'Matt':'mt','John':'jo','Luke':'lc','Mark':'mc'}[cat[1]]
        chapter=int(cat[2])
        seen=[]
        for p in body.split('\n\n')[1:24]:
            m=re.match(r'(?:(\d+):)?(\d{1,3})[abc]?[.]?\s+',p)
            if not m:
                if seen or len(p)>120:break
                continue
            if m[1] and int(m[1])!=chapter:break
            v=int(m[2])
            if seen and v>seen[-1]+1:break
            seen.append(v)
        if not seen and chapter==1 and cat[1]=='John' and int(cat[3])<=3:seen=[1]
        if seen:yield 'Catena Aurea',gospel,chapter,min(seen),max(seen),0
        else:yield 'Comentário do capítulo',gospel,chapter,0,0,0
    # Restrict scanning to windows preceding a chapter/verse separator.
    for text,kind in ((title,'Comentário'),(body,'Citação')):
        for m in re.finditer(r'\b\d{1,3}\s*[:,]\s*\d{1,3}',text):
            left=max(m.start()-36,0)
            for v in refs.passages(text[left:m.end()+15]):
                pos=v['offset']+left
                if not pos<m.start()<pos+len(v['label']):continue
                yield kind,v['key'],v['chapter'],v['verse'],v['end'] if v['chapter']==v['last'] else 999,pos if text is body else 0
        for m in refs.DOC.finditer(text):
            label='CIC '+m[1] if m[1] else m[0].upper()
            if label!=(ref or '').upper():yield 'Referência',label,0,0,0,m.start() if text is body else 0

def graph():
    with closing(sqlite3.connect(GRAPH)) as db:
        db.executescript("""
        pragma journal_mode=wal;
        create table if not exists docs(id text primary key,site,book,author,title,ref,checksum);
        create index if not exists ref on docs(ref);
        create table if not exists edge(id,kind,target,ch,lo,hi,pos,primary key(id,kind,target,ch,lo,hi));
        create index if not exists inbound on edge(target,ch);
        create virtual table if not exists labels using fts5(author,book,title,tokenize='unicode61 remove_diacritics 2');
        create table if not exists stamps(site primary key,value);
        """)
        for item in sorted(live.revision(),key=lambda i:i[0] not in ('aq','na','vaticano')):
            site=item[0]
            stamp='links-v2-'+str(item[3:])
            if db.execute('select 1 from stamps where site=? and value=?',(site,stamp)).fetchone():continue
            known=dict(db.execute('select id,checksum from docs where site=?',(site,)))
            def remove(sid):
                db.execute('delete from edge where id=?',(sid,))
                db.execute('delete from labels where rowid=(select rowid from docs where id=?)',(sid,))
                db.execute('delete from docs where id=?',(sid,))
            with live.sections(item) as src,db:
                for sid,book,author,title,ref,body in src.execute('select id,book,author,title,ref,body from sections'):
                    h=hashlib.blake2b(str(('links-v2',book,author,title,ref,body)).encode(),digest_size=12).digest()
                    prev=known.pop(sid,None)
                    if prev==h:continue
                    if prev:remove(sid)
                    row=db.execute("insert into docs values(?,?,?,?,?,?,?)",(sid,site,book,author,title,ref,h))
                    db.execute("insert into labels(rowid,author,book,title) values(?,?,?,?)",(row.lastrowid,author,book,title))
                    db.executemany("insert or ignore into edge values(?,?,?,?,?,?,?)",((sid,*e) for e in edges(title,ref,body)))
                for sid in known:remove(sid)
                db.execute('insert or replace into stamps values(?,?)',(site,stamp))
            print(site,flush=True)

if __name__=='__main__':
    os.umask(0o077)
    (graph if sys.argv[1]=='graph' else definitions)()
