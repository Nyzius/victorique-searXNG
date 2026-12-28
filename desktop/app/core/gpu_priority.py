"""Cooperative scheduling for the desktop app and local search, without killing models."""
import asyncio
import os
from pathlib import Path
import subprocess
from functools import lru_cache
import time

ROOT=Path.home()/'.cache'/'victorique'/'prioridades'
try:
    import fcntl
except ImportError:
    fcntl=None

def claim(name):
    if not fcntl:return None
    try:
        ROOT.mkdir(parents=True,exist_ok=True,mode=0o700)
        stream=(ROOT/name).open('a')
        fcntl.flock(stream,fcntl.LOCK_SH)
        return stream
    except OSError:return None

def active(name):
    if not fcntl:return False
    try:
        with (ROOT/name).open('r') as stream:
            fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
        return False
    except BlockingIOError:return True
    except OSError:return False

@lru_cache(maxsize=2)
def sample(bucket):
    try:
        data=subprocess.run(['nvidia-smi','--query-gpu=memory.free,utilization.gpu','--format=csv,noheader,nounits','-i','0'],
             capture_output=True,text=True,check=True,timeout=1.5).stdout.strip()
        free,load=map(int,data.split(','))
        return free,load
    except (ValueError,OSError,subprocess.SubprocessError):return None

def resources():
    return sample(int(time.monotonic()/3))

def defer():
    if active('chat'):return 'Prioridade do chat'
    if active('pesquisa'):return 'Prioridade da pesquisa'
    info=resources()
    if info and (info[0]<1200 or info[1]>=85):return 'Aguardando GPU livre'
    return ''

async def handoff():
    for _ in range(24):
        if not active('fundo'):break
        await asyncio.sleep(.1)
