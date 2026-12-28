"""Install the optional Brazilian Portuguese voice pack without starting the app."""
import argparse
import hashlib
from pathlib import Path
import shutil
import tempfile
from urllib.request import urlopen
import zipfile

MODELS = Path(__file__).resolve().parents[1] / ".local-models"
PIPER = "https://huggingface.co/rhasspy/piper-voices/resolve/main/pt/pt_BR/faber/medium/"
NAME = "pt_BR-faber-medium.onnx"
VOSK = "vosk-model-small-pt-0.3"
FILES = {
    NAME: (PIPER + NAME, "75e913eb463db0b6ac7ddf68d3e4c9ac19ace36dc3b710a81039b448352b8ffc"),
    NAME+".json": (PIPER + NAME+".json", "6b6801319e5a70aa4d75c63343515f55d1cd671ecd1ac511586bc16216812261"),
    "vosk.zip": ("https://alphacephei.com/vosk/models/"+VOSK+".zip",
                 "6e1ce909032e1afa7a88e68a3d628ecafff302bdf195befab308826c395e93b7"),
}


def install(cache=None):
    MODELS.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=MODELS) as tmp:
        for name, (url, digest) in FILES.items():
            dest = MODELS / (VOSK if name.endswith(".zip") else name)
            if dest.exists():
                continue
            target = Path(tmp) / name
            with (open(cache/name, "rb") if cache else urlopen(url, timeout=90)) as src, target.open("wb") as out:
                shutil.copyfileobj(src, out)
            with target.open("rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != digest:
                    raise ValueError(f"SHA-256 inválido para {name}")
            if name.endswith(".zip"):
                with zipfile.ZipFile(target) as archive:
                    archive.extractall(tmp)
                target = Path(tmp)/VOSK
            target.replace(dest)
            print("Instalado", dest.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache", type=Path)
    install(parser.parse_args().cache)
