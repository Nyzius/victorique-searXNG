"""Registro central e uma transação de cada vez por documento."""
import hashlib
import os
import re
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from index_works import SOURCES, norm

HOME = ROOT / 'bibliotecas'
SITES = {
    'aq': ('https://aquinas.cc/', 'pt'),
    'fc': ('https://freecapitalists.org/search-index.json', 'en'),
    'irb': ('https://rothbardbrasil.com/biblioteca-2/', 'pt'),
    'imb': ('https://mises.org.br/livros/', 'pt'),
    'la': ('https://libertyarchive.net/', 'en'),
    'ih': ('https://institutohoppe.com/biblioteca/', 'pt'),
}
CENTRAL = """
CREATE TABLE IF NOT EXISTS bibliotecas(
 id TEXT PRIMARY KEY,nome TEXT NOT NULL COLLATE NOCASE UNIQUE,tipo TEXT NOT NULL,
 origem TEXT NOT NULL UNIQUE,idioma TEXT,prefixo TEXT,ativa INT DEFAULT 1,
 ultima INT,estado TEXT DEFAULT 'pendente');
CREATE TABLE IF NOT EXISTS limites(
 site TEXT PRIMARY KEY REFERENCES bibliotecas(id) ON DELETE CASCADE,
 tarefas INTEGER NOT NULL CHECK(tarefas BETWEEN 1 AND CASE WHEN site='fc' THEN 720 ELSE 500 END));
CREATE TABLE IF NOT EXISTS catalogo(
 site TEXT REFERENCES bibliotecas, url TEXT, titulo TEXT, autor TEXT,
 idioma TEXT, tipo TEXT, nota TEXT, termos TEXT, PRIMARY KEY(site,url));
CREATE INDEX IF NOT EXISTS nomes ON catalogo(termos);
CREATE TABLE IF NOT EXISTS obras(
 site TEXT REFERENCES bibliotecas, livro TEXT, autor TEXT, idioma TEXT, secoes INT,
 identidade TEXT, PRIMARY KEY(site,livro,autor,idioma));
CREATE INDEX IF NOT EXISTS obras_nome ON obras(identidade);
CREATE TABLE IF NOT EXISTS execucoes(
 id INTEGER PRIMARY KEY, site TEXT REFERENCES bibliotecas, inicio INT, fim INT,
 alterados INT DEFAULT 0, inalterados INT DEFAULT 0, falhas INT DEFAULT 0, detalhe TEXT);
"""
SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(chave TEXT PRIMARY KEY,valor TEXT);
CREATE TABLE IF NOT EXISTS fila(
 url TEXT PRIMARY KEY, papel TEXT NOT NULL, titulo TEXT, autor TEXT, idioma TEXT,
 ordem INT,etag TEXT, modificado TEXT, hash TEXT, verificado INT DEFAULT 0,
 proxima INT DEFAULT 0, tentativas INT DEFAULT 0, erro TEXT, versao TEXT);
CREATE TABLE IF NOT EXISTS alternativas(principal TEXT PRIMARY KEY,outra TEXT);
CREATE INDEX IF NOT EXISTS pendentes ON fila(proxima,papel,verificado);
CREATE INDEX IF NOT EXISTS materiais ON fila(hash);
CREATE TABLE IF NOT EXISTS secoes(
 id TEXT PRIMARY KEY, origem TEXT REFERENCES fila(url), livro TEXT, autor TEXT,
 idioma TEXT, tipo TEXT, ordem INT, titulo TEXT, texto TEXT, url TEXT,
 referencia TEXT, licenca TEXT);
CREATE INDEX IF NOT EXISTS por_origem ON secoes(origem);
CREATE INDEX IF NOT EXISTS por_obra ON secoes(livro,autor,ordem);
CREATE INDEX IF NOT EXISTS por_ref ON secoes(referencia);
CREATE TABLE IF NOT EXISTS fragmentos(
 id INTEGER PRIMARY KEY AUTOINCREMENT, secao TEXT NOT NULL REFERENCES secoes(id) ON DELETE CASCADE,
 inicio INT,tamanho INT NOT NULL,UNIQUE(secao,inicio));
