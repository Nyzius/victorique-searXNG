"""Download direto ou via Gluetun. Never follow an address outside a registered host."""
import json
import re
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit, unquote
from urllib.robotparser import RobotFileParser
import httpx
from lxml import etree
from store import enqueue, catalog, norm, digest
from index_works import clean, doc, paragraphs, epub, FC

MIB=1024**2
EXT={'.htm','.html','.epub','.pdf','.txt','.md','.xhtml'}
AGENT='VictoriqueAcervo'
IMB_FILES='https://d3ptueit7w3f7j.cloudfront.net/Livros/'
from app.rede import PROXY

def safe_url(url,base=None):
    if len(url)>2048 or re.search(r'[\s\\\x00-\x1f]',url):
        raise ValueError('Endereço inválido')
    u=urlsplit(url)
    host=u.hostname or ''
    if (u.scheme!='https' or u.username is not None or u.password is not None or
        u.port not in (None,443) or not re.fullmatch(r'[a-z0-9.-]+\.[a-z]{2,}',host)
        or host.endswith(('.local','.lan','.internal','.localhost','.home','.invalid'))
        or base and host!=urlsplit(base).hostname):
        raise ValueError('Use um endereço HTTPS público no domínio cadastrado')
    return urlunsplit(('https',host,u.path or '/',u.query,''))

class Network:
    policies={}
    def __init__(self,base,transport=None):
        self.base=safe_url(base)
        self.client=httpx.Client(trust_env=False,proxy=PROXY if transport is None else None,
            transport=transport,timeout=httpx.Timeout(20,connect=8),follow_redirects=False,
            headers={'User-Agent':AGENT+'/1.0'})
        self.robots=None
        self.last=0
        self.delay=2
        self.retry_after=0
        self.policy_key=urlsplit(base).hostname if transport is None else None
        cached=self.policies.get(self.policy_key)
        if cached and time.monotonic()-cached[0]<3600:
            _,self.robots,self.delay,self.last=cached
    def close(self):
        self.client.close()
    def _get(self,url,headers,limit,payload=None,policy=False):
        for _ in range(4):
            url=safe_url(url,self.base)
            if not policy and not self.robots.can_fetch(AGENT,url):
                raise ValueError('Acesso desautorizado pelo robots.txt')
            time.sleep(max(0,self.last+self.delay-time.monotonic()))
            self.last=time.monotonic()
            if self.policy_key in self.policies:
                stamp,r,d,_=self.policies[self.policy_key]
                self.policies[self.policy_key]=(stamp,r,d,self.last)
            with self.client.stream('GET' if payload is None else 'POST',url,
                                    headers=headers,json=payload) as res:
                if res.status_code in (301,302,303,307,308) and payload is None:
                    url=urljoin(url,res.headers['location'])
                    continue
                if res.status_code==304:return None
                if policy and res.status_code in (404,410):return b'',{}
                if res.status_code!=200:
                    value=res.headers.get('Retry-After','')
                    if value:
                        from email.utils import parsedate_to_datetime
                        try:self.retry_after=max(0,int(value) if value.isdecimal() else int(parsedate_to_datetime(value).timestamp()-time.time())+1)
                        except (ValueError,TypeError,OverflowError):pass
                    raise ValueError('HTTP '+str(res.status_code))
                data=bytearray()
                for chunk in res.iter_bytes(chunk_size=65536):
                    if len(data)+len(chunk)>limit:raise ValueError('Arquivo excedeu o limite')
                    data.extend(chunk)
                return bytes(data),res.headers
        raise ValueError('Redirecionamentos em excesso')
    def get(self,url,row=None,payload=None):
        if self.robots is None:
            raw,_=self._get(urljoin(self.base,'/robots.txt'),{},MIB,policy=True)
            robots=RobotFileParser()
            robots.parse(raw.decode('utf8','replace').splitlines())
            self.robots=robots
            self.delay=max(2,robots.crawl_delay(AGENT) or 0)
            rate=robots.request_rate(AGENT)
            if rate:self.delay=max(self.delay,rate.seconds/max(rate.requests,1))
            if self.policy_key:self.policies[self.policy_key]=(time.monotonic(),robots,self.delay,self.last)
        headers={}
        if row is not None:
            if row['etag']:headers['If-None-Match']=row['etag']
            if row['modificado']:headers['If-Modified-Since']=row['modificado']
        return self._get(url,headers,90*MIB if row and row['papel']=='texto' else 12*MIB,payload)

