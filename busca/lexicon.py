"""Dicionários da Victorique. O índice local não registra as consultas."""
import re,sqlite3,unicodedata,zlib
from contextlib import closing
from pathlib import Path
from app.rede import PROXY
from urllib.parse import quote

FILE=Path(__file__).with_name('dicionarios.sqlite3')
OFFLINE=FILE.with_name('dicionarios-offline.sqlite3')
LIRIO='https://www.liriocatolico.com.br/'
API={'mario':'dicionario_filosofico_mario_ferreira','lat':'dicionario_latim_ptbr','aulete':'dicionario_aulete'}
SOURCES={
 'mario':('Dicionário de Filosofia · Mário Ferreira dos Santos','PT','Filosofia',LIRIO+API['mario']+'/'),
 'nova':('Filosofia Moral e Política · NOVA de Lisboa','PT','Filosofia','https://www.dicionariofmp-ifilnova.pt/todos-artigos/'),
 'politica':('Dicionário de Política · Galvão de Sousa, Garcia e Carvalho','PT','Política','https://archive.org/details/DicionrioDePoltica'),
 'enc':('Enciclopédia Católica · Lírio Católico','PT / EN','Teologia',LIRIO+'enciclopedia/'),
 'schutz':('Thomas-Lexikon · Ludwig Schütz','LA → DE','Filosofia','https://www.corpusthomisticum.org/tl.html'),
 'ittb':('Index Thomisticus · Treebank','LA','Filosofia','https://www.corpusthomisticum.org/it/'),
 'sep':('Stanford Encyclopedia of Philosophy','EN','Filosofia','https://plato.stanford.edu/contents.html'),
 'iep':('Internet Encyclopedia of Philosophy','EN','Filosofia','https://iep.utm.edu/'),
 'dtc':('Dictionnaire de théologie catholique · Vacant, Mangenot e Amann','FR','Teologia','https://fr.wikisource.org/wiki/Dictionnaire_de_th%C3%A9ologie_catholique'),
 'cee':('Concise Encyclopedia of Economics','EN','Economia','https://www.econlib.org/cee-archive-by-title/'),
 'lat':('Latim–Português · Lírio Católico','LA → PT','Latim',LIRIO+API['lat']+'/'),
 'faria':('Dicionário Latino-Português · Ernesto Faria','LA → PT','Latim','https://www.dicionariolatino.com/'),
 'lewis':('A Latin Dictionary · Lewis & Short','LA → EN','Latim','https://logeion.uchicago.edu/'),
 'du':('Glossarium mediæ et infimæ latinitatis · Du Cange','LA','Latim','https://ducange.enc.sorbonne.fr/'),
 'lsj':('A Greek-English Lexicon · Liddell, Scott & Jones','GRC → EN','Grego','https://logeion.uchicago.edu/'),
 'aulete':('Caldas Aulete · Lírio Católico','PT','Português',LIRIO+API['aulete']+'/'),
 'aberto':('Dicionário Aberto · Cândido de Figueiredo','PT','Português','https://dicionario-aberto.net/'),
 'novo':('Novo Dicionário da Língua Portuguesa · Gutenberg','PT','Português','https://www.gutenberg.org/ebooks/31552'),
 'kai':('Wikcionário · Kaikki','PT / LA / GRC / EN','Multilíngue','https://kaikki.org/ptwiktionary/'),
 'usp':('Dicionário Etimológico da Língua Portuguesa · USP','PT','Português','https://delpo.prp.usp.br/'),
}
def key(s):
    s=unicodedata.normalize('NFKD',s.casefold().replace('æ','ae').replace('œ','oe'))
    return ' '.join(re.findall(r'[^\W_]+',''.join(c for c in s if not unicodedata.combining(c))))
def connect():
    db=sqlite3.connect(FILE.as_uri()+'?mode=ro',uri=True,timeout=2)
    db.row_factory=sqlite3.Row
    if OFFLINE.exists():
        db.execute('attach database ? as offline',(OFFLINE.as_uri()+'?mode=ro',))
        if db.execute("select 1 from offline.sqlite_master where name='stats'").fetchone():
            db.executescript("""
              create temp view entry as select * from main.entry union all select * from offline.extra;
              create temp view terms as select * from main.terms union all select * from offline.aliases;
            """)
    return db

def attached(db):
    return db.execute("select 1 from sqlite_temp_master where name='entry'").fetchone() is not None

