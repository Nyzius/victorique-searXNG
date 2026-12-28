"""Select evidence by subject before applying the reader's author preferences."""
from collections import Counter
import re
from app.core import scholar
from app.core import study_policy as policy

PREFERRED=('Francisco Suárez','Raimundo Lúlio','Mário Ferreira dos Santos','Luis de Lossada','Juan José Urráburu')
SCHOOL=('Francisco Suárez','Luis de Lossada','Juan José Urráburu')
# Roots for inflected Latin and Iberian forms. All search patterns are local constants.
ROOTS={
    'beleza':'belez bellez pulchr pulcr formosit beaut',
    'alma':'alma anima soul','imortalidade':'imortal immortal incorruptib incorruptiv',
    'essencia':'essenci esenci essenti','existencia':'existenci existenti existencia',
    'ato':'ato acto actu actus','potencia':'potenci potenti','ente':'ente ens entis entia',
    'materia':'materi matter','forma':'forma formam','substancia':'substanci sustanci substanti',
    'conceito':'conceit concept','formal':'formal','objetivo':'objetiv objectiv',
    'intelecto':'intelect intellect entendiment entendimient','vontade':'vontade voluntad volunt',
    'universal':'universa','analogia':'analog','causa':'causa causae','acidente':'acident accident',
    'liberdade':'liberdad libertad libertas libertat','arbitrio':'arbitri',
    'distincao':'distinc distinç','individuacao':'individuac individuati',
    'quididade':'quididad quiddit','entitativo':'entitativ','principio':'principi',
    'substancial':'substancial sustancial substantial','realidade':'realidad realit',
    'dialetica':'dialet dialect','esquematologia':'esquematolog','silogismo':'silogism syllogism',
    'conhecimento':'conheciment conocimient cognitio scientia','verdade':'verdad verita',
    'abstracao':'abstrac abstract','predicamento':'predicament praedicament',
}
def concepts(q):
    words=set(policy.flat(q).split())
    keys=[k for k in ROOTS if k in words or k+'s' in words]
    if words & {'imortal','incorruptibilidade'} and 'imortalidade' not in keys:keys.append('imortalidade')
    if 'beleza' not in keys and words & {'objetiva','objectivo'} and 'objetivo' not in keys:keys.append('objetivo')
    if 'materia' in keys and 'prima' in words and 'entitativo' not in keys:
        keys.append('prima')
    if len(keys)==1 and keys[0] in {'ato','forma','formal','objetivo','causa','principio','distincao','materia','realidade','liberdade','verdade','conhecimento','prima'}:
        return []
    return keys

def anchors(key):
    return ROOTS.get(key,key).split()

def confidence(q,body):
    key=policy.technical(q)
    if key:
        hit=policy.match_passage(body,key,q)
        return (8+hit[0],hit[1]) if hit else (0,0)
    keys=concepts(q)
    if not keys:return None
    # Count distinct concepts within a local window. Preserve original offsets.
    text=policy.normalize(body)
    positions=[]
    for term in keys:
        suffix=r's?\b' if term in ('ato','ente') else r'\w*\b'
        pattern=r'\b(?:'+'|'.join(anchors(term))+')'+suffix
        if term=='alma':pattern=r'\b(?:almas?|anima(?:m|e|s|rum)?|souls?)\b'
        positions.extend((m.start(),term) for m in re.finditer(pattern,text))
    positions.sort()
    left=0
    counts=Counter()
    best=(0,0)
    for pos,term in positions:
        counts[term]+=1
        while pos-positions[left][0]>520:
            first=positions[left][1]
            counts[first]-=1
            if not counts[first]:del counts[first]
            left+=1
        score=4*len(counts)+min(2,sum(counts.values())-len(counts))
        if len(counts)>=2 and pos-positions[left][0]<150:score+=2
        if score>best[0]:best=(score,positions[left][0])
    if 'beleza' in keys and best[0] and 'objetiv' in policy.flat(q):
        if len(re.findall(r'\b\d{3,4}\b',text[:950]))>=9:return (0,0)
        for pos,term in positions:
            if term!='beleza':continue
            window=text[max(0,pos-100):pos+125]
            if re.search(r'objectiv[auo]|objetiv[ao]|extra mentem|a parte rei|subjetiv|subjectiv',window):
                return (best[0]+8,pos)
    return best if best[0]>=4*min(2,len(keys)) else (0,0)

