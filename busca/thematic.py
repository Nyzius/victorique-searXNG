"""Only topical queries can trigger specialist searches. Never generate text."""
import asyncio
import re
import sqlite3
import time
from urllib.parse import urlsplit

import httpx

import academic_translation
import papers
import subject_index as index
import topics
from app.tools import searx_local as local
from app.tools.search_relevance import focus, tokens, portuguese_bonus

BR = ("rothbardbrasil.com","universidadelibertaria.com.br","institutohoppe.com","mises.org.br",
      "institutoliberal.org.br","institutoliberdade.com.br","gazetalibertaria.news")
EN = ("mises.org","freecapitalists.org","lewrockwell.com","hanshoppe.com","stephankinsella.com","propertyandfreedom.org",
      "libertarianinstitute.org","libertarianism.org","bobmurphyshow.com","rothbard.it")
ECON = ("econlib.org","mises.pt","misesde.org","jesushuertadesoto.com","juandemariana.org",
        "ufm.edu","mercatus.org","fee.org","cato.org","theihs.org","fraserinstitute.org")
JOURNALS = ("revistamises.org.br","qjae.mises.org","libertarianpapers.org","procesosdemercado.com",
            "independent.org","link.springer.com","mises.org")
CLASSICS=("oll.libertyfund.org","libertyfund.org")
TOMAS=("aquinas.cc","corpusthomisticum.org","newadvent.org")
TOPICS = {
    "argumentação": (BR[:4],("hanshoppe.com","stephankinsella.com","mises.org","propertyandfreedom.org")),
    "libertarianismo": (BR[:4],EN),
    "escola austríaca": (("mises.org.br","rothbardbrasil.com","institutohoppe.com"),("mises.org","jesushuertadesoto.com","econlib.org",*ECON)),
    "moeda": (("mises.org.br","rothbardbrasil.com","institutoliberal.org.br"),("mises.org","econlib.org","mercatus.org","fee.org")),
    "liberalismo": (("institutoliberal.org.br","institutoliberdade.com.br","mises.org.br"),(*CLASSICS,"econlib.org","fee.org","cato.org")),
    "escolástica": ((),TOMAS),
}
FILES=("biblioteca","livros","books","book","ebooks","library","publications","titles","pdf")
LIMIT=54


def host(row):
    try:
        return (urlsplit(row["url"]).hostname or "").removeprefix("www.")
    except ValueError:
        return ""


def eligible(q,profile,source,page):
    return (profile in ("web","news","papers","books") and not source and page==1
            and not papers.OPERATOR.search(q) and not papers.article_doi(q)
            and not re.fullmatch(r"[\d\s-]+[xX]?",q))


def stats():
    if not index.DB.is_file():
        return {}
    try:
        with sqlite3.connect(f"file:{index.DB}?mode=ro",uri=True,timeout=.2) as db:
            n,t,h=db.execute("SELECT count(*), sum(length(body)>0), count(distinct host) FROM docs").fetchone()
            last=db.execute("SELECT max(updated) FROM status").fetchone()[0]
            return dict(records=n,texts=t or 0,sites=h,last=last)
    except sqlite3.Error:
        return {}


def local_search(query,profile):
    if not index.DB.is_file():
        return []
    keys=focus(query)[0][:12]
    if not keys:
        return []
    # Tokens only. No raw FTS operators or SQL from the input.
    expr=" OR ".join('"'+t+'"' for t in dict.fromkeys(keys))
    try:
        with sqlite3.connect(f"file:{index.DB}?mode=ro",uri=True,timeout=.25) as db:
            results=db.execute("""SELECT d.url,d.title,snippet(corpus,1,'','',' … ',50),d.published,d.level
                FROM corpus JOIN docs d ON d.id=corpus.rowid
                WHERE corpus MATCH ? AND d.published>=?
                ORDER BY bm25(corpus,8,1) LIMIT 40""",
                (expr,time.time()-30*86400 if profile=="news" else 0)).fetchall()
    except sqlite3.Error:
        return []
    rows=[]
    for url,title,snippet,stamp,level in results:
        if profile=="news":
            snippet=time.strftime("%d/%m/%Y",time.gmtime(stamp))+" · "+snippet
        row=dict(url=url,title=title,snippet=snippet,engine="Índice local",engines=["Índice local"])
        if local.clean_url(url):
            rows.append(row)
    return rows


def targets(topic,profile,q=""):
    br,en=TOPICS[topic]
    if topic=="escolástica":
        return [] if profile != "web" else [(TOMAS,False)]
    if profile=="news":
        return [(("gazetalibertaria.news","mises.org.br","rothbardbrasil.com"),False),
                (("lewrockwell.com","libertarianinstitute.org","mises.org"),True)]
    if profile=="papers":
        return [(("revistamises.org.br","libertarianpapers.org","qjae.mises.org","procesosdemercado.com"),True)]
    if profile=="books":
        return [(("rothbardbrasil.com","institutohoppe.com","mises.org.br","universidadelibertaria.com.br"),False),
                (("oll.libertyfund.org","mises.org","libertyfund.org","freecapitalists.org"),True)]
    text=" ".join(tokens(q))
    focus_hosts={"huerta":"jesushuertadesoto.com","menger":"misesde.org","espanha":"juandemariana.org",
       "guatemala":"ufm.edu","portugal":"mises.pt","lew rockwell":"lewrockwell.com",
       "rothbard":"rothbard.it","murphy":"bobmurphyshow.com","libertarianism":"libertarianism.org",
       "liberdade economica":"fraserinstitute.org","direitos individuais":"theihs.org","public choice":"cato.org"}
    priority=[v for k,v in focus_hosts.items() if k in text and topic!="escolástica"]
    if topic in ("escola austríaca","argumentação","libertarianismo","moeda"):
        priority.append("freecapitalists.org")
    return [(br[:4],False),(tuple(dict.fromkeys((*priority,*en)))[:4],True)]


