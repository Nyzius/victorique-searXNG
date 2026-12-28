"""Private SQLite BM25 index of public feeds, sitemap entries and selected HTML."""
import asyncio
import re
import sqlite3
import time
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlsplit, unquote, urljoin
from urllib.robotparser import RobotFileParser

import httpx
from lxml import etree, html

DB = Path(__file__).with_name("sources.sqlite3")
FEEDS = dict.fromkeys("""rothbardbrasil.com mises.org.br universidadelibertaria.com.br institutohoppe.com
gazetalibertaria.news www.institutoliberal.org.br stephankinsella.com propertyandfreedom.org
hanshoppe.com mises.pt www.bobmurphyshow.com juandemariana.org www.jesushuertadesoto.com
www.misesde.org libertarianpapers.org fee.org libertarianinstitute.org www.lewrockwell.com""".split(),"/feed/")
FEEDS.update({"revistamises.org.br":"/misesjournal/gateway/plugin/WebFeedGatewayPlugin/rss2",
              "theihs.org":"/feed.xml"})
MAPS = dict.fromkeys(["rothbardbrasil.com","mises.org.br"],"/sitemap_index.xml")
MAPS.update(dict.fromkeys(["universidadelibertaria.com.br","institutohoppe.com"],"/wp-sitemap.xml"))
AGENT = "VictoriqueIndex"
from app.rede import PROXY


