"""Local query planning shared by the desktop client and the search service."""
import re
from functools import lru_cache
from app.tools.catalog import normalize

LOCAL=re.compile(r'\b(?:(?:apenas|somente|so|exclusivamente)\s+(?:(?:no|na|nas|nos|o|a|os|as|em|da|do|com|pelo|pela|meu|minha|seu|sua)\s+){0,4}(?:acervo|biblioteca|obras|livros|documentos|arquivos|fontes locais|dicionario)|(?:acervo|biblioteca|arquivos|fontes|pesquisa|busca|consulta) loca(?:l|is)|offline|sem (?:acesso (?:a )?)?(?:a )?(?:internet|rede|web|vpn)|(?:apenas|somente|so|exclusivamente) (?:local|localmente)|(?:nao use|nao utilize|nao consulte|sem consultar|nao acesse) (?:a )?(?:internet|web|rede))\b')
def local(text):
    return bool(LOCAL.search(normalize(text)))

def strip_scope(text):
    if not local(text):return text
    s=LOCAL.sub(' ',normalize(text))
    return re.sub(r'^(?:(?:use|usando|local|locais|para|em|no|na|nos|nas|pesquisar|pesquise|busque|consulte|consultar|procure|sobre|por)\s+)+','',' '.join(s.split())).strip() or text

ALIASES={
 'Luis de Molina':('molina','luis de molina','molinismo','molinista','molinistas'),
 'Francisco Suárez':('suarez','suareziano','suareziana','suarezianismo'),
 'Luis de Lossada':('losada','lossada','luis de losada','luiz de losada','luiz de lossada'),
 'Juan José Urráburu':('urraburu','urrabaru','joannes josephus urraburu','juan jose urraburu'),
 'Raimundo Lúlio':('lulio','lull','llull','lulli','ramon llull','ramon lull','raymundus lullus','luliano','luliana','lulismo'),
 'Mário Ferreira dos Santos':('mfs','mario ferreira','concretismo','filosofia concreta'),
 'São Tomás de Aquino':('santo tomas','sao tomas','aquinas','tomas de aquino','tomismo','tomista'),
 'Santo Agostinho':('agostinho','augustine','agostiniana','agostiniano'),
 'Hans-Hermann Hoppe':('hoppe','hoppeana','hoppeano'),
 'Murray Rothbard':('rothbard','rothbardiano'),
 'Ludwig von Mises':('mises','misesiano'),
}
def flat(s):return ' '.join(re.findall(r'\w+',normalize(s)))
def inside(q,s):return ' '+s+' ' in ' '+q+' '
def known(text):
    q=flat(text)
    return any(inside(q,flat(n)) or any(inside(q,t) for t in terms) for n,terms in ALIASES.items())
STOP=set('santos silva costa pereira filho junior jesus maria homem padre frei autor diversos autores igreja catolica brasil instituto filosofia economia livro editora livros biblioteca desconhecido ltda santo cristo vida deus papa prof doutor portugal universidade liberdade historia escola estudos geral sociedade anonimo alves oliveira ferreira'.split())
@lru_cache(maxsize=6)
def names(authors):
    by_name={flat(x):x for x in authors if x and len(x)<105}
    aliases={}
    for raw,name in by_name.items():
        words=raw.split()
        if not words or len(words)>9 or set(words)&{'instituto','editora','fundacao','associacao'}:continue
        for term in (raw,words[-1]):
            if len(term)>=4 and term not in STOP:aliases.setdefault(term,set()).add(name)
    for name,terms in ALIASES.items():
        target=by_name.get(flat(name),name)
        for term in terms:
            if target:aliases[term]={target}
    return sorted(((alias,next(iter(group))) for alias,group in aliases.items() if len(group)==1),key=lambda t:-len(t[0]))

def detect(catalog,text):
    q=' '+flat(text)+' '
    found=[]
    for term,name in names(tuple(sorted(set(x.get('author','') or '' for x in catalog)))):
        pos=q.find(' '+term+' ')
        if pos<0:continue
        q=q.replace(' '+term+' ',' '+' '*len(term)+' ')
        found.append((pos,name,term))
    return sorted(found)

def subject(q,hits):
    if not hits:return q
    s=flat(q)
    for _,name,term in sorted(hits,key=lambda t:-len(t[2])):
        for t in [flat(name),term,*ALIASES.get(name,())]:
            if t not in ('filosofia concreta','lulismo','concretismo','suarezianismo','tomismo'):
                s=re.sub(r'\b'+re.escape(t)+r'\b',' ',s)
    s=' '.join(s.split())
    s=re.sub(r'^(?:(?:o que|como|que|diz|dizem|pensa|pensam|define|definem|entende|entendem|ensina|defende|sobre|acerca|da|do|das|dos|no|na|o|a|as|os|e|com|em|por|conceito|posicao|entre|segundo|para|de|visao|compare|comparar|explique|definicao|qual|relacao|diferenca|entre|ensinam|versus|vs)\s+)+','',s)
    s=re.sub(r'(?:\s+(?:segundo|em|entre|e|da|de|do|para|com|por|versus|vs))+$','',s)
    return s or q

