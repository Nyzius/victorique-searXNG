"""Book catalogues via the configured network, with site-restricted searches via SearXNG."""
import asyncio
import json
import math
import re
import time
from urllib.parse import urlsplit, parse_qs, quote, urlencode

import httpx

from app.tools import searx_local as local, vpn_reader
from app.tools.search_relevance import focus, tokens, portuguese_bonus

import works
import bibliography
IA = "Internet Archive"
OA = "OpenAlex Livros"
DIRECT = {"archive": IA}
ENDPOINTS = {IA: "https://archive.org/advancedsearch.php",
             OA: "https://api.openalex.org/works"}
LG = "library genesis"
SITES = {
    "catalogs": {"books.google.com": "Google Livros", "search.worldcat.org": "WorldCat"},
    "classics": {"gutenberg.org": "Project Gutenberg", "standardebooks.org": "Standard Ebooks"},
    "academic": {"books.scielo.org": "SciELO Livros", "directory.doabooks.org": "DOAB",
                 "library.oapen.org": "OAPEN"},
}
SITES["zlibrary"] = {"z-library.sk":"Z-Library", "pt.z-library.sk":"Z-Library", "en.z-library.sk":"Z-Library"}
SOURCES = works.CAT | set(DIRECT) | set(SITES) | {"libgen"}
SCOPES = {
    "zlibrary": "site:z-library.sk/book/",
    "catalogs": "site:books.google.com/books OR site:search.worldcat.org/title/",
    "classics": "site:gutenberg.org/ebooks/ OR site:standardebooks.org/ebooks/",
    "academic": "site:books.scielo.org OR site:directory.doabooks.org/handle/ OR site:library.oapen.org/handle/",
}
WEB = ("yahoo", "duckduckgo", "google cse")
for name in (*ENDPOINTS,LG):
    local.STATS.setdefault(name,local.fresh())
def isbn(text):
    code = re.sub(r"^isbn(?:-1[03])?\s*:?\s*", "", text.strip(), flags=re.I)
    code = re.sub(r"[\s-]", "", code).upper()
    if re.fullmatch(r"\d{9}[0-9X]",code):
        valid = sum((10-i)*(10 if ch=="X" else int(ch)) for i,ch in enumerate(code)) % 11 == 0
    elif re.fullmatch(r"97[89]\d{10}",code):
        valid = sum((1 if i%2==0 else 3)*int(ch) for i,ch in enumerate(code)) % 10 == 0
    else:
        return ""
    return code if valid else ""


def text(value):
    if isinstance(value,list):
        value = ", ".join(str(x) for x in value[:3] if isinstance(x,(int,str)))
    return " ".join(str(value or "").split())[:230] if isinstance(value,(int,str)) else ""


def entry(title,url,source,author="",meta="",snippet="",cover="",access="Catálogo",engines=None,language=""):
    if not title or not local.clean_url(url):
        return None
    return dict(language=text(language),title=title[:190],url=url,source=source,author=author,meta=meta,
                snippet=" · ".join(filter(None,[author,meta,snippet]))[:480],cover=cover,
                access=access,engine=(engines or [source])[0],engines=engines or [source])


def archive(item,code):
    key = text(item.get("identifier"))
    if not re.fullmatch(r"[\w-][\w.-]{0,180}",key,re.ASCII):
        return None
    meta = [text(item.get("year")), "ISBN " + code if code else ""]
    return entry(text(item.get("title")),"https://archive.org/details/"+key,IA,
                 text(item.get("creator"))," · ".join(filter(None,meta)),
                 cover="https://archive.org/services/img/"+key,access="Acervo digital",language=item.get("language"))


def scholarly(item):
    access = item.get("open_access")
    if item.get("type") != "book" or not isinstance(access,dict) or not access.get("is_oa"):
        return None
    uri = text(item.get("id"))
    if not re.fullmatch(r"https://openalex.org/W[0-9]+",uri):
        return None
    authors = []
    for work in (item.get("authorships") or [])[:4]:
        if isinstance(work,dict) and isinstance(work.get("author"),dict):
            authors.append(text(work["author"].get("display_name")))
    # Keep HTTPS and fall back to a persistent catalogue record for old HTTP repositories.
    candidates = (access.get("oa_url"), item.get("doi"), uri)
    url = next((v for u in candidates if isinstance(u,str) and (v := local.clean_url(u))),uri)
    return entry(text(item.get("title")),url,OA,text(authors),text(item.get("publication_year")),
                 access="Acesso aberto indicado pelo OpenAlex",language=item.get("language"))


