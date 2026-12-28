"""Local search across book sections, separate from external engine votes."""
from contextlib import closing
from functools import lru_cache
import re, sqlite3
from index_works import DB, SOURCES, norm
import live_works as live
import biblia
from live_works import options, read, revision

GLOSSARY=[
 'avareza avarento avarice covetousness avaritia ganancia','vicio vicios vice vices vitium',
 'pecado pecados sin peccatum','virtude virtudes virtue virtus','justica justice iustitia',
 'direito rights right ius','lei law lex','natural naturalis','livre free liberum',
 'arbitrio will arbitrium','propriedade property dominium proprietas','privada private',
 'autopropriedade selfownership','liberdade freedom liberty libertas','argumentativa argumentacao argumentation',
 'etica ethics ethical ethic','hoppeana hoppeano hoppean hoppe','praxeologia praxeology',
 'acao action actio','humana human','economia economics economy','calculo calculation',
 'economico economic','socialismo socialism','capitalismo capitalism','estado state',
 'agressao aggression','coercao coercion','preferencia preference','temporal time',
 'inflacao inflation','juros interest','moeda dinheiro money','democracia democracy',
 'escola school','austriaca austrian','deus god deus','existe exists','causa cause',
 'usura usury','prudencia prudence prudentia','caridade charity caritas','fe faith fides',
 'tomas thomas','aquino aquinas','suma summa','teologica theologiae','libertarianismo libertarianism']
ALIASES={k:tuple(dict.fromkeys(group.split())) for group in GLOSSARY for k in group.split()}
STOP=set('a o um uma as os e ou que se do dos da das no na nos nas de ao por para em com sobre como qual quais que segundo uma sao santo diz the a an of in to for and is or on about by livro livros obra obras'.split())
CAT={'aq','biblia','fc','irb','imb','la','ih','portal','na','vaticano'}
SOURCES={**SOURCES,'biblia':biblia.NAME,'vaticano':'Vaticano','portal':'Portal Conservador','na':'New Advent'}
ALIASES.update({'agostinho':('agostinho','augustine'),'confissoes':('confissoes','confessions')})
def terms(q):
    words=norm(q).split()
    return list(dict.fromkeys(x for x in words if x not in STOP))[:14]

def connect():
    con=sqlite3.connect('file:'+str(DB)+'?mode=ro',uri=True,timeout=1)
    con.row_factory=sqlite3.Row
    return con

@lru_cache(maxsize=2)
def _links(stamp):
    result={}
    with closing(connect()) as db:
        for r in db.execute("SELECT site,book,url FROM sections WHERE site IN ('fc','irb')"):
            url=r["url"].split("#")[0]
            if '/read/' in url:url=url.split('/read/')[0]+'/'
            result[url]=r['book']
    return result


ENTE={'o ente e a essencia','o ente e essencia','ente e a essencia','ente e essencia',
      'de ente a essencia','de ente e a essencia','de ente et essentia','on being and essence'}
THOMAS={'sao tomas de aquino','santo tomas de aquino','tomas de aquino','thomas aquinas','st thomas aquinas'}

def title_key(text):
    key=norm(text)
    return 'o ente e a essencia' if key in ENTE else key

def aquinas(row):
    return row.get('source')=='Aquinas.cc' or row.get('url','').startswith('https://aquinas.cc/')

def preference(row):
    if aquinas(row):return 0
    kind=row.get('kind','')
    path=row.get('url','').lower().split('#')[0].split('?')[0]
    if kind in ('HTML','Capítulo','Artigo','Parágrafo') or path.endswith(('.html','.htm')) or '/read/' in path:return 1
    if kind in ('EPUB','PDF') or path.endswith(('.pdf','.epub','.mobi')):return 3
    return 2

def prefer_editions(rows,q=''):
    # A downloaded chapter and an external chapter belong to the same edition.
    if rows and all(r.get('source')==biblia.NAME for r in rows):
        return list(rows)
    # Preserve relevance between unrelated works. Order competing editions in their own slots.
    out=list(rows)
    buckets={}
    for i,row in enumerate(rows):
        title=title_key(row.get('book') or row.get('title',''))
        if title:buckets.setdefault(title,[]).append(i)
    for slots in buckets.values():
        if len(slots)>1:
            for index,row in zip(slots,sorted((rows[j] for j in slots),key=preference)):
                out[index]=row
    positions=[i for i,r in enumerate(out) if aquinas(r) or norm(r.get('author','')) in THOMAS]
    for index,row in zip(positions,sorted((out[j] for j in positions),key=preference)):
        out[index]=row
    target=title_key(q)
    if norm(q) in THOMAS:
        out.sort(key=lambda r:not aquinas(r))
    elif target:
        out.sort(key=lambda r:title_key(r.get('book') or r.get('title',''))!=target and not (target=='o ente e a essencia' and aquinas(r) and '~DeEnte' in r.get('url','')))
    return out