def xml(raw):
    return etree.fromstring(raw,etree.XMLParser(no_network=True,load_dtd=False,resolve_entities=False))

def sandbox(path):
    return ['/usr/bin/prlimit','--as=805306368','--cpu=45','--fsize=33554432','--',
          '/usr/bin/bwrap','--unshare-all','--die-with-parent','--new-session',
          '--ro-bind','/usr','/usr','--symlink','usr/lib','/lib','--symlink','usr/lib64' if Path('/usr/lib64').exists() else 'usr/lib','/lib64',
          '--dev','/dev','--tmpfs','/tmp','--ro-bind',str(path),'/input.pdf']

def ocr(path,n):
    args=sandbox(path)
    model=Path(__file__).resolve().parents[1]/'tessdata/por.traineddata'
    lang='eng'
    if model.is_file():
        english=next((p for p in [Path('/usr/share/tessdata/eng.traineddata'),*Path('/usr/share/tesseract-ocr').glob('*/tessdata/eng.traineddata')] if p.is_file()),None)
        if not english: raise FileNotFoundError('Instale o modelo de inglês do Tesseract')
        args+=['--ro-bind',str(model),'/lang/por.traineddata','--ro-bind',str(english),'/lang/eng.traineddata','--setenv','TESSDATA_PREFIX','/lang']
        lang='por+eng'
    args+=['--setenv','OMP_THREAD_LIMIT','1','/usr/bin/sh','-ec',
           '/usr/bin/pdftoppm -singlefile -gray -scale-to 2250 -f "$1" -l "$1" /input.pdf /tmp/page; '
           'exec /usr/bin/tesseract /tmp/page.pgm stdout -l "$2"','ocr',str(n),lang]
    return subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=65,
            check=True).stdout.decode('utf8','replace')

def parse_pdf(path,progress=None):
    args=sandbox(path)+['/usr/bin/pdftotext','-enc','UTF-8','/input.pdf','-']
    with tempfile.TemporaryFile() as out:
        subprocess.run(args,stdout=out,stderr=subprocess.DEVNULL,check=True,timeout=60)
        out.seek(0)
        pages=out.read().decode('utf8','replace').split('\f')
    if not pages[-1].strip():pages.pop()
    if len(pages)>2000:raise ValueError('PDF excede o limite de páginas')
    for number,page in enumerate(pages,1):
        if progress:progress(number,len(pages))
        scanned=len(page.strip())<36
        if scanned:
            recognized=ocr(path,number)
            if len(recognized.strip())>len(page.strip()):page=recognized
            else:scanned=False
        text=clean(re.sub(r'(?<=\w)-\n(?=\w)','',page))
        if len(text)>35:yield number,f'Página {number}'+(' · OCR' if scanned else ''),text

def publication(raw):
    import zipfile,io
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        def xml(name):
            if z.getinfo(name).file_size>2*MIB:raise ValueError()
            return etree.fromstring(z.read(name),etree.XMLParser(resolve_entities=False,no_network=True,load_dtd=False))
        opf=xml('META-INF/container.xml').find('.//{*}rootfile').get('full-path')
        info=xml(opf).find('{*}metadata')
        def field(key):
            return clean(info.findtext('{*}'+key) or '')[:200]
        ident=next((x.text for x in info.findall('{*}identifier') if x.text and
                   re.fullmatch(r'(?:urn:isbn:)?[0-9 Xx-]{10,22}',x.text,re.I)),'')
        translator=next((x.text for x in info if x.text and 'trl' in x.attrib.values()),'')
        return (ident.split(':')[-1],field('publisher'),field('date')[:4],translator[:200],field('edition'))

