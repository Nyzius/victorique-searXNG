"""Busca nas definições e grafo de citações com origem navegável."""
from contextlib import closing
from collections import Counter
import re,sqlite3
import bibliography
from functools import lru_cache
import biblia,lexicon as lex,live_works as live
from index_works import norm
from indices import refs,GRAPH,FT,VOCAB

def definitions(q,src='',page=1):
    result=dict(rows=[],more=False,translations=[],candidates=0)
    terms=lex.key(q).split()[:15]
    if not terms or not FT.exists():return result
    phrase=q.strip().startswith('"') and q.strip().endswith('"')
    pieces=[' '.join(terms)] if phrase else list(dict.fromkeys(terms))
    match=' AND '.join('body:"'+t+'"' for t in pieces)
    if src:match+=' AND src:"'+src+'"'
    offset=(page-1)*18
    with closing(live.open_ro(FT)) as db,closing(lex.connect()) as base:
        if not db.execute("select 1 from meta where k='base' and v=?",(lex.FILE.stat().st_mtime_ns,)).fetchone():
            return dict(result,warning='Preparando o índice de definições.')
        hits=db.execute("select rowid from definitions where definitions match ? order by rank limit 19 offset ?",(match,offset)).fetchall()
        for rid, in hits[:18]:
            item=base.execute("select * from entry where id=?",(rid,)).fetchone()
            if not item:continue
            row=lex.row(item,True,base)
            body=row['body']
            folded=refs.fold(body)
            pos=max(0,folded.find(max(pieces,key=len))-85)
            # Map folded whitespace back to the original for previews.
            if pos:
                word=max(pieces,key=len).split()[0]
                found=next((m.start() for m in re.finditer(r'\w+',body) if refs.fold(m[0])==word),pos+85)
                pos=max(0,found-85)
            row.update(body=('…' if pos else '')+body[pos:pos+268]+('…' if len(body)>pos+268 else ''),
                       expand=pos>0 or len(body)>268,match='definition',match_offset=pos)
            result['rows'].append(row)
    result.update(candidates=len(result['rows']),more=len(hits)>18)
    return result

@lru_cache(maxsize=1)
def catalog(stamp):
    entries=set()
    with closing(live.open_ro(GRAPH)) as db:
        for a,b in db.execute("select distinct author,book from docs"):
            for raw in (bibliography.canonical(a or ''),b):
                term=norm(raw)
                if 6<=len(term)<=120 and len(term.split())>=2:
                    entries.add((' '+term+' ',raw))
    return sorted(entries,key=lambda x:(-len(x[0]),x[1]))

def entities(q):
    s=norm(q)
    out=[]
    for pattern,name in refs.ENTITIES:
        if re.search(pattern,s):out.append(name)
    for term,name in VOCAB.items():
        if name not in out and ' '+norm(term)+' ' in ' '+s+' ':out.append(name)
    if GRAPH.exists() and len(s)>=6:
        words=' '+s+' '
        for key,name in catalog(GRAPH.stat().st_mtime_ns):
            if key in words and name not in out:out.append(name)
            if len(out)>=8:break
    return list(dict.fromkeys(out))[:10]

def verse_range(v):
    for ch in range(v['chapter'],min(v['last'],v['chapter']+7)+1):
        yield ch,v['verse'] if ch==v['chapter'] else 1,v['end'] if ch==v['last'] else 999

def bible_rows(v):
    item=next((i for i in live.revision() if i[0]=='biblia'),None)
    if not item:return []
    rows=[]
    with live.sections(item) as db:
        for ch,lo,hi in verse_range(v):
            for r in biblia.browse(db,v['book'],ch,lo):
                if r.get('section'):
                    text=db.execute('select body from sections where id=?',(r['section'],)).fetchone()[0]
                    chosen=[p for p in text.split('\n\n') if p.partition('.')[0].isdigit() and lo<=int(p.partition('.')[0])<=hi]
                    if not chosen:continue
                    if hi!=999 and len(chosen)!=hi-lo+1:
                        gap=biblia.external(v['book'],ch,lo)
                        gap.update(title=v['label'],snippet='Intervalo incompleto na edição local. Confira a fonte.')
                        rows.append(gap)
                        continue
                    r.update(snippet='\n'.join(chosen),ref=v['label'],passage=True)
                r['title']=v['label'] if v['chapter']==v['last'] else r['title']
                rows.append(r)
    return rows

def label(e):
    if not e['ch']:return e['target']
    k=e['target']
    name=refs.BOOKS[refs.ABBR.index(k)]
    return f"{name} {e['ch']}"+(f",{e['lo']}" if e['lo'] else '')+(f"-{e['hi']}" if e['lo']<e['hi']<999 else '')

