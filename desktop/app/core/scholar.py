"""Shared query concepts and evidence ranking. Never normalize displayed quotations."""
import re
import unicodedata
from collections import defaultdict
from functools import lru_cache

# Each row is a single concept, not an assertion of doctrinal equivalence.
LEXICON = """
ciência média|scientia media|ciencia media|middle knowledge|conhecimento médio
graça congruente|gratia congrua|gracia congrua|congruent grace|graça congrua
livre arbítrio|liberum arbitrium|libre albedrio|free will
futuros condicionados|futura conditionata|futuros condicionados|conditional futures|futuros condicionais|futuribilia|futuríveis|futuribilitatis|contrafactuais de liberdade
presciência divina|praescientia divina|presciencia divina|divine foreknowledge
concurso divino|concursus divinus|concurso divino|divine concurrence
premoção física|praemotio physica|premocion fisica|physical premotion|praedeterminatio physica
ato entitativo|actus entitativus|acto entitativo|entitative act
ato formal|actus formalis|acto formal|formal act
conceito formal|conceptus formalis|concepto formal|formal concept
conceito objetivo|conceptus obiectivus|concepto objetivo|objective concept|conceptus objectivus
matéria prima|materia prima|materia prima|prime matter
forma substancial|forma substantialis|forma sustancial|substantial form
potência objetiva|potentia obiectiva|potencia objetiva|objective potency|potentia objectiva
potência subjetiva|potentia subiectiva|potencia subjetiva|subjective potency|potentia subjectiva
distinção real|distinctio realis|distincion real|real distinction
princípio de individuação|principium individuationis|principio de individuacion|principle of individuation
alma racional|anima rationalis|alma racional|rational soul
imortalidade da alma|immortalitas animae|inmortalidad del alma|immortality of the soul|immortalitate animae|anima est immortalis
lei natural|lex naturalis|ley natural|natural law|legis naturalis|legem naturalem
justiça divina|iustitia divina|justicia divina|divine justice|justitia divina
beleza objetiva|pulchritudo obiectiva|belleza objetiva|objective beauty|pulchritudine obiectiva
"""
RELATED={'ciência média':('futuros condicionados','graça congruente','presciência divina'),
         'futuros condicionados':('ciência média',),'ato entitativo':('matéria prima',),
         'conceito objetivo':('conceito formal',),'conceito formal':('conceito objetivo',)}
SCHOOLS={'suarezian':('Francisco Suárez','Luis de Lossada','Juan José Urráburu'),
         'molinist':('Luis de Molina',),'lulian':('Raimundo Lúlio',)}
def normalize(s):
    s=re.sub(r'(?<=\w)[-\u00ad]\s*\n\s*(?=\w)','',s.lower()).replace('æ','ae').replace('œ','oe').replace('ſ','s')
    s=''.join(c for c in unicodedata.normalize('NFKD',s) if not unicodedata.combining(c))
    return ' '.join(re.findall(r'[a-z0-9]+',s.replace('\xad','')))

def latin_forms(pair):
    yield pair
    words=pair.split()
    if len(words)!=2:return
    a,b=words
    for end,adj,cases in (
        ('a','a',[('ae','ae'),('am','am'),('arum','arum'),('as','as'),('is','is')]),
        ('a','is',[('ae','is'),('am','em'),('a','i')]),
        ('us','us',[('us','i'),('um','um'),('u','o'),('ui','o'),('uum','orum')]),
        ('us','is',[('us','is'),('um','em'),('u','i')]),
        ('um','um',[('i','i'),('o','o'),('a','a'),('orum','orum')]),
        ('tio','is',[('tionis','is'),('tionem','em'),('tione','i')]),
        ('tio','a',[('tionis','ae'),('tionem','am'),('tione','a')])):
        if a.endswith(end) and b.endswith(adj):
            for x,y in cases:yield a[:-len(end)]+x+' '+b[:-len(adj)]+y
            break

def build():
    result={}
    for line in LEXICON.strip().splitlines():
        pt,la,es,en,*other=line.split('|')
        forms=[pt,la,es,en,*other,*latin_forms(la)]
        for variant in other:
            if variant.startswith(('conceptus ','potentia ','justitia ')):forms.extend(latin_forms(variant))
        forms.extend(s.replace('ae','æ') for s in tuple(forms) if 'ae' in s)
        result[pt]=tuple(dict.fromkeys(forms))
    return result
FORMS=build()
NORMAL={key:tuple(dict.fromkeys(normalize(v) for v in vs)) for key,vs in FORMS.items()}