def extract(raw,url,mime='',title='',progress=None):
    ext=Path(urlsplit(url).path).suffix.lower()
    if raw.startswith(b'%PDF-'):
        ext='.pdf'
        if b'%%EOF' not in raw[-16384:]:raise ValueError('PDF incompleto')
    if raw.startswith(b'PK\x03\x04'):ext='.epub'
    if ext in ('.pdf','.epub'):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/('obra'+ext)
            p.write_bytes(raw)
            sections=list(parse_pdf(p,progress) if ext=='.pdf' else epub(p))
        return title,ext[1:].upper(),sections
    if len(raw)>10*MIB:raise ValueError('Texto grande demais')
    if ext in ('.txt','.md') or mime.startswith('text/plain'):
        return title,'Texto',[(1,title,raw.decode('utf-8-sig').strip())]
    tree=doc(raw)
    if not title:title=clean(tree.xpath('string(//h1)') or tree.xpath('string(//title)'))
    if not title or re.search('checking your browser|just a moment|captcha|access denied',title,re.I):
        raise ValueError('Título ausente ou bloqueio')
    node=None
    for selector in ('//div[@class="chapter-body"]','//article','//main','//body'):
        hits=tree.xpath(selector)
        if hits:
            node=hits[0]
            break
    if node is None:raise ValueError('Sem corpo HTML')
    for e in node.xpath('.//footer|.//header|.//form|.//*[@id="comments"]'):
        e.drop_tree()
    return title,'HTML',[(1,title,paragraphs(node))]

def link(lib,base,href):
    if not href or href.startswith('#'):return
    try:
        resolved=urljoin(base,href)
        allowed=IMB_FILES if lib['id']=='imb' and resolved.startswith(IMB_FILES) else lib['origem']
        url=safe_url(resolved,allowed)
        p=urlsplit(url)
        path=unquote(p.path)
        if '..' in path.split('/') or not path.startswith(lib['prefixo']):return
        return url
    except (TypeError,ValueError):return None