def scope_ok(row,profile):
    domain=host(row)
    path=urlsplit(row["url"]).path.lower()
    if profile=="papers":
        return (domain in JOURNALS and any(t in path for t in ("/article/","/articles/","/paper","/journal-libertarian-studies/","/publications/tir/"))
                or domain=="libertarianpapers.org" and len(path.strip("/"))>12 and "/author/" not in path)
    if profile=="books":
        return (path.startswith(("/online-book/","/titles/")) or any(re.search(r"/"+part+r"/[^/]+",path) for part in FILES)
                or path.endswith(".pdf") and any(w in (row["title"]+" "+path).lower() for w in ("livro","book","biblioteca","library")))
    if profile=="news":
        return domain in {d for group,_ in targets("libertarianismo","news") for d in group}
    return True


async def extra(q,profile,language,topic):
    groups=targets(topic,profile,q)
    if not groups:
        return [],False
    batches=[]
    translated=academic_translation.glossary(q)
    if topic=="moeda" and "moeda perde valor" in " ".join(tokens(q)):
        translated="inflation purchasing power"
    async def disk():
        rows=await asyncio.to_thread(local_search,q,profile)
        batches.append([r for r in rows if scope_ok(r,profile)])
    async def remote(domains,english,number):
        engines=[n for n in ("yahoo","duckduckgo","google cse") if local.ready(n)]
        if not engines:
            return
        # Search one grouped query per region. Do not change the Web engine weights.
        engine=engines[number%len(engines)]
        restrict=" OR ".join("site:"+d for d in domains)
        text=translated if english and translated else q
        if profile=="books":
            text += " (livro OR biblioteca OR book OR filetype:pdf)"
        args=dict(q=f"({restrict}) {text}",language="en" if english and translated else language,
                  format="json",pageno="1",engines=engine)
        if profile=="news":
            args["time_range"]="month"
        try:
            rows,errors=await local._request(client,args)
        except (ValueError,httpx.HTTPError):
            return
        if errors:
            local.observe([engine],rows,errors,0)
        valid=[r for r in rows if local.clean_url(r["url"]) and host(r) in domains and scope_ok(r,profile)]
        batches.append(valid)
    partial=False
    async with httpx.AsyncClient(trust_env=False,follow_redirects=False,timeout=3) as client:
        try:
            async with asyncio.timeout(3):
                await asyncio.gather(disk(),*(remote(d,e,n) for n,(d,e) in enumerate(groups)))
        except TimeoutError:
            partial=True
    choices=papers.make_plan(q,{"english":translated})
    if topic=="moeda" and "moeda perde valor" in " ".join(tokens(q)):
        choices.concepts.append({"poder","compra"})
    candidates=[]
    for batch in batches:
        for r in batch:
            title=papers.words(r["title"])
            # Do not admit articles citing the whole requested theory only in a reference list.
            if "hoppe" in choices.authors and {"etica","argumentativa"} in choices.concepts and not title & {"argumentativa","argumentation","hoppe"}:
                continue
            if choices.quality(r,True):
                candidates.append(r)
    candidates.sort(key=lambda row: (-choices.quality(row,True),row["engine"]!="Índice local"))
    ranked=local.rank(candidates,profile,16,q,language)
    return ranked,partial


def combine(base,supplements,q,profile,language,topic):
    # Preserve the base ranking and the existing consensus. An index is not a provider vote.
    allowed={d for pair in TOPICS[topic] for d in pair}
    if topic!="escolástica":
        allowed.update((*BR,*EN,*ECON,*CLASSICS,*JOURNALS))
    plan=papers.make_plan(q,{"english":academic_translation.glossary(q)})
    candidates={}
    for i,row in enumerate(base):
        boost=0
        if host(row) in allowed and plan.quality(row,True):
            boost=2.5
        candidates[local._result_key(row["url"])]=(i-boost,row)
    additions=0
    for i,raw in enumerate(supplements):
        key=local._result_key(raw["url"])
        if key in candidates:
            score,old=candidates[key]
            merged=list(dict.fromkeys(old["engines"]+[e for e in raw["engines"] if e!="Índice local"]))
            candidates[key]=(score-min(2,len(merged)-len(old["engines"])),dict(old,engines=merged))
            continue
        row=dict(raw)
        if profile=="books":
            row.update(source=host(row),access="Biblioteca especializada",meta="",author="",cover="")
        if profile=="papers":
            doi=papers.article_doi(row.get("doi")) or papers.article_doi(row["url"])
            if doi:
                row.update(doi=doi,sci_hub=papers.doi_link(doi))
        quality=plan.quality(row,True)
        score=4+2.7*additions+(1-quality)*10-.4*portuguese_bonus(row,language)
        candidates[key]=(score,row)
        additions+=1
    return [r for _,r in sorted(candidates.values(),key=lambda x:x[0])[:LIMIT]]


async def enhance(base,q,profile,language,topic,task=None):
    if not topic:
        return base,{}
    try:
        supplements,partial=await (task if task is not None else extra(q,profile,language,topic))
        rows=combine(base,supplements,q,profile,language,topic)
        return rows,dict(topic=topic,local=sum("Índice local" in r["engines"] for r in rows),partial=partial)
    except Exception:
        return base,dict(topic=topic,local=0,partial=True)
