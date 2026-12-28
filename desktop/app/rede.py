"""Um único modo para a busca, a leitura HTTPS e o indexador."""
from pathlib import Path

BASE = Path(__file__).resolve().parents[2]
MODO = (BASE/'rede/modo').read_text(encoding='utf-8').strip()
if MODO not in {'direct','gluetun'}:
    raise RuntimeError("Valor inválido em rede/modo")
PROXY = 'http://127.0.0.1:8118' if MODO=='gluetun' else None