def discover(db,lib,row,data):
    site=lib['id']
    base=row['url']
    role=row['papel']
    lang=lib['idioma']
    found=0
    def add(href,title='',author='',kind='texto',seq=0):
        nonlocal found
        url=link(lib,base,href)
        if not url or url==base:return
        ext=Path(urlsplit(url).path).suffix.lower()
        if ext and ext not in EXT|{'.php','.asp','.aspx','.xml','.gz'}:return
        if kind=='texto' and ext in ('.xml','.gz'):return
        enqueue(db,url,kind,clean(title)[:400],clean(author)[:240],lang,seq)
        if site=='imb' and url.startswith(IMB_FILES):
            db.execute("""UPDATE fila SET proxima=max(proxima,COALESCE(
             (SELECT CAST(valor AS INTEGER) FROM meta WHERE chave='arquivos_depois'),0)) WHERE url=?""",(url,))
        found+=1
        return url
    if role=='fc':
        for x in json.loads(data)['items']:
            if x['k']=='Book' and re.fullmatch('/books/[^/]+/',x['u']):k='book'
            elif x['k']=='Issue' and x['u'].startswith('/journals/') and '#article-' in x['u']:k='article'
            else:continue
            catalog(db,site,FC+x['u'],x['t'],x['a'],'en' if k=='article' else '',k)
            found+=1
    elif role in ('sitemap','rss','capitulos'):
        if data.startswith(b'\x1f\x8b'):
            import gzip,io
            data=gzip.GzipFile(fileobj=io.BytesIO(data)).read(12*MIB+1)
            if len(data)>12*MIB:raise ValueError('Mapa grande demais')
        root=xml(data)
        if role=='rss':
            for entry in root.xpath('//*[local-name()="item" or local-name()="entry"]')[:2000]:
                def text(name):return clean(entry.findtext('{*}'+name))
                url=text('link')
                if not url:
                    url=next((a.get('href') for a in entry.findall('{*}link') if a.get('rel','alternate')=='alternate'),'')
                enc=entry.find('{*}enclosure')
                if enc is not None and enc.get('type') in ('application/pdf','application/epub+zip'):
                    url=enc.get('url')
                add(url,text('title'),text('creator') or text('author'))
        else:
            fcbooks={r[0]:(r[1],r[2]) for r in db.execute("SELECT url,titulo,autor FROM central.catalogo WHERE site='fc' AND tipo='book'")} if role=='capitulos' else {}
            for n,entry in enumerate(root[:50000]):
                url=clean(entry.findtext('{*}loc'))
                if not url:continue
                if role=='capitulos':
                    basebook,sep,chapter=url.partition('read/')
                    if not sep or not chapter.strip('/') or basebook not in fcbooks:continue
                    if re.match(r'(?:index(?:-|/)|references/|copyright|bibliography|table-of-contents|[a-z]/)',chapter):continue
                    add(url,*fcbooks[basebook],'capitulo',100000+n)
                elif entry.tag.endswith('sitemap'):add(url,kind='sitemap')
                else:add(url)
    else:
        tree=doc(data)
        if role=='pagina':
            for a in tree.xpath('//a[@href]')[:5000]:
                add(a.get('href'))
        elif role=='ficha':
            if site=='irb':
                import fontes
                fontes.irb_links(db,lib,row,tree)
            options=[]
            for a in tree.xpath('//a[@href]'):
                url=fontes.checked(lib,row,a.get('href')) if site=='irb' else link(lib,base,a.get('href'))
                if url and urlsplit(url).path.lower().endswith(('.pdf','.epub')):
                    options.append(url)
            if not options and site=='irb':fontes.irb_fallback(db,row['titulo'],row['autor'])
            if options:
                options=sorted(dict.fromkeys(options),key=lambda u:not urlsplit(u).path.lower().endswith('.epub'))
                add(options[0],row['titulo'],row['autor'])
                if len(options)>1:
                    db.execute('INSERT OR REPLACE INTO alternativas VALUES(?,?)',(options[0],options[1]))
            return
        elif role=='la':
            for tr in tree.xpath('//tr[td/a]'):
                fields=[clean(td.text_content()) for td in tr.xpath('./td')]
                u=tr.xpath('string(td/a/@href)')
                if u.startswith('/books/') and len(fields)>=2:
                    catalog(db,site,'https://libertyarchive.net'+u,*fields[:2],'en',note=' · '.join(fields[2:4]))
                    found+=1
            for u in tree.xpath('//a/@href'):
                if re.fullmatch(r'/catalog\?page=\d+',u):add(u,kind='la')
        else:
            sel={'irb':'//a[contains(@class,"td-image-wrap") and @title]',
                 'imb':'//a[@class="livro-card"]','ih':'//a[contains(@href,"/biblioteca/")]'}
            for a in tree.xpath(sel[role]):
                parts=[clean(x) for x in a.itertext() if clean(x)]
                title=a.get('title') if role=='irb' else parts[0] if parts else ''
                author=(a.xpath('string(ancestor::div[contains(@class,"td-module-container")][1]//a[contains(@href,"/author/")])')
                        if role=='irb' else 'Instituto Hoppe' if role=='ih' else parts[1] if len(parts)>1 else '')
                if not title or 'catalogo-de-links' in a.get('href',''):continue
                url=add(a.get('href'),title,author,'ficha')
                if url:catalog(db,site,url,title,author,lang)
    if not found:raise ValueError('Nenhuma entrada válida na fonte')