@lru_cache(512)
def concepts(q):
    s=' '+normalize(q)+' '
    return tuple(k for k,vs in NORMAL.items() if any(' '+v+' ' in s for v in vs))

def variants(q):
    return list(dict.fromkeys(v for k in concepts(q) for v in FORMS[k]))

def fts(keys):
    # Only curated tokens may enter the FTS expression.
    terms=[v for k in keys for v in FORMS[k]]
    noisy=list(dict.fromkeys(ocr_forms(terms)))[:24]
    return ' OR '.join('texto:"'+v+'"' for v in terms+noisy)

@lru_cache(128)
def ocr_variants(k):
    return tuple(normalize(x) for x in ocr_forms(FORMS[k]))

def match(keys,body):
    s=' '+normalize(body)+' '
    total=0
    for k in keys:
        if any(' '+v+' ' in s for v in NORMAL[k]):total+=10
        elif k=='ciência média' and re.search(r'\bscientia[mse]? (?:\w+ ){1,3}media[mse]?\b',s):total+=7
        elif any(' '+v+' ' in s for v in ocr_variants(k)):total+=5
        elif any(v.replace(' ','') in s.replace(' ','') for v in NORMAL[k] if len(v)>9):total+=4
    return total

def plan(q,bare):
    keys=concepts(q)
    if not keys:return bare
    s=' '+normalize(bare)+' '
    for k in keys:
        for v in NORMAL[k]:s=s.replace(' '+v+' ',' ')
    s=re.sub(r'\b(?:e|a|as|o|os|de|da|do|das|dos|em|entre|para|solucao|diferenca|qual|sobre|concordas|problema|com|compare|segundo|posicao|doutrina|visao|que|livres)\b',' ',s)
    return ' '.join(keys) if not s.strip() else bare

def role(body):
    s=normalize(body)
    marks=[(m.start(),label) for label,pat in (
        ('objeção',r'videtur quod|dices|obiectiones|objicies|obje[cç]ao'),
        ('resposta',r'respondeo|ad primum|ad secundum|nego|concedo|distinguo|respondo'),
        ('contraponto',r'sed contra'),('posição da escola',r'nostra (?:autem )?(?:schola|sententia)|sententia nostra'),
        ('comentário',r'nota do tradutor|nota do editor|comentario editorial|a mencao ao|texto introdutorio'))
        for m in re.finditer(r'\b(?:'+pat+r')\b',s)]
    return list(dict.fromkeys(label for _,label in sorted(marks)))

def balanced(rows,keys,authors,limit):
    by=defaultdict(list)
    seen=set()
    for r in rows:
        if r.get('profile','works')!='works' or r.get('metadata_only'):continue
        a=r.get('author','')
        if authors and a not in authors:continue
        body=r.get('excerpt') or r.get('snippet') or ''
        score=match(keys,body)
        if score<4:continue
        ident=(r.get('section') or r.get('url'),r.get('offset',0))
        if ident in seen:continue
        seen.add(ident)
        tags=role(body)
        score+=2*int('resposta' in tags or 'posição da escola' in tags)
        score-=3*int('comentário' in tags or r.get('general_only',False))
        by[a].append((score,r))
    for group in by.values():group.sort(key=lambda x:-x[0])
    order=authors or sorted(by,key=lambda a:-by[a][0][0])
    return [by[a][i][1] for i in range(limit) for a in order if i<len(by[a])][:limit]

def locate(body,keys):
    for k in keys:
        for v in FORMS[k]:
            m=re.search(r'\b'+r'[\s–-]+'.join(map(re.escape,v.split()))+r'\b',body,re.I)
            if m:return m.start()
    return None

def alternate(rows, keys, requested=()):
    """Keep unrelated material below verified matches. Rotate only within requested authors."""
    def score(r):
        b=r.get('snippet','')
        return match(keys,b) + 2*int('resposta' in role(b))
    ordered=sorted(rows,key=score,reverse=True)
    if requested:
        heads=[next((r for r in ordered if r.get('author')==a and score(r)>=7),None) for a in requested]
        chosen=[h for h in heads if h]
        if chosen:return chosen+[r for r in ordered if r not in chosen]
    return ordered

def author_scope(q):
    from . import study_policy as policy
    names=[h[1] for h in policy.detect([],q)]
    s=normalize(q)
    for word,school in SCHOOLS.items():
        if re.search(r'\b'+word+r'\w*\b',s):names.extend(school)
    return list(dict.fromkeys(names))