def scoped(row,group,code):
    url = local.clean_url(row["url"])
    if not url:
        return None
    parsed = urlsplit(url)
    host = parsed.hostname.removeprefix("www.")
    if host == "books.google.com.br":
        host = "books.google.com"
    source = SITES[group].get(host)
    if not source:
        return None
    path = parsed.path.rstrip("/")
    if group == "zlibrary":
        if not re.fullmatch(r"/book/[A-Za-z0-9_-]+(?:/[^/]+){1,3}",path):
            return None
        url = "https://" + host + path
    elif host == "books.google.com":
        value = parse_qs(parsed.query).get("id",[""])[0]
        if not path.startswith("/books") or not re.fullmatch(r"[A-Za-z0-9_-]{4,40}",value):
            return None
        url = "https://books.google.com/books?id=" + value
    elif host == "search.worldcat.org":
        if not re.search(r"/title/(?:[^/]+/oclc/)?\d+$",path):
            return None
    elif host == "gutenberg.org":
        if not re.fullmatch(r"/ebooks/\d+",path):
            return None
        url = "https://www.gutenberg.org" + path
    elif host == "standardebooks.org":
        if not re.fullmatch(r"/ebooks/[^/]+/[^/]+(?:/[^/]+){0,2}",path) or "/text/" in path:
            return None
    elif host == "books.scielo.org":
        if not re.fullmatch(r"/id/\w+(?:/pdf/[^/]+-\d{13}\.pdf)?",path):
            return None
    elif not re.fullmatch(r"/handle/\d+(?:\.\d+)+/\d+",path):
        return None
    title,desc = text(row["title"]),text(row["snippet"])
    if code and code not in re.sub(r"[\s-]","",title+desc).upper():
        return None
    access = {"classics":"Leitura gratuita","catalogs":"Catálogo","academic":"Livro acadêmico","zlibrary":"Ficha indexada"}[group]
    if source in ("DOAB","OAPEN"):
        access = "Acesso aberto"
    return entry(title,url,source,snippet=desc,access=access,engines=row.get("engines") or [row["engine"]])


def params(name,q,language,code):
    if name == OA:
        return dict(filter="type:book,is_oa:true",search=q,per_page=20,
                    select="id,title,authorships,publication_year,open_access,doi,type,language")
    terms = re.findall(r"\w+",q)[:18]
    expr = " AND ".join(f'"{term}"' for term in terms)
    query = f'isbn:"{code}"' if code else f"(title:({expr}) OR creator:({expr}))"
    return {"q":"mediatype:texts AND "+query,"output":"json","rows":26,
            "fl[]":["identifier","title","creator","year","language"]}


async def catalogue(client,name,query,language,code,obs):
    if not local.ready(name):
        return []
    start = time.monotonic()
    rows,failures = [],{}
    try:
        async with asyncio.timeout(8):
            async with client.stream("GET",ENDPOINTS[name],params=params(name,query,language,code)) as res:
                res.raise_for_status()
                body = bytearray()
                async for chunk in res.aiter_bytes():
                    if len(body)+len(chunk)>1_500_000:
                        raise ValueError("Resposta grande")
                    body.extend(chunk)
            data = json.loads(body)
            if name == OA:
                records = data["results"]
            else:
                records = data["response"]["docs"]
            for doc in records[:54]:
                if not isinstance(doc,dict):
                    continue
                if name == OA:
                    row = scholarly(doc)
                else:
                    row = archive(doc,code)
                if row:
                    rows.append(row)
    except (TimeoutError,httpx.TimeoutException):
        failures[name] = "timeout"
    except httpx.HTTPStatusError as error:
        failures[name] = str(error.response.status_code)
    except (httpx.HTTPError, KeyError, TypeError, ValueError, IndexError):
        failures[name] = "indisponível"
    local.observe([name],rows,failures,time.monotonic()-start)
    obs[name] = local.STATS[name]["last"]
    return rows


