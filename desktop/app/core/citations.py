"""Portable reference parsing for both the desktop client and the local catalog."""
import re
import unicodedata

def fold(s):
    return ' '.join(''.join(c for c in unicodedata.normalize('NFD',s.lower()) if not unicodedata.combining(c)).split())

BOOKS = ['Gênesis', 'Êxodo', 'Levítico', 'Números', 'Deuteronômio', 'Josué', 'Juízes', 'Rute', 'I Samuel', 'II Samuel', 'I Reis', 'II Reis', 'I Crônicas', 'II Crônicas', 'Esdras', 'Neemias', 'Tobias', 'Judite', 'Ester', 'Jó', 'Salmos', 'I Macabeus', 'II Macabeus', 'Provérbios', 'Eclesiastes', 'Cântico dos Cânticos', 'Sabedoria', 'Eclesiástico', 'Isaías', 'Jeremias', 'Lamentações', 'Baruc', 'Ezequiel', 'Daniel', 'Oséias', 'Joel', 'Amós', 'Abdias', 'Jonas', 'Miquéias', 'Naum', 'Habacuc', 'Sofonias', 'Ageu', 'Zacarias', 'Malaquias', 'São Mateus', 'São Marcos', 'São Lucas', 'São João', 'Atos dos Apóstolos', 'Romanos', 'I Coríntios', 'II Coríntios', 'Gálatas', 'Efésios', 'Filipenses', 'Colossenses', 'I Tessalonicenses', 'II Tessalonicenses', 'I Timóteo', 'II Timóteo', 'Tito', 'Filêmon', 'Hebreus', 'São Tiago', 'I São Pedro', 'II São Pedro', 'I São João', 'II São João', 'III São João', 'São Judas', 'Apocalipse']
TOTAL = [50, 40, 27, 36, 34, 24, 21, 4, 31, 24, 22, 25, 29, 36, 10, 13, 14, 16, 16, 42, 150, 16, 15, 31, 12, 8, 19, 51, 66, 52, 5, 6, 48, 14, 14, 4, 9, 1, 4, 7, 3, 3, 3, 2, 14, 3, 28, 16, 24, 21, 28, 16, 16, 13, 6, 6, 4, 4, 5, 3, 6, 4, 3, 1, 13, 5, 5, 3, 5, 1, 1, 1, 22]
ABBR='gn ex lv nm dt js jz rt 1sm 2sm 1rs 2rs 1cr 2cr esd ne tb jt est job sl 1mc 2mc pr ecl ct sb eclo is jr lm br ez dn os jl am ab jn mq na hab sf ag zc ml mt mc lc jo at rm 1cor 2cor gl ef fl cl 1ts 2ts 1tm 2tm tt fm hb tg 1pd 2pd 1jo 2jo 3jo jd ap'.split()
EN='Genesis Exodus Leviticus Numbers Deuteronomy Joshua Judges Ruth 1Samuel 2Samuel 1Kings 2Kings 1Chronicles 2Chronicles Ezra Nehemiah Tobit Judith Esther Job Psalms 1Maccabees 2Maccabees Proverbs Ecclesiastes Song_of_Solomon Wisdom Sirach Isaiah Jeremiah Lamentations Baruch Ezekiel Daniel Hosea Joel Amos Obadiah Jonah Micah Nahum Habakkuk Zephaniah Haggai Zechariah Malachi Matthew Mark Luke John Acts Romans 1Corinthians 2Corinthians Galatians Ephesians Philippians Colossians 1Thessalonians 2Thessalonians 1Timothy 2Timothy Titus Philemon Hebrews James 1Peter 2Peter 1John 2John 3John Jude Revelation'.split()
ALIASES={'Salmo':'sl','Psalm':'sl','Ps':'sl','Eccl':'ecl','Matt':'mt','Rom':'rm','Gal':'gl','Eph':'ef','Col':'cl','Heb':'hb','Prov':'pr','Gen':'gn','Eccli':'eclo','Jn':'jo'}
for name,key,en in zip(BOOKS,ABBR,EN,strict=True):
    for alias in (name,name.replace('São ',''),key,en.replace('_',' ')):
        for word in (alias,fold(alias)):
            prefix=re.match(r'^(iii |ii |i |[123])(.+)',word,re.I)
            if prefix:
                for pre in (key[0],'I'*int(key[0])):
                    ALIASES[pre+' '+prefix[2]]=key
                    ALIASES[pre+prefix[2]]=key
            else:ALIASES[word]=key
