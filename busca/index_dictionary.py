"""Reconstrói o índice atomicamente a partir dos arquivos públicos, sem tocar no acervo."""
import re,json,os,sqlite3,zlib,zipfile,html
from collections import defaultdict,Counter
from pathlib import Path
from urllib.parse import quote,urljoin,urlsplit
from lxml import html as dom
from lexicon import FILE,SOURCES,API,key

ROOT=FILE.parent/'dados-dicionario.zip'
def clean(s):
    return ' '.join(s.split())
def plain(s):
    return clean(html.unescape(re.sub(r'<[^>]*>',' ',s))).replace(' ,',',').replace(' .','.').replace(' ;',';').replace(' :',':')
def data(name):
    return archive.read(name).decode('utf-8-sig')
def insert(src,title,body='',url='',aliases=(),label='',lookup=None):
    title=clean(title)
    k=key(lookup or title)
    if not k or len(k)>210:return
    if url:
        url=urljoin(SOURCES[src][3],url.replace('http://','https://',1))
        dest=urlsplit(url)
        if dest.scheme!='https' or dest.netloc!=urlsplit(SOURCES[src][3]).netloc:return
    body=body.strip()
    rid=db.execute('insert into entry values(null,?,?,?,?,?,?)',(src,title,k,zlib.compress(body.encode(),3) if body else None,url,label)).lastrowid
    keys={k:0}
    for alt in aliases:
        a=key(alt)
        if a and a!=k:keys[a]=1
    if src in ('lewis','du','lat','schutz','ittb'):
        keys.setdefault(k.replace('j','i').replace('v','u'),1)
    if src in ('sep','iep','enc','nova','politica','dtc','cee','mario'):
        for word in k.split():
            if len(word)>=3:keys.setdefault(word,2)
    db.executemany('insert into terms values(?,?,?,?)',[(a,src,v,rid) for a,v in keys.items()])
def links():
    for code,name in zip(API,['fwords','lwords','awords']):
        for title,slug in json.loads(data(name)):
            word=re.sub(r'^\d+[\s.]*','',title.split(',')[0].split('(')[0]).strip() if code=='lat' else title
            insert(code,title,url='view/'+quote(slug,safe='')+'/',lookup=word,aliases=[title])
    for e in json.loads(data('enc')):
        insert('enc',e['title_pt'],clean(e['desc_pt'] or ''),'palavra/'+quote(e['href'])+'/',[e['title_en'] or ''],e['title_en'] or '')
    for code,files in [('sep',['sep']),('iep',['il']+['iep-'+chr(x) for x in range(98,123)]),('nova',['moral']),('dtc',['dtc']),('cee',['cee']),('schutz',['tl'])]:
        seen=set()
        for file in files:
            tree=dom.fromstring(data(file))
            for a in tree.xpath('//a[@href]'):
                href=a.get('href')
                if code=='iep' and a.get('rel')!='bookmark':continue
                if code=='sep' and not href.startswith('entries/'):continue
                if code=='nova' and not a.xpath("ancestor::li/ancestor::div[contains(@class,'avia_textblock')]"):continue
                if code=='cee' and '/library/Enc/' not in href:continue
                if code=='dtc' and not href.startswith('/wiki/Dictionnaire_de_th%C3%A9ologie_catholique/'):continue
                if code=='schutz' and not re.match('tl[a-z]+[.]html#',href):continue
                title=clean(a.get('title') if code=='iep' and a.get('title') else a.text_content())
                if not title or href in seen or code=='dtc' and href.endswith('/Liste_des_principaux_articles'):continue
                seen.add(href)
                if code=='sep' and a.xpath('ancestor::li[2]'):
                    parent=a.xpath('ancestor::li[2]')[0]
                    subject=clean((parent.text or '')+' '+''.join(x.text_content() for x in parent.xpath('./a[1]|./strong[1]')))
                    if subject and len(subject)<95:title=subject+' · '+title
                insert(code,title,url=href,label='PDF' if code=='nova' and '.pdf' in href.lower() else '')
def classic():
    for name,src in [('lewis','lewis')]+[(p,'lsj')for p in archive.namelist() if p.startswith('grc') and p.endswith('.xml')]+[(p,'du')for p in archive.namelist() if re.fullmatch(r'du[A-Z][.]xml',p)]:
        text=data(name)
        for match in re.finditer(r'<(entryFree|entry)\b([^>]*)>(.*?)</\1>',text,re.S):
            _,head,b=match.groups()
            tag=re.search(r'<orth\b[^>]*>(.*?)</orth>',b,re.S)
            if src=='du':
                ix=re.search(r'xml:id="([^"]+)"',head)
                if not ix or not tag:continue
                title=plain(tag[1])
                b=b.split('</form>',1)[-1]
                url=quote(ix[1])
            else:
                ix=re.search('key="([^"]+)"',head)
                if not ix:continue
                title=re.sub(r'\d+$','',ix[1])
                url=quote(title)
            body=plain(b)
            if body:insert(src,title,body,url,[plain(tag[1])] if tag else [])
