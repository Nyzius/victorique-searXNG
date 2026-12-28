"""Pesquisa local compartilhada pelo chat e pelo painel da Victorique."""

import asyncio
from contextvars import ContextVar

preview=ContextVar("preview",default=None)
import json
import re
import time
from collections import Counter
from itertools import zip_longest
from pathlib import Path
from html import unescape
from html.parser import HTMLParser
from urllib.parse import unquote_plus, urlsplit, urlunsplit

import httpx

from app.tools.search_relevance import focus, score_adjustments, tokens, portuguese_bonus

ENDPOINT = "http://127.0.0.1:8888/search"
PROFILES = {
    "web": "yahoo,mwmbl,google cse,duckduckgo",
    "code": "github,stackoverflow,mdn",
    "papers": "arxiv,openalex,semantic scholar",
    "news": "bing news,brave.news",
    "images": "bing images,brave.images,openverse",
}
RESERVE = {
    "web": "encyclosearch,wiby,duckduckgo web",
    "code": "gitlab,superuser,askubuntu",
    "papers": "openairepublications,europepmc,crossref,google scholar",
    "news": "google news,duckduckgo news",
    "images": "flickr,wikicommons.images",
}


def fresh():
    return {
        "weights": {},
        "calls": 0,
        "success": 0,
        "empty": 0,
        "filtered": 0,
        "errors": 0,
        "streak": 0,
        "last_reply": 0,
        "until": 0,
        "last": "Ainda não consultado",
        "duration": 0,
    }


STATS = {
    name: fresh()
    for group in (*PROFILES.values(), *RESERVE.values(), "discuss.python", "arch linux wiki")
    for name in group.split(",")
}


DISABLED = set()
observer = None


def ready(name):
    return name not in DISABLED and STATS[name]["until"] <= time.monotonic()


def new_connection():
    # Preserve rejection pauses across VPN changes, but drop connection-specific timings.
    for d in STATS.values():
        previous = d.copy()
        d.update(fresh())
        if previous["until"] > time.monotonic() and previous["last"] != "Tempo esgotado":
            d.update(
                until=previous["until"],
                last=previous["last"] + " · pausa anterior"
                if "anterior" not in previous["last"]
                else previous["last"],
            )


def report(language="pt-BR"):
    now = time.monotonic()
    return [
        dict(
            name=name,
            enabled=name not in DISABLED,
            weight=round(next((v for (kind, lang), v in d["weights"].items() if lang == language), 1.0), 3),
            **{k: d[k] for k in ("calls", "success", "empty", "errors", "duration", "last", "filtered")},
            remaining=max(0, int(d["until"] - now + 0.99)),
        )
        for name, d in sorted(STATS.items())
    ]


def observe(names, rows, failures, elapsed, *, started=None):
    counts = Counter(engine for row in rows for engine in row.get("engines", [row["engine"]]))
    if observer:
        observer(names, counts, failures)
    now = time.monotonic()
    for name in names:
        d = STATS[name]
        d["calls"] += 1
        d["duration"] = round(elapsed, 2)
        # Overlapping language variants share a connection and a cooldown.
        blocked = d["until"] > now and d["last"].split(" · ")[0] in (
            "CAPTCHA", "Limite de consultas", "Acesso negado"
        )
        if counts[name] or name not in failures:
            key = "success" if counts[name] else "empty"
            d[key] += 1
            if not blocked:
                d.update(last="Respondeu" if counts[name] else "Sem resultados",
                         streak=0, until=0, last_reply=now)
            continue
        msg = failures[name].lower()
        d["errors"] += 1
        if "captcha" in msg:
            label, wait = "CAPTCHA", 3600
        elif any(v in msg for v in ("demasiad", "muitas solicitações", "muitas requisições",
                                     "limite", "429", "too many", "rate limit")):
            label, wait = "Limite de consultas", 3600
        elif any(v in msg for v in ("negado", "denied", "forbidden", "403")):
            label, wait = "Acesso negado", 1800
        else:
            if d["until"] > now or (started is not None and d["last_reply"] > started):
                continue
            if any(v in msg for v in ("esgotado", "timeout", "timed out")):
                label = "Tempo esgotado"
                d["streak"] = d["streak"] + 1 if d["last"] == label else 1
                wait = min(900 if name=="library genesis" else 120, 10 * 2 ** min(7,d["streak"]-1))
            else:
                label, wait = "Indisponível", 300
        if not blocked or now + wait > d["until"]:
            d.update(last=label, until=now + wait)


