import json
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock

import pytest

from app.core import assistant, context_builder, response_review
from app.core.turn_policy import detail_for, needs_documents, reasoning
from app.memory.memory_store import memory_store
from app.models.events import FinishReason
from app.models.local_routing import CODE, DEEP, FAST, GENERAL, GIB, choose_model, route_local
from app.models.ollama_client import OllamaClient
from app.tools.catalog import classify, factual_web_query, for_turn
from app.tools.registry import tool_registry


@pytest.mark.parametrize("question", [
    "Qual é o valor de 20% de 50?", "Sem pesquisar na web, qual é o valor de 20% de 50?",
    "Pesquise no arquivo despesas.txt", "Pesquise na pasta Downloads", "Pesquise nas nossas conversas",
    "Quem é o autor desse texto?", "Quem é a pessoa que está falando comigo?", "Quem é você?",
    "Oi, tudo bem?", "Quem é você e o que você faz?", "Resuma em três linhas.", "Quanto é 8 x 5?",
    "Sem web, quem foi Ada Lovelace?", "Não use a internet. Qual a cotação atual?",
    "Qual a previsão do tempo sem pesquisar?", "Pesquise no histórico", "Pesquise /home/ana/privado",
    "Qual a cotação sem acessar a internet?", "É mesmo?", "E agora?", "Quem é o autor do texto acima?",
])
def test_local_scope(question):
    assert not factual_web_query(question)
    selected = for_turn(question, tool_registry.tools, previous={"search_web", "read_url", "delete_file"})
    assert not selected.intersection({"search_web", "read_url", "delete_file"})


@pytest.mark.parametrize("question", [
    "Como está o tempo hoje em Curitiba?", "Vai chover amanhã em São Paulo?",
    "Pesquise a cotação do dólar", "Quais as últimas notícias do Brasil?",
    "Qual a previsão do tempo para Recife?", "Busque na web os lançamentos da semana.",
])
def test_public_search(question):
    assert factual_web_query(question)


def test_followups_and_depth():
    assert "search_history" in for_turn("Pesquise nas nossas conversas", tool_registry.tools)
    assert reasoning(classify("Quem é você?"), True, "auto") == (False, "light")
    assert reasoning(classify("Quanto é 30% de 100?"), True, "auto") == (False, "light")
    assert reasoning(classify("Analise este código Python"), True, "auto") == (True, "high")
    assert not reasoning(classify("Analise este código Python"), False, "auto")[0]
    assert detail_for("Em uma frase, explique o céu", "detailed") == "short"
    assert detail_for("Explique passo a passo", "short") == "detailed"
    history = [{"role": "user", "attachments": [{"kind": "document"}]}]
    assert needs_documents("Resuma", classify("Resuma"), history)
    assert not needs_documents("Quem é você?", classify("Quem é você?"), history)


def test_filter_small_memory_set():
    items = [memory_store.add_memory("fact", "Minha tartaruga é a Pérola."),
             memory_store.add_memory("instruction", "Use frases simples.")]
    try:
        ctx = memory_store.get_context_for_prompt(user_query="Qual é minha placa de vídeo?")
        assert "Pérola" not in ctx and "frases simples" in ctx
        assert "Pérola" in memory_store.get_context_for_prompt(user_query="Como se chama minha tartaruga?")
        assert "Pérola" in memory_store.get_context_for_prompt(user_query="O que sabe sobre mim?")
    finally:
        for item in items:
            memory_store.delete_memory(item["id"])


def test_model_choice():
    installed = [{"name": k, "size": n * GIB} for k, n in [(CODE, 5), (GENERAL, 3), (DEEP, 5), (FAST, 2)]]
    def pick(text, ram=12, gpu=0, warm=()):
        return choose_model("manual", classify(text), installed, warm,
                            {"ram_available": ram * GIB, "vram_total": gpu * GIB})
    assert pick("Oi!") == FAST
    assert pick("Oi!", warm=[{"name": GENERAL}]) == GENERAL
    assert pick("Implemente em Python") == CODE
    assert pick("Analise as causas", gpu=7) == DEEP
    assert pick("Analise as causas", ram=5) == GENERAL
    assert pick("Analise as causas", ram=1) == "manual"
    installed[-1]["remote_host"] = "remote"
    assert pick("Olá!") == GENERAL