def graph(q='',section='',comments=True):
    output=dict(nodes=[],references=[],entities=entities(q),verses=list(refs.passages(q))[:8],focus=q)
    if not GRAPH.exists():return output
    with closing(live.open_ro(GRAPH)) as db:
        hits=[]
        def query(where,params):
            sql="""select d.*,kind,pos,target,ch,lo,hi from edge e join docs d using(id) where """
            hits.extend(db.execute(sql+where+" order by case kind when 'Catena Aurea' then 0 when 'Comentário' then 1 when 'Citação' then 2 else 3 end, d.id limit 400",params))
        refs_out=[]
        def incoming(target):
            query("target=? and ch=0",(target,))
        def verse(v):
            for ch,lo,hi in verse_range(v):
                query("target=? and ch=? and ((lo<=? and hi>=?) or lo=0)",(v['key'],ch,hi,lo))
        if section:
            doc=db.execute('select * from docs where id=?',(section,)).fetchone()
            if not doc:return output
            output.update(focus=doc['title'],entities=[doc['author'],doc['book']])
            edges=db.execute('select * from edge where id=? order by pos limit 65',(section,)).fetchall()
            refs_out.extend(label(e) for e in edges if e['lo'] or not e['ch'])
            if doc['ref']:incoming(doc['ref'].upper())
            if doc['site']=='biblia':
                chapter=biblia.reference(doc['ref'])
                if chapter:query('target=? and ch=?',(refs.ABBR[refs.BOOKS.index(chapter[0])],chapter[1]))
            for e in edges[:4]:
                if e['ch'] and e['lo']:
                    query('target=? and ch=? and lo<=? and hi>=?',(e['target'],e['ch'],e['hi'],e['lo']))
                elif e['kind']=='Conceito':
                    incoming(e['target'])
                elif not e['ch']:
                    hits.extend(db.execute("select *, 'Referência' kind,0 pos,ref target,0 ch,0 lo,0 hi from docs where ref=?",(e['target'],)))
        else:
            direct=refs.references(q)
            for term in direct:
                v=next(refs.passages(term),None)
                if v:verse(v)
                else:
                    hits.extend(db.execute("select *, 'Texto' kind,0 pos,ref target,0 ch,0 lo,0 hi from docs where ref=?",(term,)))
                    incoming(term)
            if not direct:
                for term in output['entities']:
                    if term in VOCAB.values():incoming(term)
                subject=refs.expand(q)
                tokens=lex.key(subject).split()[:9]
                if tokens:
                    match=' AND '.join('"'+t+'"' for t in tokens)
                    hits[0:0]=list(db.execute("""select d.*,'Título ou autor' kind,0 pos,'' target,0 ch,0 lo,0 hi
                        from labels join docs d on d.rowid=labels.rowid where labels match ? order by rank limit 180""",(match,)))
        if not comments and output['verses']:hits=[h for h in hits if h['kind']=='Texto']
        if not comments and section:hits=[h for h in hits if h['kind'] not in ('Catena Aurea','Comentário','Comentário do capítulo')]
        seen={section}
        counts=Counter()
        def priority(h):
            k=h['book']
            counts[k]+=1
            return (0 if h['kind']=='Texto' else 1 if h['kind'] in ('Catena Aurea','Comentário') else 2,counts[k],{'Catena Aurea':0,'Comentário':1,'Título ou autor':1,'Citação':2,'Referência':2,'Conceito':3}.get(h['kind'],4))
        for h in sorted(hits,key=priority):
            if h['id'] in seen:continue
            seen.add(h['id'])
            output['nodes'].append(dict(section=h['id'],book=h['book'],author=h['author'],title=h['title'],
                ref=h['ref'],site=h['site'],relation=h['kind'],target=label(h),offset=h['pos']))
            if len(output['nodes'])>=54:break
        output['references']=list(dict.fromkeys(refs_out))
    return output

def passages(query):
    g=graph(query.q,comments=query.comments)
    first=[]
    for v in g['verses']:first.extend(bible_rows(v))
    extras=[]
    for r in g['nodes']:
        if r['relation']=='Texto' or query.comments:extras.append(r)
    rows=[]
    allowed={x[0]:x for x in live.revision()}
    for r in first+extras:
        site=r.get('site','biblia')
        if query.source and query.source!=site or query.advanced.sites and site not in query.advanced.sites:continue
        if query.author and bibliography.canonical(query.author)!=bibliography.canonical(r.get('author','')) or query.book and query.book!=r['book']:continue
        if r.get('relation'):
            if site not in allowed:continue
            with live.sections(allowed[site]) as shard:
                data=shard.execute('select * from sections where id=?',(r['section'],)).fetchone()
            if not data:continue
            pos=max(0,r['offset']-130)
            r.update(snippet=data['body'][pos:pos+640],language=data['lang'],url=data['url'],
                     source=allowed[site][1],kind=data['kind'],engines=[allowed[site][1]],engine=allowed[site][1])
        if query.edition and r.get('language')!=query.edition:continue
        rows.append(r)
    return rows
