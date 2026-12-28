"""Curated indexes. Follow only recognized links within each source."""
import json
import re
from urllib.parse import urlsplit,unquote,quote
from store import enqueue,catalog,section,now
from sources import link,doc,clean,paragraphs
from index_works import norm
import biblia

import catecismo

CIC=catecismo.BOOK
BASE='https://www.vatican.va/archive/cathechism_po/index_new/'
FEEDS={
 'biblia':(biblia.NAME,biblia.ROOT,'pt',30),
 'vaticano':('Vaticano',BASE+'prima-pagina-cic_po.html','pt',60),
 'portal':('Portal Conservador','https://portalconservador.com/biblioteca/','pt',30),
 'na':('New Advent','https://www.newadvent.org/fathers/','en',30),
}
ROLES=set(FEEDS)|{'cic','pontifice','padre','parte','autorportal','irbhtml'}
DELAY={'biblia':90*86400,'pontifice':86400,'cic':30*86400,'padre':14*86400,'parte':30*86400,
       'autorportal':7*86400,'irbhtml':30*86400}

def bootstrap(c):
    from contextlib import closing
    from store import shard
    for site,(name,url,lang,cap) in FEEDS.items():
        previous=c.execute('SELECT origem FROM bibliotecas WHERE id=?',(site,)).fetchone()
        if previous and previous[0]!=url:raise ValueError('Identificador ocupado '+site)
        with closing(shard(site)) as db,db:
            if site!='biblia':enqueue(db,url,site,lang=lang)
            db.execute("INSERT OR IGNORE INTO meta VALUES('fila','1')")
            if site=='vaticano':
                for pope,name_pope in [('leo-xiv','Leão XIV'),('francesco','Francisco'),('benedict-xvi','Bento XVI'),('john-paul-ii','João Paulo II')]:
                    for category in ['encyclicals','apost_exhortations','apost_letters']:
                        enqueue(db,f'https://www.vatican.va/content/{pope}/pt/{category}.index.html','pontifice',author=name_pope,lang='pt')
        with c:
            c.execute("INSERT OR IGNORE INTO bibliotecas(id,nome,tipo,origem,idioma,prefixo) VALUES(?,?,'integrada',?,?,'/')",(site,name,url,lang))
            c.execute('INSERT OR IGNORE INTO limites VALUES(?,?)',(site,cap))
    with closing(shard('biblia')) as db,db:
        for book,(_,total) in biblia.BOOKS.items():
            catalog(db,'biblia',biblia.url(book,1),book,biblia.EDITION,'pt',
                    note=(f'{total} capítulos' if total>1 else '1 capítulo'))
        # Include every book in the first pass, then proceed in chapter order.
        for n in range(1,max(x[1] for x in biblia.BOOKS.values())+1):
            for book,(_,total) in biblia.BOOKS.items():
                if n<=total:
                    enqueue(db,biblia.url(book,n),'biblia',book,biblia.EDITION,'pt',n)
    with closing(shard('irb')) as db,db:
        if not db.execute("SELECT 1 FROM meta WHERE chave='html-v1'").fetchone():
            db.execute("""UPDATE fila SET hash=NULL,etag=NULL,modificado=NULL,proxima=0
                WHERE papel='ficha' AND verificado>0 AND erro IS NULL AND titulo NOT IN
                (SELECT livro FROM secoes)""")
            db.execute("INSERT INTO meta VALUES('html-v1','1')")

def checked(lib,row,href):
    if not href:return None
    u=href.strip().replace(' ','%20')
    host=urlsplit(lib['origem']).netloc
    if u.startswith('http://'+host+'/'):u='https://'+u[7:]
    return link(lib,row['url'],u)

def catechism(db,row,tree):
    url=row['url']
    blocks=catecismo.parse(url,tree)
    replace(db,row)
    db.execute("""CREATE TABLE IF NOT EXISTS cic(
        secao TEXT PRIMARY KEY REFERENCES secoes(id) ON DELETE CASCADE,
        caminho TEXT NOT NULL, dados TEXT NOT NULL)""")
    for n,b in blocks.items():
        path=b.pop('path')
        label=path[-1] if path else CIC
        if label.lower().startswith('resumindo') and len(path)>1:
            label=path[-2]+' · Resumo'
        section(db,'vaticano',url,CIC,'Igreja Católica','pt','Parágrafo',n,
                f'CIC § {n} · {label}',b.pop('body'),url+b.pop('anchor'),f'CIC {n}')
        db.execute("""INSERT INTO cic SELECT id,?,? FROM secoes WHERE origem=? AND ordem=?
            ON CONFLICT(secao) DO UPDATE SET caminho=excluded.caminho,dados=excluded.dados
            WHERE caminho!=excluded.caminho OR dados!=excluded.dados""",
            (json.dumps(path,ensure_ascii=False),json.dumps(b,ensure_ascii=False),url,n))
    catalog(db,'vaticano',FEEDS['vaticano'][1],CIC,'Igreja Católica','pt')

