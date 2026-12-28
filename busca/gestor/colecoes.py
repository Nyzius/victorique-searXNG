"""Catálogo de obras com edições agrupadas e seleção persistente."""
import json
import re
from urllib.parse import quote
from contextlib import closing
from store import now, enqueue, catalog, section, shard
from sources import Network
from index_works import plain

BASE='https://aquinas.cc/'
def link(lang,ref):
    return BASE+('la/'+lang if lang!='la' else 'la/index')+'/~'+quote(ref,safe='')

def aquinas(net):
    data=json.loads(net.get(BASE+'api/init')[0])
    for group,items,*_ in data['navTreeRoot']:
        for wid,title,versions,_,_,ref in items:
            editions={}
            for did,name,_,lang,kind,*_ in versions:
                if kind=='text' and did>0 and re.fullmatch('[a-z]{2}',lang):
                    editions.setdefault(lang,[]).append([did,name])
            if not editions or not ref or not isinstance(wid,int):
                raise ValueError('Entrada inválida no catálogo')
            lang=next(l for l in ['pt','en','la',*editions] if l in editions)
            yield wid,ref,plain(title),plain(group),editions,lang,link(lang,ref)

CONNECTORS={'aq':aquinas}

def setup(db):
    db.execute("""CREATE TABLE IF NOT EXISTS publicacoes(
        wid INTEGER PRIMARY KEY, codigo TEXT UNIQUE, titulo TEXT, grupo TEXT,
        edicoes TEXT, preferida TEXT, url TEXT UNIQUE, visto INTEGER)""")

def meta(db,key):
    row=db.execute('SELECT valor FROM meta WHERE chave=?',(key,)).fetchone()
    return row[0] if row else ''

def schedule(db,language=None,work=None):
    added=matches=0
    for r in db.execute('SELECT * FROM publicacoes ORDER BY wid'):
        if work and work not in (str(r['wid']),r['codigo']):continue
        if language and language not in json.loads(r['edicoes']):continue
        matches+=1
        if db.execute("SELECT 1 FROM fila WHERE ordem=? AND papel IN ('volume','obra')",(r['wid'],)).fetchone():continue
        enqueue(db,r['url'],'obra',r['titulo'],'São Tomás de Aquino' if r['codigo']!='ST.Intro' else 'Aquinas Institute',
                language or r['preferida'],r['wid'])
        added+=1
    if not matches:raise ValueError('Nenhuma obra correspondente no catálogo')
    return added

def refresh(db,site,net,force=False):
    if site not in CONNECTORS:return
    setup(db)
    if not force and int(meta(db,'descoberta') or 0)>now()-86400:return
    try:items=list(CONNECTORS[site](net))
    except (KeyError,TypeError,IndexError,ValueError) as e:
        raise ValueError('Falha ao ler catálogo · '+str(e)[:100]) from e
    if not items or len(set(x[0] for x in items))!=len(items):raise ValueError('Catálogo vazio ou repetido')
    stamp=now()
    with db:
        for wid,code,title,group,versions,lang,url in items:
            db.execute("""INSERT INTO publicacoes VALUES(?,?,?,?,?,?,?,?)
                ON CONFLICT(wid) DO UPDATE SET titulo=excluded.titulo,grupo=excluded.grupo,
                edicoes=excluded.edicoes,preferida=excluded.preferida,visto=excluded.visto""",
                (wid,code,title,group,json.dumps(versions),lang,url,stamp))
            catalog(db,site,db.execute('SELECT url FROM publicacoes WHERE wid=?',(wid,)).fetchone()[0],
                    title,'Aquinas Institute' if code=='ST.Intro' else 'São Tomás de Aquino',lang,note=group+' · '+', '.join(versions))
        db.execute("INSERT OR REPLACE INTO meta VALUES('descoberta',?)",(stamp,))
        if meta(db,'todas'):schedule(db)
    print(site,'·',len(items),'entradas descobertas')

