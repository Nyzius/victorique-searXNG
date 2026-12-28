"""Rebuild the private index from local editions. No network or script execution."""
import hashlib, json, os, posixpath, re, sqlite3, subprocess, zipfile
from pathlib import Path
from urllib.parse import unquote
from lxml import etree, html
from html import unescape
import unicodedata

ROOT=Path(__file__).resolve().parent
STORE=ROOT/'acervo'
DB=ROOT/'obras.sqlite3'
FC='https://freecapitalists.org'
BR='https://rothbardbrasil.com/'
AQ='https://aquinas.cc/la/pt/~'
SOURCES={'fc':'FreeCapitalists','irb':'Instituto Rothbard Brasil','imb':'Instituto Mises Brasil',
         'la':'LibertyArchive.net','aq':'Aquinas.cc','ih':'Instituto Hoppe'}
EDITIONS={
 'etica.epub':('A Ética da Liberdade','Murray N. Rothbard','a-etica-da-liberdade/'),
 'acao-pt.epub':('Ação Humana','Ludwig von Mises','acao-humana-um-tratado-de-economia-42/'),
 'democracia.epub':('Democracia, o Deus que Falhou','Hans-Hermann Hoppe','democracia-o-deus-que-falhou-2/'),
 'propriedade.epub':('A Economia e a Ética da Propriedade Privada','Hans-Hermann Hoppe','a-economia-e-a-etica-da-propriedade-privada/'),
 'anatomia.pdf':('A Anatomia do Estado','Murray N. Rothbard','a-anatomia-do-estado-2/')}
def clean(t):
    return ' '.join((t or '').split())
def norm(s):
    return ' '.join(re.findall('[a-z0-9]+',''.join(c for c in unicodedata.normalize('NFD',s.lower()) if not unicodedata.combining(c))))
def plain(s):
    s=re.sub(r'<fn\b.*?</fn>','',s or '',flags=re.S|re.I)
    return clean(unescape(re.sub('<[^>]+>','',s)))
def doc(raw):
    return html.fromstring(raw,parser=html.HTMLParser(encoding='utf-8',no_network=True))
def paragraphs(node):
    for x in node.xpath('.//script|.//style|.//nav|.//aside|.//noscript'):
        x.drop_tree()
    lines=[clean(x.text_content()) for x in node.xpath('.//p|.//h1|.//h2|.//h3|.//h4|.//li[not(.//p)]')]
    return '\n\n'.join(filter(None,lines)) or clean(node.text_content())
def epub(path):
    with zipfile.ZipFile(path) as z:
        if len(z.infolist())>6000 or sum(i.file_size for i in z.infolist())>120_000_000:
            raise ValueError('EPUB muito grande')
        normalized={}
        for entry in z.namelist():
            key=unicodedata.normalize("NFC",entry)
            normalized[key]=entry if key not in normalized else None
        def read_entry(name):
            if name in z.NameToInfo:return z.read(name)
            actual=normalized.get(unicodedata.normalize("NFC",name))
            if not actual:raise ValueError("Recurso EPUB ausente ou ambíguo")
            return z.read(actual)
        def xml(name):
            return etree.fromstring(read_entry(name),etree.XMLParser(resolve_entities=False,no_network=True,load_dtd=False))
        def rel(base,ref):
            return posixpath.normpath(posixpath.join(posixpath.dirname(base),unquote(ref.partition('#')[0])))
        opf=xml('META-INF/container.xml').find('.//{*}rootfile').get('full-path')
        root=xml(opf)
        manifest={i.get('id'):rel(opf,i.get('href')) for i in root.findall('.//{*}item')}
        toc={}
        for name in manifest.values():
            if name.endswith('.ncx'):
                for p in xml(name).findall('.//{*}navPoint'):
                    link=p.find('{*}content')
                    if link is not None:
                        toc.setdefault(rel(name,link.get('src')),clean(p.findtext('{*}navLabel/{*}text')))
        for n,item in enumerate(root.findall('.//{*}itemref'),1):
            name=manifest[item.get('idref')]
            if not name.lower().endswith(('html','htm')):continue
            tree=doc(read_entry(name))
            node=tree.find('body')
            if node is None:continue
            body=paragraphs(node)
            title=toc.get(name) or body.split('\n')[0][:95]
            if not title or len(body)<130 or (toc and name not in toc and len(body)<1200):continue
            if norm(title)=='copyright':continue
            yield n,title,body

def pdf(path):
    if path.stat().st_size>90_000_000:raise ValueError('PDF muito grande')
    out=subprocess.run(['pdftotext','-enc','UTF-8','-raw',str(path.resolve()),'-'],
                       check=True,capture_output=True,timeout=60).stdout.decode('utf8','replace')
    for n,page in enumerate(out.split('\f'),1):
        text=re.sub(r'(?<=\w)-\n(?=[a-zá-ú])','',page)
        text=clean(text)
        if len(text)>70:yield n,'Página '+str(n),text