LEX={
 'beleza':('belleza','pulchritudo'),'objetiva':('objetiva','objectiva'),
 'essencia':('esencia','essentia'),'existencia':('existencia','existentia'),'analogia':('analogia','analogia'),
 'ente':('ente','ens'),'ser':('ser','esse'),'distincao':('distincion','distinctio'),'real':('real','realis'),
 'substancia':('sustancia','substantia'),'acidente':('accidente','accidens'),'potencia':('potencia','potentia'),
 'ato':('acto','actus'),'verdade':('verdad','veritas'),'liberdade':('libertad','libertas'),
 'intelecto':('entendimiento','intellectus'),'vontade':('voluntad','voluntas'),'amor':('amor','amor'),
 'bondade':('bondad','bonitas'),'bem':('bien','bonum'),'deus':('dios','deus'),'criacao':('creacion','creatio'),
 'direito':('derecho','ius'),'natural':('natural','naturalis'),'lei':('ley','lex'),'justica':('justicia','iustitia'),
 'virtude':('virtud','virtus'),'avareza':('avaricia','avaritia'),'pecado':('pecado','peccatum'),
 'propriedade':('propiedad','dominium'),'preco':('precio','pretium'),'justo':('justo','iustum'),
 'fe':('fe','fides'),'razao':('razon','ratio'),'conhecimento':('conocimiento','scientia'),
 'universal':('universal','universale'),'materia':('materia','materia'),'forma':('forma','forma'),
 'causa':('causa','causa'),'alma':('alma','anima'),'arte':('arte','ars'),'logica':('logica','logica'),
 'demonstracao':('demostracion','demonstratio'),'sabedoria':('sabiduria','sapientia')}
def translations(q):
    terms=[t for t in flat(q).split() if t not in {'o','a','os','as','e','entre','do','de','da','no','na','dos','das','em','um','uma','sobre'}]
    if not terms or not all(t in LEX for t in terms):return {}
    return {lang:' '.join(LEX[t][j] for t in terms) for j,lang in enumerate(('es','la'))}

PREFER=[
 ('metafisica|ente|essencia|substancia|potencia|existencia|escolastica|ontologia','suarez|ferreira dos santos|lulio|lossada|urraburu|aquino|dupasquier'),
 ('logica|categorias|silogismo|universal','lossada|urraburu|aristoteles|porfirio|ferreira dos santos'),
 ('lulismo|lulio|llull|ars magna','lulio|bonner|bove'),
 ('teologia|pecado|avareza|sacramento|biblia|fe|catecismo','igreja catolica|biblia|agostinho|augustine|aquino'),
 ('economia|mercado|preco|dinheiro|austriaca|libertarianismo','mises|rothbard|molina|mariana|laures|hoppe'),
 ('argumentativa|hoppe|autopropriedade','hoppe'),
 ('concretismo|esquematologia|simbolica','ferreira dos santos')]
def prioritize(rows,q):
    focus=[a for t,a in PREFER if re.search(r'\b('+t+r')\b',flat(q))]
    def rank(pair):
        i,r=pair
        return i-3.5*any(re.search(a,flat(r.get('author') or '')) for a in focus)
    return [r for _,r in sorted(enumerate(rows),key=rank)] if focus else rows

STYLES={
 'natural':'',
 'academic':'Apresente a questão, tese, evidências e limites documentais com rigor acadêmico.',
 'scholastic':'Estruture como quaestio disputata: questão, objeções, sed contra, respondeo e respostas às objeções.',
 'lullian':'Examine a questão pela Arte luliana. Identifique princípios, relações e combinações pertinentes. Não invente figuras ou atribuições.',
 'concrete':'Aplique a dialética concreta de Mário Ferreira dos Santos. Distinga aspectos, oposições e sua síntese sem confundir interpretação com citação.',
 'debate':'Reconstrua a versão mais forte da objeção, responda e indique o que permanece aberto.',
 'compare':'Compare ponto por ponto, separando o que cada autor afirma das suas inferências. Identifique autores sem fonte.',
 'exegesis':'Distinga texto bíblico, contexto, leitura patrística, comentário e juízo teológico. Identifique edições e versículos.'}
def guidance(style,log):
    return '\n'+STYLES.get(style,'')

