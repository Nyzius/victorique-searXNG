"""On-demand, fixed-origin comparison. Does not change the acquisition queue."""
import re,sys,time,threading
from pathlib import Path
from collections import OrderedDict
from urllib.parse import urljoin,urlsplit
import biblia
from indices import refs
from index_works import clean,doc,norm
sys.path.insert(0,str(Path(__file__).parent/'gestor'))
from sources import Network

EDITIONS={'ave':('biblia-ave-maria','Bíblia Ave Maria'),
          'matos':('biblia-matos-soares-1956','Bíblia Matos Soares (1956)'),
          'vulgata':('vulgata-clementina','Vulgata Clementina'),
          'neo':('neo-vulgata-latina','Neo Vulgata Latina')}
cache=OrderedDict()
lock=threading.Lock()

def fetch(net,url):
    if url in cache and time.monotonic()-cache[url][0]<1800:return cache[url][1]
    data,_=net.get(url)
    tree=doc(data)
    cache[url]=(time.monotonic(),tree)
    if len(cache)>24:cache.popitem(last=False)
    return tree

def extract(tree,edition,ch,book):
    title=norm(tree.xpath('string(//title)'))
    heading=norm(tree.xpath('string(//h1)'))
    if norm(edition) not in title or not heading.endswith(' '+str(ch)):
        raise ValueError('A fonte não confirmou o capítulo ou a edição.')
    if edition.startswith('Bíblia') and heading!=norm(f'{book} {ch}'):
        raise ValueError('Livro divergente.')
    lines={}
    for p in tree.xpath('//h1[1]/following::*[self::p or self::h2 or self::h3 or self::hr]'):
        if lines and p.tag!='p':break
        m=re.match(r'^(\d{1,3})\s*[.]\s*(.+)',clean(p.text_content().replace('\xad','')))
        if not m:continue
        i=int(m[1])
        if i in lines:break
        lines[i]=m[2]
    if not lines:raise ValueError('Não encontrei versículos numerados.')
    return lines

def compare(q,left,right):
    v=next(refs.passages(q),None)
    if not v or v['chapter']!=v['last'] or v['end']-v['verse']>179:
        raise ValueError('Informe um intervalo de um único capítulo, como Jo 3,16-18.')
    if left==right or left not in EDITIONS or right not in EDITIONS:raise ValueError('Escolha duas edições distintas.')
    ch=v['chapter']
    url=biblia.url(v['book'],ch)
    if not lock.acquire(False):raise ValueError('Outra comparação está em andamento.')
    try:
        net=Network(biblia.ROOT)
        try:
            base=fetch(net,url)
            columns=[]
            for key in (left,right):
                prefix,name=EDITIONS[key]
                href=next((urljoin(url,x) for x in base.xpath('//a/@href') if
                      urlsplit(x).path.startswith('/'+prefix+'/') and urlsplit(x).path.endswith('/'+str(ch)+'/') and
                      urlsplit(urljoin(url,x)).netloc==urlsplit(url).netloc),None) if key!='ave' else url
                if not href:raise ValueError('Edição sem correspondência neste capítulo.')
                verses=extract(fetch(net,href),name,ch,v['book'])
                columns.append(dict(name=name,url=href,lines=[verses.get(i) for i in range(v['verse'],v['end']+1)]))
            return dict(label=v['label'],start=v['verse'],columns=columns)
        finally:net.close()
    finally:lock.release()