def ranked(rows,q,prefer,limit):
    matches=[]
    for r in rows:
        result=confidence(q,r.get('excerpt',''))
        if not result or not result[0]:continue
        author=r.get('author') or ''
        score=result[0]+(1.5 if prefer and author in PREFERRED else 0)
        matches.append((score,r))
    if not matches:return []
    floor=max(s for s,_ in matches)*.72
    matches=[item for item in matches if item[0]>=floor]
    selected=[]
    counts=Counter()
    seen=set()
    while matches and len(selected)<limit:
        def rank(item):
            score,row=item
            return score-2*counts[row.get('author') or row.get('book')]
        best=max(matches,key=rank)
        matches.remove(best)
        score,row=best
        ident=row.get('section') or row.get('url')
        if ident in seen:continue
        seen.add(ident)
        name=row.get('author') or row.get('book')
        if counts[name]>=2:continue
        counts[name]+=1
        selected.append(row)
    return selected


def prune_unrelated(groups,question):
    """Use strong textual matches to discard obvious off-topic alternatives.

    Avoid a lexical veto for references, translations and semantic-only queries.
    """
    from app.tools.search_relevance import focus
    ignore=set('quero gostaria saber pesquisar buscar pesquise procure diga explique mostre pode poderia sobre segundo autor autores quais qual como entre relacao diferenca obras textos artigos fontes pergunta resposta'.split())
    words={w[:6] for w in focus(question)[0] if len(w)>=4 and w not in ignore}
    if len(words)<2:return
    scores={}
    for group in groups:
        for row in group:
            if row.get('bible') or row.get('relation') or row.get('favorite'):continue
            if row.get('profile') not in ('works','dictionary','web','papers','news','books'):continue
            if row.get('site') in ('acervo-pessoal-la','acervo-pessoal-es','acervo-pessoal-en'):continue
            text=policy.flat(row.get('excerpt') or '')
            if len(text)<30:continue
            tokens={t[:6] for t in text.split()}
            scores[id(row)]=len(words & tokens)
    if max(scores.values(),default=0)<max(2,len(words)*.6):return
    for group in groups:
        group[:]=[row for row in group if scores.get(id(row),1)]


def demand(question, rows, authors, limit, deep=False):
    """Assess distinct passages before spending time on embeddings."""
    from app.tools.search_relevance import focus
    ignore={'diga','mostre','pesquise','procure','compare','segundo','autor','fontes','sobre','quero','saber','pode','possui'}
    words={w[:6] for w in focus(question)[0] if len(w)>=4 and w not in ignore}
    good={}
    for row in rows:
        body=row.get('excerpt') or ''
        if row.get('metadata_only') or not body.strip():continue
        result=confidence(question,body)
        concepts_found=scholar.concepts(question)
        if concepts_found and scholar.match(concepts_found,body)>=7 and not policy.technical(question):
            good.setdefault(row.get('section') or row.get('url'),row)
            continue
        if result is not None:
            if not result[0]:continue
            if "beleza" in concepts(question) and "objetiv" in policy.flat(question) and result[0]<10:continue
        elif words:
            tokens={w[:6] for w in policy.flat(body).split()}
            if len(tokens & words)<min(len(words),max(2,(len(words)+1)//2)):continue
        good.setdefault(row.get('section') or row.get('url'),row)
    for name in authors:
        if not any(r.get('author')==name for r in good.values()):
            return 'falta uma passagem pertinente de '+name,name
    if len(good)<min(limit,4 if deep else 2):
        return ('poucas passagens distintas' if good else 'sem correspondência textual suficiente'),next(iter(authors),'')
    return '', ''