def checks(answer,rows):
    nums={int(x) for x in re.findall(r'\[(\d{1,5})\]',answer)}
    cited=[s for s in rows if s['number'] in nums]
    return f"{len(cited)}/{len(rows)} fontes citadas · {sum(bool(s.get('section') or s.get('full_page')) for s in cited)} com passagem recuperada · cobertura de referências, sem garantia de veracidade."

def work_label(r,title):
    return " · ".join(dict.fromkeys(x for x in (r.get("author"),r.get("book"),r.get("ref"),title,r.get("bibliography")) if x))

def page(title):
    match=re.search(r"p[áa]gina\s+(\d+)",title,re.I)
    return int(match[1]) if match else 1

def book_in(catalog,text,author=""):
    q=flat(text)
    titles={r["book"] for r in catalog if r.get("book") and (not author or r.get("author")==author)
            and len(flat(r["book"]))>=9 and inside(q,flat(r["book"]))}
    return max(titles,key=len,default="")

# Search technical expressions as units. In particular, "matéria prima" can
# designate an economic input or a metaphysical principle.
TECHNICAL={
    "ato entitativo":("acto entitativo","actus entitativus","entitative act"),
    "ato formal":("acto formal","actus formalis","formal act"),
    "potência subjetiva":("potencia subjetiva","potentia subiectiva","subjective potency"),
    "potência objetiva":("potencia objetiva","potentia obiectiva","objective potency"),
    "forma substancial":("forma sustancial","forma substantialis","substantial form"),
    "distinção real":("distincion real","distinctio realis","real distinction"),
}
def technical(text):
    q=flat(text)
    q=re.sub(r'\b(?:acto|ato)s? entitativ[oa]s?\b','ato entitativo',q)
    return next((k for k,v in TECHNICAL.items() if any(inside(q,flat(t)) for t in (k,*v))),"")

def metaphysics(text):
    return bool(technical(text) or re.search(r'\b(?:analogia do ente|hilemorfismo|metafisica|escolastica|quididade|substancia primeira|ato e potencia|potencia e ato)\b',flat(text)))

def match_passage(text,key,question):
    normalized=normalize(text)
    hits=[]
    for variant in (key,*TECHNICAL[key]):
        pattern=r'\b'+r'[\W_]+'.join(flat(variant).split())+r'\b'
        for m in re.finditer(pattern,normalized):
            around=normalized[max(0,m.start()-350):m.end()+380]
            # Require the subject near the predicate, not just in book metadata.
            if 'materia prima' in flat(question) and not re.search(r'\b(materi\w*|matter)\b',around):continue
            score=1
            if re.search(r'\b(digo|afirmo|respondo|respondeo|sostengo|dicendum|concluyo|concluo)\b',around):score+=4
            if re.search(r'\b(imperfecto|imperfeito|relativo|relativus|incompleto|incompleta|imperfeito)\b',around):score+=2
            if re.search(r'\b(segundo alguns|otros dicen|otros citados|oponentes|objecion)\b',around):score-=1
            if re.search(r"\b(imperfecto|imperfeito|incompleto)\s+(?:y|e)\s+relativo\b",around):score+=3
            if re.search(r"\b(esta opinion|esta opiniao|hanc opinionem|segun esta posicion)\b",around):score-=3
            hits.append((score,m.start()))
    return max(hits,default=None)

def unsupported(answer,rows):
    available=' '.join(flat(str(r.get(k) or '')) for r in rows for k in ('author','title','book','excerpt'))
    issues=[]
    for _,name,term in detect([{'author':r.get('author','')} for r in rows],answer):
        if not any(inside(available,flat(t)) for t in (name,term,*ALIASES.get(name,()))):
            clauses=[flat(t) for t in re.split(r'[.!?;\n]',answer) if inside(flat(t),term)]
            if clauses and all(re.search(r'\b(nao (?:encontrei|localizei|disponho de|tenho|posso confirmar|ha) (?:\w+ ){0,3}(?:fontes?|passagens?|textos?|trechos?|evidencias?|testemunhos?|referencias?)|sem (?:uma )?(?:fonte|passagem|texto)|falta (?:a |uma )?(?:fonte|passagem|texto))\b',t)
                               and not re.search(r'\b(segundo|afirma|ensina|sustenta|defende|nega|escreve|demonstra)\b',t) for t in clauses):
                continue
            issues.append('Autor ausente das fontes · '+name)
    for title in re.findall(r'(?:obra|tratado|livro|escrito)\s+["“«*]([^"”»*\n]{5,125})',answer,re.I):
        if flat(title) not in available:issues.append("Título sem confirmação nas fontes.")
    return issues
