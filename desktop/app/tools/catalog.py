"""Select a small catalog from the current task without another model call."""
import re
import unicodedata
from dataclasses import dataclass


DISCOVER = "discover_tools"
GROUPS = {
    "documents": ("search_documents", "read_file"),
    "files": ("list_directory", "search_files", "read_file"),
    "write": ("write_file", "create_directory", "create_document"),
    "edit": ("edit_word", "edit_spreadsheet", "edit_pdf", "read_file"),
    "organize": ("move_files", "rename_file", "delete_file", "list_directory", "search_files"),
    "web": ("search_web", "read_url"),
    "system": ("get_system_metrics", "get_system_info"),
    "math": ("calculate",),
    "music": ("spotify_tocar", "spotify_controlar", "spotify_fila", "spotify_tocando", "spotify_buscar"),
}
PATTERNS = {
    "documents": r"document|anexo|\bpdf\b|relatorio|planilha|contrato|\bdocx\b|\bxlsx\b",
    "files": r"\barquivos?\b|\bpastas?\b|diretorio|[a-z]:\\|\b(?:files?|folders?)\b",
    "write": r"(cri[ea]|salv|grav|escrev|ger[ea]).{0,36}(arquiv|document|pasta|pdf|planilha|relatorio)",
    "edit": r"edit|revis|corrig|alter|atualiz",
    "organize": r"organiz|renome|mov[ea]|apag|delet|exclu",
    "web": r"internet|\bsite\b|noticia|naveg|\bweb\b|\bonline\b",
    "system": r"\b(?:cpu|ram|gpu|vram|hardware|processador)\b|memoria.{0,16}(uso|livre)",
    "math": r"calcul|\b\d+\s*[-+*/×÷]\s*\d+",
    "music": r"spotify|musica|\balbum\b|playlist|\bfaixa\b|\bpodcast\b|(?:que|qual) (?:esta )?tocando",
}
SPECIALTIES = {
    "edit": {
        "edit_word": r"\b(?:word|docx)\b",
        "edit_spreadsheet": r"planilha|\b(?:excel|xlsx|xlsm|csv|tsv)\b",
        "edit_pdf": r"\bpdf\b",
    },
    "music": {
        "spotify_controlar": r"paus|volume|aleatori|repit|curtir|descurtir|pul[ae]|retom",
        "spotify_tocar": r"\b(?:toca|toque|reproduza)\b",
        "spotify_fila": r"\bfila\b",
        "spotify_buscar": r"busqu|procur|pesquis",
        "spotify_tocando": r"\btocando\b|\bqual musica\b",
    },
    "system": {
        "get_system_metrics": r"uso|livre|temperatura|consumo|ocupad",
        "get_system_info": r"especifica|configuracao|\bqual modelo\b",
    },
}
DISCOVERY_SCHEMA = {
    "type": "function", "function": {
        "name": DISCOVER, "description": "Find tools for a task when the available tools are insufficient.",
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}},
                       "required": ["query"], "additionalProperties": False},
    },
}


def normalize(text):
    return "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c))


# Match the entire utterance. A greeting before a real task must not hide the task.
_GREETING = r"(?:oi+|ola|ei|e ai|bom dia|boa tarde|boa noite|hi|hello|hey)"
_SOCIAL = re.compile(
    rf"(?:(?:{_GREETING}|victorique) ){{0,2}}(?:"
    rf"{_GREETING}|tudo (?:bem|bom|certo)|como (?:vai|voce (?:esta|ta|vai)|esta voce)|"
    r"(?:muito )?obrigad[ao]|valeu|tchau|ate (?:mais|logo|amanha)|"
    r"quem e (?:voce|vc) (?:de verdade|e o que (?:voce |vc )?(?:faz|pode fazer|sabe fazer))|"
    r"quem e a pessoa que esta falando comigo|"
    r"quem (?:e (?:voce|vc|tu|a victorique|victorique)|voce e|es tu)|"
    r"(?:qual (?:e )?(?:o )?(?:seu|teu) nome|como (?:voce se chama|se chama|te chamas))|"
    r"(?:se apresente|apresente se|fale (?:um pouco )?sobre voce|o que (?:voce|vc) (?:faz|sabe fazer|pode fazer))|"
    r"(?:voce|vc) (?:e (?:uma )?(?:ia|inteligencia artificial|assistente)|esta ai)|"
    r"who are you|what s your name|what is your name|how are you|thank you|thanks"
    r")(?: (?:victorique|por favor|mesmo))?"
)


