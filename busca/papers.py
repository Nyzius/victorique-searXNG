"""Bilingual academic search. All external retrieval goes through the local SearXNG."""
import asyncio
from dataclasses import dataclass
from itertools import zip_longest
import math
import time
import re
from urllib.parse import urlsplit, unquote, quote

import httpx

import academic_translation
from app.tools import searx_local as local
from app.tools.search_relevance import focus, tokens

MAX_PAGES = 3
MAX_POOL = 54
# The translator may miss proper names or translate a technical term too literally.
GIVEN = set("john adam friedrich ludwig hans hermann immanuel karl robert georg david jean milton murray jurgen john thomas".split())
NAMES = "hoppe kant hegel plato aristotle rawls nozick popper mill mises hayek rothbard friedman keynes smith locke marx engels nietzsche hume hobbes frege sen habermas bentham austin wittgenstein leibniz spinoza schopenhauer foucault russell descartes".split()
ALIASES = {"ethic":"ethics", "ethical":"ethics", "etico":"etica", "eticas":"etica","platao":"plato","aristoteles":"aristotle","kantian":"kant","kantiana":"kant",
           "kantiano":"kant","hoppeana":"hoppe","hoppeano":"hoppe","hoppean":"hoppe",
           "keynesian":"keynes","keynesiana":"keynes","keynesiano":"keynes"}
EXTRA = set("as by is articles scientific journal the a and do e on in by for from with para entre seu sua seus suas de dos das da artigo artigos papers study studies estudos estudo effects efeitos impacto impact research revisao review analise analysis artigos scholarly paper scientific pesquisa pesquisas acerca sobre hans hermann".split())
PHIL = set("etica ética moral ethics philosophy filosofia epistemologia epistemology metaphysics metafisica justice justica argumentation argumentativa ontologia ontology".split())
ECON = set("economics economy economic economia economica economico monetary monetaria monetario inflation inflacao fiscal juros macroeconomia microeconomia macroeconomics taxation tributacao econometria econometrics finance financas".split())
SCOPES = {
    "filosofia": ["philpapers.org/rec/", "philarchive.org/rec/"],
    "economia": ["ideas.repec.org", "econpapers.repec.org"],
    "revistas de filosofia": ["scielo.br/j/kr/", "scielo.br/j/trans/", "scielo.br/j/man/", "journals.publishing.umich.edu/ergo/", "quod.lib.umich.edu/p/phimp/"],
    "revistas de economia": ["aeaweb.org/articles", "scielo.br/j/rbe/", "scielo.br/j/neco/", "scielo.br/j/ee/", "qjae.mises.org/article/"],
}
SOURCES = {
    "philpapers.org":"PhilPapers", "philarchive.org":"PhilArchive",
    "ideas.repec.org":"IDEAS/RePEc", "econpapers.repec.org":"EconPapers",
    "scielo.br":"SciELO", "journals.publishing.umich.edu":"Ergo",
    "quod.lib.umich.edu":"Philosophers’ Imprint", "aeaweb.org":"American Economic Association",
    "qjae.mises.org":"Quarterly Journal of Austrian Economics",
}
OPERATOR = re.compile(r"(?:^|\s)(?:!|[-+]\w|\w+:)|https?://", re.I)


def word(t):
    if t in ALIASES:
        return ALIASES[t]
    if len(t) > 4 and t.endswith("s") and not t.endswith(("ss","is","us","ics")) and t not in NAMES:
        return ALIASES.get(t[:-1], t[:-1])
    return t


def words(text):
    return {word(t) for t in tokens(text)}


def scoped_source(url, scope):
    try:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").removeprefix("www.")
    except ValueError:
        return None
    for spec in SCOPES[scope]:
        domain, _, prefix = spec.partition("/")
        if host == domain and parsed.path.startswith("/" + prefix):
            if domain in ("philpapers.org","philarchive.org") and not re.match(r"^/rec/[A-Za-z0-9-]+/?$",parsed.path):
                continue
            if domain == "journals.publishing.umich.edu" and not parsed.path.startswith("/ergo/article/"):
                continue
            if domain == "ideas.repec.org" and not re.match(r"^/[aphcb]/", parsed.path):
                continue
            if domain == "econpapers.repec.org" and not parsed.path.lower().startswith(("/repec:", "/article/", "/paper/", "/bookchap/")):
                continue
            if domain == "scielo.br":
                if "/a/" not in parsed.path:
                    continue
                names = {"kr":"Kriterion", "trans":"Trans/Form/Ação", "man":"Manuscrito",
                         "rbe":"Revista Brasileira de Economia", "neco":"Nova Economia", "ee":"Estudos Econômicos"}
                return names[parsed.path.split("/")[2]] + " · SciELO"
            return SOURCES[domain]


