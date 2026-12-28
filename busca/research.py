"""Recuperação lexical e vetorial de trechos, com filtros antes da classificação."""
import asyncio, sqlite3, re, json, time
from collections import OrderedDict,Counter
from contextlib import closing
from pathlib import Path
from typing import Literal
import numpy as np
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel,Field
import bibliography as bib
import vector_index as vec
from app.core import scholar, gpu_priority
import suarez_index
import live_works as live
import works,semantic,archive_backup
import work_translation as wt
from app.core import study_policy as policy
from index_works import norm
router=APIRouter()
cache=OrderedDict()
class Filters(BaseModel):
    translate:bool=True
    view:Literal["books","global"]="global"
    sites:list[str]=Field(default_factory=list,max_length=50)
    phrase:str=Field('',max_length=180)
    exclude:str=Field('',max_length=160)
    title:str=Field('',max_length=120)
    metadata:str=Field('',max_length=120)
    role:Literal['','texto','notas','indice','sumario']=''
    mode:Literal['all','any','exact']='all'
    family:str=Field('',max_length=600)

_query_locks=[asyncio.Lock() for _ in range(16)]

async def embeddings(queries):
    # Parallel author filters share the same query. Recheck the cache under the lock.
    async with _query_locks[hash(tuple(queries))%len(_query_locks)]:
        return await _cached_embeddings(queries)

async def _cached_embeddings(queries):
    # Run both Nomic prompts in one local process, reusing individual vectors.
    unique=list(dict.fromkeys(queries))
    vectors={q:cache[q] for q in unique if q in cache}
    for q in vectors:cache.move_to_end(q)
    missing=[q for q in unique if q not in vectors]
    if missing:
        raw=await semantic.embed(['search_query: '+q for q in missing])
        for q,values in zip(missing,raw,strict=True):
            v=np.asarray(values,dtype=np.float32)
            if v.shape!=(768,) or not np.isfinite(v).all() or not np.any(v):
                raise ValueError('Nomic')
            vectors[q]=cache[q]=v/np.linalg.norm(v)
            if len(cache)>96:cache.popitem(last=False)
    return np.stack([vectors[q] for q in unique])

async def embedding(q):
    return (await embeddings([q]))[0]


def merge_languages(original,translated,language):
    # Keep the best rank of a section, never count a translation as a second vote.
    if not translated:return original
    scores={}
    rows={}
    for variant,ranking in enumerate((original,translated)):
        for position,r in enumerate(ranking):
            k=r['section']
            preference=2 if language=='pt-BR' and r.get('language')=='pt' else 0
            score=position+variant*.5-preference
            if k not in scores or score<scores[k]:
                scores[k]=score
                rows[k]=r
    return [rows[k] for k in sorted(scores,key=scores.get)[:54]]


def options():
    cards,_=bib.records()
    assigned={(c['site'],c['book'],c['lang']):c for c in cards.values()}
    out=[];seen=set()
    for x in works.options():
        card=assigned.get((x['site'],x['book'],x['lang']),{})
        row=dict(x,author=card.get('author',bib.canonical(x['author'])))
        key=(row['site'],row['lang'],card.get('digest') or (row['author'],row['book']))
        if key not in seen:out.append(row);seen.add(key)
    return out


def details(row):
    hit=bib.enrich([dict(row,section=row['id'])])[0]
    if hit.get('kind')=='PDF':
        item=next((i for i in live.revision() if i[0]==hit.get('site')),None)
        if item:hit.update(scholar.navigation(item[2],row['id']))
    return hit


def allowed_sections(f):
    if not (f.role or f.metadata or f.family):return None
    cards,parts=bib.records()
    keys={key for key,c in cards.items() if
          (not f.family or f.family==c['family']) and
          (not f.metadata or norm(f.metadata) in norm(' '.join([c['book'],c['author'],*(c.get(k,'') for k in bib.FIELDS)])))}
    return {sid for sid,(k,role,n,_) in parts.items() if k in keys and
            (not f.role or role==f.role or (f.role=='notas' and n))}