def catalogue(q,source='',articles=False):
    keys=terms(title_key(q) if not articles else q)
    if not keys:return []
    titles={x['original']:x['book'] for x in options() if x['site']=='aq'} if not articles and source in ('','aq') else {}
    links=_links(DB.stat().st_mtime_ns) if DB.is_file() else {}
    groups=[set(ALIASES.get(k,[k])) for k in keys]
    ranked=[]
    with closing(live.open_ro(live.HOME/'catalogo.sqlite3')) as db:
        indexed={(r[0],norm(r[1])):r[1] for r in db.execute("SELECT site,livro FROM obras")}
        for r in db.execute("""SELECT site,url,titulo title,autor author,idioma lang,nota note,termos terms
                FROM catalogo WHERE tipo=? AND (site=? OR ?='')""",('article' if articles else 'book',source,source)):
            if r['site'] not in CAT:continue
            title=titles.get(r['title'],r['title']) if r['site']=='aq' else r['title']
            words=set(r['terms'].split())|set(norm(title).split())
            if norm(r['author']) in THOMAS:words.update('sao santo tomas aquino thomas aquinas'.split())
            if not all(group & words for group in groups):continue
            if articles:title=re.split(r'Number \d+, (?:\d+\. )?',title)[-1].strip('“”')
            source_name=SOURCES[r['site']]
            # A translated title is used for matching only, never presented as an edition.
            row=dict(title=title,url=r['url'],author=r['author'],source=source_name,
                 language=r['lang'],engine=source_name,engines=[source_name],meta=r['note'],
                 snippet=r['title'] if articles else r['author'],access='Acervo digital',cover='',catalog_match=True)
            if not articles:
                linked=indexed.get((r['site'],norm(title))) or links.get(r['url'])
                if r['site']=='irb' and r['url'].endswith('/a-anatomia-do-estado-2/'):linked='A Anatomia do Estado'
                if r['site']=='aq':
                    linked=title
                    row.update(kind='HTML',library='aq')
                if linked:row['indexed']=linked
            ranked.append((len(words.intersection(keys))+int(r['site']=='fc'),row))
    ordered=[r for _,r in sorted(ranked,key=lambda x:-x[0])]
    return (ordered if articles else prefer_editions(ordered,q))[:90]

def reference(q):
    s=norm(q)
    part=re.search(r'\b(ii ii|i ii|iii sup|iiisup|iii|i) (?=(?:questao|q) ?\d)',s)
    question=re.search(r'\b(?:questao|q) ?(\d+)\b',s)
    article=re.search(r'\b(?:artigo|art|a) ?(\d+)\b',s) if question else re.search(r'\b(?:artigo|art) ?(\d+)\b',s)
    if not question and not article:return '',q
    pat='ST.'+(part[1].replace(' ','-').upper().replace('III-SUP','IIISup') if part else '*')+'.Q'
    pat+=question[1] if question else '[0-9]*'
    if article:pat+='.A'+article[1]
    for m in (part,question,article):
        if m:s=s.replace(m[0],' ',1)
    return pat,' '.join(w for w in s.split() if w not in ('st','suma','teologica','summa','theologiae'))

