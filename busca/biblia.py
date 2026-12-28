"""Public book and chapter navigation for the Ave-Maria edition only."""
import re
from index_works import norm, clean

ROOT = 'https://www.bibliacatolica.com.br/biblia-ave-maria/'
NAME = 'Bíblia Católica · Ave-Maria'
EDITION = 'Bíblia Ave-Maria'
BOOKS = {
    'Gênesis': ('genesis', 50),
    'Êxodo': ('exodo', 40),
    'Levítico': ('levitico', 27),
    'Números': ('numeros', 36),
    'Deuteronômio': ('deuteronomio', 34),
    'Josué': ('josue', 24),
    'Juízes': ('juizes', 21),
    'Rute': ('rute', 4),
    'I Samuel': ('i-samuel', 31),
    'II Samuel': ('ii-samuel', 24),
    'I Reis': ('i-reis', 22),
    'II Reis': ('ii-reis', 25),
    'I Crônicas': ('i-cronicas', 29),
    'II Crônicas': ('ii-cronicas', 36),
    'Esdras': ('esdras', 10),
    'Neemias': ('neemias', 13),
    'Tobias': ('tobias', 14),
    'Judite': ('judite', 16),
    'Ester': ('ester', 16),
    'Jó': ('jo', 42),
    'Salmos': ('salmos', 150),
    'I Macabeus': ('i-macabeus', 16),
    'II Macabeus': ('ii-macabeus', 15),
    'Provérbios': ('proverbios', 31),
    'Eclesiastes': ('eclesiastes', 12),
    'Cântico dos Cânticos': ('cantico-dos-canticos', 8),
    'Sabedoria': ('sabedoria', 19),
    'Eclesiástico': ('eclesiastico', 51),
    'Isaías': ('isaias', 66),
    'Jeremias': ('jeremias', 52),
    'Lamentações': ('lamentacoes', 5),
    'Baruc': ('baruc', 6),
    'Ezequiel': ('ezequiel', 48),
    'Daniel': ('daniel', 14),
    'Oséias': ('oseias', 14),
    'Joel': ('joel', 4),
    'Amós': ('amos', 9),
    'Abdias': ('abdias', 1),
    'Jonas': ('jonas', 4),
    'Miquéias': ('miqueias', 7),
    'Naum': ('naum', 3),
    'Habacuc': ('habacuc', 3),
    'Sofonias': ('sofonias', 3),
    'Ageu': ('ageu', 2),
    'Zacarias': ('zacarias', 14),
    'Malaquias': ('malaquias', 3),
    'São Mateus': ('sao-mateus', 28),
    'São Marcos': ('sao-marcos', 16),
    'São Lucas': ('sao-lucas', 24),
    'São João': ('sao-joao', 21),
    'Atos dos Apóstolos': ('atos-dos-apostolos', 28),
    'Romanos': ('romanos', 16),
    'I Coríntios': ('i-corintios', 16),
    'II Coríntios': ('ii-corintios', 13),
    'Gálatas': ('galatas', 6),
    'Efésios': ('efesios', 6),
    'Filipenses': ('filipenses', 4),
    'Colossenses': ('colossenses', 4),
    'I Tessalonicenses': ('i-tessalonicenses', 5),
    'II Tessalonicenses': ('ii-tessalonicenses', 3),
    'I Timóteo': ('i-timoteo', 6),
    'II Timóteo': ('ii-timoteo', 4),
    'Tito': ('tito', 3),
    'Filêmon': ('filemon', 1),
    'Hebreus': ('hebreus', 13),
    'São Tiago': ('sao-tiago', 5),
    'I São Pedro': ('i-sao-pedro', 5),
    'II São Pedro': ('ii-sao-pedro', 3),
    'I São João': ('i-sao-joao', 5),
    'II São João': ('ii-sao-joao', 1),
    'III São João': ('iii-sao-joao', 1),
    'São Judas': ('sao-judas', 1),
    'Apocalipse': ('apocalipse', 22),
}

def url(book,chapter):
    slug,total=BOOKS[book]
    if not 1<=chapter<=total:raise ValueError('Capítulo inexistente')
    return f'{ROOT}{slug}/{chapter}/'

ALIASES={}
for book in BOOKS:
    key=norm(book)
    ALIASES[key]=book
    key=key.replace('sao ','')
    ALIASES[key]=book
    for prefix,no in [('iii ','3 '),('ii ','2 '),('i ','1 ')]:
        if key.startswith(prefix):ALIASES[no+key[len(prefix):]]=book