def rrf(left,right):
    scores=Counter()
    rows={}
    for ranking in (left,right):
        for pos,row in enumerate(ranking,1):
            key=row['section']
            scores[key]+=1/(60+pos)
            rows.setdefault(key,row)
    return [rows[k] for k,_ in scores.most_common(54)]

def ranked_vectors(db,qv,where,args):
    cursor=db.execute('''SELECT f.id,v.vec FROM emb.vectors v JOIN fragmentos f ON f.id=v.id AND f.secao=v.section
                       JOIN sections s ON s.id=f.secao WHERE '''+where,args)
    best=[]
    while batch:=cursor.fetchmany(2048):
        m=np.frombuffer(b''.join(x[1] for x in batch),dtype=np.int8).reshape(len(batch),768).astype('f')
        # Both languages share a single scan of the filtered document vectors.
        scores=np.einsum('ij,kj->ik',m,np.atleast_2d(qv)).max(axis=1)
        scores/=np.maximum(np.linalg.norm(m,axis=1),1)
        best.extend((float(scores[i]),batch[i][0]) for i in np.argsort(-scores)[:128])
    return sorted(best,reverse=True)[:128]

def collect(q,language,site,author,book,lang,f,qv,english=""):
    items=[i for i in live.revision() if (not site or site==i[0]) and (not f.sites or i[0] in f.sites)]
    if not book and f.mode=='all' and not f.family and not f.phrase and norm(q) in works.THOMAS and any(i[0]=='aq' for i in items) and not author and not lang:
        items=[i for i in items if i[0]=='aq']
        site,q,qv='aq','*',None
    if not book and f.mode=='all' and not f.family and not f.phrase and q!='*':
        targets=[o for o in works.options() if o['site'] in {i[0] for i in items}
                 and works.title_key(q) in (works.title_key(o['book']),works.title_key(o['original']))
                 and (not lang or lang==o['lang']) and (not author or bib.canonical(o['author'])==bib.canonical(author))]
        primary=next((o for o in targets if o['site']=='aq'),None)
        if primary or (targets and norm(q) in works.ENTE):
            target=primary or targets[0]
            site,book=target['site'],target['book']
            items=[i for i in items if i[0]==site]
            q,qv='*',None
    keys=scholar.concepts(q) if f.translate and f.mode=="all" and not f.phrase and not re.search('["“”]',q) else ()
    scope=scholar.author_scope(q) if keys and not author else []
    allowed=allowed_sections(f)
    simple=not any([f.phrase,f.exclude,f.title,f.role,f.metadata,f.family,f.sites,f.mode!='all'])
    phrases=[norm(phrase) for phrase in (f.phrase,q if f.mode=='exact' else '') if norm(phrase)]
    words=works.terms(q)[:16] or norm(q).split()[:16]
    if simple and (not author or (book and site=='aq')):
        lex=works.search(q,language,site,author,book,lang)
        if qv is not None and (re.fullmatch(r'[\w-]+(?:\.[\w-]+)+',q) or any(x.get('external_bible') for x in lex)):
            return lex,False
    else:lex=None
    translated=wt.terms(english) if q!='*' else []
    variants=policy.translations(q) if f.translate and not f.phrase and f.mode!="exact" and q!="*" and not re.search('["“”]',q) else {}
    if not variants and not keys and f.translate and f.mode=="all" and not f.phrase and not re.search('["“”]',q):
        variants=scholar.dictionary_terms(q)
    if lex is not None and (any(r.get('external_bible') for r in lex) or (qv is None and not translated and not variants and not keys)):
        return lex,False
    english_hits=[]
    marks=list(dict.fromkeys(words+[v for w in translated for v in wt.variants(w)]+[v for t in variants.values() for v in t.split()]))
    technical=[]
    textual=[];semantic_hits=[];available=False
    if author:
        cards,parts=bib.records()
        canonical=bib.canonical(author)
        matching={k for k,c in cards.items() if c["author"]==canonical}
        sites={cards[k]["site"] for k in matching}
        items=[item for item in items if item[0] in sites or any(bib.canonical(r["author"])==canonical for r in live.listings(item))]
        def assigned(sid,name):
            part=parts.get(sid)
            return int(part[0] in matching if part else bib.canonical(name)==canonical)
    for item in items:
        with live.sections(item) as db:
            db.create_function('normal',1,norm,deterministic=True)
            db.create_function('canonical',1,bib.canonical,deterministic=True)
            if author:
                db.create_function('assigned',2,assigned,deterministic=True)
            filters=['1'];args=[]
            if book=='Suma Teológica':
                filters.append("s.site='aq' AND s.original LIKE 'Suma Teológica · %'")
            for field,value in [('s.book','' if book=='Suma Teológica' else book),('s.lang',lang)]:
                if value:
                    filters.append(field+'=?');args.append(value)
            if author:filters.append('assigned(s.id,s.author)')
            if allowed is not None:
                db.execute('CREATE TEMP TABLE selected(id TEXT PRIMARY KEY)')
                db.executemany('INSERT INTO selected VALUES(?)',((sid,) for sid in allowed))
                filters.append('s.id IN selected')
            if f.title:
                filters.append("instr(normal(s.title),?)>0");args.append(norm(f.title))
            if phrases or f.exclude:
                tests=['texto : "'+phrase+'"' for phrase in phrases]
                for test in tests:
                    filters.append('f.id IN (SELECT rowid FROM busca WHERE busca MATCH ?)')
                    args.append(test)
                if norm(f.exclude):
                    filters.append('f.id NOT IN (SELECT rowid FROM busca WHERE busca MATCH ?)')
                    args.append(' OR '.join('"'+w+'"' for w in norm(f.exclude).split()))
            where=' AND '.join(filters)
            cols='s.id,s.title,s.book,s.author,s.kind,s.lang,s.url,s.ref,f.inicio,substr(s.body,f.inicio+1,f.tamanho) snippet'
            joins='fragmentos f JOIN sections s ON s.id=f.secao'
            def result(r):
                body=r['snippet']
                match=next((p.start() for p in re.finditer(r'\w+',body) if norm(p[0]) in marks),0)
                if keys:
                    pos=scholar.locate(body,keys)
                    if pos is not None:match=pos
                pos=max(0,match-100)
                return dict(site=item[0],section=r['id'],title=r['title'],book=r['book'],author=bib.canonical(r['author']),
                    language=r['lang'],url=r['url'],ref=r['ref'],source=item[1],engine=item[1],engines=[item[1]],
                    kind=r['kind'],snippet=body[pos:pos+430],marks=marks,offset=r['inicio']+match)
            if keys:
                sql=f"""SELECT {cols},bm25(busca,8,1,2) rankscore FROM busca
                  JOIN fragmentos f ON busca.rowid=f.id JOIN sections s ON s.id=f.secao
                  WHERE busca MATCH ? AND {where} ORDER BY rankscore LIMIT 90"""
                for r in db.execute(sql,[scholar.fts(keys),*args]):
                    hit=result(r)
                    if scope and hit['author'] not in scope:continue
                    technical.append((r['rankscore'],hit))
            if lex is None:
                if words:
                    expr=(' OR ' if f.mode=='any' else ' AND ').join('"'+w+'"' for w in words)
                    sql=f"""SELECT {cols},bm25(busca,8,1,2) rankscore FROM busca
                      JOIN fragmentos f ON busca.rowid=f.id JOIN sections s ON s.id=f.secao
                      WHERE busca MATCH ? AND {where} ORDER BY rankscore LIMIT 180"""
                    params=[expr,*args]
                else:
                    first='' if phrases or f.exclude else 'AND f.inicio=0'
                    sql=f'SELECT {cols},0 rankscore FROM {joins} WHERE {where} {first} ORDER BY s.book,s.seq LIMIT 120'
                    params=args
                textual.extend((r['rankscore'],result(r)) for r in db.execute(sql,params))
            for code,translated_words in [("",translated),*((k,v.split()) for k,v in variants.items())]:
                if not translated_words or code and lang and lang!=code:continue
                terms=['('+' OR '.join('"'+x+'"' for x in wt.variants(w))+')' for w in translated_words]
                expr=(' OR ' if f.mode=='any' else ' AND ').join(terms)
                # The trechos view also exposes the old schema during an index migration.
                sql=f"""SELECT s.id,s.title,s.book,s.author,s.kind,s.lang,s.url,s.ref,
                     f.inicio,f.texto snippet,bm25(busca,8,1,2) rankscore FROM busca
                     JOIN trechos f ON busca.rowid=f.id JOIN sections s ON s.id=f.secao
                     WHERE busca MATCH ? AND {where} AND (?='' OR s.lang=?) ORDER BY rankscore LIMIT 180"""
                english_hits.extend((r['rankscore'],result(r)) for r in db.execute(sql,[expr,*args,code,code]))
            if qv is not None and vec.path(item[0]).exists():
                db.execute('ATTACH ? AS emb',(vec.path(item[0]).as_uri()+'?mode=ro',))
                best=ranked_vectors(db,qv,where,args)
                available|=bool(best)
                seen=set()
                for score,fid in best:
                    r=db.execute(f'SELECT {cols} FROM {joins} WHERE f.id=?',(fid,)).fetchone()
                    if r and r['id'] not in seen:
                        semantic_hits.append((score,result(r)));seen.add(r['id'])
                    if len(seen)>=54:break
    def unique(pairs,reverse=False):
        ranked={}
        for _,row in sorted(pairs,key=lambda a:a[0],reverse=reverse):
            ranked.setdefault(row['section'],row)
        return list(ranked.values())[:54]
    if lex is None:
        if f.family and not words:
            # Do not let the first volume fill all 54 browsing positions.
            ordinal=Counter()
            def by_volume(pair):
                row=pair[1]
                k=(row['source'],row['book'],row['language'])
                ordinal[k]+=1
                return ordinal[k]
            textual.sort(key=by_volume)
        lex=unique(textual)
    lex=merge_languages(lex,unique(english_hits),language)
    ranked=rrf(lex,unique(semantic_hits,True)) if available else lex
    if language=='pt-BR' and available:
        # Prefer Portuguese within a small relevance window.
        ranked=[r for _,r in sorted(enumerate(ranked),key=lambda pair:pair[0]-(2 if pair[1]['language']=='pt' else 0))]
    if technical:
        ranked=scholar.alternate(rrf(unique(technical),ranked),keys,scope)
        for hit in ranked:
            hit["concepts"]=[k for k in keys if scholar.match([k],hit.get("snippet",""))]
            hit["roles"]=scholar.role(hit.get("snippet",""))
    return ranked,available

