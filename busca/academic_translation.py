"""Portuguese to English academic queries. Local MarianMT and a technical glossary."""
import asyncio
import functools
import json
from pathlib import Path
import re
import sys
import threading

ROOT = Path(__file__).resolve().parent
MODEL = ROOT / "marian"
sys.path.append(str(ROOT/"translator_lib"))
_gate = threading.Lock()

GLOSSARY = {
 "etica argumentativa hoppeana":"argumentation ethics Hoppe",
 "etica argumentativa":"argumentation ethics", "contradicao performativa":"performative contradiction",
 "autopropriedade":"self-ownership", "apropriacao original":"original appropriation",
 "propriedade privada":"private property", "preferencia temporal":"time preference",
 "acao humana":"human action", "anarcocapitalismo":"anarcho-capitalism",
 "teoria austriaca dos ciclos economicos":"Austrian business cycle theory",
 "ciclos economicos":"business cycles", "escola austriaca":"Austrian school of economics",
 "economia austriaca":"Austrian economics", "calculo economico":"economic calculation",
 "praxeologia":"praxeology", "utilidade marginal":"marginal utility", "catalaxia":"catallactics",
 "reserva fracionaria":"fractional reserve banking", "politica monetaria":"monetary policy",
 "inflacao":"inflation", "teoria do valor subjetivo":"subjective theory of value",
 "justica como equidade":"justice as fairness", "direito natural":"natural law",
 "principio da nao agressao":"non-aggression principle", "padrao ouro":"gold standard",
 "avareza":"avarice", "critica da razao pura":"critique of pure reason",
 "suma teologica":"Summa Theologiae", "suma de teologia":"Summa Theologiae",
 "aprendizado de maquina":"machine learning", "inteligencia artificial":"artificial intelligence",
 "filosofia politica":"political philosophy", "economia politica":"political economy",
}
COMMON={"de","da","do","dos","das","e","em","sobre","a","o","os","as","por","para","no","na"}
NAMES=set("hoppe hans hermann kant rawls mises hayek rothbard friedman nozick aquinas locke marx keynes smith kinsella john ludwig von".split())


@functools.lru_cache(maxsize=1)
def load():
    import onnxruntime as ort
    import sentencepiece as sp
    opts=ort.SessionOptions()
    opts.intra_op_num_threads=2
    opts.inter_op_num_threads=1
    opts.add_session_config_entry("session.intra_op.allow_spinning","0")
    def session(name):
        return ort.InferenceSession(str(MODEL/(name+"_model_quantized.onnx")),opts,providers=["CPUExecutionProvider"])
    vocab=json.loads((MODEL/"vocab.json").read_text())
    return (session("encoder"),session("decoder"),sp.SentencePieceProcessor(model_file=str(MODEL/"source.spm")),
            sp.SentencePieceProcessor(model_file=str(MODEL/"target.spm")),vocab,{v:k for k,v in vocab.items()})


def marian(query):
    import numpy as np
    with _gate:
        enc,dec,src,tgt,vocab,rev=load()
        seq=[vocab.get(t,1) for t in src.encode(query,out_type=str)[:128]]+[0]
        ids=np.array([seq],dtype=np.int64)
        mask=np.ones_like(ids)
        hidden=enc.run(None,{"input_ids":ids,"attention_mask":mask})[0]
        generated=[65000]
        for _ in range(min(68,len(seq)*2+6)):
            logits=dec.run(["logits"],{"input_ids":np.array([generated],dtype=np.int64),
                            "encoder_attention_mask":mask,"encoder_hidden_states":hidden})[0]
            token=int(logits[0,-1,:65000].argmax())
            if token==0:
                break
            generated.append(token)
        else:
            return ""
        return tgt.decode([rev[i] for i in generated[1:]]).strip(" .")


def glossary(query):
    from app.tools.search_relevance import tokens
    parts=tokens(query)
    chosen=[]
    count=0
    while parts:
        for n in range(min(len(parts),6),0,-1):
            phrase=" ".join(parts[:n])
            if phrase in GLOSSARY:
                chosen.append(GLOSSARY[phrase])
                count+=1
                del parts[:n]
                break
        else:
            term=parts.pop(0)
            if term in NAMES:
                chosen.append(term.capitalize())
            elif term not in COMMON:
                return ""
    return " ".join(chosen) if count else ""


async def translate(query):
    # Persist short terminology only. Never key on a conversation or save prompts.
    from app.core import token_control as tc
    if not re.fullmatch(r"[^\W\d_]+(?:[ -][^\W\d_]+){0,5}",query) or len(query)>100:
        return await _translate(query)
    stamp=tuple((p.name,p.stat().st_mtime_ns) for p in MODEL.glob("*.onnx"))
    key=tc.key("pt-en-v1",query.casefold(),glossary(query),stamp)
    hit=await asyncio.to_thread(tc.cached,"Traduções",key)
    if hit:return hit
    result=await _translate(query)
    if result.get("english") and len(result["english"])<=200:
        await asyncio.to_thread(tc.cached,"Traduções",key,result)
    return result

async def _translate(query):
    from app.tools.search_relevance import tokens
    english=glossary(query)
    method="glossário"
    if not english:
        terms=set(tokens(query))
        if terms <= NAMES or terms & {"the","and","of","ethics","philosophy","austrian","economics","learning"}:
            return {"english":"","method":"original"}
        import lexicon
        word=await asyncio.to_thread(lexicon.english,query)
        if word:return {"english":word,"method":"Wikcionário · Kaikki"}
        method="MarianMT"
        try:
            english=await asyncio.wait_for(asyncio.to_thread(marian,query),3)
        except Exception as exc:
            raise RuntimeError("Tradutor local indisponível") from exc
    return {"english":english,"method":method}