def replace(db,row):
    from store import prepare
    prepare(db,row)

def fathers(db,lib,row,tree):
    root=tree.xpath('//div[@id="springfield2"]')
    if not root:raise ValueError('Texto patrístico ausente')
    root=root[0]
    url=row['url']
    prefix=urlsplit(url).path.split('/')[-1].split('.')[0]
    children={}
    if row['papel']=='padre':
        for a in root.xpath('./p//a[@href]'):
            u=checked(lib,row,a.get('href'))
            if u and re.fullmatch('/fathers/'+re.escape(prefix)+r'[0-9a-z]{1,5}\.htm',urlsplit(u).path):
                children[u]=clean(a.text_content())
    if children:
        for i,u in enumerate(children,1):
            enqueue(db,u,'parte',row['titulo'],row['autor'],'en',i)
        return
    title=clean(root.xpath('string(h1)')) or row['titulo']
    sections=[]
    label=title
    lines=[]
    for node in root.xpath('./h2|./h3|./p|./blockquote|./ul|./ol'):
        text=clean(node.text_content())
        if not text or text.startswith('Please help support'):continue
        if node.tag in ('h2','h3'):
            if lines:sections.append((label,lines))
            label=title+' · '+text
            lines=[]
        else:lines.append(text)
    if lines:sections.append((label,lines))
    if sum(len(t) for _,lines in sections for t in lines)<120:raise ValueError('Texto patrístico incompleto')
    replace(db,row)
    for i,(heading,lines) in enumerate(sections):
        section(db,'na',url,row['titulo'],row['autor'],'en','Capítulo',row['ordem']*10000+i,
                heading,'\n\n'.join(lines),url)

def irb_links(db,lib,row,tree):
    db.execute('CREATE TABLE IF NOT EXISTS indice_irb(ficha TEXT, link TEXT, ordem INTEGER, PRIMARY KEY(ficha,link))')
    urls=[]
    for a in tree.xpath('//*[contains(@class,"td-post-content")]//a[@href]'):
        url=checked(lib,row,a.get('href'))
        if not url or url==row['url'] or not clean(a.text_content()):continue
        if not re.fullmatch(r'/[\w%\-]+/?',urlsplit(url).path) or urlsplit(url).query:continue
        urls.append(url)
    if len(urls)>=2:
        db.executemany('INSERT OR REPLACE INTO indice_irb VALUES(?,?,?)',
                       [(row['url'],u,i) for i,u in enumerate(dict.fromkeys(urls),1)])

def irb_fallback(db,title,author):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='indice_irb'").fetchone():return False
    if db.execute('SELECT 1 FROM secoes WHERE livro=? AND tipo!="HTML"',(title,)).fetchone():return False
    links=db.execute('SELECT link,i.ordem FROM indice_irb i JOIN fila f ON i.ficha=f.url WHERE f.titulo=?',(title,)).fetchall()
    for u,i in links:enqueue(db,u,'irbhtml',title,author,'pt',i)
    return bool(links)