PREFERRED = (
    "docs.python.org",
    "kernel.org",
    "developer.mozilla.org",
    "docs.searxng.org",
    "docs.docker.com",
    "wiki.archlinux.org",
    "gov.br",
    "edu.br",
)
LOWER = ("quora.com", "facebook.com")
CORE_SETTINGS = Path(__file__).resolve().parents[3] / "rede/core-config/settings.yml"
CORE_HIGH = ("docs.python.org", "docs.searxng.org", "wiki.archlinux.org", "developer.mozilla.org")
CORE_LOW = ("quora.com",)
LEGACY_PINTEREST = r"(^|.*\.)pinterest\.com(\.br)?$"
TRACKING = {"gclid", "fbclid", "msclkid", "mc_cid", "mc_eid", "igshid", "dclid", "ttclid"}
HOST = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$", re.I)


class ResultsParser(HTMLParser):
    """Only keep headings, matching descriptions and engine labels of result articles."""

    def __init__(self):
        super().__init__()
        self.rows = []
        self.item = self.field = None
        self.heading = False

    def handle_starttag(self, tag, attrs):
        p = dict(attrs)
        classes = (p.get("class") or "").split()
        if tag == "article" and "result" in classes:
            self.item = dict(title="", url="", snippet="", engine="")
            self.field = None
            self.heading = False
        if self.item is None:
            return
        if tag == "h3":
            self.heading = True
        if tag == "a" and self.heading and not self.item["url"]:
            self.item["url"] = p.get("href") or ""
            self.field = "title"
        elif tag == "p" and "content" in classes:
            self.field = "snippet"
        elif tag == "div" and "engines" in classes:
            self.field = "engine"
        elif self.field == "engine" and tag in ("a", "svg"):
            self.field = None

    def handle_data(self, data):
        if self.item is not None and self.field and len(self.item[self.field]) < 1800:
            self.item[self.field] += data

    def handle_endtag(self, tag):
        if tag == "article" and self.item is not None:
            self.rows.append(self.item)
            self.item = self.field = None
        elif tag == "h3":
            self.heading = False
            self.field = None
        elif (tag, self.field) in (("p", "snippet"), ("div", "engine"), ("a", "title")):
            self.field = None


def clean_url(url):
    if len(url) > 1000 or re.search(r"[\s\\\x00-\x1f\x7f]", url):
        return None
    try:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").lower().rstrip(".")
        if (
            parsed.scheme != "https"
            or parsed.username is not None
            or parsed.port not in (None, 443)
            or not HOST.fullmatch(host)
            or host.endswith((".internal", ".localhost", ".lan", ".local", ".home.arpa"))
            or (host == "search.brave.com" and parsed.path.startswith("/go/"))
        ):
            return None
        keys = [(part, unquote_plus(part.partition("=")[0]).lower()) for part in parsed.query.split("&")]
        if any(k in {"signature", "x-amz-signature", "x-goog-signature", "sig"} for _, k in keys):
            return url
        query = "&".join(part for part, k in keys if not k.startswith("utm_") and k not in TRACKING)
        return urlunsplit(parsed._replace(query=query))
    except ValueError:
        return None


def _matches(host, domains):
    return any(host == domain or host.endswith("." + domain) for domain in domains)


def _legacy_priorities():
    # Only replace Hostnames for the exact old configuration. Other installations
    # and future custom rules (e.g. blocked domains) stay under SearXNG's control.
    try:
        config = CORE_SETTINGS.read_text()
    except (OSError, UnicodeError):
        return False
    def rule(domain):
        return r"(^|.*\.)" + re.escape(domain) + "$"

    expected = ["  high_priority:", *(f"    - '{rule(d)}'" for d in CORE_HIGH),
                "  low_priority:", f"    - '{LEGACY_PINTEREST}'",
                *(f"    - '{rule(d)}'" for d in CORE_LOW)]
    return config.partition("\nhostnames:\n")[2].splitlines() == expected