async def test_remote_not_probed():
    remote = OllamaClient("https://example.org")
    remote.list_models = AsyncMock()
    assert await route_local(remote, None, "manual", classify("oi"), False) == "manual"
    remote.list_models.assert_not_awaited()


@pytest.fixture
def chat(client, monkeypatch):
    monkeypatch.setattr(assistant.settings, "tts_enabled", False)
    monkeypatch.setattr(assistant.settings, "tool_calling_enabled", True)
    monkeypatch.setattr(assistant.ollama_client, "local", True)
    monkeypatch.setattr(assistant, "public_web_results", AsyncMock(return_value=[]))
    monkeypatch.setattr(context_builder, "retrieve", AsyncMock(return_value={"excerpts": []}))

    def run(question, **options):
        payload = dict(backend="ollama", model=GENERAL, message=question, reasoning_level="auto",
                       deep_thinking=True, auto_review=True, auto_web=True)
        response = client.post("/api/chat", json={**payload, **options})
        assert response.status_code == 200
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
        assert events[-1]["type"] == "done" and not any(e["type"] == "error" for e in events)
        return events
    return run


def test_dynamic_tools_cannot_override_no_web(chat, monkeypatch):
    offered = []
    execute = AsyncMock()
    monkeypatch.setattr(tool_registry, "execute_tool", execute)

    async def model(**kwargs):
        offered.append({tool["function"]["name"] for tool in kwargs["tools"]})
        if len(offered) == 1:
            yield '{"name":"discover_tools","arguments":{"query":"search_web"}}'
        elif len(offered) == 2:
            yield '{"name":"search_web","arguments":{"query":"secret"}}'
        else:
            yield "Sem internet."
    monkeypatch.setattr(assistant.ollama_client, "chat_stream", model)
    events = chat("Confira o arquivo sem pesquisar na web.")
    assert events[-1]["content"] == "Sem internet."
    assert len(offered) == 3 and not any({"read_url", "search_web"} & group for group in offered)
    execute.assert_not_awaited()
    assistant.public_web_results.assert_not_awaited()


def test_auto_reasoning_and_math_review(chat, monkeypatch):
    calls = []
    async def model(**kwargs):
        calls.append(kwargs)
        yield "O resultado é 42."
    monkeypatch.setattr(assistant.ollama_client, "chat_stream", model)
    events = chat("Sem pesquisar na web, qual é o valor de 20% de 50?")
    assert events[-1]["content"] == "10"
    assert "".join(e["content"] for e in events if e["type"] == "token") == "10"
    assert not calls
    assert chat("Quanto é 8 x 5?", reasoning_level="light")[-1]["content"] == "40"
    assert not calls
    assert chat("20% de 50?", deep_thinking=False, reasoning_level="medium")[-1]["content"] == "10"
    assert len(calls) == 1 and calls[0]["thinking"] is False and not calls[0]["tools"]
    assert "Cite filename" not in calls[0]["system_prompt"]
    assistant.public_web_results.assert_not_awaited()
    context_builder.retrieve.assert_not_awaited()
    assert chat("20% de 50?", auto_review=False)[-1]["content"] == "O resultado é 42."