def handle(db,lib,row,raw):
    role=row['papel']
    site=lib['id']
    if role=='cic':
        # Several numbered paragraphs have no opening <p> in the original.
        raw=re.sub(rb'(?i)(<b>\s*\d{1,4}(?=[. <]))',rb'<p>\1',raw)
    tree=doc(raw)
    if role=='biblia':
        book,n=row['titulo'],row['ordem']
        url=biblia.url(book,n)
        if url!=row['url']:raise ValueError('Endereço bíblico divergente')
        gaps=[]
        body=biblia.parse(tree,book,n,gaps=gaps)
        suffix=' [lacunas: '+', '.join(map(str,gaps))+']' if gaps else ''
        old=db.execute('SELECT texto FROM secoes WHERE origem=?',(url,)).fetchone()
        if old and not set(re.findall(r'(?m)^([0-9]+)\. ',old[0])).issubset(re.findall(r'(?m)^([0-9]+)\. ',body)):
            raise ValueError('Versículos anteriores ausentes')
        if old and body.count('\n\n')<old[0].count('\n\n'):
            raise ValueError('Capítulo menor do que a versão existente')
        replace(db,row)
        return section(db,site,url,book,biblia.EDITION,'pt','Capítulo',n,
                       f'{book} {n}'+suffix,body,url,f'{book} {n}')
    def href(a):return checked(lib,row,a.get('href'))
    if role=='cic':return catechism(db,row,tree)
    if role in ('padre','parte'):return fathers(db,lib,row,tree)
    if role=='irbhtml':
        body=tree.xpath('//*[contains(@class,"td-post-content")]')
        if not body:raise ValueError('Capítulo HTML ausente')
        text=paragraphs(body[0])
        if len(text)<100:raise ValueError('Capítulo sem texto')
        replace(db,row)
        return section(db,'irb',row['url'],row['titulo'],row['autor'],'pt','HTML',row['ordem'],
                       clean(tree.xpath('string(//h1)')) or row['titulo'],text,row['url'])
    count=0
    if role=='vaticano':
        for a in tree.xpath('//a[@href]'):
            u=href(a)
            if u and u.startswith(BASE) and re.search(r'\d+-\d+_po.html$',u):
                seq=int(re.search(r'(\d+)-\d+_po',unquote(u))[1])
                enqueue(db,u,'cic',CIC,'Igreja Católica','pt',seq)
                count+=1
    elif role=='pontifice':
        prefix=row['url'].removesuffix('.index.html')+'/'
        for a in tree.xpath('//a[@href]'):
            u=href(a)
            if u and u.startswith(prefix) and re.fullmatch(r'\d{4}\.index\.html',u[len(prefix):]):
                enqueue(db,u,'pontifice',author=row['autor'],lang='pt')
                count+=1
        # Some yearly indexes contain only Latin editions.
        if tree.xpath('//div[@class="item"]//a[contains(@href,"/documents/")]'):count+=1
        for a in tree.xpath('//div[@class="item"]//a[@href]'):
            u=href(a)
            if u and '/pt/' in u and '/documents/' in u:
                title=clean(a.xpath('string(ancestor::div[@class="item"][1]/h2)'))
                if not title:continue
                catalog(db,site,u,title,row['autor'],'pt','article','Documento pontifício')
                count+=1
    elif role=='na':
        for a in tree.xpath('//div[@id="springfield2"]/p//a[@href]'):
            u=href(a)
            if not u or not re.fullmatch(r'/fathers/[0-9a-z]+\.htm',urlsplit(u).path):continue
            author=clean(a.xpath('string(ancestor::p[1]//strong[1])')) or 'Patrística'
            title=clean(a.text_content())
            if not title:continue
            enqueue(db,u,'padre',title,author,'en')
            catalog(db,site,u,title,author,'en')
            count+=1
    elif role in ('portal','autorportal'):
        for a in tree.xpath('//div[contains(concat(" ",@class," ")," entry ")]//a[@href]'):
            u=href(a)
            name=clean(a.text_content())
            if not u or not name:continue
            if role=='portal':
                if urlsplit(u).query or not re.fullmatch('/(?:biblioteca/)?[a-z0-9-]+/',urlsplit(u).path):continue
                enqueue(db,u,'autorportal',author=name,lang='pt')
            else:
                if not re.search(r'\.(epub|pdf)$',urlsplit(u).path,re.I):continue
                title=re.sub(r'\b(PDF|EPUB|DOWNLOAD)\b','',clean(a.getparent().text_content()),flags=re.I).strip(' –-')[:260]
                if not title or len(title)>=250:title=unquote(urlsplit(u).path.split('/')[-1]).rsplit('.',1)[0].replace('-',' ')
                lang='es' if re.search(r'\b(esp|espanhol)\b',title,re.I) else 'en' if re.search(r'\b(eng|english|the|of|on)\b',title,re.I) else 'pt'
                catalog(db,site,u,title,row['autor'],lang)
                from tomas import covered
                if not covered(db,row['autor'],title):
                    enqueue(db,u,'texto',title,row['autor'],lang)
                    # Keep a new edition independent of the unavailable original.
                    for previous in db.execute("""SELECT url,titulo FROM fila WHERE papel='texto'
                            AND autor=? AND idioma=? AND url!=? AND verificado=0
                            AND erro IN ('HTTP 404','HTTP 410','PDF incompleto')""",(row['autor'],lang,u)):
                        if norm(previous[1])==norm(title) and norm(title):
                            db.execute("INSERT OR REPLACE INTO alternativas VALUES(?,?)",(previous[0],u))
            count+=1
        if role=='autorportal':return
    if not count:raise ValueError('Nenhum link reconhecido em '+role)