def sources():
    with closing(connect()) as db:
        counts=dict(db.execute('select * from counts'))
        cached={}
        totals={}
        if attached(db):
            cached=dict(db.execute('select * from offline.stats'))
            totals=dict(db.execute("select k, v from offline.meta where k!='stamp'"))
            counts['dtc']+=db.execute('select count(*) from offline.extra').fetchone()[0]
    return [dict(id=k,offline=cached.get(k,0),queued=totals.get(k),name=s[0],lang=s[1],area=s[2],url=s[3],n=counts.get(k,0)) for k,s in SOURCES.items()]

def english(text):
    """Only unambiguous, reversible Portuguese lemmas can precede the translator."""
    if len(text)<3 or not text.isalpha() or text.isupper() or not FILE.exists():return ''
    try:
        with closing(connect()) as db:
            k=key(text)
            words=db.execute("""select distinct target from gloss where k=? and lang='pt' and dst='en' limit 2""",(k,)).fetchall()
            if len(words)!=1:return ''
            word=words[0][0]
            if not word.isascii() or not word.isalpha() or k==word:return ''
            back=db.execute("select distinct target from gloss where k=? and lang='en' and dst='pt' limit 2",(word,)).fetchall()
            if len(back)!=1 or back[0][0]!=k:return ''
            if not db.execute("select 1 from terms where k=? and rank=0 and src in ('novo','aberto','aulete')",(k,)).fetchone():return ''
            return word
    except sqlite3.Error:return ''

def greek(k):
    for latin,char in [('ph','φ'),('th','θ'),('ch','χ'),('kh','χ'),('ps','ψ'),('ou','ου'),('rh','ρ')]:
        k=k.replace(latin,char)
    return k.removeprefix('h').translate(str.maketrans('abgdezhtiklmnxoprsyfwcu','αβγδεζητικλμνξοπρσυφωκυ'))

def entry_url(src,title,url):
    if url:return url
    if src=='kai':return 'https://pt.wiktionary.org/wiki/'+quote(title.replace(' ','_'),safe='')
    return SOURCES[src][3]

def row(r,full=False,db=None):
    src=r['src']
    name,lang,area,_=SOURCES[src]
    local=None
    if db is not None and r['url'] and attached(db):
        local=db.execute("select body,saved from offline.job where url=? and body is not null",(r['url'],)).fetchone()
    blob=local[0] if local else r['body']
    text=zlib.decompress(blob).decode() if blob else ''
    if src=='mario':name+=' · Lírio Católico'
    if src=='dtc':name+=' · Wikisource'
    if src=='cee':name+=' · Econlib'
    if src=='sep':name+=' · Stanford University'

    return dict(id=r['id'],src=src,name=name,lang=lang,label=r['label'],area=area,
                title=r['title'],url=entry_url(src,r['title'],r['url']),
                body=text if full else text[:265]+('…' if len(text)>265 else ''),
                expand=len(text)>265,remote=src in API and not local,offline=bool(local),saved=local[1] if local else None)