def test_review_once_before_stream_and_save(chat, monkeypatch):
    calls = []
    draft = "O primeiro cenário tem custo menor. O segundo custa custa mais e demora mais."
    async def model(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            yield draft
        else:
            yield '{"before":"custa custa","after":"custa"}'
    monkeypatch.setattr(assistant.ollama_client, "chat_stream", model)
    events = chat("Compare estes dois cenários em detalhes.")
    assert len(calls) == 2 and calls[0]["thinking"] and not calls[1]["thinking"]
    assert not calls[1]["tools"] and calls[1]["max_tokens"] == 128
    assert any(e.get("phase") == "reviewing" for e in events)
    expected = draft.replace("custa custa", "custa")
    assert "".join(e["content"] for e in events if e["type"] == "token") == expected
    assert events[-1]["content"] == expected
    assert assistant.conversation_store.get_messages(events[-1]["conversation_id"])[-1]["content"] == expected


def test_review_error_preserves_draft(chat, monkeypatch):
    draft = "A resposta original contém dados suficientes para a comparação solicitada."
    async def model(**kwargs):
        if kwargs.get("temperature") == 0:
            raise RuntimeError("offline")
        yield draft
    monkeypatch.setattr(assistant.ollama_client, "chat_stream", model)
    assert chat("Compare as duas ideias")[-1]["content"] == draft
    for reply in ["{}", "invalid", '{"before":"dados","after":"https://example.org"}',
                  '{"before":"dados","after":"valor de 9000"}']:
        assert response_review.apply_correction(draft, reply) == draft


def test_reasoning_budget_fallback(chat, monkeypatch):
    calls = []
    async def model(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            yield FinishReason("reasoning_limit")
        else:
            yield "Pronto."
    monkeypatch.setattr(assistant.ollama_client, "chat_stream", model)
    assert chat("Analise o algoritmo Python.")[-1]["content"] == "Pronto."
    assert len(calls) == 2 and calls[0]["reasoning_budget"] == 1536 and not calls[1]["thinking"]
    assert assistant.DEEP_THINKING_INSTRUCTIONS not in calls[1]["system_prompt"]


async def test_ollama_interrupts_long_reasoning(monkeypatch):
    class Response:
        status_code = 200

        async def aiter_lines(self):
            yield json.dumps({"message": {"thinking": "a" * 24}})
            pytest.fail("stream kept running")

    @asynccontextmanager
    async def stream(*args):
        yield Response()
    client = OllamaClient()
    monkeypatch.setattr(client, "_chat_response", stream)
    events = [e async for e in client.chat_stream(messages=[], model=GENERAL, thinking=True,
                                                  include_usage=True, reasoning_budget=8)]
    assert events == [FinishReason("reasoning_limit")]


@pytest.mark.parametrize("part", ["`valor`", "t" * 3300])
def test_review_releases_long_or_code_stream(chat, monkeypatch, part):
    async def model(**kwargs):
        yield "Primeiro "
        yield part
        yield " fim."
    monkeypatch.setattr(assistant.ollama_client, "chat_stream", model)
    events = chat("Compare as soluções em detalhes")
    assert not any(e.get("phase") == "reviewing" for e in events)
    assert "".join(e["content"] for e in events if e["type"] == "token") == "Primeiro " + part + " fim."
    assert events[-1]["content"] == "Primeiro " + part + " fim."


def test_agent_options_inherit_no_search():
    from app.core.turn_policy import agent_guidance
    from app.codex.backend import build_command

    history = [{"role": "user", "turn": {"response_detail": "short", "auto_web": True}}]
    for question in ("Não precisa pesquisar na web, qual é a cotação?", "Sem usar a internet, confira o arquivo"):
        note, allowed = agent_guidance(question, classify(question), history)
        assert not allowed and "short" in note and "Do not browse" in note
        assert 'web_search="disabled"' in build_command(["codex"], ".", None, "", allow_web=allowed)


def test_auto_model_preserves_selection_on_replay(chat, monkeypatch):
    from app import main
    route = AsyncMock(return_value=FAST)
    monkeypatch.setattr(main, "route_local", route)

    async def model(**kwargs):
        assert kwargs["model"] == FAST
        yield "Olá."
    monkeypatch.setattr(assistant.ollama_client, "chat_stream", model)
    events = chat("Olá!", auto_local_model=True, response_detail="short")
    assert events[0]["auto_selected"] and events[0]["model"] == FAST
    saved = assistant.conversation_store.get_messages(events[-1]["conversation_id"])[0]["turn"]
    assert saved["auto_local_model"] and saved["model"] == GENERAL and saved["response_detail"] == "short"
    route.assert_awaited_once()


def test_disabling_automatic_lookup_does_not_expose_news_tools(chat, monkeypatch):
    async def model(**kwargs):
        assert not kwargs["tools"]
        yield "Sem consulta."
    monkeypatch.setattr(assistant.ollama_client, "chat_stream", model)
    assert chat("Quais as últimas notícias?", auto_web=False)[-1]["content"] == "Sem consulta."
    assistant.public_web_results.assert_not_awaited()


@pytest.mark.parametrize(("query", "expected"), [
    ("Qual é o valor de 20% de 50?", "10"), ("8 x 5?", "40"), ("2,5 + 0,25", "2,75"),
    ("4 ÷ 0", None), ("2/3", None), ("1.000 + 2", None), ("Quanto é 11% de 110 em reais?", None),
])
def test_calculator_only_accepts_unambiguous_question(query, expected):
    value = response_review.expected_result(query)
    assert (response_review.format_result(value) if value is not None else None) == expected