def init(db):
    db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS docs(id INTEGER PRIMARY KEY, url TEXT UNIQUE, host TEXT, title TEXT,
             body TEXT, published REAL, level INT, checked REAL);
        CREATE VIRTUAL TABLE IF NOT EXISTS corpus USING fts5(title,body,tokenize='unicode61 remove_diacritics 2');
        CREATE TABLE IF NOT EXISTS fetch(url TEXT PRIMARY KEY,etag TEXT,modified TEXT,updated REAL);
        CREATE TABLE IF NOT EXISTS status(host TEXT PRIMARY KEY,updated REAL,detail TEXT);
    """)


def clean(value):
    return " ".join((value or "").split())


def allowed(url,host):
    try:
        p = urlsplit(url)
        return p.scheme=="https" and p.netloc.removeprefix("www.")==host.removeprefix("www.") and len(url)<900 and len(p.path)>1
    except ValueError:
        return False


def save(db,host,url,title,body="",published=0,level=0):
    url = url.partition("#")[0]
    if not allowed(url,host) or not title:
        return
    old = db.execute("SELECT id,level,published FROM docs WHERE url=?", (url,)).fetchone()
    if old and (old[1]>level or level==0):
        return
    title, body = clean(title)[:230],clean(body)[:55000]
    fields = (host,title,body,published or (old[2] if old else 0),level,time.time() if level==2 else 0)
    if old:
        rid = old[0]
        db.execute("UPDATE docs SET host=?,title=?,body=?,published=?,level=?,checked=? WHERE id=?",(*fields,rid))
        db.execute("DELETE FROM corpus WHERE rowid=?",(rid,))
    else:
        rid=db.execute("INSERT INTO docs(host,title,body,published,level,checked,url) VALUES (?,?,?,?,?,?,?)",(*fields,url)).lastrowid
    db.execute("INSERT INTO corpus(rowid,title,body) VALUES (?,?,?)",(rid,title,body))


def parse_feed(db,host,root):
    for item in root.xpath('//*[local-name()="item" or local-name()="entry"]')[:100]:
        def get(tag):
            node=item.find("{*}"+tag)
            return (node.text or node.get("href") or "").strip() if node is not None else ""
        body=get("encoded") or get("content") or get("description") or get("summary")
        if "<" in body:
            body=html.fragment_fromstring(body,create_parent=True).text_content()
        date=get("pubDate") or get("published") or get("updated")
        try:
            stamp=(datetime.fromisoformat(date) if date[:4].isdigit() else parsedate_to_datetime(date)).timestamp()
        except (TypeError,ValueError,OverflowError):
            stamp=0
        save(db,host,get("link"),get("title"),body,stamp,1)


def from_map(db,host,root):
    for url in root.xpath('/*/*[local-name()="url"]/*[local-name()="loc"]/text()')[:5000]:
        if allowed(url,host):
            label=unquote(urlsplit(url).path.rstrip("/").split("/")[-1]).replace("-"," ")
            if len(label)>5:
                save(db,host,url,label.capitalize())


def parse_xml(data):
    return etree.fromstring(data,parser=etree.XMLParser(no_network=True,resolve_entities=False,load_dtd=False))


async def feed_prefix(response, limit=100, byte_limit=6_000_000):
    """Keep complete entries from large feeds without loading the entire archive."""
    parser=etree.XMLPullParser(events=("end",),no_network=True,resolve_entities=False,load_dtd=False)
    entries=etree.Element("entries")
    remaining=byte_limit
    async for chunk in response.aiter_bytes(chunk_size=32768):
        parser.feed(chunk[:remaining])
        for _,node in parser.read_events():
            if etree.QName(node).localname in ("item","entry"):
                entries.append(node)
                if len(entries)>=limit:
                    return entries
        remaining-=len(chunk)
        if remaining<=0:
            if not len(entries):
                raise ValueError("no complete feed entry within limit")
            return entries
    parser.close()
    return entries


async def refresh(hosts=FEEDS):
    sem=asyncio.Semaphore(4)
    db=sqlite3.connect(DB,timeout=6)
    init(db)
    async def site(host,path):
        async with sem, httpx.AsyncClient(proxy=PROXY,trust_env=False,timeout=14,
                      headers={"User-Agent":AGENT+"/1.0"},follow_redirects=False) as client:
            base="https://"+host
            robots=RobotFileParser()
            last=0
            async def fetch(url,kind="feed"):
                nonlocal last
                headers={}
                if kind!="robots":
                    if not allowed(url,host) or not robots.can_fetch(AGENT,url):
                        return
                    await asyncio.sleep(max(0,last+max(1,robots.crawl_delay(AGENT) or 0)-time.monotonic()))
                    old=db.execute("SELECT etag,modified,updated FROM fetch WHERE url=?",(url,)).fetchone()
                    if old and kind=="map" and time.time()-old[2]<86400:
                        return
                    if old and old[0]:headers["If-None-Match"]=old[0]
                    if old and old[1]:headers["If-Modified-Since"]=old[1]
                last=time.monotonic()
                async with client.stream("GET",url,headers=headers) as res:
                    if kind=="robots" and res.status_code in (404,410):
                        return b""
                    if res.status_code==304:return
                    res.raise_for_status()
                    data=bytearray()
                    if kind=="feed":
                        root=await feed_prefix(res)
                    else:
                        async for chunk in res.aiter_bytes():
                            data.extend(chunk)
                            if len(data)>6_000_000:raise ValueError("size")
                    if kind!="robots":
                        validators=(url,res.headers.get("etag"),res.headers.get("last-modified"),time.time())
                        if kind=="html":
                            tree=html.fromstring(bytes(data),parser=html.HTMLParser(encoding='utf-8'))
                            title=tree.xpath("string(//h1[1])") or tree.xpath("string(//title)")
                            paragraphs=tree.xpath("//article//p | //div[contains(@class,'entry-content') or contains(@class,'td-post-content')]//p")
                            body=" ".join(p.text_content() for p in paragraphs)
                            if title and len(body)>350:
                                save(db,host,url,title,body,level=2)
                            db.execute("UPDATE docs SET checked=? WHERE url=?",(time.time(),url))
                        else:
                            if kind!="feed":
                                root=parse_xml(bytes(data))
                            if kind=="feed":
                                parse_feed(db,host,root)
                            elif kind=="map":
                                from_map(db,host,root)
                            elif kind=="root":
                                return root
                        db.execute("INSERT OR REPLACE INTO fetch VALUES (?,?,?,?)",validators)
                        db.commit()
                    return bytes(data)
            issues=[]
            try:
                policy=await fetch(base+"/robots.txt","robots")
                robots.parse(policy.decode(errors="replace").splitlines())
                if (robots.crawl_delay(AGENT) or 0)>240:
                    raise ValueError("delay")
                try:
                    await fetch(base+path)
                except (ValueError,httpx.HTTPError,etree.LxmlError):
                    issues.append("feed")
                if host in MAPS:
                    try:
                        root=await fetch(base+MAPS[host],"root")
                    except (ValueError,httpx.HTTPError,etree.LxmlError):
                        issues.append("map")
                        root=None
                    if root is not None:
                        urls=root.xpath('/*/*[local-name()="sitemap"]/*[local-name()="loc"]/text()')
                        for url in [u for u in urls if re.search(r"/(post-sitemap\d*|wp-sitemap-posts-(post|livros?|biblioteca)-\d+)\.xml$",u)][:15]:
                            try:
                                await fetch(url,"map")
                            except (httpx.HTTPError,etree.LxmlError,ValueError) as exc:
                                issues.append(type(exc).__name__)
                                if isinstance(exc,httpx.HTTPStatusError) and exc.response.status_code in (403,429):
                                    break
                    targets=db.execute("""SELECT url FROM docs WHERE host=? AND checked=0 AND level<2
                        ORDER BY (title LIKE '%tica argumentativa%') DESC,(title LIKE '%hoppe%') DESC,
                        (title LIKE '%praxeologia%') DESC,id DESC LIMIT 6""",(host,)).fetchall()
                    for (url,) in targets:
                        try:await fetch(url,"html")
                        except (httpx.HTTPStatusError,etree.LxmlError):
                            db.execute("UPDATE docs SET checked=? WHERE url=?",(time.time(),url))
                            db.commit()
                            break
            except (httpx.HTTPError,ValueError,etree.LxmlError,TypeError) as err:
                db.rollback()
                issues.append(type(err).__name__)
            count=db.execute("SELECT count(*) FROM docs WHERE host=?",(host,)).fetchone()[0]
            detail=",".join(issues) or "ok"
            db.execute("INSERT OR REPLACE INTO status VALUES (?,?,?)",(host,time.time(),detail))
            db.commit()
            print(host,count,detail,flush=True)
    try:
        await asyncio.gather(*(site(h,p) for h,p in FEEDS.items() if h in hosts))
    finally:
        db.close()


if __name__=="__main__":
    asyncio.run(refresh())