def is_small_talk(text):
    if not text or len(text) > 160:
        return False
    words = " ".join(re.findall(r"\w+", normalize(text)))
    return bool(_SOCIAL.fullmatch(words))


# Decide scope from the original request. A tool's own query cannot expand it.
_NO_WEB = re.compile(
    r"\b(?:offline|sem (?:a )?(?:web|internet|busca|pesquisa)|"
    r"(?:sem|nao|nunca|evite) (?:usar |use |acessar |acesse |consulte |faca |fazer |uma |a |na |o |"
    r"buscar |pesquisar |utilizar |utilize |pela |de |precisar |precisa |quero |que |voce |recorrer |em |nenhuma ){0,6}"
    r"(?:pesquis\w*|busc\w*|procur\w*|consultar|internet|web|google|online|naveg\w*)|"
    r"(?:do not|don t|without|no) (?:search\w*|brows\w*|web|internet)|"
    r"(?:apenas|somente|so) (?:localmente|com (?:o |seu )?conhecimento))\b"
)
_HISTORY = re.compile(r"\b(?:historico|nas? conversas?|conversas? (?:anteriores|passadas)|nossas? (?:mensagens|conversas?)|falamos|combinamos|decidimos|search_history)\b")
_PRIVATE = re.compile(
    r"\b(?:meu|minha|meus|minhas|seu|sua|teu|tua|senha|token|cpf|chave de api|localhost|comigo|anterior|acima|abaixo|disto|disso|"
    r"valor de [a-z]\b|(?:esse|essa|este|esta|aquele|aquela|nesse|nessa|desse|dessa) (?:assunto|valor|nome|caso|calculo|numero|pessoa)|"
    r"(?:[dn]?(?:ess|est)[ea]s?|seu|sua|do|da|no|na) (?:texto|trecho|chat|mensagem|conversa|codigo|projeto|imagem)|"
    r"(?:me|te) (?:disse|falou)|aqui (?:no|na))\b|\S+@\S+|(?:^|\s)(?:[a-z]:[\\/]|[~/]\/?)\w|"
    r"\b[\w.-]+\.(?:txt|md|docx?|xlsx?|csv|json|py|log|png|jpe?g)\b"
)
_MATH = re.compile(r"\d\s*(?:[-+*/×÷^%]|x|mais|menos|vezes|dividido por)\s*(?:de\s*)?\d|\b(?:porcentagem|raiz quadrada|equacao)\b")
_CODE = re.compile(r"\b(?:codigo|programacao|python|javascript|typescript|rust|sql|debug|traceback|implemente|refatore|bug|script|git|regex)\b|\x60{3}")
_WEB_REQUEST = re.compile(
    r"\b(?:search_web|read_url|pesquis(?:e|ar|a)|busque|procure|consulte|verifique|confira|acesse|abra|leia|use)"
    r"(?:\s+(?:no|na|a|o|pela|via|em))?\s+(?:web|internet|google|site|online)\b|https?://|\b(?:search_web|read_url)\b"
)
_CURRENT = re.compile(
    r"\b(?:ultimas noticias|noticias (?:de |do dia|sobre)|cotacao|previsao do tempo|"
    r"(?:tempo|clima) (?:agora|hoje|amanha|em |para )|(?:vai chover|chovera|chovendo)|"
    r"atualmente|hoje em dia|cite fontes|com fontes|dados atualizados|latest news|current price)\b"
)
_ENTITY = re.compile(
    r"^(?:quem (?:foi|e|sao|era)|quando (?:nasceu|morreu|surgiu|ocorreu|terminou|comecou|foi)|"
    r"onde (?:fica|nasceu|ocorreu)|qual (?:e )?a (?:capital|populacao)|"
    r"qual (?:e )?o (?:preco|valor) (?:de|do|da)|where is|who (?:is|was|were)|pesquise|pesquisar)\s+"
    r"(?!(?:voce|vc|tu|eu|ele|ela|eles|elas|nos|voces|que|isso|isto|aquilo|you|i|this|that)\b)"
)
_FOLLOW = re.compile(r"^(?:e (?:agora|se|o|a|quanto|como|qual|por)|agora|tambem|continue|de novo|repita|resuma|explique melhor|detalhe|por que|mais detalhes)\b")