def show_books(q,query):
    f=query.advanced
    return (f.view=='books' and not query.book and not f.phrase and not f.title and not f.role
            and f.mode!='exact' and not works.biblia.reference(q)
            and not works.reference(q)[0]
            and not re.fullmatch(r'[\w-]+(?:\.[\w-]+)+',q)
            and not re.search(r'\b(?:cap[ií]tulo|chapter|cap|p[aá]gina|p[aá]g|par[aá]grafo|cic)\.?\s*(?:\d+|[ivxl]+)\b|§\s*\d+',q,re.I))

def volumes(q,query,hits=None,english=""):
    f=query.advanced
    catalog=[x for x in options() if x.get('first') and
             (not query.source or x['site']==query.source) and
             (not f.sites or x['site'] in f.sites) and
             (not query.edition or x['lang']==query.edition) and
             (not query.author or x['author']==bib.canonical(query.author))]
    cards,parts=bib.records()
    groups={}
    for x in catalog:
        k=parts.get(x['first'],('',))[0]
        c=cards.get(k,{})
        if f.family and c.get('family')!=f.family:continue
        if f.metadata and norm(f.metadata) not in norm(' '.join([x['book'],x['author'],*(c.get(j,'') for j in bib.FIELDS)])):continue
        title=x['book']
        if x['site']=='aq' and x['original'] in live.SUMMA:title='Suma Teológica'
        group=(x['author'],norm(re.sub(r'\s*\.?(?:mobi|epub|pdf)$','',title,flags=re.I)),x['lang'])
        row=groups.setdefault(group,dict(volume=True,title=title,book=title,author=x['author'],language=x['lang'],
            editions=[],snippet=x['author'],url='',source=x['source'],section=x['first'],hits=[]))
        if title=='Suma Teológica' and x['original'] in live.SUMMA and row['editions']:
            ed=row['editions'][0];ed['n']+=x['n']
            if x['original']==live.SUMMA[0]:ed['first']=x['first']
        else:row['editions'].append(dict(x,card=k))
    rows=list(groups.values())
    for row in rows:
        row['editions'].sort(key=lambda x:(x['site']!='aq',x['site']=='portal',x['source']))
        ed=row['editions'][0]
        row.update(section=ed['first'],source=ed['source'],card=ed['card'])
    if hits is not None:
        by_book={(ed['source'],ed['book'],ed['lang'],r['author']):r for r in rows for ed in r['editions']}
        chosen=[]
        for hit in hits:
            if 'section' not in hit:continue
            key=(hit['source'],hit['book'],hit['language'],hit['author'])
            r=by_book.get(key)
            if not r and hit['book'] in live.SUMMA:
                r=next((x for x in rows if x['book']=='Suma Teológica' and x['source']==hit['source']),None)
            if not r:continue
            if not r['hits']:chosen.append(r)
            r['hits'].append(dict(section=hit['section'],marks=hit.get('marks',[]),offset=hit.get('offset',0)))
        return chosen
    if f.exclude:return []
    names=wt.author_matches(q,{r['author'] for r in rows})
    key=works.title_key(q)
    if key=='summa theologiae':key='suma teologica'
    if names:rows=[r for r in rows if r['author'] in names]
    elif q!='*':
        tokens=works.terms(key) or key.split()
        translated=wt.terms(english)
        def match(r):
            words=set(norm(r['title']+' '+r['author']+' '+' '.join(x['original'] for x in r['editions'])).split())
            check=any if f.mode=='any' else all
            return (bool(tokens) and check(t in words for t in tokens)) or (
                bool(translated) and check(any(v in words for v in wt.variants(t)) for t in translated))
        rows=[r for r in rows if match(r)]
    exact_titles={key,norm(english)}
    ordered=sorted(rows,key=lambda r:(norm(r['title']) not in exact_titles,query.language=='pt-BR' and r['language']!='pt',
                                      norm(r['author']),norm(r['title'])))
    if len(names)>1:
        counts=Counter()
        def alternate(row):
            counts[row['author']]+=1
            return counts[row['author']]
        ordered.sort(key=alternate)
    return ordered