def command(c,args):
    site=args.id
    lib=c.execute('SELECT * FROM bibliotecas WHERE id=?',(site,)).fetchone()
    if not lib or site not in CONNECTORS:raise ValueError('Biblioteca sem conector de catálogo')
    with closing(shard(site)) as db:
        setup(db)
        if args.cmd=='descobrir' or (args.cmd=='importar' and not meta(db,'descoberta')):
            if not lib['ativa']:raise ValueError('Biblioteca pausada')
            with closing(Network(lib['origem'])) as net:refresh(db,site,net,True)
        if args.cmd=='importar':
            with db:
                n=schedule(db,args.idioma,args.obra)
                if args.todas:db.execute("INSERT OR REPLACE INTO meta VALUES('todas','1')")
            print(n,'novas entradas na fila · as já cadastradas foram preservadas')
        if args.cmd=='catalogo':
            if not meta(db,'descoberta'):raise ValueError('Execute acervo descobrir '+site)
            for r in db.execute("""SELECT p.*,f.idioma,f.erro,f.versao,f.papel FROM publicacoes p
                LEFT JOIN fila f ON f.ordem=p.wid AND f.papel IN ('volume','obra') ORDER BY p.grupo,p.wid"""):
                langs=json.loads(r['edicoes'])
                if args.idioma and args.idioma not in langs:continue
                state='pendente' if r['erro'] else 'indexada' if r['versao'] else 'na fila' if r['papel'] else 'disponível'
                print(r['wid'],r['codigo'],r['grupo'],r['titulo'],','.join(langs),state,r['idioma'] or '',sep=' · ')

def fetch(db,row,net):
    wid=row['ordem']
    pub=db.execute('SELECT * FROM publicacoes WHERE wid=?',(wid,)).fetchone()
    editions=json.loads(pub['edicoes'])
    lang=row['idioma']
    raw,_=net.get(BASE+'api/work/getStructure',payload={'wid':wid,'lang':lang})
    version,structure=json.loads(raw)
    if not version:raise ValueError('Estrutura indisponível')
    if str(version)==row['versao']:return None
    for candidate in dict.fromkeys([lang,'pt','en','la']):
        for did,_ in editions.get(candidate,[]):
            text,_=net.get(BASE+'api/data/getCells',payload={'did':str(did),'start':0,'len':-1})
            v,rows=json.loads(text)
            if v!=version or len(rows)!=len(structure[0]):raise ValueError('Edições divergentes')
            if not any(x and plain(x[1]) for x in rows[1:] or rows):continue
            return raw+text,dict(version=str(version),tree=json.loads(structure[1]),rows=rows,
                                 lang=candidate,ref=pub['codigo'])
    raise ValueError('Nenhuma edição com texto')

def write(db,row,h):
    rows=h['rows']
    starts={0:(h['ref'],row['titulo'])}
    def walk(node,path):
        name=plain(node.get('t',''))
        ref=node.get('r')
        if name:path=path+[name]
        if ref and (name or node.get('c')):
            i=node['i']
            if not 0<=i<len(rows):raise ValueError('Referência fora da obra')
            starts[i]=(ref,' · '.join(path) or ref)
        for child in node.get('c',[]):walk(child,path)
    walk(h['tree'],[])
    points=sorted(starts)+[len(rows)]
    for i,end in zip(points,points[1:]):
        ref,title=starts[i]
        body='\n\n'.join(filter(None,(plain(x[1]) for x in rows[i:end] if x)))
        code=ref.split('.')[-1]
        kind=next((label for pattern,label in [('Q','Questão'),('A','Artigo'),('C','Capítulo'),('L','Livro'),('Lect','Lição'),('D','Distinção')] if re.fullmatch(pattern+r'\d+',code)),'Seção')
        section(db,'aq',row['url'],row['titulo'],row['autor'],h['lang'],kind,i,title,body,link(h['lang'],ref),ref)
    db.execute('UPDATE fila SET idioma=? WHERE url=?',(h['lang'],row['url']))