def _core_priority(row):
    try:
        host = (urlsplit(row["url"]).hostname or "").rstrip(".")
    except ValueError:
        return 0
    return _matches(host, CORE_LOW) - _matches(host, CORE_HIGH)


def _consensus_score(score, row, initial_votes):
    # SearXNG already used the first record's engines to rank it. Reward only
    # additional providers found while merging duplicates, at most four points.
    providers = {_provider(name) for name in row["engines"]}
    return score - min(4, 2 * (len(providers) - initial_votes))


def _provider(name):
    return "duckduckgo" if name == "duckduckgo web" else name


def _result_key(url):
    # Ignore fragments and trailing path slashes, never strip query values.
    parts = urlsplit(url)
    return (parts.hostname.lower(), parts.path.rstrip("/"), parts.query)


def rank(rows, profile, limit, query="", language="pt-BR", learn=None, *, page=1):
    unique, counts = {}, {}
    # Search snippets can include comments. Require the topic in the title
    # before Nomic or the consensus bonus can promote a Facebook post.
    topic = set(focus(query)[0]) if page == 1 and profile != "images" else set()
    if re.search(r"(?<!\w)facebook(?!\w)", query, re.I):
        topic.clear()
    for i, item in enumerate(rows):
        raw = item["url"]
        # arXiv publishes http identifiers for articles also available via HTTPS.
        if raw.startswith("http://arxiv.org/"):
            raw = "https://" + raw[7:]
        url = clean_url(raw)
        title = " ".join(item["title"].split())[:180]
        if not url or not title:
            continue
        host = urlsplit(url).hostname.removeprefix("www.").rstrip(".")
        if topic and _matches(host, ("facebook.com",)) and not topic.issubset(tokens(title)):
            continue
        key = _result_key(url)
        if profile == "images":
            pic = clean_url(item.get("image", ""))
            thumb = clean_url(item.get("thumb", "")) or pic
            if not pic or not thumb:
                continue
            key = _result_key(pic)
        names = list(dict.fromkeys(name for name in [*(item.get("engines") or []), item["engine"]] if name))
        snippet = " ".join(item["snippet"].split())[:480]
        if key in unique:
            _, existing, _ = unique[key]
            for field in ("doi", "language"):
                if item.get(field) and not existing.get(field):
                    existing[field] = item[field]
            existing["engines"] = list(dict.fromkeys(existing["engines"] + names))
            if item.get("paper_quality", 0) > existing.get("paper_quality", 0):
                existing.update(title=title, snippet=snippet, paper_quality=item["paper_quality"])
            if not existing["snippet"]:
                existing["snippet"] = snippet
            continue
        repeats = counts.get(host, 0)
        counts[host] = repeats + 1
        boost = 4 * _matches(host, PREFERRED) - 12 * _matches(host, LOWER)
        if profile == "code" and _matches(host, ("github.com", "stackoverflow.com", "gitlab.com")):
            boost += 5
        score = i - boost + (4 * repeats if profile != "papers" else 0)
        if profile == "images":
            score = i + repeats * 2
        row = {
            "title": title,
            "url": url,
            "snippet": snippet,
            "engine": " ".join(item["engine"].split())[:65],
            "engines": names,
        }
        for field in ("doi", "language"):
            if item.get(field):
                row[field] = item[field]
        if profile == "images":
            row.update(image=pic, thumb=thumb, size=item.get("size", ""))
        if profile == "papers" and "paper_quality" in item:
            row["paper_quality"] = item["paper_quality"]
            score = i * .15 - boost
        unique[key] = (score, row, len({_provider(name) for name in names}))

    # Merge all available results before truncating the page. Stable ties keep
    # the original order even when the peer is found near the end of a batch.
    records = list(unique.values())
    shifts = (
        score_adjustments([r[1] for r in records], query, profile, language, STATS, learn)
        if query
        else [0] * len(records)
    )
    def adjusted(i):
        record = records[i]
        # Academic scores run on a much smaller scale than ordinary result ranks.
        scale = .35 if profile == "papers" else 1
        return _consensus_score(*record) - shifts[i] - scale * portuguese_bonus(record[1], language)

    ranked = sorted(range(len(records)), key=adjusted)
    return [records[i][1] for i in ranked[:limit]]