def portuguese():
    with zipfile.ZipFile(archive.open('abertoxml')) as z:
        for f in z.namelist():
            if not f.endswith('.xml'):continue
            for entry in re.findall(r'<entry\b[^>]*>(.*?)</entry>',z.read(f).decode(),re.S):
                title=re.search('<orth>(.*?)</orth>',entry,re.S)
                if title:
                    insert('aberto',plain(title[1]),plain(entry.split('</form>',1)[-1]).replace('_',''))
    g=data('guten')
    g=g[g.index('*A.*,'):].split('*** END OF THE PROJECT')[0]
    starts=list(re.finditer(r'^(?:\* )?\*([^*\n]{1,74})\*,',g,re.M))
    for i,m in enumerate(starts):
        end=starts[i+1].start() if i+1<len(starts) else len(g)
        body=clean(re.sub(r'^\^\d+','',g[m.end():end]).replace('_',''))
        if body and len(body)<8000:insert('novo',m[1],body)
def kaikki():
    langs={'pt':'PT','en':'EN','la':'LA','grc':'GRC','fr':'FR','de':'DE'}
    for name in ['kaiwords','latink','kaiEN','kaigrc']:
        for raw in archive.open(name):
            line=raw.decode('utf-8')
            d=json.loads(line)
            w=d['word']
            lang=d['lang_code']
            if lang not in langs:continue
            senses=[clean(' '.join(s.get('glosses',[]))) for s in d.get('senses',[]) if s.get('glosses')]
            if not senses:continue
            tr=[(a['lang_code'],a['word']) for a in d.get('translations',[]) if a.get('lang_code') in langs and a.get('word')]
            if lang in ('en','la','grc'):
                tr.extend(('pt',s) for s in senses if re.fullmatch(r'[a-zA-ZÀ-ÿ-]+',s))
            if tr:
                db.executemany('insert or ignore into gloss values(?,?,?,?,?)',[(key(w),lang,l,v,key(v)) for l,v in tr if len(v)<=65 and key(v)])
            body='\n'.join(dict.fromkeys(senses))
            if d.get('etymology_texts'):body+='\n\n'+' '.join(d['etymology_texts'])
            insert('kai',w,body,'',label=langs[lang]+' · '+d.get('pos_title',''))
def thomas():
    counts=Counter()
    samples=defaultdict(list)
    forms=defaultdict(set)
    for name in ('ittb','ittbdev','ittbtest'):
        for raw in archive.open(name):
            line=raw.decode('utf-8')
            if line.startswith('# text = '):sentence=line[9:].strip()
            if line.startswith('# reference = '):ref=line[14:].strip()
            if line[0].isdigit():
                _,form,lemma,*_=line.split('\t')
                if not key(lemma):continue
                counts[lemma]+=1
                forms[lemma].add(form)
                if len(samples[lemma])<3 and (sentence,ref) not in samples[lemma]:
                    samples[lemma].append((sentence,ref))
    for w,n in counts.items():
        insert('ittb',w,'\n\n'.join(s+' · '+r for s,r in samples[w]),aliases=forms[w],label=f'{n} ocorrências no Treebank')
def politics():
    from lxml import etree
    chunks=[]
    for n,(_,page) in enumerate(etree.iterparse(archive.open('polxml'),events=['end'],tag='OBJECT',resolve_entities=False,no_network=True)):
        if 4<=n<279:
            for p in page.iter('PARAGRAPH'):
                words=p.findall('.//WORD')
                if not words:continue
                x,y,r,t,*_=map(int,words[0].get('coords').split(','))
                if y<=135:continue
                s=clean(' '.join(w.text or '' for w in words)).replace('¬ ','')
                if 2<len(s)<73 and s.isupper() and y-t>=24 and not re.search(r'\d',s):
                    chunks.append((s,n,[]))
                elif chunks:chunks[-1][2].append(s)
        page.clear()
    for title,n,pars in chunks:
        if pars:insert('politica',title,'\n\n'.join(pars),'https://archive.org/details/DicionrioDePoltica/page/n'+str(n)+'/mode/1up',label='OCR')
if __name__=='__main__':
    os.umask(0o077)
    archive=zipfile.ZipFile(ROOT)
    tmp=FILE.with_suffix('.pending')
    tmp.unlink(missing_ok=True)
    db=sqlite3.connect(tmp)
    db.executescript('''pragma journal_mode=off; pragma synchronous=off; pragma temp_store=memory;
    create table entry(id integer primary key,src,title,k,body,url,label);
    create table terms(k,src,rank,id);
    create table gloss(k,lang,dst,word,target,primary key(k,lang,dst,word)) without rowid;''')
    for fn in [links,politics,thomas,classic,portuguese,kaikki]:
        fn()
        print(fn.__name__,db.execute('select count(*) from entry').fetchone(),flush=True)
    db.executescript('''create index lookup on terms(k,src,rank,id); create index reverse on gloss(target,dst,lang,k);
    create table counts as select src,count(*) n from entry group by src;
    analyze;''')
    print(db.execute('select * from counts').fetchall())
    assert db.execute('select count(*) from counts').fetchone()[0]==18 and db.execute('pragma quick_check').fetchone()[0]=='ok'
    db.close()
    archive.close()
    os.replace(tmp,FILE)