CREATE VIEW IF NOT EXISTS trechos AS
 SELECT f.id,f.secao,f.inicio,s.titulo,substr(s.texto,f.inicio+1,f.tamanho) texto,
 s.livro||' '||s.autor metadados FROM fragmentos f JOIN secoes s ON s.id=f.secao;
CREATE VIRTUAL TABLE IF NOT EXISTS busca USING fts5(
 titulo,texto,metadados,content='trechos',content_rowid='id',tokenize='unicode61 remove_diacritics 2');
CREATE TRIGGER IF NOT EXISTS incluir INSTEAD OF INSERT ON trechos BEGIN
 INSERT INTO fragmentos(secao,inicio,tamanho) VALUES(new.secao,new.inicio,length(new.texto));
 INSERT INTO busca(rowid,titulo,texto,metadados)
 SELECT id,titulo,texto,metadados FROM trechos WHERE id=last_insert_rowid();
END;
CREATE TRIGGER IF NOT EXISTS excluir BEFORE DELETE ON secoes BEGIN
 INSERT INTO busca(busca,rowid,titulo,texto,metadados)
 SELECT 'delete',id,titulo,texto,metadados FROM trechos WHERE secao=old.id;
 DELETE FROM fragmentos WHERE secao=old.id;
END;
CREATE TABLE IF NOT EXISTS campos(origem TEXT PRIMARY KEY,isbn TEXT,editora TEXT,ano TEXT,tradutor TEXT,edicao TEXT);