@dataclass
class Plan:
    original: str
    english: str
    authors: set
    concepts: list
    scopes: list
    warning: str = ""
    method: str = ""

    def quality(self, row, scoped=False):
        # A surname alone (e.g. Hoppe trees) is not evidence for a specific theory.
        title = words(row["title"])
        whole = title | words(row["snippet"][:480])
        if not self.authors <= whole:
            return 0.0
        best = 0.0
        for concept in self.concepts:
            count = len(concept)
            n = len(concept & whole)
            if n < math.ceil(count * (1 if count <= 2 else .70)):
                continue
            # For broad queries, require a title signal or the entire concept in the abstract.
            # Web indexes often quote references and related papers as snippets.
            if scoped and not (concept or self.authors) & title:
                continue
            if count and not concept & title and n < count:
                continue
            required = concept | self.authors
            if required:
                best = max(best, (.68 * len(required & whole) + .32 * len(required & title)) / len(required))
        return best


def make_plan(query, data, warning=""):
    original = tokens(query)
    english = " ".join(str(data.get("english", "")).split())
    english = re.sub(r"['’]s\b", "", english)
    # Model output can only supply a short string of plain search terms.
    if (not re.fullmatch(r"[\w '’.,()\-]{1,240}", english)
            or len(tokens(english)) > len(original)*2+4 or not tokens(english)
            or OPERATOR.search(english) or set(tokens(english)) & {"site", "inurl", "filetype", "intitle"}):
        english = ""
    if tokens(english) == original:
        english = ""
    raw_terms = words(query)
    if "hoppe" in raw_terms and {"etica", "argumentativa"} <= words(query):
        if words(query) <= {"hoppe","etica","argumentativa","de","do","da","a","hans","hermann"}:
            english = "argumentation ethics Hoppe"
    if {"rawls","justica","equidade"} <= raw_terms and raw_terms <= {"justica","como","equidade","de","john","rawls","a","em","para"}:
        english = "justice as fairness Rawls"
    if {"teoria","austriaca","ciclo","economico"} == words(query) - {"do","dos","de"}:
        english = "Austrian business cycle theory"
    raw = words(query)
    field = data.get("field")
    explicit = words(str(data.get("author",""))) & raw
    names = raw & set(NAMES)
    # Keep explicitly named authors beyond the small dictionary when a full
    # proper name follows an author cue. Never infer a surname from translation.
    candidate = re.search(r"\b(?:de|por|by|autor)\s+(?:[A-ZÀ-Ý][\w-]+\s+){1,3}([A-ZÀ-Ý][\w-]+)$",query)
    if candidate and words(candidate[1]) <= words(english) and candidate[1].casefold() not in PHIL|ECON:
        explicit |= words(candidate[1])
    if not (raw | words(english)) & (PHIL | ECON) and field not in ("philosophy","economics","both"):
        names -= {"mill","sen","smith","austin"}
    authors = names | {a for a in explicit if len(a)>2 and a not in EXTRA and a not in PHIL | ECON}
    if authors and english and not authors <= words(english):
        # Keep surnames supplied by the user in the translated search too.
        english += " " + " ".join(sorted(authors - words(english)))
    variants = [query] + ([english] if english else [])
    concepts = []
    for text in variants:
        terms, quoted = focus(text)
        basic = {word(t) for t in terms if t not in EXTRA or t in quoted}
        if authors:
            basic -= GIVEN
        basic -= authors
        if not basic and not authors:
            basic = words(text)
        if basic and basic not in concepts:
            concepts.append(basic)
    if not concepts:
        concepts = [set()]
    scope = []
    corpus = raw | words(english)
    if field in ("philosophy","both") or corpus & PHIL or names & {"kant","rawls","hegel","hoppe","plato","aristotle"}:
        scope.append("filosofia")
    if field in ("economics","both") or corpus & ECON or names & {"mises","hayek","keynes","friedman","rothbard"}:
        scope.append("economia")
    if OPERATOR.search(query):
        scope = []
    return Plan(query, english, authors, concepts, scope, warning, data.get("method",""))


async def prepare(query):
    if OPERATOR.search(query) or not tokens(query):
        return make_plan(query,{})
    try:
        data = await academic_translation.translate(query)
        if not isinstance(data,dict) or not isinstance(data.get("english"),str):
            raise ValueError()
        return make_plan(query,data)
    except (TimeoutError, RuntimeError, OSError, ValueError, IndexError, KeyError, TypeError, StopIteration, httpx.HTTPError):
        return make_plan(query, {}, "Tradutor indisponível. Usei a consulta original e o glossário local.")


def merge_status(obs, update):
    for name, state in update.items():
        if name not in obs or state == "Respondeu" or obs[name] == "Sem resultados":
            obs[name] = state


def blend(groups):
    return [row for bunch in zip_longest(*groups) for row in bunch if row is not None]


def accepted(rows, plan, scoped=False):
    # Keep the matching record even if a different index supplied a shorter abstract.
    selected = []
    for row in rows:
        quality = plan.quality(row, scoped)
        if quality:
            selected.append(dict(row, paper_quality=quality))
    return selected


