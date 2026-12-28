"""Tradução local de consultas do acervo. Os filtros continuam literais."""
import asyncio
import re
import academic_translation
import bibliography
import works
from index_works import norm

TITLES={pt:en for _,pt,en in bibliography.TITLES}
TITLES.update({
    'anatomia do estado':'anatomy of the state',
    'etica da liberdade':'the ethics of liberty',
    'a divisao do trabalho':'division of labor',
    'divisao do trabalho':'division of labor',
    'o vicio da avareza':'the vice of avarice',
    'vicio da avareza':'vice of avarice',
    'livre arbitrio':'free will',
    'graca divina':'divine grace',
    'lei natural':'natural law',
    'bem comum':'common good',
    'justica distributiva':'distributive justice',
    'virtudes teologais':'theological virtues',
    'substancia e acidentes':'substance and accidents',
    'ato e potencia':'act and potency',
    'teoria do dinheiro e do credito':'the theory of money and credit',
})
EN_STOP=set('a an and are as at be by do does for from how in is it of on or the to what when where which who why with s'.split())
SPELLING={'labour':'labor','behaviour':'behavior','organisation':'organization',
          'civilisation':'civilization','honour':'honor','defence':'defense',
          'judgement':'judgment','neighbour':'neighbor','favour':'favor'}
SPELLING.update({v:k for k,v in SPELLING.items()})
_locks=[asyncio.Lock() for _ in range(16)]

def terms(text):
    words=norm(text).split()
    return list(dict.fromkeys(w for w in words if w not in EN_STOP))[:16]

def variants(word):
    return (word,SPELLING[word]) if word in SPELLING else (word,)

def is_reference(q,book):
    return bool(works.biblia.reference(q,book) or works.reference(q)[0] or
                re.fullmatch(r'[\w-]+(?:\.[\w-]+)+',q) or '§' in q or
                re.search(r'\b(?:capitulo|chapter|cap|pagina|pag|paragrafo|cic|catecismo)\s*(?:\d+|[ivxl]+)\b',norm(q)))

def literal(q,query):
    key=norm(q)
    return (not query.advanced.translate or query.advanced.mode=='exact' or
            not key or not re.search('[a-z]',key) or key in works.ENTE|works.THOMAS or
            key in TITLES.values() or key in ('suma teologica','summa theologiae','suma de teologia') or
            key in works.biblia.ALIASES or is_reference(q,query.book) or
            '://' in q or '"' in q or '“' in q or '”' in q)

def author_matches(text,authors):
    def resolve(name):
        key=norm(bibliography.canonical(name.strip()))
        exact={a for a in authors if norm(a)==key}
        if exact:return exact
        return {a for a in authors if norm(a).endswith(' '+key) and
                not norm(a).startswith(('instituto ','fundacao ','editora '))}
    s=re.sub(r'^(?:livros|obras)\s+(?:de|do|da)\s+','',text.strip(),flags=re.I)
    direct=resolve(s)
    if direct:return direct
    names=re.split(r'\s*(?:[,;&+]|\s+e\s+)\s*',s,flags=re.I)
    found=[resolve(n) for n in names if n.strip()]
    return set().union(*found) if found and all(found) else set()

def is_author(q):
    authors={bibliography.canonical(x['author']) for x in works.options() if x['author']}
    return bool(author_matches(q,authors))

async def translate(q,query,cache):
    if literal(q,query):return {}
    text=' '.join(q.split())
    key=text.casefold()
    async with _locks[hash(key)%len(_locks)]:
        hit=cache.get(key)
        if hit is not None:return hit
        if await asyncio.to_thread(is_author,text):
            result={}
        elif norm(text) in TITLES:
            result={'english':TITLES[norm(text)],'method':'glossário'}
        else:
            try:
                result=await academic_translation.translate(text)
                en=' '.join(result['english'].split()).strip(' .?!')
                if (not terms(en) or norm(en)==norm(text) or len(en)>600 or
                    len(en.split())>2*len(text.split())+6):
                    result={}
                else:
                    result={'english':en,'method':result['method']}
            except (RuntimeError,ValueError,KeyError,TypeError,AttributeError,TimeoutError,OSError):
                return {'warning':'Tradutor local indisponível. Busca mantida no idioma original.'}
        cache.put(key,result,3600)
        return result
