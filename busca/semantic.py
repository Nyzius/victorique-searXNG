"""Reordenação híbrida local. Prioriza o chat e recua para CPU quando necessário."""

import asyncio
from collections import OrderedDict
query_cache=OrderedDict()
import json
import math
import re
import secrets
import socket
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]/'desktop'
import os
STORE = Path(os.environ.get("OLLAMA_MODELS", ROOT / ".local-ollama/.ollama/models"))
BINARY = Path(os.environ.get("LLAMA_CPP_SERVER_EXE", ROOT / "data/llama.cpp/llama-server"))
import sys
sys.path.insert(0,str(ROOT))
from app.core import gpu_priority
lock = asyncio.Lock()


def model_path():
    manifest = json.loads(
        (STORE / "manifests/registry.ollama.ai/library/nomic-embed-text/latest").read_text()
    )
    digest = next(
        layer["digest"]
        for layer in manifest["layers"]
        if layer["mediaType"] == "application/vnd.ollama.image.model"
    )
    if not re.fullmatch("sha256:[a-f0-9]{64}", digest):
        raise ValueError("Identificador de modelo inválido.")
    return STORE / "blobs" / digest.replace(":", "-")


def hybrid(rows, vectors):
    if len(vectors) != len(rows) + 1:
        raise ValueError("Vetores incompletos")

    def norm(v):
        magnitude = math.sqrt(sum(x * x for x in v))
        return [x / magnitude for x in v]

    query = norm(vectors[0])
    scores = [sum(a * b for a, b in zip(query, norm(v), strict=True)) for v in vectors[1:]]
    order = sorted(range(len(rows)), key=lambda i: -scores[i])
    position = {i: j for j, i in enumerate(order)}
    indices = sorted(order, key=lambda i: -(0.58 / (8 + position[i]) + 0.42 / (8 + i)))
    return [rows[i] for i in indices]


async def rerank(query, rows):
    if len(rows) < 2:
        return rows
    inputs = ["search_query: " + query] + [
        "search_document: " + r["title"] + " " + r["snippet"][:250] for r in rows
    ]
    key=inputs[0]
    cached=query_cache.get(key)
    if cached is None:
        vectors=await embed(inputs)
        ranked=hybrid(rows,vectors)
        query_cache[key]=vectors[0]
        if len(query_cache)>96:query_cache.popitem(last=False)
        return ranked
    query_cache.move_to_end(key)
    return hybrid(rows,[cached,*await embed(inputs[1:])])


async def embed(inputs):
    async with asyncio.timeout(45), lock:
        handle=gpu_priority.claim('pesquisa')
        try:
            await gpu_priority.handoff()
            info=await asyncio.to_thread(gpu_priority.resources)
            if info and info[0]>=1900 and info[1]<75 and not gpu_priority.active('chat'):
                try:
                    return await _encode(inputs,True)
                except (RuntimeError,OSError,httpx.HTTPError,TimeoutError):
                    pass
            return await _encode(inputs,False)
        finally:
            if handle:handle.close()

async def _encode(inputs,gpu):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    key = secrets.token_hex(24)
    proc = await asyncio.create_subprocess_exec(
        str(BINARY),
        "-m",
        str(model_path()),
        "--embedding",
        "--pooling",
        "mean",
        "--device",
        "Vulkan0" if gpu else "none",
        "-ngl",
        "99" if gpu else "0",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--no-ui",
        "--threads",
        "4",
        "--ctx-size",
        "2048",
        "--parallel",
        "1",
        "-b",
        "2048",
        "-ub",
        "2048",
        "--api-key",
        key,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        async with httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{port}",
            trust_env=False,
            timeout=18,
            headers={"Authorization": "Bearer " + key},
        ) as c:
            for _ in range(65):
                if proc.returncode is not None:
                    raise RuntimeError("Falha ao iniciar o modelo.")
                try:
                    if (await c.get("/health")).is_success:
                        break
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(0.1)
            else:
                raise TimeoutError()
            vectors = []
            for start in range(0, len(inputs), 6):
                res = await c.post("/v1/embeddings", json={"input": inputs[start : start + 6]})
                res.raise_for_status()
                vectors.extend(
                    v["embedding"] for v in sorted(res.json()["data"], key=lambda v: v["index"])
                )
            return vectors
    finally:
        if proc.returncode is None:
            try:
                proc.terminate()
                await asyncio.wait_for(proc.wait(), 3)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
            except ProcessLookupError:
                pass

# Aggregated phase measurements only. No query or source identifiers.
import time as _time
phases={}
def record(label,start):
    count,total,_=phases.get(label,(0,0,0))
    elapsed=_time.monotonic()-start
    phases[label]=(count+1,total+elapsed,elapsed)
def measurements():
    return {k:dict(n=n,media=round(t/n,3),ultimo=round(last,3)) for k,(n,t,last) in phases.items()}
