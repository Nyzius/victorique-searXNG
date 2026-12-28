"""Local term scoring and bounded per-engine feedback. No stored search text."""

from collections import Counter, defaultdict
from urllib.parse import urlsplit
import math
import re
import unicodedata

# Function words are ignored only when the query also has meaningful words.
STOP = set(
    """a as o os um uma uns umas de da do das dos em na no nas nos com por pra para e ou que se
ao aos entre como qual quais quem quando onde sobre este esta isso esse essa me
a an the of to for from and or in on with how is what which when who where about this that""".split()
)
INTRO = set(
    """guia entender compreender aprender explicacao explique introducao tutorial significado
guide understand understanding introduction learn explain explanation""".split()
)
TOKEN = re.compile(r"[^\W_]+(?:\+\+|#)?")
OPERATOR = re.compile(r"(?:^|\s)(?:(?:site|filetype|inurl|intitle):|[!\-])\S+", re.I)


def tokens(text):
    plain = unicodedata.normalize("NFKD", text.casefold())
    return TOKEN.findall("".join(c for c in plain if not unicodedata.combining(c)))


def focus(query):
    query = OPERATOR.sub(" ", query)
    words = tokens(query)
    quoted = {word for phrase in re.findall(r'["“]([^"”]+)["”]', query) for word in tokens(phrase)}
    terms = [w for w in words if w not in STOP or w in quoted] or words
    if any(w not in INTRO and w not in STOP for w in terms):
        terms = [w for w in terms if w not in INTRO or w in quoted]
    return terms, quoted


def relevance(query, rows):
    """Score token coverage and adjacent pairs without hard rejection."""
    terms, quoted = focus(query)
    if not terms or not rows:
        return [0.0] * len(rows)
    docs = [(tokens(r["title"]), tokens(r["snippet"])) for r in rows]
    df = Counter(term for title, body in docs for term in set(title + body))
    # Terms absent from every candidate cannot distinguish the candidates.
    weights = {
        w: (1.6 if w in quoted else 1.0) * (1 + min(1.5, math.log((len(rows) + 1) / (df[w] + 1))))
        for w in terms
        if df[w]
    }
    if not weights:
        return [0.0] * len(rows)
    total = sum(weights.values())
    pairs = set(zip(terms, terms[1:]))
    scores = []
    for title, body in docs:
        t, b = set(title), set(body)
        coverage = (
            sum(weight * (1.0 if w in t else 0.70 if w in b else 0.0) for w, weight in weights.items())
            / total
        )
        if pairs:
            title_pairs = set(zip(title, title[1:]))
            body_pairs = set(zip(body, body[1:]))
            phrase = (len(pairs & title_pairs) + 0.7 * len((pairs - title_pairs) & body_pairs)) / len(pairs)
            coverage = 0.8 * coverage + 0.2 * phrase
        scores.append(coverage)
    return scores


def weight(stats, engine, profile, language):
    return stats.get(engine, {}).get("weights", {}).get((profile, language), 1.0)


def score_adjustments(rows, query, profile, language, stats, learn=None):
    # The academic panel has already matched concepts in both languages.
    if profile == "papers" and all("paper_quality" in r for r in rows):
        lexical = [r["paper_quality"] for r in rows]
    else:
        lexical = relevance(query, rows)
    samples = defaultdict(list)
    shifts = []
    for row, match in zip(rows, lexical):
        engines = row["engines"]
        # Avoid multiplying the bonus again when engines agree.
        factor = sum(weight(stats, e, profile, language) for e in engines) / len(engines) if engines else 1.0
        shifts.append(24 * match + 16 * (factor - 1.0))
        distinct = {"duckduckgo" if e == "duckduckgo web" else e for e in engines}
        for e in engines:
            if len(samples[e]) < 5:
                samples[e].append((match, len(distinct) > 1))
    if learn is not None:
        for e, status in learn.items():
            if e not in stats or status in ("Sem resultados", "Grupo sem resposta"):
                continue
            if status == "Respondeu":
                if not samples[e]:
                    continue
                # Use title/snippet overlap as a proxy, not a claim of factual accuracy.
                # A query with no lexical overlap gives no quality signal.
                if not any(lexical):
                    continue
                quality = sum(0.8 * m + 0.2 * agree for m, agree in samples[e]) / len(samples[e])
                target = 0.80 + 0.45 * quality
            else:
                target = 0.75
            old = weight(stats, e, profile, language)
            stats[e].setdefault("weights", {})[profile, language] = min(
                1.25, max(0.75, 0.8 * old + 0.2 * target)
            )
    return shifts


# The SearXNG request language is a preference, not a label for every hit.
_PT = set("""não uma são aos das dos pela pelo pelos pelas para por mais também muito como
sobre entre até foi está esse essa este esta será mas com sem seu sua seus suas aos da do
nas nos em que Brasil brasileira brasileiro brasileiros brasileiras você usuários acesso
edição livro livros pesquisa artigo artigos notícias educação saúde economia política
português governo escola universidade história guia direito sociedade ciência
programação código exemplo nossa todos isso aqui quando onde pode fazer""".casefold().split())
_BR = {"brasil","brasileiro","brasileira","brasileiros","brasileiras","brasilia","br"}
_PT = {t for w in _PT for t in tokens(w)}
_STRONG_PT = re.compile(r"ã|õ|ç[ãõ]|\b(?:você|não|saúde|também|português|até)\b",re.I)


def portuguese_bonus(row, language):
    """Bounded language preference. Never infer the language from the request."""
    if language != "pt-BR":
        return 0
    location = urlsplit(row["url"])
    host = (location.hostname or "").lower().rstrip(".")
    path = location.path.lower()
    lang = str(row.get("language","")).casefold().replace("_","-")
    if lang in ("pt-br","por-br") or host.startswith("pt-br.") or re.search(r"/pt-br(?:/|$)",path):
        return 7
    brazil = host.endswith(".br") or host.startswith("br.")
    portuguese = (lang in ("pt","por","portuguese","português") or host.startswith("pt.")
                  or host.endswith(".pt") or re.search(r"/pt(?:/|$)",path))
    title = row["title"]
    # Exclude locally generated Portuguese labels (edition, publisher, date).
    snippet = row.get("snippet","") if not row.get("meta") else ""
    body = title + " " + snippet[:430]
    terms = set(tokens(body))
    if lang in ("en","eng","es","spa","fr","fra","de","deu") and not portuguese:
        return 1 if brazil else 0
    signal = len(terms & _PT)
    if not portuguese and not brazil and len(terms & {"el","los","las","del","una","con","desde"}) >= 2 and not _STRONG_PT.search(body):
        return 0
    if portuguese or _STRONG_PT.search(body) or signal >= 3:
        return 7 if brazil or terms & _BR else 5
    if brazil:
        return 4
    if signal >= 2 or terms & {"brasileiro","brasileira","brasileiros","brasileiras"}:
        return 2
    return 0


def prefer_portuguese(rows, language):
    """Reinstate a modest preference after semantic ranking, before paging."""
    if language != "pt-BR":
        return rows
    return [r for _,r in sorted(enumerate(rows),
            key=lambda pair: pair[0] - .6 * portuguese_bonus(pair[1], language))]