async def search(q,query,english=""):
    claim=gpu_priority.claim("pesquisa")
    try:
        if query.semantic:await gpu_priority.handoff()
        return await _search(q,query,english)
    finally:
        if claim:claim.close()

async def _search(q,query,english=""):
    f=query.advanced
    grouped=show_books(q,query)
    if grouped:
        titles=await asyncio.to_thread(volumes,q,query,english=english)
        if (titles and (not query.semantic or not english or
                any(norm(r['title']) in {works.title_key(q),norm(english)} for r in titles))) or (q=='*' and not f.exclude):
            return titles,False
    qv=None
    if query.semantic and q!='*' and norm(q) not in works.ENTE|works.THOMAS and not wt.is_reference(q,query.book):
        started=time.monotonic()
        try:
            async with asyncio.timeout(15 if getattr(query,"interactive",False) else 38):
                qv=await embeddings([q,english] if english else [q])
        except Exception:pass
        finally:semantic.record("vetores" if qv is not None else "retorno_textual",started)
    rows,hybrid=await asyncio.to_thread(collect,q,query.language,query.source,query.author,query.book,query.edition,f,qv,english)
    if q!="*" and not wt.is_reference(q,query.book):
        refs=await asyncio.to_thread(suarez_index.lookup,q,query)
        if refs:
            ids={r["section"] for r in refs}
            other=[r for r in rows if r.get("section") not in ids]
            at=0 if query.author or "suarez" in norm(q) else min(3,len(other))
            rows=other[:at]+refs+other[at:]
    rows=bib.enrich(works.prefer_editions(rows,q))
    if getattr(query,'priority',True) and not query.author and not query.book and q!='*' and not wt.is_reference(q,query.book):
        rows=policy.prioritize(rows,q)
    if grouped and not any(r.get('external_bible') for r in rows):
        matches=await asyncio.to_thread(volumes,q,query,rows) if rows else []
        linked={r['section']:r for r in matches}
        rows=[linked.pop(r['section'],r) for r in titles]+list(linked.values())
    return rows,hybrid

