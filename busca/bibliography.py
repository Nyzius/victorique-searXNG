"""Fichas derivadas, sem substituir dados ou endereços das fontes."""
import sqlite3, re, json, hashlib, os
from contextlib import closing
from functools import lru_cache
from pathlib import Path
import live_works as live
from index_works import norm, EDITIONS, STORE
FILE=Path(__file__).with_name('fichas.sqlite3')
FIELDS=('isbn','editora','ano','tradutor','edicao','corrente')
ALIASES={
    'São Tomás de Aquino':['Santo Tomás de Aquino','Thomas Aquinas','Tomás de Aquino','St Thomas Aquinas'],
    'Murray N. Rothbard':['Murray Rothbard','Murray Newton Rothbard','Rothbard, Murray N.'],
    'Hans-Hermann Hoppe':['Hans Hermann Hoppe','Hoppe, Hans-Hermann'],
    'Ludwig von Mises':['Ludwig Von Mises','Mises, Ludwig von'],
    'Santo Agostinho':['Augustine of Hippo','Agostinho de Hipona','São Agostinho'],
    'Friedrich A. Hayek':['F. A. Hayek','Friedrich August von Hayek','Friedrich Hayek']}
NAMES={norm(x):k for k,v in ALIASES.items() for x in [k,*v]}
TITLES=[
 ('mises','acao humana','human action'),
 ('rothbard','a anatomia do estado','anatomy of the state'),
 ('rothbard','a etica da liberdade','the ethics of liberty'),
 ('rothbard','o que o governo fez com o nosso dinheiro','what has government done to our money'),
 ('rothbard','homem economia e estado','man economy and state'),
 ('hoppe','democracia o deus que falhou','democracy the god that failed'),
 ('hoppe','a economia e a etica da propriedade privada','the economics and ethics of private property'),
 ('mises','liberalismo','liberalism'),('mises','socialismo','socialism'),
 ('hayek','o caminho da servidao','the road to serfdom')]

def canonical(name):
    return NAMES.get(norm(name),name)

def family(author,book):
    a=norm(canonical(author))
    t=norm(book)
    for last,pt,en in TITLES:
        if last in a.split() and any(t==x or t.startswith(x+' ') for x in (pt,en)):
            t=pt
            break
    return a+' / '+t

def sha(value):
    return hashlib.sha256(value.encode()).hexdigest()

def classify(title,body):
    h=norm(title)
    start=norm(body[:90])
    for key,terms in [('sumario',('sumario','table of contents','contents','indice geral')),
                      ('indice',('indice','indice remissivo','index','name index','subject index')),
                      ('notas',('notas','notas de rodape','footnotes','endnotes','notes'))]:
        if any(h==t or (re.match(r'pagina \d+',h) and (start+' ').startswith(t+' ')) for t in terms):return key
    return 'texto'

def extract_fields(text):
    vals={}
    for k,pattern in {
      'isbn':r'\bISBN(?:-1[03])?\s*:?\s*([\d][\d -]{8,21}[\dxX])\b',
      'editora':r'(?:^|\n)\s*(?:editora|publisher)\s*:\s*([^\n;]{2,90})',
      'ano':r'(?:©|copyright|publicado em|published in|edição de|ano:)[^0-9\n]{0,12}((?:1[5-9]|20)\d\d)\b',
      'tradutor':r'(?:tradução(?: de)?|tradutor[a]?|translated by)\s*:?\s+([A-ZÀ-Ü][^;\n.]{2,65})',
      'edicao':r'\b(\d{1,2}\.?\s*[ªaº°]?\s*edição|(?:first|second|third) edition)\b'}.items():
        m=re.search(pattern,text,re.I)
        if m:vals[k]=m[1].strip()
    return vals