async def lookup(query, profile="web", limit=10, language="pt-BR", page=1, observations=None):
    if profile not in PROFILES or language not in ("pt-BR", "en", "all"):
        raise ValueError("Perfil de pesquisa desconhecido.")
    query = " ".join(query.split())[:600]
    if not query:
        return []
    groups = [PROFILES[profile].split(","), RESERVE[profile].split(",")]
    if profile == "code":
        if re.search(r"\b(python|pip|asyncio|django|pandas)\b", query, re.I):
            groups[0][-1] = "discuss.python"
        elif re.search(r"\b(arch|cachyos|pacman)\b", query, re.I):
            groups[0][-1] = "arch linux wiki"
        elif re.search(r"\b(ubuntu|linux|systemd)\b", query, re.I):
            groups[0][-1] = groups[1].pop(2 if "ubuntu" in query.lower() else 1)
    available = [[e for e in g if ready(e)] for g in groups]
    # Avoid sending the same search to both DDG variants on a successful lookup.
    if (
        profile == "web"
        and STATS["duckduckgo"]["until"] > time.monotonic()
        and STATS["duckduckgo"]["last"] != "Tempo esgotado"
    ):
        available[1] = [e for e in available[1] if e != "duckduckgo web"]
    if available[0]:
        while len(available[0]) < len(groups[0]) and available[1]:
            if available[1][0] == "duckduckgo web" and "duckduckgo" in available[0]:
                break
            available[0].append(available[1].pop(0))
    params = {"q": query, "format": "json", "language": language, "pageno": str(page)}
    if profile == "images":
        params["safesearch"] = "1"
    first = []
    results = []
    outcomes = observations if observations is not None else {}

    def finish(candidates):
        ranked=rank(candidates, profile, limit, query, language, outcomes if page == 1 else None, page=page)
        if observations is not None:
            retained={name for row in ranked for name in row["engines"]}
            for name,status in outcomes.items():
                if name in STATS and status=="Respondeu" and name not in retained:
                    STATS[name]["filtered"]+=1
        return ranked

    async def initial_batch(client,names):
        # One request per engine. A slow group must not delay the first visible hits.
        slow=[e for e in names if e=="yahoo" or STATS[e]["streak"]>=2]
        fast=[e for e in names if e not in slow]
        if not fast or not slow or query.startswith("!"):
            return await batch(client,params,names,outcomes)
        async def request(group):
            try:
                rows,errors=await batch(client,params,group,outcomes)
                if rows:
                    partial=rank(rows,profile,min(limit,8),query,language)
                    if partial:preview.get()(partial)
                return rows,errors
            except (httpx.HTTPError,ValueError):
                outcomes.update(dict.fromkeys(group,"Grupo sem resposta"))
                return [],dict.fromkeys(group,"Grupo sem resposta")
        (a,x),(b,y)=await asyncio.gather(request(fast),request(slow))
        return [r for pair in zip_longest(a,b) for r in pair if r is not None],{**x,**y}

    async with (
        asyncio.timeout(19),
        httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=8.5) as client,
    ):
        for index, names in enumerate(available):
            if not names:
                continue
            try:
                if not index and profile=="web" and page==1 and preview.get():
                    rows,errors=await initial_batch(client,names)
                else:
                    rows, errors = await batch(client, params, names, outcomes)
            except (httpx.HTTPError, ValueError):
                if results:
                    return finish(first)
                raise
            if index:
                # Mix original and reserve results before de-duplication.
                merged = [r for pair in zip_longest(first, rows) for r in pair if r is not None]
                return finish(merged)
            first = rows
            if page > 1:
                return finish(rows)
            # Base the reserve decision on the visible page, not on hidden Nomic candidates.
            shown = 36 if profile == "images" else 18
            results = rank(rows, profile, min(limit, shown), query, language)
            publish=preview.get()
            if publish and profile=="web" and results:publish(results)
            if profile == "web":
                if STATS["duckduckgo"]["last"] not in (
                    "Tempo esgotado",
                    "Sem resultados",
                    "Ainda não consultado",
                ):
                    available[1] = [e for e in available[1] if e != "duckduckgo web"]
            # Supplement a sparse first page without dropping the usable results.
            contributing = {e for r in results for e in r["engines"] if e in names}
            target = 3 if profile == "web" else 2
            if results and (
                len(contributing) >= target or query.startswith("!") or (not errors and observations is None)
            ):
                return finish(first)
        return finish(first)


