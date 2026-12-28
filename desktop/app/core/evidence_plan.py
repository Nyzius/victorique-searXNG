"""Extractive evidence planning. Nothing here records opinions or conversation state."""
from collections import Counter
from functools import lru_cache
import re
from . import scholar,arts,token_control as tc

MARKS={
 'definição':r'definit\w*|defini\w+|dicitur|intelligitur|entende se|significa|chama se|se entiende',
 'premissa':r'ponatur|suppon\w*|principium|principio|pressup\w*|premissa|praemissa|admitamos|premisa',
 'demonstração':r'probatur|demonstr\w+|ergo|igitur|logo|portanto|sequitur|se sigue|por consiguiente',
 'distinção':r'disting\w+|difer\w+|differt|discrimen|distin\w+|dupliciter|duplex',
 'objeção':r'videtur quod|dices|objici\w*|obieci\w*|obiection\w*|objec\w*|objecc\w*|contra argument\w*',
 'refutação':r'refut\w*|ad primum|nego|falsum|nao procede|respondeo|respondo|solutio',
 'exemplo':r'exempl\w*|ejemplo|verbi gratia|e g|v g',
 'posição adversária':r'alii dicunt|secundum alios|sed contra|adversari\w*|contraria sententia|segundo outros'}
PATTERNS={k:re.compile(r'\b(?:'+v+r')\b') for k,v in MARKS.items()}

@lru_cache(512)
def _roles(text):
    body=scholar.normalize(text)
    return tuple(k for k,v in PATTERNS.items() if v.search(body))

def roles(row):
    return _roles((row.get("excerpt") or row.get("snippet") or "")[:5000])

def desired(q,style):
    s=scholar.normalize(q)
    if re.search(r'\b(defina|significa|definicao)\b',s):return ('definição','exemplo')
    if style in ('compare','debate') or scholar.route(q)=='comparação':
        return ('distinção','posição adversária','refutação')
    if any(arts.modes(q,style)) or style=='scholastic' or re.search('demonst|prove|deduz|critique|conteste|objec',s):
        return ('premissa','distinção','demonstração','objeção','refutação')
    return ('definição','distinção')

def gaps(q,style,rows):
    present={v for r in rows if not r.get('general_only') for v in roles(r)}
    return [v for v in desired(q,style) if v not in present]

def diversify(rows,q,style):
    # Rerank only neighbours, after relevance and author filtering.
    needed=set(desired(q,style))
    todo=list(rows)
    out=[]
    while todo:
        ix=max(range(min(4,len(todo))),key=lambda i:len(needed.intersection(roles(todo[i])))-.35*i)
        r=todo.pop(ix)
        needed.difference_update(roles(r))
        out.append(r)
    return out

def signature(text):
    w=scholar.normalize(text).split()
    return {tuple(w[i:i+5]) for i in range(len(w)-4)}

def overlap(a,b):
    return min(len(a),len(b))>=18 and len(a&b)>=.8*min(len(a),len(b))

def prune(rows,job):
    previous=[]
    kept=[]
    for r in rows:
        if r.get('profile')!='works' or r.get('selected') or r.get('verified_paragraph') or r.get('bible'):
            kept.append(r)
            continue
        sig=signature(r.get('excerpt',''))
        author=r.get('author') or r.get('book') or r.get('site')
        if any(a==author and overlap(sig,s) for a,s in previous):
            reject(job,r,'Passagem já representada em outra seção')
        else:
            previous.append((author,sig))
            kept.append(r)
    return kept

def reject(job,r,reason):
    if job is None or not hasattr(job,'discarded') or len(job.discarded)>=60:return
    name=r.get('title') or r.get('book')
    if name and [name,reason] not in job.discarded:job.discarded.append([name[:240],reason])

def cross(q,rows):
    # Score all 50 relations against the current material. Select at most one
    # leading opposition per plane, with evidence anchors rather than verdicts.
    plan=('unidade|essentia|essencia|unum','parte|whole|totum|composit','especie|species|genero|genus',
          'sistema|relacao|ordem|causa|ordo','univers|totalidade|mundo|mundus')
    field=('sujeit|objet|subiect','atual|actual|virtua|actus','poten|possib','intens|extens','qualit|quantit',
           'razao|ratio|intuic','conhec|cognit|ignora','virtualiz|raciocin','intui|imediat','invarian|varian|covarian')
    texts=[(r['number'],scholar.normalize(r['excerpt'])) for r in rows]
    ranked=[]
    for i,(plane,axis) in enumerate(arts.CROSS):
        a,b=divmod(i,10)
        refs=[str(n) for n,t in texts if re.search(plan[a],t) and re.search(field[b],t)]
        if refs:ranked.append((len(refs),plane,axis,refs[:2]))
    out={}
    for _,plane,axis,refs in sorted(ranked,reverse=True):
        out.setdefault(plane,axis+' (fontes '+', '.join(refs)+')')
    return '; '.join(k+' × '+v for k,v in out.items())

def guidance(q,style,rows):
    if not rows:return ''
    missing=gaps(q,style,rows)
    s='\nOs papéis das passagens são hipóteses lexicais. Confere quem fala, se é objeção ou resposta, e o contexto. '
    if missing:s+='Sem marcador seguro de '+', '.join(missing)+'. Não inventes uma passagem para preencher a lacuna. '
    if style=='scholastic' or re.search('disputatio|escolastica',scholar.normalize(q)):
        s+='Reconstrói a objeção na forma mais forte. Concede a parte verdadeira, distingue os sentidos e resolve a dificuldade. '
    if style=='compare' or scholar.route(q)=='comparação':
        s+='Compara as posições pelo mesmo critério, com referência própria para cada autor. Distingue desacordo real de diferenças terminológicas. '
    if re.search('formal|deduz|demonst|silogismo',scholar.normalize(q)):
        s+='Explicita a regra de inferência e as premissas implícitas. Testa se há um contraexemplo com premissas verdadeiras e conclusão falsa. '
    s+='Antes de concluir, verifica se o argumento é circular ou muda o sentido de um termo. Limita a conclusão ao que resiste à objeção. Não relates essas instruções.'
    return s

def proof(text):
    """Check a supplied finite proof, never infer logical atoms from prose."""
    from .ars_engine import verify
    m=re.search(r'(?im)^\s*(?:prova|argumento)\s*:\s*([^\n]{1,1000})\s*$',text)
    if not m:return ''
    premises,sep,goal=m[1].replace('⊢','|-').partition('|-')
    if not sep:return ''
    facts=[]
    rules=[]
    for term in premises.split(';'):
        left,arrow,right=term.replace('→','->').partition('->')
        if arrow:rules.append([x.strip() for x in left.split('&')]+[right.strip()])
        else:facts.append(left.strip())
    try:
        result=verify(facts,rules,goal.strip())
    except ValueError:return 'Formalização fora da sintaxe aceita. Não há certificado.'
    return ('Verificação local de regras de Horn · '+result['resultado']+' · regras utilizadas '+
            str(result['regras aplicadas'])+'. O teste pressupõe as premissas e as regras declaradas.')

def passage_features(row):
    """Only content-derived labels. No query, verdict or generated prose."""
    body=row.get('excerpt','')
    key=tc.key('passage-v1',row.get('section'),body,MARKS)
    cacheable=bool(row.get('section') and row.get('profile')=='works' and not row.get('note'))
    if cacheable:
        old=tc.cached('Anatomia textual',key)
        if old:return old
    data=dict(roles=list(dict.fromkeys(scholar.role(body)+list(roles(row)))),divisions=scholar.structure(body))
    if cacheable:tc.cached('Anatomia textual',key,data)
    return data