def search(text,src='',page=1,expand=True,language='pt-BR'):
    import academic_translation as tr
    k=key(text)
    if not k:return dict(rows=[],translations=[],more=False)
    with closing(connect()) as db:
        translations=[]
        def add(lang,word):
            if key(word)!=k and (lang,key(word)) not in {(i['lang'],key(i['word'])) for i in translations}:
                translations.append(dict(lang=lang,word=word))
        if k in tr.GLOSSARY:add('EN',tr.GLOSSARY[k])
        for lang,word in db.execute("""select dst,word from gloss where k=? and dst in ('en','pt','la','grc','fr','de')
            order by case dst when 'en' then 0 when 'pt' then 1 when 'la' then 2 when 'grc' then 3 else 4 end limit 80""",(k,)):
            if sum(i['lang']==lang.upper() for i in translations)<3:add(lang.upper(),word)
        # Recover the original Portuguese spelling for Latin, Greek and English lookups.
        reverse=[k]
        if re.fullmatch('[a-z]+',k):reverse.append(greek(k))
        for v in reverse:
            for gloss, in db.execute("select distinct k from gloss where target=? and lang='pt' limit 6",(v,)):
                term=db.execute("select title from main.terms as terms join main.entry as entry using(id,src) where terms.k=? and terms.src='kai' and entry.label like 'PT%' limit 1",(gloss,)).fetchone()
                if term and sum(t['lang']=='PT' for t in translations)<3:add('PT',term[0])
        forms=[(k,0)]
        if expand:forms.extend((key(t['word']),1) for t in translations if key(t['word']))
        candidates={}
        for term,tier in forms:
            variants={term}
            if re.fullmatch('[a-z]+',term):
                variants.add(term.replace('j','i').replace('v','u'))
                if not tier or src=='lsj':variants.add(greek(term))
            for v in variants:
                if not v:continue
                sql='select id,src,rank from terms where k=?'
                params=[v]
                if src:sql+=' and src=?';params.append(src)
                for rid,code,rank in db.execute(sql+' limit 1500',params):
                    if v!=term and code not in ('lsj','lat','du','lewis','ittb','schutz'):continue
                    weight=(rank==2)*3+tier+(rank==1)*.2
                    pref=int(language!='all' and ('PT' if language=='pt-BR' else 'EN') not in SOURCES[code][1])
                    score=(weight,pref,list(SOURCES).index(code),rid)
                    if rid not in candidates or score<candidates[rid][0]:candidates[rid]=(score,term,code)
        if len(candidates)<8 and len(k)>=2:
            sql='select id,src,k from terms where k>? and k<? and rank=0'
            params=[k,k+'\U0010ffff']
            if src:sql+=' and src=?';params.append(src)
            for rid,code,word in db.execute(sql+' order by k limit 120',params):
                candidates.setdefault(rid,((6,len(word),list(SOURCES).index(code),rid),word,code))
        editions={}
        if not src:
            # Gutenberg and Dicionário Aberto reproduce the same historical dictionary.
            same={}
            for rid,(_,_,code) in list(candidates.items()):
                if code not in ('aberto','novo'):continue
                name,content=db.execute('select k,body from entry where id=?',(rid,)).fetchone()
                identity=name,content
                if identity in same and same[identity][1]!=code:
                    editions[same[identity][0]]=SOURCES[code][3]
                    del candidates[rid]
                else:same[identity]=(rid,code)
        ordered=sorted(candidates,key=lambda rid:candidates[rid][0])
        # Show different dictionaries before multiple homonyms from a single source.
        seen={}
        def order(rid):
            score,term,code=candidates[rid]
            pair=code,score[0]
            n=seen.get(pair,0);seen[pair]=n+1
            return score[0],n,*score[1:]
        ordered.sort(key=order)
        out=[]
        for rid in ordered[(page-1)*18:page*18]:
            result=row(db.execute('select * from entry where id=?',(rid,)).fetchone(),db=db)
            if rid in editions:result['edition']=editions[rid]
            result['match']='prefix' if candidates[rid][0][0]==6 else 'translated' if candidates[rid][1]!=k else 'original'
            out.append(result)
        return dict(rows=out,translations=translations,more=len(ordered)>page*18,candidates=len(ordered))

def read(rid):
    with closing(connect()) as db:
        item=db.execute('select * from entry where id=?',(rid,)).fetchone()
        return row(item,True,db) if item else None

async def fetch(item=None,term=None):
    import httpx
    from lxml import html
    from urllib.parse import urlsplit
    if item is not None:
        src=item['src']
        if src not in API:raise ValueError('Fonte local')
        slug=urlsplit(item['url']).path.rstrip('/').rsplit('/',1)[-1]
        if not re.fullmatch(r'[\w%.-]+',slug) or slug in ('.','..'):raise ValueError('Verbete inválido')
        url=SOURCES[src][3]+'api/'+slug+'/data.html'
    else:
        url=SOURCES['faria'][3]+'search.php'
        if not term or len(term)>80 or not re.fullmatch(r"[\wÀ-ž ,.'-]+",term):raise ValueError('Informe um lema latino')
    async with httpx.AsyncClient(proxy=PROXY,trust_env=False,timeout=9,
                                 follow_redirects=False,headers={'User-Agent':'VictoriqueAcervo/1.0'}) as c:
        async with c.stream('GET' if item else 'POST',url,data=None if item else {'query':term}) as res:
            res.raise_for_status()
            data=bytearray()
            async for b in res.aiter_bytes():
                data.extend(b)
                if len(data)>2_000_000:raise ValueError('Resposta muito grande')
    if not data:return []
    tree=html.fromstring(bytes(data).decode('utf-8','replace'),parser=html.HTMLParser(no_network=True))
    for x in tree.xpath('//script|//style|//noscript'):x.drop_tree()
    clean=lambda node:' '.join(node.text_content().split())
    if item:
        if tree.xpath('//title|//nav'):raise ValueError('Verbete indisponível')
        content='\n\n'.join(clean(x) for x in tree.xpath('//p|//li[not(.//p)]')) or clean(tree)
        return [dict(item,body=content[:120000])]
    rows=[]
    for link in tree.xpath('//li/a[h3 and h4]'):
        path=link.get('href','')
        if not re.fullmatch(r'pagina/\d+\.pdf',path):continue
        rows.append(dict(title=clean(link.find('h3')),body=clean(link.find('h4'))[:20000],
                         url=SOURCES['faria'][3]+path,name=SOURCES['faria'][0],lang='LA → PT',src='faria'))
    return rows[:15]