"""

def now():
    return int(time.time())

def digest(data):
    return hashlib.sha256(data).hexdigest()

def open_db(path):
    conn = sqlite3.connect(path, timeout=15, uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys=ON')
    return conn

def registry():
    HOME.mkdir(parents=True, exist_ok=True, mode=0o700)
    c = open_db(HOME/'catalogo.sqlite3')
    c.executescript(CENTRAL)
    return c

def shard(site):
    if not re.fullmatch('[a-z][a-z0-9_-]{0,47}',site):
        raise ValueError('Identificador inválido')
    db = open_db(HOME/(site+'.sqlite3'))
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='trechos' AND type='table'").fetchone():
        db.close()
        raise ValueError('Migração de fragmentos necessária')
    # Keep atomic commits across shard and attached catalogue. Avoid early
    # exclusive locks while a large document is still being prepared.
    db.execute("PRAGMA cache_size=-65536")
    db.execute("PRAGMA cache_spill=16384")
    db.execute("PRAGMA busy_timeout=20000")
    db.executescript(SCHEMA)
    db.execute("CREATE TEMP TABLE pendentes(id TEXT PRIMARY KEY,origem TEXT)")
    db.execute('ATTACH ? AS central',(str(HOME/'catalogo.sqlite3'),))
    return db

def enqueue(db,url,role,title='',author='',lang='',order=0):
    db.execute('''INSERT OR IGNORE INTO fila(url,papel,titulo,autor,idioma,ordem)
                  VALUES(?,?,?,?,?,?)''',(url,role,title,author,lang,order))

def catalog(db,site,url,title,author,lang,kind='book',note=''):
    terms = norm(title+' '+author)
    db.execute('''INSERT INTO central.catalogo VALUES(?,?,?,?,?,?,?,?)
          ON CONFLICT(site,url) DO UPDATE SET titulo=excluded.titulo,autor=excluded.autor,
          idioma=excluded.idioma,tipo=excluded.tipo,nota=excluded.nota,termos=excluded.termos
          WHERE (titulo,autor,idioma,tipo,nota) IS NOT
          (excluded.titulo,excluded.autor,excluded.idioma,excluded.tipo,excluded.nota)''',
          (site,url,title,author,lang,kind,note,terms))

def prepare(db,row):
    db.execute("INSERT OR IGNORE INTO pendentes SELECT id,origem FROM secoes WHERE origem=?",(row['url'],))


def finish(db):
    db.execute("DELETE FROM secoes WHERE id IN (SELECT id FROM pendentes)")
    db.execute("DELETE FROM pendentes")


def section(db,site,origin,book,author,lang,kind,seq,title,body,url,ref='',license='',key=None):
    if not body.strip():return
    key = key or digest(f'{site}|{origin}|{seq}|{ref}'.encode())[:24]
    # Match imported identifiers as well as the native digest.
    previous=db.execute("SELECT * FROM secoes WHERE id=?",(key,)).fetchone()
    if not previous:
        previous=db.execute("""SELECT s.* FROM secoes s JOIN pendentes p ON p.id=s.id
          WHERE s.origem=? AND s.ordem=? AND s.referencia=? AND s.livro=? LIMIT 1""",
          (origin,seq,ref,book)).fetchone()
    if previous:
        key=previous['id']
        db.execute("DELETE FROM pendentes WHERE id=?",(key,))
    values=(key,origin,book,author,lang,kind,seq,title,body,url,ref,license)
    if previous and tuple(previous)==values:return
    if previous:db.execute("DELETE FROM secoes WHERE id=?",(key,))
    db.execute('INSERT INTO secoes VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',values)
    start = 0
    while start<len(body):
        end = min(start+1550,len(body))
        if end<len(body):
            end=max(start+1250,body.rfind(' ',start+1250,end))
        db.execute('INSERT INTO trechos(secao,inicio,titulo,texto,metadados) VALUES(?,?,?,?,?)',
                   (key,start,title,body[start:end],book+' '+author))
        if end==len(body):break
        start=end-130

def summarize(db,site):
    # Restrict writes to titles whose coverage changed.
    rows=db.execute("SELECT livro,autor,idioma,count(*) FROM secoes GROUP BY livro,autor,idioma").fetchall()
    db.execute("CREATE TEMP TABLE IF NOT EXISTS lista(livro,autor,idioma,PRIMARY KEY(livro,autor,idioma))")
    db.execute("DELETE FROM lista")
    for book,author,lang,n in rows:
        db.execute("INSERT INTO lista VALUES(?,?,?)",(book,author,lang))
        db.execute("""INSERT INTO central.obras VALUES(?,?,?,?,?,?)
               ON CONFLICT(site,livro,autor,idioma) DO UPDATE SET secoes=excluded.secoes
               WHERE secoes!=excluded.secoes""",(site,book,author,lang,n,norm(book+' '+author)))
    db.execute("DELETE FROM central.obras WHERE site=? AND (livro,autor,idioma) NOT IN (SELECT * FROM lista)",(site,))

def verify(db):
    if db.execute('PRAGMA main.quick_check').fetchone()[0]!='ok':
        raise ValueError('Falha de integridade SQLite')
    if db.execute('PRAGMA main.foreign_key_check').fetchone():
        raise ValueError('Referência sem documento')
    db.execute("INSERT INTO busca(busca,rank) VALUES('integrity-check',1)")

def migrate(c,original):
    """Keep the published index read-only. Each shard can resume independently."""
    for site,(root,lang) in SITES.items():
        with c:
            c.execute("""INSERT OR IGNORE INTO bibliotecas(id,nome,tipo,origem,idioma,prefixo)
                       VALUES(?,?,'integrada',?,?,'/')""",(site,SOURCES[site],root,lang))
        db=shard(site)
        try:
            if db.execute("SELECT 1 FROM meta WHERE chave='importado'").fetchone():continue
            db.execute('ATTACH ? AS legado',(original.resolve().as_uri()+'?mode=ro',))
            with db:
                db.execute('''INSERT INTO central.catalogo
                    SELECT site,url,title,author,lang,kind,note,terms FROM legado.catalog WHERE site=?''',(site,))
                db.execute('''INSERT OR IGNORE INTO fila(url,papel,titulo,autor,idioma,ordem,proxima)
                    SELECT url,'legado',book,author,lang,seq,0 FROM legado.sections WHERE site=?''',(site,))
                db.execute('''INSERT INTO secoes
                    SELECT id,url,book,author,lang,kind,seq,title,body,url,ref,license
                    FROM legado.sections WHERE site=?''',(site,))
                db.execute('''INSERT INTO trechos(secao,inicio,titulo,texto,metadados)
                    SELECT p.id,p.pos,p.title,p.body,p.metadata FROM legado.passages p
                    JOIN secoes s ON s.id=p.id''')
                db.execute("INSERT INTO busca(busca) VALUES('optimize')")
                verify(db)
                db.execute("INSERT INTO meta VALUES('importado',?)",(now(),))
                print(site,'importado',flush=True)
        finally:db.close()