def select(groups,q,code,language,feedback):
    terms = set(focus(q)[0]) - {"livro","livros","books","book","autor","author"}
    if not terms:
        terms = set(tokens(q))
    unique = {}
    editions = set()
    for group in groups:
        for pos,row in enumerate(group):
            title,author = set(tokens(row["title"])),set(tokens(row["author"]))
            principal = title | author
            match = terms & principal
            if not code:
                covered = terms & (principal | set(tokens(row["snippet"])))
                if not row.get("catalog_match") and (not match or len(covered) < math.ceil(.72*len(terms))):
                    continue
            key = local._result_key(row["url"])
            if key in unique:
                old = unique[key][1]
                old["engines"] = list(dict.fromkeys(old["engines"] + row["engines"]))
                continue
            if row["source"] in ENDPOINTS and row["author"]:
                signature = (row["source"],tuple(tokens(row["title"])),tuple(tokens(row["author"])),
                             row["meta"].split(" · ")[0])
                if signature in editions:
                    continue
                editions.add(signature)
            score = 15*len(match)/max(1,len(terms)) - pos*.45
            if works.aquinas(row):score+=12
            if works.title_key(q)==works.title_key(row['title']):score+=15
            if terms == title or terms == author:
                score += 9
            if row["access"] in ("Leitura gratuita","Acesso aberto"):
                score += 10
            score += portuguese_bonus(row,language)
            if row.get("catalog_match"):
                score+=6 if row["source"]=="FreeCapitalists" else 1 if row["source"]=="LibertyArchive.net" else 5
            unique[key] = (score,row)
    rows = [x[1] for x in unique.values()]
    adjustments = local.score_adjustments(rows,q,"books",language,local.STATS,feedback) if not code else [0]*len(rows)
    ranked = []
    for (score,row),adjust in zip(unique.values(),adjustments):
        support = min(4,2*(len(row["engines"])-1))
        ranked.append((score+adjust+support,row))
    ranked.sort(key=lambda pair:-pair[0])
    return distinct_first(works.prefer_editions([row for _,row in ranked],q))[:54]


def book_identity(row):
    title=re.sub(r"(?i)\s*[\[(](?:pdf|epub|html|mobi)[\])]\s*$","",row["title"])
    title=works.title_key(title)
    title=re.sub(r"\s+(?:\d+\s*(?:a|th|st|nd|rd)?\s*)?(?:edicao|edition)(?: \d{4})?$","",title)
    author=bibliography.canonical(row.get("author") or "")
    if not author and works.aquinas(row):author="São Tomás de Aquino"
    if works.norm(author) in works.THOMAS:
        if title in ("sermao sobre o credo","exposicao sobre o simbolo dos apostolos a saber creio em deus"):
            title="credo"
    return bibliography.family(author,title)


def distinct_first(rows):
    # A first occurrence of every book precedes secondary editions, across all sites.
    counts={}
    def occurrence(row):
        key=book_identity(row)
        n=counts.get(key,0)
        counts[key]=n+1
        return n
    return sorted(rows,key=occurrence)


def genesis_record(row, code):
    url = row["url"]
    if url.startswith("http://"):
        url = "https://" + url[7:]
    if not local.clean_url(url):
        return None
    parts = urlsplit(url)
    if parts.hostname.removeprefix("www.") not in ("libgen.rs","libgen.is","libgen.li","libgen.st"):
        return None
    if parts.path.lower() not in ("/book/index.php","/book","/edition.php","/book.php","/ads.php") or not parts.query:
        return None
    if code and code not in re.sub(r"[\s-]", "", row["title"]+" "+row["snippet"]).upper():
        return None
    return entry(text(row["title"]),url,"Library Genesis",
                 snippet=text(row["snippet"]),engines=[LG],access="Registro bibliográfico")


def shortcuts(q, source):
    links = []
    if source in ("","zlibrary") and q not in (".",".."):
        links.append(["Z-Library","https://z-library.sk/s/"+quote(q,safe="")])
    if source in ("","libgen"):
        links.append(["Library Genesis","https://libgen.rs/search.php?"+urlencode({"req":q})])
    return links