def citation_role(row,q):
    from . import study_policy as policy
    a=row.get('author')
    if row.get('general_only'):return 'contexto indireto'
    if a and a in [h[1] for h in policy.detect([],q)]:return 'autor solicitado'
    if a and a in author_scope(q):return 'representante da escola'
    return 'fonte complementar' if author_scope(q) else 'obra consultada'

def structure(body):
    fields=re.findall(r'(?i)\b(?:liber|livro|tomus|tomo|disputatio|disputação|disp\.|sectio|seção|caput|capítulo|quaestio|quæstio|questão|articulus|artigo|art\.)\s+(?:[ivxlcdm]+|\d+)\b',body)
    return list(dict.fromkeys(fields))[:6]

def card(row,q):
    body=row.get('excerpt','')
    keys=concepts(q)
    spans=re.split(r'(?<=[.!?])\s+',body)
    options=[s.strip() for s in spans if 35<=len(s.strip())<=380 and s[-1:] in ('.','!','?') and not re.search(r'[<>{}\[\]|*]',s)]
    best=max(options,key=lambda s:match(keys,s),default='') if keys else ''
    if (match(keys,best)<7 or row.get('general_only') or 'objeção' in role(best)
            or 'comentário' in role(best) or row.get('ocr') or best==spans[0] and not body[:1].isupper()):best=''
    from .evidence_plan import passage_features
    return dict(mentions=[b for _,kind,b,_ in graph([row],q) if kind=='menciona'][:5],authority=citation_role(row,q),**passage_features(row),
                concepts=[k for k in keys if match([k],body)],literal=best,
                caution=bool(row.get('ocr') or re.search(r'\w[~�]\w|\.{3,}',body)))

def route(q):
    s=normalize(q)
    if re.search(r'\b(compare|comparar|diferenca|diverge|versus|confronte)\b',s):return 'comparação'
    if re.search(r'\b(concordas|opinas|avalias|preferes|opiniao)\b',s):return 'avaliação pessoal'
    if re.search(r'\b(deduz|deduza|demonstra|demonstre|prove)\b',s):return 'demonstração'
    if re.search(r'\b(passagem|localiza|cite|cita|transcreve)\b',s):return 'localização documental'
    return 'consulta'

# Bounded structural index, invalidated by the library revision. Only headings
# and locations are kept, never a second copy of the volume.
HEAD=re.compile(r'(?i)(?:^|\n)\s*(liber|livro|tomus|tomo|disputatio|disputação|disp\.|sectio|seção|caput|capítulo|quaestio|quæstio|questão|articulus|artigo|art\.)\s+([ivxlcdm]+|\d+)\b')
NUMBER=re.compile(r'(?:^|\n)\s*(\d{1,4})[.)]\s+[A-ZÀ-ÚÆ]')
LINK=re.compile(r'(?i)\b(?:vide|cf\.?|ver)\s+(supra|infra)[, ]+(?:n(?:um)?\.?|§)\s*(\d{1,4})')
@lru_cache(16)
def outline(path,revision,origin):
    import sqlite3
    from contextlib import closing
    from pathlib import Path
    from app.core import token_control as tc
    import zlib,base64,json
    ident=tc.key(str(path),origin,revision,HEAD.pattern,NUMBER.pattern)
    packed=tc.cached("Estrutura",ident)
    if packed:
        try:
            return json.loads(zlib.decompress(base64.b64decode(packed)))
        except (ValueError,zlib.error,TypeError):pass
    locations=defaultdict(list)
    levels={}
    headings={}
    with closing(sqlite3.connect(Path(path).as_uri()+'?mode=ro',uri=True,timeout=.3)) as db:
        for key,page,text in db.execute("SELECT id,ordem,texto FROM secoes WHERE origem=? ORDER BY ordem",(origin,)):
            for h in HEAD.finditer(text):
                name=normalize(h[1])
                level=next((i for i,group in enumerate(('tom','lib','liv','disp','cap','qua','que','sec','art')) if name.startswith(group)),9)
                for n in list(levels):
                    if n>=level:del levels[n]
                levels[level]=h[0].strip()
            headings[key]=tuple(levels.values())
            for h in NUMBER.finditer(text):
                locations[h[1]].append((page,key,h.start()))
    if headings:
        data=json.dumps([headings,locations],separators=(',',':')).encode()
        tc.cached("Estrutura",ident,base64.b64encode(zlib.compress(data)).decode())
    return headings,locations