async def batch(client, params, names, observations):
    names = [n for n in names if n not in DISABLED]
    if not names:
        return [], {}
    start = time.monotonic()
    request = dict(params, engines=",".join(names))
    legacy = _legacy_priorities()
    if legacy:
        request["disabled_plugins"] = "hostnames"
    try:
        rows, errors = await _request(client, request)
    except httpx.ReadTimeout:
        # The whole local request expired. It gives no information about individual engines.
        if observations is not None:
            observations.update(dict.fromkeys(names, "Grupo sem resposta"))
        return [], {}
    if legacy:
        rows = sorted(rows, key=_core_priority)
    observe(names, rows, errors, time.monotonic() - start, started=start)
    if observations is not None:
        observations.update({name: STATS[name]["last"] for name in names})
    return rows, errors


TEST_QUERIES = {
    "web": "linux kernel",
    "code": "python asyncio",
    "news": "Brasil",
    "papers": "machine learning",
    "images": "montanhas",
}


async def diagnose(profile):
    observations = {}
    params = {
        "q": TEST_QUERIES[profile],
        "language": "pt-BR",
        "format": "json",
        "pageno": "1",
        "safesearch": "1",
    }
    async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=8.5) as client:
        for group in (PROFILES[profile], RESERVE[profile]):
            names = group.split(",")
            if profile == "code" and "github" in names:
                names.extend(["discuss.python", "arch linux wiki"])
            names = [e for e in names if ready(e)]
            if (
                "duckduckgo web" in names
                and STATS["duckduckgo"]["until"] > time.monotonic()
                and STATS["duckduckgo"]["last"] != "Tempo esgotado"
            ):
                names.remove("duckduckgo web")
            if names:
                await batch(client, params, names, observations)
    return observations


async def _request(client, params):
    async with client.stream("POST", ENDPOINT, data=params) as response:
        if (
            response.status_code == 403
            and params["format"] == "json"
            and response.headers.get("content-type", "").startswith("text/html")
        ):
            # A restored SearXNG configuration may only offer HTML.
            await response.aclose()
            params["format"] = "html"
            return await _request(client, params)
        response.raise_for_status()
        kind = response.headers.get("content-type", "").split(";", 1)[0].strip()
        if kind not in ("application/json", "text/html"):
            raise ValueError("Formato inesperado do SearXNG.")
        data = bytearray()
        async for chunk in response.aiter_bytes():
            if len(data) + len(chunk) > 2_000_000:
                raise ValueError("Resposta muito grande.")
            data.extend(chunk)
    if kind == "text/html":
        parser = ResultsParser()
        parser.feed(data.decode("utf-8", errors="replace"))
        parser.close()
        return parser.rows, {}
    obj = json.loads(data)
    if not isinstance(obj, dict) or not isinstance(obj.get("results"), list):
        raise ValueError("JSON inválido do SearXNG.")
    rows = []
    for item in obj["results"][:450]:
        if not isinstance(item, dict) or not all(isinstance(item.get(k), str) for k in ("title", "url")):
            continue

        def absolute(v):
            if not isinstance(v, str):
                return ""
            return "https:" + v if v.startswith("//") else v

        name = str(item.get("engine") or "")
        engines = item.get("engines")
        row = dict(
            title=unescape(item["title"]),
            url=absolute(item["url"]),
            snippet=unescape(str(item.get("content") or "")),
            engine=name,
        )
        for field in ("language", "doi"):
            value = item.get(field)
            if isinstance(value, str) and 0 < len(value) <= 220:
                row[field] = value
        if isinstance(engines, list) and all(isinstance(e, str) for e in engines):
            row["engines"] = engines or [name]
        if item.get("img_src"):
            row.update(
                image=absolute(item["img_src"]),
                thumb=absolute(item.get("thumbnail_src") or item.get("thumbnail")),
                size=str(item.get("resolution") or "")[:36],
            )
        rows.append(row)
    errors = {
        x[0]: str(x[1])
        for x in (obj.get("unresponsive_engines") or [])
        if isinstance(x, list) and len(x) > 1 and isinstance(x[0], str)
    }
    return rows, errors
