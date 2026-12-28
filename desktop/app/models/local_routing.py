"""Opt-in routing within the loopback Ollama instance. Never pull a model."""
import asyncio
import logging

GIB = 1024 ** 3
FAST = "qwen2.5:3b"
GENERAL = "qwen3.5:4b"
CODE = "qwen2.5-coder:7b"
DEEP = "qwen3:8b"


def choose_model(current, intent, installed, running, resources, thinking=False):
    sizes = {item.get("name"): item.get("size") for item in installed
             if not item.get("remote_host") and not item.get("remote_model")}
    warm = {item.get("name"): item for item in running}
    ram = resources.get("ram_available", 0)
    vram = resources.get("vram_total", 0) - resources.get("vram_used", 0)
    # Leave space for KV cache, the desktop and other applications. Don't
    # assume another process' loaded model can be evicted to make room.
    def fits(name):
        size = sizes.get(name)
        return bool(size and (name in warm or size + GIB <= vram or size + 2 * GIB <= ram))

    def priority(name):
        return (name in warm, bool(warm.get(name, {}).get("size_vram")), name == current)

    if intent.kind == "code" and not thinking:
        order = [CODE, GENERAL, FAST]
    elif intent.complex or thinking:
        order = [DEEP, GENERAL] if (intent.complex and (vram >= 5 * GIB or DEEP in warm)) else [GENERAL, DEEP]
        if not thinking:
            order.append(FAST)
    else:
        order = [FAST, GENERAL] if intent.kind in {"social", "conversation", "math"} else [GENERAL, FAST]
        order.sort(key=priority, reverse=True)
    return next((name for name in order if fits(name)), current)


async def route_local(client, scheduler, current, intent, thinking):
    if not client.local:
        return current
    try:
        installed, running, sample = await asyncio.wait_for(asyncio.gather(
            client.list_models(), client.running_models(), asyncio.to_thread(scheduler.sample),
        ), timeout=1.5)
        return choose_model(current, intent, installed, running, sample, thinking)
    except Exception:
        logging.getLogger(__name__).debug("Mantendo o modelo escolhido", exc_info=True)
        return current
