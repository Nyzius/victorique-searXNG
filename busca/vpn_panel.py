"""Monitor local. A única operação de escrita remota é o estado do Gluetun."""

import asyncio
import json
from pathlib import Path
import re
import time
import tomllib

import httpx
from fastapi import APIRouter, HTTPException

from app.rede import PROXY
router = APIRouter()
HERE = Path(__file__).resolve().parent
BASE = HERE.parent / "rede/gluetun"
AUTH = BASE / "victorique.toml"
ENDPOINT = BASE / "victorique-peer"
PENDING = HERE / ".vpn-retomar"
LAST = HERE / ".vpn-ultima"
CONTROL = "http://127.0.0.1:18081/v1/vpn/status"
lock = asyncio.Lock()
samples = []
last_success = 0
next_poll = 0
job = None
message = ""


def current():
    try:
        raw = ENDPOINT.read_text()[:12000]
        ips = set(re.findall(r"(?:^| )-d ([0-9.]+)(?:/32)? ", raw, re.M))
        rows = json.loads((BASE / "servers/protonvpn.json").read_bytes())["servers"]
        names = {
            s["server_name"]
            for s in rows
            if s.get("free") and s["vpn"] == "wireguard" and ips.intersection(s["ips"])
        }
        if len(names) == 1:
            return names.pop(), ENDPOINT.stat().st_mtime_ns
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None, 0


async def load_samples():
    global samples, last_success, next_poll
    async with lock:
        if time.monotonic() < next_poll:
            return
        next_poll = time.monotonic() + 90
        proc = await asyncio.create_subprocess_exec(
            "/usr/bin/python3",
            "-I",
            str(HERE / "vpn_loads.py"),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            data, _ = await asyncio.wait_for(proc.communicate(), 18)
            values = json.loads(data)
            if proc.returncode == 0 and isinstance(values, list) and values:
                samples = values
                last_success = time.time()
                next_poll = time.monotonic() + 180
        except (ValueError, TimeoutError):
            pass
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()


async def control(state=None):
    secret = tomllib.loads(AUTH.read_text())["roles"][0]["apikey"]
    async with httpx.AsyncClient(
        trust_env=False, timeout=12 if state else 2, follow_redirects=False, headers={"X-API-Key": secret}
    ) as c:
        r = await c.put(CONTROL, json={"status": state}) if state else await c.get(CONTROL)
        r.raise_for_status()
        if state is None:
            return r.json()["status"]


async def state():
    if not AUTH.is_file():
        return "inactive"
    try:
        return await control()
    except Exception:
        return "unavailable"


def remaining():
    try:
        return min(600, max(0, int(LAST.stat().st_mtime + 601 - time.time())))
    except OSError:
        return 0


def busy():
    return bool(job and not job.done())


@router.get("/vpn")
async def report():
    if not PROXY: return {"status":"direct","servers":[],"switching":False}
    import study
    if not busy():
        await load_samples()
    status = await state()
    name, _ = current() if status == "running" else (None, 0)
    age = int(time.time() - last_success) if last_success else None
    return {
        "status": status,
        "active": name,
        "health": await asyncio.to_thread(study.health,name) if study.FILE.exists() else None,
        "servers": samples if age is not None and 0 <= age < 420 else [],
        "age": age,
        "cooldown": remaining(),
        "switching": busy(),
        "message": message,
        "pending": PENDING.exists(),
    }


async def resume():
    global message
    for delay in (0, 2, 5):
        await asyncio.sleep(delay)
        try:
            if await state() != "running":
                await control("running")
            if await state() == "running":
                PENDING.unlink(missing_ok=True)
                message="Gluetun em execução. Aguardando a identificação do servidor."
                return True
        except Exception:
            pass
    message = "Não consegui confirmar a reconexão. Use Retomar VPN ou confira o Gluetun."
    return False


async def switch():
    global message, next_poll
    old, stamp = current()
    try:
        PENDING.touch(mode=0o600)
        LAST.touch(mode=0o600)
        message = "Reconectando o Gluetun…"
        try:
            await control("stopped")
        finally:
            resumed=await resume()
        if not resumed:
            return
        for _ in range(35):
            await asyncio.sleep(1)
            name, updated = current()
            if updated != stamp and name and await state() == "running":
                if name == old:
                    message = "O Gluetun reconectou ao mesmo servidor."
                elif not old:
                    message = "VPN reconectada em " + name + "."
                else:
                    message = f"Servidor alterado de {old} para {name}."
                next_poll = 0
                return
        message = "A mudança de servidor ainda não foi confirmada. Confira o estado do Gluetun."
    except Exception:
        message = "Falha na troca. Confira o estado do túnel."


async def recover():
    if not PROXY: return
    global job, message
    if PENDING.exists() and AUTH.is_file() and not busy():
        job = asyncio.create_task(resume())
        message = "Retomando uma reconexão interrompida."


@router.post("/vpn/trocar")
async def change():
    if not PROXY: raise HTTPException(409,"Modo direto")
    global job, message
    status = await state()
    if busy():
        raise HTTPException(409, "Já há uma reconexão em andamento.")
    if status not in ("running", "stopped"):
        raise HTTPException(503, "Controle local do Gluetun indisponível.")
    if status == "stopped" or PENDING.exists():
        message = "Retomando a VPN."
        job = asyncio.create_task(resume())
    else:
        if remaining():
            raise HTTPException(429, "Aguarde o intervalo entre trocas.")
        message = "Solicitando nova conexão…"
        job = asyncio.create_task(switch())
    return {"ok": True}