def navigation(path,key):
    import sqlite3
    from contextlib import closing
    from pathlib import Path
    path=Path(path)
    try:
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=.3)) as db:
            current=db.execute('SELECT origem,ordem,texto FROM secoes WHERE id=? AND tipo="PDF"',(key,)).fetchone()
            if not current:return {}
            origin,page,body=current
            if not origin:return {}
            if not LINK.search(body) and not HEAD.search(body) and not NUMBER.search(body):return {}
            rev=db.execute("SELECT verificado,hash,versao FROM fila WHERE url=?",(origin,)).fetchone()
        headings,places=outline(path,tuple(rev) if rev else path.stat().st_mtime_ns,origin)
        links=[]
        for m in LINK.finditer(body):
            options=[x for x in places.get(m[2],()) if (x[0]-page)*(-1 if m[1].lower()=='supra' else 1)>0]
            if len(options)==1:
                p,sid,pos=options[0]
                links.append(dict(label=m[0]+' · PDF '+str(p),section=sid,offset=pos))
        return dict(divisions=headings.get(key,()),references=links[:6])
    except (sqlite3.Error,OSError):return {}

def excerpt_block(body,question):
    """Identify a numbered paragraph and stop at explicit editorial markers."""
    keys=concepts(question)
    if not keys:return ''
    stops=r'(?i)(?:\n|(?<=\. )\s*)(?:a menção (?:ao|à)|nota (?:do|da) (?:tradutor|editor)|comentário editorial|explicação do tradutor|\d{1,4}\.\s+[A-ZÀ-Ú])'
    spans=list(re.finditer(r'(?<!\w)\d{1,4}\.\s+[A-ZÀ-Ú]',body))
    out=[]
    for m in spans:
        tail=body[m.end():]
        end=re.search(stops,tail)
        block=body[m.start():m.end()+(end.start() if end else len(tail))].strip()
        if 34<len(block)<=1700 and block.endswith(('.','!','?')) and match(keys,block)>=10:
            out.append((match(keys,block),block))
    return max(out,default=(0,''))[1]

def vector_coverage(rows):
    """Only read existing vector databases, never enqueue or reschedule work."""
    import sqlite3
    from pathlib import Path
    from contextlib import closing
    root=Path(__file__).resolve().parents[3]/'busca'
    for site in {r.get('site') for r in rows}:
        if not site or not re.fullmatch('acervo-pessoal-[a-z]+',site):continue
        vec=list((root/'vetores').glob(site+'-v1-*.db'))
        if len(vec)!=1:continue
        try:
            with closing(sqlite3.connect((root/'bibliotecas'/(site+'.sqlite3')).as_uri()+'?mode=ro',uri=True,timeout=.2)) as db:
                db.execute('ATTACH ? AS emb',(vec[0].as_uri()+'?mode=ro',))
                for r in rows:
                    if r.get('site')!=site:continue
                    n,k=db.execute('SELECT count(*),count(v.id) FROM fragmentos f LEFT JOIN emb.vectors v ON v.id=f.id AND v.section=f.secao WHERE f.secao=?',(r.get('section'),)).fetchone()
                    if n:r['vectorCoverage']=f'{k}/{n}'
        except sqlite3.Error:continue

def context(q,rows):
    import json
    requested=author_scope(q)
    available={r.get('author') for r in rows if not r.get('general_only')}
    plan=dict(intent=route(q),concepts=concepts(q),requested=requested,coverage=reference_counts(q,rows),
              without_direct_passage=[a for a in requested if a not in available])
    if not requested and not plan['concepts'] and plan['intent']=='consulta':return ''
    return ('\nPlano documental '+json.dumps(plan,ensure_ascii=False)+
            '\nResolve as partes documentadas. Se faltar o texto de um autor, delimita a lacuna uma vez. '
            'Uma testemunha da escola permite descrever a escola, sem provar a posição pessoal do mestre. '
            'Separa objeção, resposta e comentário editorial. Explica o que deduzes por conta própria. '
            'Conserva tua voz também ao admitir uma dúvida. Não descrevas o plano.')

def render_quotes(answer,rows):
    def replace(m):
        i=int(m[1])
        row=next((r for r in rows if r.get('number')==i),{})
        line=row.get('evidenceCard',{}).get('literal')
        if not line or line not in row.get('excerpt','') or any(x in line for x in '“”"«»'):
            return f'[{i}]'
        return f'“{line}” [{i}]'
    return re.sub(r'\{\{trecho:(\d+)\}\}',replace,answer)