ALIASES['jo']='jo'
lookup={s.casefold():k for s,k in ALIASES.items()}
lookup['jó']='job'
names='|'.join(re.escape(s) for s in sorted(lookup,key=len,reverse=True))
VERSE=re.compile(r'(?<!\w)('+names+r')\.?\s*(\d{1,3})\s*[:,]\s*(\d{1,3})(?:\s*[-–—]\s*(?:(\d{1,3})\s*[:,]\s*)?(\d{1,3}))?(?!\d)',re.I)
DOC=re.compile(r'\b(?:CIC|Catecismo)\s*§?\s*(\d{1,4})\b|\bST\.(?:II-II|I-II|I{1,3})\.Q\d+(?:\.A\d+)?\b',re.I)
def passages(text):
    for m in VERSE.finditer(text):
        k=lookup.get(m[1].casefold())
        if not k:continue
        a,b,c,d=int(m[2]),int(m[3]),int(m[4] or m[2]),int(m[5] or m[3])
        if not (1<=a<=c<=TOTAL[ABBR.index(k)] and b and d and (a<c or b<=d)):continue
        yield dict(key=k,book=BOOKS[ABBR.index(k)],chapter=a,verse=b,last=c,end=d,label=m[0],offset=m.start())
SUMMA=re.compile(r'\b(II-II|I-II|III|II|I)\s*[,.;]?\s*(?:q(?:uestão|uestao)?)\.?\s*(\d{1,3})(?:\s*[,.;]?\s*a(?:rt(?:igo)?)?\.?\s*(\d{1,2}))?\b',re.I)
def scholastic(text):
    for m in SUMMA.finditer(text):
        yield m.start(),f'ST.{m[1].upper()}.Q{m[2]}'+('.A'+m[3] if m[3] else '')

def references(text):
    found=[(v['offset'],v['label']) for v in passages(text)]
    found.extend((m.start(),'CIC '+m[1] if m[1] else m[0].upper()) for m in DOC.finditer(text))
    found.extend(scholastic(text))
    return list(dict.fromkeys(s for _,s in sorted(found)))[:8]

ENTITIES=[
    (r'\bhoppe(?:an[ao]s?)?\b','Hans-Hermann Hoppe'),
    (r'\brothbard(?:ian[ao]s?)?\b','Murray Rothbard'),
    (r'\bmises(?:ian[ao]s?)?\b','Ludwig von Mises'),
    (r'\b(?:tomis(?:ta[s]?|mo)|(?:sao |santo )?tomas de aquino|santo tomas|aquinas)\b','São Tomás de Aquino'),
    (r'\b(?:agostin(?:ho|ian[ao]s?)|augustine)\b','Santo Agostinho'),
    (r'\b(?:aristoteles|aristotelic[ao]s?)\b','Aristóteles'),
    (r'\b(?:catecismo|cic)\b','Catecismo da Igreja Católica'),
    (r'\b(?:summa theologica|summa theologiae|suma teologica)\b','Suma Teológica'),
    (r'\bcatena aurea\b','Catena Áurea'),
    (r'\betica argumentativa\b','Ética argumentativa'),
    (r'\bpropriedade privada\b','Propriedade privada'),
    (r'\b(?:avareza|avaritia|avarice)\b','Avareza'),
    (r'\b(?:escola austriaca|austrian school)\b','Escola Austríaca'),
]
def expand(text):
    flat=fold(text)
    for pattern,name in ENTITIES[:6]:
        if re.fullmatch(pattern,flat):return name
    for pattern,surname in [(r'\bhoppean[ao]s?\b','Hoppe'),(r'\brothbardian[ao]s?\b','Rothbard'),
                             (r'\bmis[e]sian[ao]s?\b','Mises'),(r'\bagostinian[ao]s?\b','Agostinho'),
                             (r'\btomistas?\b','Tomás de Aquino')]:
        text=re.sub(pattern,surname,text,flags=re.I)
    return text