for book,abbr in zip(BOOKS, 'gn ex lv nm dt js jz rt 1sm 2sm 1rs 2rs 1cr 2cr esd ne tb jt est job sl 1mc 2mc pr ecl ct sb eclo is jr lm br ez dn os jl am ab jn mq na hab sf ag zc ml mt mc lc jo at rm 1cor 2cor gl ef fl cl 1ts 2ts 1tm 2tm tt fm hb tg 1pd 2pd 1jo 2jo 3jo jd ap'.split(),strict=True):
    ALIASES[abbr]=book
    ALIASES[re.sub(r'^(\d)',r'\1 ',abbr)]=book
ALIASES['salmo']='Salmos'

def reference(q,selected=''):
    m=re.fullmatch(r'(?:(.*?[^\d\s.,:])\s*\.?\s*)?(\d{1,3})(?:\s*[:,.]\s*(\d{1,3}))?',q.strip())
    if not m:return None
    prefix=(m[1] or '').strip()
    name=norm(prefix)
    if selected and name in ('','cap','capitulo'): book=selected
    elif prefix.casefold()=='jó':book='Jó'
    else:book=ALIASES.get(name)
    if not book or book not in BOOKS or selected and selected!=book:return None
    return book,int(m[2]),int(m[3]) if m[3] else None

def parse(tree,book,chapter,*,gaps=None):
    title=norm(tree.xpath('string(//title)'))
    heading=norm(tree.xpath('string(//h1)'))
    if 'biblia ave maria' not in title or heading!=norm(f'{book} {chapter}'):
        raise ValueError('Tradução ou capítulo divergente')
    verses=[]
    last=0
    for node in tree.xpath('//h1[1]/following::*[self::p or self::h2 or self::h3 or self::hr]'):
        if verses and node.tag!='p':break
        line=clean(''.join(node.itertext()).replace('\u00ad',''))
        m=re.match(r'^(\d{1,3})\s*[.]\s*(.+)',line)
        if not m:continue
        n=int(m[1])
        if n!=last+1:
            if gaps is None or n<=last or n>200:
                raise ValueError('Sequência incompleta de versículos')
            gaps.append(str(last+1) if n==last+2 else f"{last+1}–{n-1}")
        last=n
        verses.append(f'{n}. {m[2]}')
    if len(verses)<2:raise ValueError('Versículos ausentes')
    return '\n\n'.join(verses)

def browse(db,book,chapter=None,verse=None):
    if not book:
        return [external(name,1,None,True) for name in BOOKS]
    total=BOOKS[book][1]
    if chapter is not None and not 1<=chapter<=total or verse==0:return []
    local={x['seq']:x for x in db.execute('SELECT * FROM sections WHERE book=?',(book,))}
    out=[]
    for n in ([chapter] if chapter else range(1,total+1)):
        x=local.get(n)
        if not x:
            out.append(external(book,n,verse))
            continue
        passage=x['body']
        target=re.search(rf'(?m)^{verse}\. ',passage) if verse else None
        if verse and not target:
            if '[lacunas:' in x['title']:
                missing=external(book,n,verse)
                missing['snippet']=f'Versículo {verse} ausente na fonte. Conferir o capítulo original.'
                out.append(missing)
            continue
        start=target.start() if target else 0
        out.append(dict(section=x['id'],book=book,language='pt',author=EDITION,source=NAME,
            title=(x['title'] if '[lacunas:' in x['title'] and not verse else f'{book} {n}'+(f',{verse}' if verse else '')),kind='Capítulo',ref=x['ref'],
            snippet=passage[start:start+390],offset=start,marks=[str(verse)] if verse else [],
            url=x['url'],engine=NAME,engines=[NAME]))
    return out

def external(book,n,verse=None,overview=False):
    label=book if overview else f'{book} {n}'+(f',{verse}' if verse else '')
    note=(f'{BOOKS[book][1]} capítulos' if BOOKS[book][1]>1 else '1 capítulo') if overview else 'Abrir o capítulo na Bíblia Católica Online'
    if verse:note+=f' e consultar o versículo {verse}'
    return dict(title=label,book=book,source=NAME,language='pt',external_bible=True,
                url=url(book,n),engine=NAME,engines=[NAME],snippet=note)