@router.get('/acervo/fichas')
def cards():
    return list(bib.records()[0].values())

class Edit(BaseModel):
    k:str=Field(pattern='^[a-f0-9]{32}$')
    values:dict[str,str]

@router.post('/acervo/ficha')
def edit(x:Edit):
    if x.k not in bib.records()[0] or any(k not in (*bib.FIELDS,'grupo','author') or len(v)>300 for k,v in x.values.items()):
        raise HTTPException(400,'Ficha inválida.')
    with closing(sqlite3.connect(bib.FILE)) as db,db:
        db.execute('REPLACE INTO edits VALUES(?,?)',(x.k,json.dumps({k:v.strip() for k,v in x.values.items() if v.strip()})))
    bib.load.cache_clear()
    return {'ok':True}

class Admin(BaseModel):
    site:str
    action:Literal['pause','resume','limit']
    limit:int=Field(12,ge=1,le=720)

@router.post('/acervo/gerenciar')
def manage(x:Admin):
    with closing(sqlite3.connect(live.HOME/'catalogo.sqlite3')) as c,c:
        if not c.execute('SELECT 1 FROM bibliotecas WHERE id=?',(x.site,)).fetchone():
            raise HTTPException(400,'Biblioteca desconhecida.')
        if x.action=='limit':
            if x.site!='fc' and x.limit>500:raise HTTPException(400,'Teto de 500 entradas por hora.')
            c.execute('INSERT OR REPLACE INTO limites VALUES(?,?)',(x.site,x.limit))
        else:c.execute('UPDATE bibliotecas SET ativa=? WHERE id=?',(x.action=='resume',x.site))
    return {'ok':True}

@router.get('/acervo/estado')
def progress():
    counts={}
    for item in live.revision():
        dbpath=vec.path(item[0])
        if dbpath.exists():
            with closing(live.open_ro(dbpath)) as c:
                counts[item[0]]=c.execute('SELECT count(*) FROM vectors').fetchone()[0]
    state=json.loads(vec.STATUS.read_text()) if vec.STATUS.exists() else {}
    backups=sorted(archive_backup.BASE.glob('*.json'))
    return dict(counts=counts,status=state.get('state') if time.time()-state.get('at',0)<180 else 'Sem atualização recente',
                backup=backups[-1].stat().st_mtime if backups else None)
