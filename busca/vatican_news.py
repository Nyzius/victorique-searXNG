"""On-demand Portuguese RSS for the news tab. Nothing is written to the index."""
import asyncio
from datetime import timezone
from email.utils import parsedate_to_datetime
import time
from urllib.parse import urlsplit
from lxml import etree,html
import httpx
from index_works import clean,norm
from app.tools import vpn_reader

FEED='https://www.vaticannews.va/pt.rss.xml'
NAME='Vatican News'
lock=asyncio.Lock()
stories=[]
expires=last_ok=0

def parse(raw):
    root=etree.fromstring(raw,etree.XMLParser(no_network=True,resolve_entities=False,load_dtd=False))
    found={}
    for x in root.xpath('//item')[:250]:
        u=clean(x.findtext('link'))
        title=clean(x.findtext('title'))
        if not title or not u.startswith('https://www.vaticannews.va/pt/') or '\\' in u:continue
        try:date=parsedate_to_datetime(x.findtext('pubDate')).astimezone(timezone.utc)
        except (ValueError,TypeError,AttributeError):continue
        text=clean(html.fromstring(x.findtext('description') or '<p/>').text_content()).removesuffix('Leia tudo').strip()
        found[u]=(date,dict(title=title,url=u,snippet=text[:600],source=NAME,language='pt',
                            engine=NAME,engines=[NAME],published=date.strftime('%d/%m/%Y')))
    if not found:raise ValueError('RSS vazio')
    return [x[1] for x in sorted(found.values(),key=lambda pair:pair[0],reverse=True)]

async def download():
    async with asyncio.timeout(10),httpx.AsyncClient(proxy=vpn_reader.PROXY,trust_env=False,timeout=8) as c:
        async with c.stream('GET',FEED) as r:
            r.raise_for_status()
            raw=bytearray()
            async for chunk in r.aiter_bytes():
                raw.extend(chunk)
                if len(raw)>2_000_000:raise ValueError('RSS grande demais')
    return parse(bytes(raw))

async def search(q):
    global stories,expires,last_ok
    async with lock:
        if time.monotonic()>=expires:
            try:
                stories=await download()
                last_ok=time.monotonic()
                expires=last_ok+300
            except (httpx.HTTPError,TimeoutError,ValueError,etree.LxmlError):
                expires=time.monotonic()+60
                if time.monotonic()-last_ok>1800:stories=[]
    if not stories:return [],'RSS do Vatican News temporariamente indisponível.'
    terms=set(norm(q).split())-set('a e o as os ao de da das do dos um uma no na em para sobre que vatican news'.split())
    rows=[dict(x) for x in stories if terms<=set(norm(x['title']+' '+x['snippet']).split())]
    return rows,('Última atualização do RSS indisponível. Mostrando cópia recente.' if time.monotonic()-last_ok>300 else '')