def init(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS cards(k TEXT PRIMARY KEY,site TEXT,book TEXT,author TEXT,lang TEXT,
       signature TEXT,digest TEXT,fields TEXT);
    CREATE TABLE IF NOT EXISTS parts(id TEXT PRIMARY KEY,k TEXT,role TEXT,notes INTEGER,digest TEXT);
    CREATE INDEX IF NOT EXISTS pbook ON parts(k);
    CREATE TABLE IF NOT EXISTS edits(k TEXT PRIMARY KEY,fields TEXT);
    """)

def refresh():
    os.umask(0o077)
    import sys
    sys.path.append(str(FILE.parent/'gestor'))
    from sources import publication
    with closing(sqlite3.connect(FILE,timeout=10)) as c:
        init(c)
        for item in live.revision():
            site=item[0]
            with live.sections(item) as db:
                groups=db.execute("""SELECT s.book,s.author,s.lang,count(*),max(f.id),s.original
                     FROM sections s JOIN fragmentos f ON f.secao=s.id
                     GROUP BY s.book,s.author,s.lang,s.original""").fetchall()
            seen=set()
            for book,author,lang,n,latest,original in groups:
                key=sha(json.dumps([site,book,author,lang,original]))[:32]
                seen.add(key)
                signature=f'{n}-{latest}'
                if c.execute('SELECT 1 FROM cards WHERE k=? AND signature=?',(key,signature)).fetchone():continue
                with live.sections(item) as db:
                    rows=db.execute("""SELECT s.id,s.title,s.body,s.seq,r.origem FROM sections s
                        JOIN secoes r ON r.id=s.id WHERE s.original=? AND s.author=? AND s.lang=? AND s.book=?
                        ORDER BY s.seq,s.id""",(original,author,lang,book)).fetchall()
                    if not rows:continue
                    cic_notes={}
                    if site=='vaticano' and original==live.catecismo.BOOK and live.has_cic(db):
                        cic_notes={sid:len(json.loads(data)['notes']) for sid,data in db.execute('SELECT secao,dados FROM cic')}
                    info=db.execute('SELECT isbn,editora,ano,tradutor,edicao FROM campos WHERE origem=?',(rows[0][-1],)).fetchone()
                fields=extract_fields('\n'.join(r[2][:3500] for r in rows[:6]))
                for file,(edition,writer,_) in EDITIONS.items():
                    if file.endswith('.epub') and (edition,writer)==(book,author) and (STORE/file).exists() and not info:
                        info=publication((STORE/file).read_bytes())
                if info:fields.update({k:v for k,v in zip(FIELDS,info) if v})
                fingerprints=[]
                h=hashlib.sha256()
                for sid,title,body,seq,origin in rows:
                    raw=' '.join(body.split()).encode()
                    h.update(raw+b' ')
                    notes=len(re.findall(r'(?m)^(?:\[\d{1,4}\]|\(\d{1,4}\)|\d{1,3}\.\s*Nota\b|\*{1,3} )',body))
                    fingerprints.append((sid,key,classify(title,body),cic_notes.get(sid,notes),hashlib.sha256(raw).hexdigest()))
                with c:
                    c.execute('REPLACE INTO cards VALUES(?,?,?,?,?,?,?,?)',(key,site,book,author,lang,signature,h.hexdigest(),json.dumps(fields)))
                    c.execute('DELETE FROM parts WHERE k=?',(key,))
                    c.executemany('REPLACE INTO parts VALUES(?,?,?,?,?)',fingerprints)
            with c:
                for (k,) in c.execute('SELECT k FROM cards WHERE site=?',(site,)).fetchall():
                    if k not in seen:
                        c.execute('DELETE FROM cards WHERE k=?',(k,))
                        c.execute('DELETE FROM parts WHERE k=?',(k,))

@lru_cache(maxsize=2)
def load(stamp):
    data={}
    with closing(live.open_ro(FILE)) as c:
        for r in c.execute('SELECT cards.*,edits.fields custom FROM cards LEFT JOIN edits USING(k)'):
            x=dict(r)
            x.update(json.loads(x.pop('fields')))
            x.update(json.loads(x.pop('custom') or '{}'))
            x['author']=canonical(x['author'])
            x['family']=x.get('grupo') or family(x['author'],x['book'])
            data[x['k']]=x
        parts={r[0]:tuple(r[1:]) for r in c.execute('SELECT * FROM parts') if r[1] in data}
    return data,parts

def records():
    return load(FILE.stat().st_mtime_ns) if FILE.exists() else ({},{})

def enrich(rows):
    cards,parts=records()
    seen={}
    result=[]
    for row in rows:
        part=parts.get(row.get('section'))
        if not part:
            result.append(row)
            continue
        key,role,notes,digest=part
        c=cards[key]
        identity=(c['digest'],digest)
        if identity in seen and seen[identity]!=key:continue
        seen[identity]=key
        result.append(dict(row,card=key,role=role,notes=notes,author=c['author'],
             bibliography=' · '.join(c[k] for k in FIELDS if c.get(k))))
    return result

if __name__=='__main__':refresh()