def catalog(db,site,title,author,url,language,kind='book',note=''):
    if not title or not url.startswith('https://'):return
    db.execute('INSERT OR IGNORE INTO catalog VALUES(?,?,?,?,?,?,?,?)',
               (site,clean(title),clean(author),url,language,kind,note,norm(title+' '+author)))
def unit(db,site,book,author,lang,kind,seq,title,body,url,ref='',license=''):
    if not body.strip() or not url.startswith('https://'):return
    key=hashlib.sha256((site+'|'+book+'|'+str(seq)+'|'+url).encode()).hexdigest()[:24]
    db.execute('INSERT OR IGNORE INTO sections VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
        (key,site,book,author,lang,kind,seq,title,body,url,ref,license))
    if not db.execute('SELECT changes()').fetchone()[0]:return
    # Overlap avoids losing phrases on the boundary between excerpts.
    start=0
    while start<len(body):
        end=min(len(body),start+1550)
        if end<len(body):
            end=max(body.rfind(' ',start+1250,end),start+1250)
        db.execute('INSERT INTO passages VALUES(?,?,?,?,?)',(key,start,title,body[start:end],book+' '+author))
        if end==len(body):break
        start=end-130

def summa(db,d):
    for wid in (161,180,181,182,183,184):
        version,(styles,tree,*_)=json.loads((d/f'str{wid}').read_bytes())
        v,rows=json.loads((d/f'pt{wid}').read_bytes())
        if version!=v or len(styles)!=len(rows):raise ValueError('Edições divergentes')
        def flatten(x):
            if 'r' in x:yield x
            for child in x.get('c',[]):yield from flatten(child)
        nav=sorted(flatten(json.loads(tree)),key=lambda x:x['i'])
        refs={x['i']:x['r'] for x in nav}
        starts=[x for x in nav if re.fullmatch(r'ST\.[^.]+\.Q\d+(?:\.A\d+)?',x['r'])]
        if not starts:starts=[dict(i=0,r=nav[0]['r'],t='Prólogo')]
        question=''
        for i,x in enumerate(starts):
            ref=x['r']
            part=ref.split('.')[1]
            title=plain(x['t']) or ref
            if '.A' not in ref:question=title
            elif question:title=question+' · '+title
            lines=[]
            for j in range(x['i'],starts[i+1]['i'] if i+1<len(starts) else len(rows)):
                s=plain(rows[j][1] if rows[j] else '')
                if not s:continue
                role=refs.get(j,'').split('.')[-1]
                if role=='C':s='Resposta de Tomás — '+s
                elif role=='SC':s='Em sentido contrário — '+s
                elif role.startswith('Obj'):s='Objeção '+role[3:]+' — '+s
                elif role.startswith('Rep'):s='Resposta à objeção '+role[3:]+' — '+s
                lines.append(s)
            unit(db,'aq','Suma Teológica · '+part,'São Tomás de Aquino','pt','Artigo' if '.A' in ref else 'Questão',
                 x['i'],title,'\n\n'.join(lines),AQ+ref,ref)