async def collect(query,language,obs,source="",diagnostic=False):
    code = isbn(query)
    if not code and re.fullmatch(r"(?i)(?:isbn(?:-1[03])?\s*:?\s*)?[\d -]{9,}[0-9x]",query):
        return [],{"warning":"ISBN inválido. Confira os dígitos e pesquise novamente."}
    if not tokens(query):
        return [],{"warning":"Digite um título, autor ou ISBN."}
    q = code or query
    collection=[]
    if not code and (source in works.CAT or not source):
        collection=await asyncio.to_thread(works.catalogue,q,source)
    if source=='biblia':
        # A single canonical collection. Keep every book in scriptural order.
        import biblia
        order={name:i for i,name in enumerate(biblia.BOOKS)}
        collection.sort(key=lambda r:order.get(r['title'],len(order)))
        return collection,dict(partial=False,links=[],isbn=code)
    if source in works.CAT:
        return select([collection],q,code,language,None),dict(partial=False,links=[],isbn=code)
    jobs = [DIRECT[source]] if source in DIRECT else ([] if source else list(DIRECT.values()))
    if not code and source in ("","academic"):
        jobs.append(OA)
    scopes = [source] if source in SITES else ([] if source or code else list(SITES))
    if code and not source:
        scopes = ["zlibrary"]
    groups = [collection]
    partial = False

    async def genesis():
        if not local.ready(LG):
            obs[LG] = "Em pausa"
            return
        params = dict(q=q,format="json",language=language,pageno="1")
        started = time.monotonic()
        try:
            async with asyncio.timeout(6 if source or diagnostic else 3):
                records,_ = await local.batch(core,params,[LG],obs)
        except (TimeoutError, ValueError, httpx.HTTPError) as problem:
            failure = "timeout" if isinstance(problem, (TimeoutError, httpx.TimeoutException)) else "indisponível"
            local.observe([LG],[],{LG:failure},time.monotonic()-started)
            obs[LG] = local.STATS[LG]["last"]
            return
        groups.append([r for hit in records if (r:=genesis_record(hit,code))])

    async def direct(name):
        groups.append(await catalogue(proxy,name,q,language,code,obs))

    async def web(group,index):
        engines = [e for e in WEB if local.ready(e)]
        if not engines:
            return
        engines = engines[:2] if source else [engines[index % len(engines)]]
        status = {}
        scope = SCOPES[group]
        if source == "academic" and len(q.split()) > 1 and '"' not in q:
            scope = 'site:directory.doabooks.org/handle/ OR site:library.oapen.org/handle/ OR site:books.scielo.org/id/'
        params = dict(q="("+scope+") "+q,format="json",language=language,pageno="1")
        try:
            rows,_ = await local.batch(core,params,engines,status)
        except (ValueError,httpx.HTTPError):
            status = dict.fromkeys(engines,"Grupo sem resposta")
            rows = []
        for engine,state in status.items():
            if obs.get(engine)!="Respondeu":
                obs[engine]=state
        groups.append([book for row in rows if (book:=scoped(row,group,code))])

    async with (
        httpx.AsyncClient(trust_env=False,follow_redirects=False,timeout=8.5) as core,
        httpx.AsyncClient(proxy=vpn_reader.PROXY,trust_env=False,follow_redirects=False,timeout=7,
                          headers={"User-Agent":"VictoriqueBooks/1.0","Accept":"application/json"}) as proxy,
    ):
        try:
            async with asyncio.timeout(10):
                tasks = [direct(n) for n in jobs] + [web(g,i) for i,g in enumerate(scopes)]
                if source in ("","libgen"):
                    tasks.append(genesis())
                if source or diagnostic or code:
                    await asyncio.gather(*tasks)
                else:
                    pending={asyncio.create_task(t) for t in tasks}
                    try:
                        while pending:
                            done,pending=await asyncio.wait(pending,timeout=3.5,return_when=asyncio.FIRST_COMPLETED)
                            for task in done:task.result()
                            if pending and len([g for g in groups if g])>=3 and sum(map(len,groups))>=24:
                                partial=True
                                break
                    finally:
                        for task in pending:task.cancel()
                        await asyncio.gather(*pending,return_exceptions=True)
        except TimeoutError:
            partial = True
    feedback = None if diagnostic else {k:v for k,v in obs.items() if k in ENDPOINTS or k == LG}
    # Make ties independent of which server replied first.
    groups.sort(key=lambda group: group[0]["source"] if group else "")
    rows = select(groups,q,code,language,feedback)
    partial = partial or any(v not in ("Respondeu","Sem resultados") for v in obs.values())
    info = {"isbn":code,"partial":partial,"links":shortcuts(q,source)}
    if source == "libgen" and not rows and obs.get(LG) != "Sem resultados":
        info["warning"] = "Library Genesis · " + obs.get(LG,"indisponível") + ". Tente abrir a consulta no navegador."
    elif source=="zlibrary" and not rows:
        info["warning"] = "Nenhuma ficha indexada. A Z-Library pode pedir verificação no navegador."
    return rows, info