def article_doi(value):
    # Only accept explicit identifiers or a DOI in a resolver/publisher URL.
    raw = str(value or "").strip()
    if raw.lower().startswith(("http://","https://")):
        try:
            url = urlsplit(raw)
        except ValueError:
            return ""
        path = unquote(url.path).strip("/")
        if url.hostname not in ("doi.org","dx.doi.org","oadoi.org","www.doi.org"):
            match = re.search(r"(?:^|/)doi/(?:abs/|pdf/|full/|epdf/)?(10\..+)$",path,re.I)
            if not match:
                return ""
            path = match[1]
        raw = path
    raw = re.sub(r"^doi:\s*","",raw,flags=re.I)
    if not re.fullmatch(r"10\.\d{4,9}/[a-z0-9._;()/:+%-]{1,195}",raw,re.I):
        return ""
    if any(x in ("", ".", "..") for x in raw.split("/")) or "%" in raw:
        return ""
    return raw


def doi_link(doi):
    return "https://sci-hub.ru/" + quote(doi,safe="/.()-_") if article_doi(doi) == doi and doi else ""


async def collect(query, language, observations, source=""):
    direct = article_doi(query)
    if direct and not source:
        return [], dict(english="",author=[],pages=0,reserve=False,searches=[],partial=False,warning="",
                        doi=direct,links=[["Abrir DOI","https://doi.org/"+quote(direct,safe="/.()-_")],
                                          ["Sci-Hub",doi_link(direct)]])
    plan = await prepare(query)
    variants = [(query, language)]
    if plan.english:
        variants.append((plan.english, "en"))
    groups = []
    pages = 0
    used_reserve = False
    partial = False
    academic = local.PROFILES["papers"].split(",")
    spare = local.RESERVE["papers"].split(",")
    scopes = plan.scopes + ["revistas de " + s for s in plan.scopes]
    if source:
        scopes = [source]
    seen_scopes = set()

    def current(learn=False):
        feedback = None
        if learn:
            feedback = {k:v for k,v in observations.items() if k in academic + spare}
        return local.rank(blend(groups), "papers", MAX_POOL, query, language, feedback)

    async def fetch(text, lang, page, engines, scope=None):
        nonlocal partial
        ready = [e for e in engines if local.ready(e)]
        if not ready:
            return []
        if scope:
            seen_scopes.add(scope)
            restriction = " OR ".join("site:" + x for x in SCOPES[scope])
            text = f"({restriction}) {text}"
        status = {}
        try:
            rows, _ = await local.batch(client, {"q":text, "format":"json", "pageno":str(page),
                                                 "language":lang}, ready, status)
        except (httpx.HTTPError, ValueError):
            partial = True
            status = dict.fromkeys(ready, "Grupo sem resposta")
            rows = []
        merge_status(observations, status)
        if scope:
            rows = [r for r in rows if scoped_source(r["url"], scope)]
        if status and all(state == "Grupo sem resposta" for state in status.values()):
            partial = True
        matches = accepted(rows, plan, bool(scope))
        groups.append(matches)
        return [e for e in ready if any(e in (r.get("engines") or [r["engine"]]) for r in matches)]

    def scoped_job(scope):
        text, lang = variants[0] if scope.startswith("revistas") else variants[-1]
        return (text, lang, 1, web(), scope)

    def web():
        return [e for e in ("yahoo", "duckduckgo", "google cse")
                if local.ready(e)][:2]

    # One bounded round at a time. Only advance engines that supplied matches.
    # Each job tracks its own page, so a late reserve never skips its page 2.
    if source:
        jobs = [(t,l,1,web(),source) for t,l in variants]
        pending = []
    else:
        jobs = [(t,l,1,academic,None) for t,l in variants]
        pending = list(scopes)
        if pending:
            jobs.append(scoped_job(pending.pop(0)))
    async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=8.5) as client:
        try:
            async with asyncio.timeout(19):
                for step in range(MAX_PAGES):
                    if not jobs:
                        break
                    pages = max(pages, max(job[2] for job in jobs))
                    done = await asyncio.gather(*(fetch(*job) for job in jobs))
                    pool = current()
                    if len(pool) >= MAX_POOL or step == MAX_PAGES - 1:
                        break
                    jobs = [(t,l,page+1,engines,scope)
                            for (t,l,page,_,scope),engines in zip(jobs,done)
                            if engines and (source or not scope)]
                    if step == 0 and not source:
                        good = sum(r["paper_quality"] >= .78 for r in pool)
                        if len(pool) < 18 or good < 12:
                            available = [e for e in spare if local.ready(e)]
                            if available:
                                used_reserve = True
                                jobs.extend((t,l,1,available,None) for t,l in variants)
                    if pending:
                        jobs.append(scoped_job(pending.pop(0)))
                    if step == MAX_PAGES - 2 and pending:
                        jobs.append(scoped_job(pending.pop(0)))
        except TimeoutError:
            partial = True

    rows = current(learn=True)
    for row in rows:
        row.pop("paper_quality",None)
        doi = article_doi(row.get("doi")) or article_doi(row["url"])
        if doi:
            row.update(doi=doi, sci_hub=doi_link(doi))
        for scope in scopes:
            source = scoped_source(row["url"],scope)
            if source:
                row["source"] = source
                break
    return rows, dict(english=plan.english, method=plan.method, author=sorted(plan.authors), pages=pages,
                      reserve=used_reserve, searches=sorted(seen_scopes), partial=partial,
                      warning=plan.warning)
