"""Local, deterministic decisions for the current message only."""
import re

from app.tools.catalog import normalize


def reasoning(intent, enabled, level):
    if intent.kind == "social":
        return False, "light"
    if level != "auto":
        return enabled, level
    if intent.complex:
        return enabled, "high" if intent.kind in ("code", "math", "documents") else "medium"
    return False, "light"


def detail_for(query, preference):
    text = normalize(query)
    if re.search(r"\b(?:(?:resposta|resumo|versao) curt[oa]|breve|em (?:uma|duas|tres|[1-3]) (?:unica )?(?:frases?|linhas?)|so (?:o resultado|a resposta)|sem enrolacao|resumidamente)\b", text):
        return "short"
    if re.search(r"\b(?:passo a passo|em detalhes|detalhadamente|com exemplos|detalhe)\b", text):
        return "detailed"
    return preference


def reply_guidance(query, intent, detail):
    text = normalize(query)
    notes = []
    if detail == "short":
        notes.append("Honor any requested length exactly. Keep it short and omit the preamble.")
    elif detail == "detailed":
        notes.append("Explain the key steps and include a useful example when applicable.")
    elif detail == "standard":
        notes.append("Give the answer first, then the essential context.")
    elif intent.kind in {"math", "conversation"} and not intent.complex:
        notes.append("Answer directly and briefly.")
    if re.search(r"\b(?:frustrad[oa]|irritad[oa]|nao funciona|deu errado|triste|perdi|desesperad[oa]|nao aguento)\b", text):
        notes.append("Respond with care. Skip jokes and give one useful next step first.")
    elif re.search(r"\b(?:piada|brinque|engracad[oa]|kkk+|haha+)\b", text):
        notes.append("A playful aside fits here. Keep it kind.")
    elif intent.kind == "conversation":
        notes.append("Match the user's register. Stay in character without describing your style.")
    elif intent.kind in {"computer", "code", "web", "documents"}:
        notes.append("Separate observations from guesses. Claim success only with evidence.")
    return " ".join(notes)


def needs_documents(query, intent, history, focus=(), project_id=None):
    if focus or intent.kind == "documents":
        return True
    if intent.kind in {"web", "math", "social", "conversation", "history"} and not intent.followup:
        return False
    if re.search(r"\b(?:biblioteca|dossie|clausula|pagina|capitulo|[\w-]+\.(?:txt|md|csv|doc))\b", normalize(query)):
        return True
    recent = history[-5:]
    if any(any(a.get("kind") == "document" for a in m.get("attachments") or [])
           or any(s.get("document") for s in m.get("sources") or []) for m in recent):
        return True
    return bool(project_id and intent.kind in {"general", "code"})


def agent_guidance(query, intent, history):
    """Read the saved request options even when resuming an external session."""
    turn = (history[-1].get("turn") or {}) if history and history[-1]["role"] == "user" else {}
    detail = detail_for(query, turn.get("response_detail", "auto"))
    guidance = reply_guidance(query, intent, detail)
    if intent.kind == "social":
        guidance = "Respond naturally in one short sentence. Do not list your personality traits."
    if intent.no_tools:
        guidance += " Answer directly without calling tools."
    allow_web = intent.web and (intent.requested or (intent.lookup and turn.get("auto_web", False)))
    if not allow_web:
        guidance += " Do not browse or search the web for this turn."
    return guidance.strip(), allow_web