def imports(db,d):
    books={}
    for x in json.loads((d/'cat').read_bytes())['items']:
        if x['k']=='Book' and re.fullmatch('/books/[^/]+/',x['u']):
            books[x['u'].split('/')[2]]=(x['t'],x['a'])
            catalog(db,'fc',x['t'],x['a'],FC+x['u'],'')
        elif x['k']=='Issue' and '#article-' in x['u'] and x['u'].startswith('/journals/'):
            catalog(db,'fc',x['t'],x['a'],FC+x['u'],'en','article')
    urls=re.findall(r'<loc>(https://freecapitalists.org/books/[^/]+/read/[^/]+/)</loc>',(d/'read').read_text())
    order={url:n for n,url in enumerate(urls)}
    files={p.name:p for p in (d/'html').iterdir() if '@' in p.name}
    with (d/'livros.jsonl').open() as f:
        articles={norm(re.split(r'Number \d+, (?:\d+\. )?',t)[-1]):u
                  for t,u in db.execute("SELECT title,url FROM catalog WHERE kind='article'")}
        for x in map(json.loads,f):
            slug=x['book_slug']
            if slug in ('anatomy-of-the-state','theory-of-socialism-and-capitalism-a','human-action'):continue
            url=FC+'/books/'+x['id'].replace('/','/read/')+'/'
            if url not in order:url=FC+'/books/'+slug+'/'
            if slug not in books:
                url=articles.get(norm(x['book_title']))
                if not url: continue
                books[slug]=(x['book_title'],x['author'])
            title=x['chapter_title'] if x['chapter_title']!='Start' else x['book_title']
            if re.fullmatch(r'(?:[0-9ivxl]+ )?(?:index(?: of names)?|references|copyright page|title page|notes|footnotes|selected bibliography)',norm(title)):continue
            if len(x['text'])<120 or norm(title) in ('index','copyright','table of contents','contents','bibliography'):continue
            unit(db,'fc',*books[slug],'en','Capítulo',x['chapter_index'],title[:240],x['text'],url,'',x['license']['name'])
    for name,p in files.items():
        if name.startswith('human-action@'):continue
        if name.endswith(('@references','@index-of-names-a')):continue
        slug,chapter=name.split('@')
        url=f'{FC}/books/{slug}/read/{chapter}/'
        tree=doc(p.read_bytes())
        body=paragraphs(tree.xpath('//div[@class="chapter-body"]')[0])
        title=clean(tree.xpath('string(//h1)'))
        unit(db,'fc',*books[slug],'en','HTML',order[url]+100000,title,body,url)
    # The archive combines XI–XIII and XXV–XXVI on two HTML pages.
    root=FC+'/books/human-action/read/'
    paths=[url for url in urls if url.startswith(root)]
    for n,title,body in epub(d/'acao.epub'):
        chapter=re.match(r'Chapter ([IVXL]+)\.',title)
        if not chapter and title!='Introduction':continue
        number=chapter[1] if chapter else ''
        slug='chapter-'+number.lower()+'-' if number else 'introduction-1-'
        if number in ('XI','XII','XIII'):slug='part-three-'
        if number in ('XXV','XXVI'):slug='part-five-'
        url=next((u for u in paths if u.startswith(root+slug)),root)
        if number=='I':
            tree=doc(files['human-action@chapter-i-acting-man'].read_bytes())
            body=paragraphs(tree.xpath('//div[@class="chapter-body"]')[0])
        unit(db,'fc',*books['human-action'],'en','HTML' if number=='I' else 'EPUB',n,title,body,url)
    for f in ['libertyarchive.net' ,'lac2','lac3','lac4']:
        for row in doc((d/f).read_bytes()).xpath('//tr[td/a]'):
            fields=[clean(x.text_content()) for x in row.xpath('./td')]
            url=row.xpath('string(td/a/@href)')
            if url.startswith('/books/'):catalog(db,'la',*fields[:2],'https://libertyarchive.net'+url,'en',note=' · '.join(fields[2:4]))
    for a in doc((d/'mb').read_bytes()).xpath('//a[@class="livro-card"]'):
        title,*names=[clean(x) for x in a.itertext() if clean(x)]
        if a.get('href').startswith('https://mises.org.br/livros/'):catalog(db,'imb',title,names[0] if names else '',a.get('href'),'pt')
    for a in doc((d/'brb').read_bytes()).xpath('//a[contains(@class,"td-image-wrap") and @title]'):
        if a.get('href').startswith(BR):
            author=a.xpath('string(ancestor::div[contains(@class,"td-module-container")][1]//a[contains(@href,"/author/")])')
            catalog(db,'irb',a.get('title'),author,a.get('href'),'pt')
    for a in doc((d/'ih').read_bytes()).xpath('//a[contains(@href,"/biblioteca/")]'):
        url=a.get('href')
        if url.startswith('https://institutohoppe.com/biblioteca/') and 'catalogo-de-links' not in url:
            catalog(db,'ih',a.text_content(),'Instituto Hoppe',url,'pt')
    for filename,(book,author,slug) in EDITIONS.items():
        file=d/filename
        for n,title,body in (pdf(file) if filename.endswith('.pdf') else epub(file)):
            # The final files in these two editions contain detached endnotes.
            if (filename=='etica.epub' and n>44) or (filename=='propriedade.epub' and (n>26 or n==5)):continue
            title=re.sub(r'(?<=[a-zá-ú])\d+$','',title)
            chapter=re.match(r'Capítulo (?:[IVXL]+|[0-9]+)\b',body)
            if chapter:title=chapter[0]+' · '+title
            url=BR+slug
            if file.suffix=='.pdf':url=BR+'wp-content/uploads/2021/10/A-anatomia-do-estado_new.pdf#page='+str(n)
            unit(db,'irb',book,author,'pt',file.suffix[1:].upper(),n,title,body,url)
    summa(db,d)

def build(d=STORE,dest=DB):
    tmp=dest.with_suffix('.building')
    if tmp.exists():tmp.unlink()
    db=sqlite3.connect(tmp)
    try:
        db.executescript("""
        CREATE TABLE catalog(site,title,author,url PRIMARY KEY,lang,kind,note,terms);
        CREATE TABLE sections(id TEXT PRIMARY KEY,site,book,author,lang,kind,seq INTEGER,title,body,url,ref,license);
        CREATE INDEX bybook ON sections(book,site,seq);
        CREATE INDEX byref ON sections(ref);
        CREATE VIRTUAL TABLE passages USING fts5(id UNINDEXED,pos UNINDEXED,title,body,metadata,tokenize='unicode61 remove_diacritics 2');
        """)
        imports(db,d)
        db.execute("INSERT INTO passages(passages) VALUES('optimize')")
        db.commit()
        print(db.execute('SELECT site,kind,count(*) FROM catalog GROUP BY site,kind').fetchall())
        print(db.execute('SELECT site,kind,count(*),count(distinct book) FROM sections GROUP BY site,kind').fetchall())
        print(db.execute('SELECT count(*) FROM passages').fetchone())
        if db.execute('pragma quick_check').fetchone()[0]!='ok':raise ValueError('Índice inválido')
    finally:db.close()
    tmp.replace(dest)
if __name__=='__main__':
    os.umask(0o077)
    build()