@dataclass(frozen=True)
class Intent:
    kind: str
    web: bool
    lookup: bool
    requested: bool
    followup: bool
    complex: bool
    no_tools: bool

    def restrict(self, names, *, automatic_search=False, require_request=False):
        if self.no_tools:
            return set()
        if not self.web or automatic_search or (require_request and not self.requested):
            return set(names).difference(GROUPS["web"])
        return set(names)


def classify(text, *, documents=False, attached=False):
    clean = normalize(text).strip()
    social = not (documents or attached) and is_small_talk(text)
    docs = documents or bool(re.search(PATTERNS["documents"], clean))
    history = bool(_HISTORY.search(clean))
    files = bool(re.search(PATTERNS["files"], clean))
    math = bool(_MATH.search(clean))
    code = bool(_CODE.search(clean))
    computer = files or bool(re.search(PATTERNS["system"], clean))
    no_tools = social or bool(re.search(r"\b(?:sem|nao (?:use|utilize)) (?:usar )?(?:as )?ferramentas\b", clean))
    explicit = bool(_WEB_REQUEST.search(clean))
    local = bool(history or files or docs or attached or code or math or _PRIVATE.search(clean)
                 or re.search(PATTERNS["music"], clean))
    public = bool(_CURRENT.search(clean) or _ENTITY.search(clean))
    requested = explicit or bool(re.search(r"\b(?:pesquise|pesquisar|busque|procure)\b", clean) and not local)
    web = not (no_tools or _NO_WEB.search(clean)) and (requested or (public and not local))
    lookup = bool(web and not local and clean and len(clean) <= 500 and "\n" not in clean
                  and not re.search(r"https?://|[a-z]:[\\/]", clean))
    kind = ("social" if social else "documents" if docs else "history" if history else
            "code" if code else "computer" if computer else "math" if math else
            "web" if web else "conversation" if re.search(r"\b(?:estou|sinto|voce|vc|conversar|piada|triste|desabafar)\b", clean)
            else "general")
    complex_task = not social and (len(clean) > 420 or bool(re.search(
        r"\b(?:analise|compare|investigue|diagnostique|demonstre|prove|implemente|refatore|"
        r"passo a passo|em detalhes|detalhadamente|arquitetura|complexidade|causa raiz)\b", clean)))
    return Intent(kind, web, lookup, requested, bool(_FOLLOW.search(clean)), complex_task, no_tools)


def factual_web_query(text):
    return classify(text).lookup


def select(query, names, *, documents=False, previous=(), intent=None):
    intent = intent or classify(query, documents=documents)
    query = normalize(query).strip()
    document_task = documents or bool(re.search(PATTERNS["documents"], query))
    selected = set()
    for group, pattern in PATTERNS.items():
        if re.search(pattern, query):
            if group == "edit" and not document_task:
                continue
            direct = {name for name, match in SPECIALTIES.get(group, {}).items() if re.search(match, query)}
            selected.update(direct or GROUPS[group])
            if group == "edit":
                selected.add("read_file")
    if re.search(r"https?://", query):
        selected.add("read_url")
    if intent.web and intent.requested and not selected:
        selected.add("search_web")
    if documents:
        selected.update(GROUPS["documents"])
    if intent.kind == "math":
        selected.add("calculate")
    if intent.kind == "history":
        selected.add("search_history")
    if intent.followup and not selected:
        selected.update(set(previous).intersection({"calculate", "search_history", "search_documents",
                                                   "get_system_info", "get_system_metrics"}))
    selected.update(name for name in names if name in query)
    return intent.restrict(selected.intersection(names))


def for_turn(query, names, *, documents=False, previous=(), intent=None):
    intent = intent or classify(query, documents=documents)
    if intent.no_tools:
        return set()
    selected = select(query, names, documents=documents, previous=previous, intent=intent)
    ambiguous = re.search(
        r"\b(abra|busque|procure|encontre|pesquise|execute|verifique|acesse|veja|confira|continue|faca|mostre)\b",
        normalize(query),
    )
    if selected or ambiguous:
        selected.add(DISCOVER)
    return selected


def discover(query, descriptions, offered):
    """Offer only new matches. Keep discovery itself independent of executors."""
    matches = select(query, descriptions) - offered
    if matches:
        return matches
    words = set(re.findall(r"\b\w{4,}\b", normalize(query)))
    ranked = []
    for name, description in descriptions.items():
        if name not in offered:
            score = len(words.intersection(re.findall(r"\b\w{4,}\b", normalize(name.replace("_", " ") + " " + description))))
            if score:
                ranked.append((-score, name))
    return {name for _, name in sorted(ranked)[:4]}
