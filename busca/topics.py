"""Local topic selection. Activations use matching phrases, never substrings."""
import json
import math
import re
from pathlib import Path

from app.tools.search_relevance import tokens

RULES = {
    "argumentação": {
        10:"hoppe|hoppeana|hoppeano|hoppean|etica argumentativa|argumentation ethics|kinsella",
        7:"contradicao performativa|performative contradiction|argumentation a priori",
        3:"argumentativa|performativa|justificar|autopropriedade"},
    "libertarianismo": {
        10:"libertarianismo|libertario|libertaria|libertarios|libertarian|libertarianism|anarcocapitalismo|anarcho capitalism|ancap|agorismo|agorism|rothbard|rothbardiano|walter block|lew rockwell",
        8:"autopropriedade|propriedade de si mesmo|self ownership|principio da nao agressao|non aggression principle|apropriacao original|direito natural|jusnaturalismo|propriedade intelectual|intellectual property",
        4:"propriedade privada|private property|pna|coercao|nao agressao|estado minimo"},
    "escola austríaca": {
        10:"mises|hayek|praxeologia|praxeology|catalaxia|catallactics|escola austriaca|austrian school|economia austriaca|ciclo austriaco|austrian economics|menger|bohm bawerk|huerta de soto|israel kirzner",
        8:"preferencia temporal|time preference|utilidade marginal|marginal utility|acao humana|human action|calculo economico|economia de mercado|ciclos economicos|business cycle|teoria subjetiva do valor",
        4:"socialismo|empreendedorismo|capitalismo|livre mercado|free market"},
    "moeda": {
        9:"moeda perde valor|perda de poder de compra|desvalorizacao da moeda|criacao de dinheiro|reserva fracionaria|reservas fracionarias|fractional reserve|padrao ouro|gold standard|expansao crediticia|expansao de credito|credit expansion|efeito cantillon",
        6:"poder de compra|politica monetaria|monetary policy|inflacao|inflation|banco central|central bank",
        3:"juros|moeda|credito|bancos|dinheiro|money|interest rates"},
    "liberalismo": {
        9:"liberalismo classico|classical liberalism|liberalismo|adam smith|john locke|bastiat|mercado livre e concorrencia",
        5:"liberdade economica|liberdade individual|liberdade contratual|direitos naturais",
        3:"liberdade|mercado|direitos individuais"},
    "escolástica": {
        10:"tomas de aquino|aquinas|tomismo|tomista|suma teologica|summa theologiae|escolastica|escolastico",
        6:"lei natural|causa final|causas finais|virtudes cardeais|pecados capitais"}
}
VECTORS = Path(__file__).with_name("topics.json")
EXAMPLES = {
 "argumentação":"É possível justificar a propriedade de si mesmo sem cair em contradição? Ethics of argumentation and performative contradiction in Hoppe",
 "libertarianismo":"Quem é dono do meu corpo? Direitos de propriedade, agressão, coerção e consentimento. Self ownership, private property and libertarian theory",
 "escola austríaca":"Como os preços transmitem conhecimento? Escolhas individuais e o cálculo econômico em uma ordem espontânea. Austrian economic theory",
 "moeda":"Como a criação de dinheiro pelos bancos afeta os preços e as taxas de juros? Money supply and inflation",
 "liberalismo":"Liberdade individual, limites do poder do Estado, concorrência e livre comércio. Classical liberalism",
 "escolástica":"Lei natural, virtudes e vícios na filosofia medieval de Tomás de Aquino. Thomism and natural law",
 "outros":"Como configurar o sistema operacional, programar em Python e instalar pacotes? Computer technology",
 "geral":"Viagem, esportes, receitas, animais, entretenimento, atualidades e notícias sobre saúde e ciência",
}
PATTERNS={key:[(points, re.compile(r"\b(?:"+phrases+r")\b")) for points,phrases in rules.items()] for key,rules in RULES.items()}


def classify(query):
    if re.search(r"(?:^|\s)(?:!|[-+]\w|\w+:)|https?://",query,re.I):
        return "",0
    text=" ".join(tokens(query))
    scores={key:sum(points*len(p.findall(text)) for points,p in patterns) for key,patterns in PATTERNS.items()}
    best=max(scores,key=scores.get)
    return (best if scores[best]>=6 else ""),scores[best]


def unit(v):
    norm=math.sqrt(sum(x*x for x in v))
    return [x/norm for x in v]


async def build():
    import semantic
    vectors=await semantic.embed(["search_document: "+v for v in EXAMPLES.values()])
    VECTORS.write_text(json.dumps(dict(zip(EXAMPLES,[unit(v) for v in vectors],strict=True))))


async def infer(query):
    import semantic
    references=json.loads(VECTORS.read_text())
    v=unit((await semantic.embed(["search_query: "+query]))[0])
    scores={k:sum(a*b for a,b in zip(v,w,strict=True)) for k,w in references.items()}
    key=max(scores,key=scores.get)
    text=set(tokens(query))
    if text & {"moeda","monetario","monetaria","inflacao","dinheiro","bancos","juros","credito"}:
        key="moeda"
    if key=="argumentação" and not text & {"argumentacao","justificar","contradicao","fundamento","performativa","argumento","argumentos","etica","justificacao","propriedade","ethics"}:
        return ""
    if key in RULES and scores[key]>=.57 and scores[key]-max(scores["outros"],scores["geral"])>.065:
        return key
    return ""


if __name__=="__main__":
    import asyncio
    asyncio.run(build())
