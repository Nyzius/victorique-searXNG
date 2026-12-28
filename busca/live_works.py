"""Read the indexer's committed data directly. No second copy of the texts."""
from contextlib import closing, contextmanager
from functools import lru_cache
from pathlib import Path
from collections import Counter
import re
import sqlite3
import biblia
import catecismo
import json

HOME = Path(__file__).resolve().parent / 'bibliotecas'

def open_ro(path):
    db = sqlite3.connect(path.as_uri()+'?mode=ro', uri=True, timeout=8)
    db.row_factory = sqlite3.Row
    return db

def revision():
    result = []
    with closing(open_ro(HOME/'catalogo.sqlite3')) as db:
        libraries = db.execute('SELECT id,nome FROM bibliotecas ORDER BY id').fetchall()
    for site, name in libraries:
        if not re.fullmatch('[a-z][a-z0-9-]{0,47}',site):
            continue
        path = HOME/(site+'.sqlite3')
        if not path.is_file() or path.is_symlink():
            continue
        def stamp(p):
            try:
                st=p.stat()
                return st.st_ino,st.st_mtime_ns,st.st_size
            except FileNotFoundError:
                return ()
        result.append((site,name,path,stamp(path),stamp(Path(str(path)+'-wal'))))
    return tuple(result)

@lru_cache(maxsize=4)
def aquinas_titles(item):
    # The original language catalogue uses "On the Soul" for two distinct works.
    with closing(open_ro(item[2])) as db:
        entries = db.execute("""SELECT origem,livro,referencia,substr(texto,1,300)
            FROM secoes WHERE idioma='pt' AND ordem=0 AND origem NOT LIKE '%/~ST.%'""")
        titles = {}
        for origin,original,ref,body in entries:
            title=body.split('\n',1)[0].strip(' <>')
            if not title or len(title)>220:
                title=original
            titles[origin]=(title,ref)
    counts=Counter(title for title,_ in titles.values())
    return {url:title if counts[title]==1 else f'{title} ({ref})' for url,(title,ref) in titles.items()}

@contextmanager
def sections(item):
    site,name,path,*_=item
    with closing(open_ro(path)) as db:
        titles=aquinas_titles(item) if site=='aq' else {}
        db.create_function('edition_title',2,titles.get,deterministic=True)
        db.create_function('library_id',0,lambda:site,deterministic=True)
        db.execute("""CREATE TEMP VIEW sections AS SELECT id, library_id() site,
            edition_title(origem,livro) book, livro original, autor author, idioma lang,
            CASE WHEN origem LIKE 'urn:victorique:%' AND tipo IN ('PDF','EPUB')
                 THEN tipo || ' indexado' ELSE tipo END kind, ordem seq, titulo title, texto body, referencia ref, licenca license,
            CASE WHEN url LIKE 'https://%' THEN url ELSE '' END url
            FROM main.secoes""")
        db.execute('BEGIN')
        yield db

@lru_cache(maxsize=32)
def listings(item):
    with sections(item) as db:
        rows=db.execute("""SELECT site,author,book,original,lang,count(*) n,min(seq) first_seq,id first FROM sections
                           GROUP BY site,author,book,original,lang ORDER BY book""")
        entries=[dict(r,source=item[1]) for r in rows]
        if item[0]=='biblia':
            counts={row['book']:row for row in entries}
            return [dict(site='biblia',source=item[1],author=biblia.EDITION,book=book,
                         original=book,lang='pt',n=counts.get(book,{}).get('n',0),first=counts.get(book,{}).get('first'),chapters=total)
                    for book,(_,total) in biblia.BOOKS.items()]
        return entries

def options():
    return [r for item in revision() for r in listings(item)]

def matches(item,columns,where,params,groups):
    with sections(item) as db:
        if groups:
            sql=f"""SELECT {columns},p.inicio pos,p.texto body,bm25(busca,8,1,2) score
                FROM busca JOIN trechos p ON p.id=busca.rowid JOIN sections s ON s.id=p.secao
                WHERE busca MATCH ? AND {where} ORDER BY score LIMIT 320"""
            return db.execute(sql,(' AND '.join(groups),*params)).fetchall()
        return db.execute(f"""SELECT {columns},0 pos,substr(s.body,1,1500) body,0 score
                FROM sections s WHERE {where} ORDER BY s.book,s.seq LIMIT 120""",params).fetchall()

SUMMA=tuple('Suma Teológica · '+part for part in ('Pr','I','I-II','II-II','III','IIISup'))


def has_cic(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='cic'").fetchone() is not None


def read(key):
    for item in revision():
        with sections(item) as db:
            row=db.execute('SELECT * FROM sections WHERE id=?',(key,)).fetchone()
            if not row:continue
            result=dict(row,source=item[1])
            if item[0]=='vaticano' and row['original']==catecismo.BOOK and has_cic(db):
                meta=db.execute('SELECT caminho,dados FROM cic WHERE secao=?',(key,)).fetchone()
                if meta:
                    result['cic']=dict(json.loads(meta[1]),path=json.loads(meta[0]))
            for tag,op,order in [('prev','<','DESC'),('next','>','ASC')]:
                neighbor=db.execute(f"""SELECT id FROM sections
                    WHERE original=? AND book=? AND author=? AND lang=? AND seq{op}?
                    ORDER BY seq {order} LIMIT 1""",
                    (row['original'],row['book'],row['author'],row['lang'],row['seq'])).fetchone()
                if not neighbor and item[0]=='aq' and row['original'] in SUMMA:
                    index=SUMMA.index(row['original'])+(-1 if tag=='prev' else 1)
                    if 0<=index<len(SUMMA):
                        neighbor=db.execute(f"""SELECT id FROM sections WHERE original=?
                            AND author=? AND lang=? ORDER BY seq {order} LIMIT 1""",
                            (SUMMA[index],row['author'],row['lang'])).fetchone()
                result[tag]=neighbor[0] if neighbor else None
            return result