def attributions(answer,rows):
    from . import study_policy as policy
    cited={r['number']:r for r in rows}
    issues=[]
    for clause in re.split(r'\n+|(?<=[.!?])\s+(?=[A-ZÀ-Ú])',answer):
        refs=[cited[int(x)] for x in re.findall(r'\[(\d+)\]',clause) if int(x) in cited]
        if not refs or any(r.get('profile')!='works' for r in refs):continue
        for _,name,term in policy.detect([],clause):
            if not re.search(r'\b'+re.escape(term)+r' (?:afirma|ensina|sustenta|defende|nega|demonstra|argumenta)\b',normalize(clause)):continue
            if not any(r.get('author')==name or term in normalize(r.get('excerpt','')).split() for r in refs):
                issues.append('Reveja a atribuição a '+name+' nas referências deste período.')
    return list(dict.fromkeys(issues))

@lru_cache(256)
def glosses(term,revision):
    """Only unambiguous, single-word dictionary equivalents, for secondary queries."""
    from pathlib import Path
    from contextlib import closing
    import sqlite3
    file=Path(__file__).resolve().parents[3]/'busca/dicionarios.sqlite3'
    if not re.fullmatch('[a-z]{5,40}',term):return ()
    try:
        with closing(sqlite3.connect(file.as_uri()+'?mode=ro',uri=True,timeout=.2)) as db:
            found=[]
            for dst in ['la','es','en']:
                options=db.execute("SELECT DISTINCT target FROM gloss WHERE k=? AND lang='pt' AND dst=? LIMIT 2",(term,dst)).fetchall()
                if len(options)==1 and re.fullmatch('[a-z]{4,40}',options[0][0]) and options[0][0]!=term:
                    found.append((dst,options[0][0]))
            return tuple(found)
    except sqlite3.Error:return ()

def dictionary_terms(q):
    from pathlib import Path
    try:
        from . import token_control as tc
        term=normalize(q)
        if not re.fullmatch('[a-z]{5,40}',term):return {}
        revision=(Path(__file__).resolve().parents[3]/'busca/dicionarios.sqlite3').stat().st_mtime_ns
        key=tc.key('gloss-v1',term,revision)
        hit=tc.cached('Traduções',key)
        if hit:return hit
        hit=dict(glosses(term,revision))
        if hit:tc.cached('Traduções',key,hit)
        return hit
    except OSError:return {}

def evidence_stats(pool,kept,keys):
    retained={r.get('section') for r in kept}
    counts=defaultdict(int)
    for row in pool:
        if row.get('section') in retained:continue
        if row.get('metadata_only'):why='sem texto'
        elif match(keys,row.get('excerpt',''))==0:why='sem termo correspondente'
        elif row.get('general_only'):why='contexto geral'
        else:why='prioridade ou limite'
        counts[why]+=1
    return ['Descartados · '+str(v)+' · '+k for k,v in counts.items()]

def by_author(rows,keys,authors,limit):
    # Equal reciprocal-rank votes for each retrieval pass, then one slot per author.
    scores=defaultdict(float)
    for group in rows:
        seen=set()
        for idx,r in enumerate(group):
            sid=r.get('section')
            if sid and sid not in seen:
                scores[sid]+=1/(60+idx+1)
                seen.add(sid)
    pool=sorted((r for g in rows for r in g),key=lambda r:-scores[r.get('section')])
    selected=balanced(pool,keys,authors,limit*3)
    unique={}
    for r in selected:unique.setdefault(r.get('section') or r.get('url'),r)
    return list(unique.values())[:limit]

def graph(rows,question):
    """Ground relation labels in the retrieved work. Mentions never imply agreement."""
    from . import study_policy as policy
    edges=[]
    for r in rows:
        a=r.get('author')
        if not a:continue
        for _,b,_ in policy.detect([],r.get('excerpt','')):
            if a!=b:edges.append((a,'menciona',b,r.get('number')))
        for concept in concepts(question):
            if match([concept],r.get('excerpt',''))>=7:
                edges.append((a,'trata de',concept,r.get('number')))
    return list(dict.fromkeys(edges))[:16]

def ocr_forms(forms):
    # Single conservative OCR substitution; never write these to the edition.
    for s in forms:
        if len(s)<10:continue
        for old,new in (('ti','tl'),('ae','e'),('ct','et'),('m','rn'),('fi','ﬁ'),('ci','cl')):
            if old in s and old!=new:yield s.replace(old,new,1)

def reference_counts(q,rows):
    keys=concepts(q)
    return {a:{k:sum(1 for r in rows if r.get("author")==a and match([k],r.get("excerpt",""))>=7)
               for k in keys} for a in author_scope(q)}