def search(q,language,site='',author='',book='',lang=''):
    libraries=revision()
    names={item[0]:item[1] for item in libraries}
    if (site in ('','biblia') and 'biblia' in names and lang in ('','pt')
            and author in ('',biblia.EDITION) and (not book or book in biblia.BOOKS)):
        ref=biblia.reference(q,book)
        key=norm(q)
        if not ref and (site=='biblia' or book or len(key)>2):
            title=next((b for b in biblia.BOOKS if norm(b)==key),None)
            if not title and key in ('mateus','marcos','lucas','joao','jo','salmo'):
                title='Jó' if q.casefold()=='jó' else biblia.ALIASES.get(key)
            if title and (not book or title==book):ref=(title,None,None)
        if not ref and (key in ('biblia','biblia ave maria') or
                        (key=='ave maria' and site=='biblia') or
                        (q=='*' and (site=='biblia' or book or author))):
            ref=(book,None,None)
        if ref:
            with live.sections(next(item for item in libraries if item[0]=='biblia')) as db:
                return biblia.browse(db,*ref)
    pat,rest=reference(q)
    number=re.fullmatch(r'(?:cic|catecismo|parágrafo)?\s*§?\s*(\d{1,4})',q.strip(),re.I)
    if number and (site=='vaticano' or (not site and not q.strip().isdecimal())):
        site='vaticano'
        pat=rest=''
    else:number=None
    direct=re.fullmatch(r'[A-Za-z0-9-]+(?:[.][A-Za-z0-9-]+)+',q.strip())
    if direct and site in ('','aq'):
        with_ref=next((item for item in libraries if item[0]=='aq'),None)
        if with_ref:
            with live.sections(with_ref) as db:
                if db.execute('SELECT 1 FROM sections WHERE ref=? COLLATE NOCASE',(direct[0],)).fetchone():
                    pat=rest=''
                    site='aq'
                else:direct=None
        else:direct=None
    else:direct=None
    keys=terms(rest)
    exact=title_key(rest)
    selected=[o for o in options() if exact in (norm(o['book']),norm(o['original'])) and (not site or o['site']==site) and (not lang or lang==o['lang'])]
    if not selected and exact in ('acao humana','human action','anatomia do estado','a anatomia do estado','anatomy of the state'):
        alt='human action' if exact=='acao humana' else 'acao humana' if exact=='human action' else 'a anatomia do estado' if exact=='anatomy of the state' else 'anatomy of the state'
        selected=[o for o in options() if norm(o['book'])==alt and (not site or o['site']==site) and (not lang or lang==o['lang'])]
    if not pat and not book and len(selected)>1 and any(o['site']=='aq' for o in selected):
        selected=[o for o in selected if o['site']=='aq']
    if not pat and not book and len(selected)==1:
        book=selected[0]['book']
        if selected[0]['site']=='aq':site='aq'
        keys=[]
    elif not pat and exact in THOMAS|{'suma teologica','summa theologiae'} and site in ('','aq'):
        site='aq'
        keys=[]
    elif not pat and not author and keys:
        authors={o['author'] for o in options() if exact==norm(o['author']) or (norm(o['author']) and exact==norm(o['author']).split()[-1])}
        if len(authors)==1:
            author=next(iter(authors))
            keys=[]
    chapter=re.search(r'\b(?:capitulo|chapter|cap) (\d{1,2}|[ivxl]+)\b',exact)
    if chapter and not pat:
        keys=terms(exact.replace(chapter[0],''))
    expanded=[ALIASES.get(k,(k,)) for k in keys]
    if not keys and not pat and not (book or author or site or lang or chapter):return []
    conditions=[];params=[]
    if number:
        conditions.append('s.seq=?');params.append(int(number[1]))
    if direct:
        conditions.append('s.ref=? COLLATE NOCASE');params.append(direct[0])
    if exact in ('suma teologica','summa theologiae') and site=='aq':
        conditions.append("s.ref LIKE 'ST.%'")
    if book=='Suma Teológica':
        conditions.append("s.site='aq' AND s.original LIKE 'Suma Teológica · %'")
        book=''
    for field,value in [('site',site),('author',author),('book',book),('lang',lang)]:
        if value:
            conditions.append('s.'+field+'=?');params.append(value)
    if chapter and not pat:
        def roman(n):
            result=''
            for val,symbol in ((50,'l'),(40,'xl'),(10,'x'),(9,'ix'),(5,'v'),(4,'iv'),(1,'i')):
                result+=symbol*(n//val)
                n%=val
            return result
        number=next((n for n in range(1,100) if chapter[1] in (str(n),roman(n))),0)
        if not number:return []
        conditions.append("(s.title LIKE ? OR s.title LIKE ? OR s.title LIKE ? OR s.title LIKE ? OR s.title LIKE ? OR s.ref LIKE ?)")
        params.extend([f"Capítulo {number} %",f"Capítulo {roman(number).upper()} %",f"Chapter {number}:%",f"Chapter {roman(number)}.%",f"{number}. %",f"%.C{number}"])
    if pat:
        conditions.append('s.ref GLOB ?');params.append(pat)
        if '.A' not in pat:conditions.append("s.kind='Questão'")
    where=' AND '.join(conditions) or '1'
    marks=list(dict.fromkeys(t for group in expanded for t in group))
    columns='s.id,s.site,s.book,s.author,s.lang,s.kind,s.seq,s.title,s.ref,s.url'
    groups=['('+' OR '.join('"'+x+'"' for x in variants)+')' for variants in expanded]
    if 'autopropriedade' in keys:groups[keys.index('autopropriedade')]='(autopropriedade OR "self ownership" OR "propriedade de si")'
    def collect():
        return [hit for item in libraries if (not site or site==item[0]) and (not pat or item[0]=='aq')
                for hit in live.matches(item,columns,where,params,groups)]
    hits=collect()
    if not hits and 'vicio' in keys and len(keys)>1:
        groups.pop(keys.index('vicio'))
        hits=collect()
    best={}
    for r in hits:
        title=norm(r['title'])
        if title in ('references','index of names','copyright page','table of contents'):continue
        headings=set(title.split())
        body=r['body']
        score=-r['score']*.55+sum(6 for g in expanded if headings.intersection(g))
        if r['lang']==language[:2]:score+=6
        if rest and ' '.join(keys) in title and len(keys)>1:score+=7
        # Favor texts by the named author over commentary in the enlarged collection.
        named=set(keys).intersection({'hoppe','hoppeana','hoppeano','rothbard','mises'})
        if any(set(ALIASES.get(k,(k,))).intersection(norm(r['author']).split()) for k in named):
            score+=28+sum(4 for g in expanded if headings.intersection(g))
            if r['lang']==language[:2]:score+=4
        if not keys:score=0
        if keys and set(keys).issubset(set(norm(r['author']).split())):score+=20
        if 'vicio' in keys and len(keys)>1:
            score+=17*sum(1 for k,g in zip(keys,expanded) if k!='vicio' and headings.intersection(g))
        if keys and r['kind']=='Artigo'  and 'Resposta de Tomás' in body:score+=5
        if keys and set(keys).issubset(headings):score+=4
        if keys and r['kind']=='Questão':score+=3
        if any(t in title for t in ['indice remissivo','index of ','bibliograf','references','footnotes']):score-=18
        if r['id'] in best and score<=best[r['id']][0]:continue
        words=list(re.finditer(r'\w+',body))
        positions=[m.start() for m in words if norm(m[0]) in marks]
        pos=positions[0] if positions else 0
        if keys and r['site']=='aq' and 'Resposta de Tomás' in body:
            pos=body.index('Resposta de Tomás')
        start=pos if r['site']=='aq' and 'Resposta de Tomás' in body else max(0,pos-80)
        snippet=('… ' if r['pos'] or start else '')+body[start:start+390].strip()+(' …' if len(body)>start+390 else '')
        name=names[r['site']]
        best[r['id']]=(score,dict(section=r['id'],title=r['title'],book=r['book'],author=r['author'],
                     language=r['lang'],url=r['url'],ref=r['ref'],source=name,engine=name,engines=[name],
                     kind=r['kind'],snippet=snippet,marks=marks,offset=r['pos']+pos))
    ranked=prefer_editions([r for _,r in sorted(best.values(),key=lambda x:-x[0])],q)[:54]
    # Show the answer with the article heading instead of quoting an objection out of context.
    aq=next((item for item in libraries if item[0]=='aq'),None)
    if not aq:return ranked
    with live.sections(aq) as db:
        for r in ranked:
            if r['source']!=names['aq']:continue
            if r['kind']!='Artigo' or (not marks and not pat and not direct) or any(k in keys for k in ('objecao','objecoes')):continue
            record=db.execute("SELECT body FROM sections WHERE id=?",(r['section'],)).fetchone()
            if not record:continue
            body=record[0]
            start=body.find('Resposta de Tomás')
            if start<0:continue
            answer=body[start:].split('Resposta à objeção')[0]
            if set(marks).intersection(norm(answer+' '+r['title']).split()) or not keys:
                r.update(snippet=answer[:390].strip()+(' …' if len(answer)>390 else ''),offset=start)
    return ranked


def vatican_articles(q,language):
    docs=catalogue(q,'vaticano',True)
    text=re.sub(r'(?i)\b(?:catecismo|cic|vaticano)\b','',q).strip()
    if not text and not docs:text='*'
    hits=search(text,language,'vaticano') if text else []
    return (docs+hits)[:54]
