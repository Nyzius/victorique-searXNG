"""Optional components installed by the Windows GUI. No global Python or PATH edits."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.request import ProxyHandler, Request, build_opener, urlopen
import zipfile

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
LOCAL = "http://127.0.0.1:11434"
DIRECT = build_opener(ProxyHandler({}))
MODELS = {"small": "qwen2.5:3b", "coder": "qwen2.5-coder:7b", "large": "qwen3:8b",
          "vision": "qwen3.5:4b"}
PACKAGES = {
    "llama-server": ("ggml-org/llama.cpp/releases/download/b13016/llama-b13016-bin-win-cpu-x64.zip",
                     "7e207a3cc9308f053f217bbf8b4f073625cff47bc48a54e6cf1132afb2a892aa"),
    "codex": ("openai/codex/releases/download/rust-v0.177.4/codex-x86_64-pc-windows-msvc.exe.zip",
              "f981b85130babc82ad8618d4c132639e082574ce2efbe4ce4b941f44e4628f3b"),
    "ollama": ("ollama/ollama/releases/download/v0.40.22/ollama-windows-amd64.zip",
               "8c07d3b7cdc20d8d5a5e129b44f2001e1bd55a06623c448ddcfa91673103f0a8"),
}


def run(*args, **kw):
    subprocess.run(args, check=True, stdout=sys.stderr, **kw)


def powershell(script, **env):
    run(Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe",
        "-NoProfile", "-NonInteractive", "-Command", "$ErrorActionPreference='Stop'; " + script,
        env={**os.environ, **{k: str(v) for k, v in env.items()}})


def download(url, path, digest=None):
    sha = hashlib.sha256()
    with urlopen(url, timeout=120) as response, path.open("wb") as dest:
        total = int(response.headers.get("Content-Length", 0))
        last = -1
        while chunk := response.read(1024 * 1024):
            sha.update(chunk)
            dest.write(chunk)
            progress = dest.tell() * 100 // total if total else dest.tell() // 10485760
            if progress != last:
                print(f"{path.name}   ·   {progress}%" if total else f"{path.name}   ·   {progress*10} MB")
                last = progress
    if digest and sha.hexdigest() != digest:
        raise ValueError(f"SHA-256 incorreto para {path.name}")


def package(name):
    source, digest = PACKAGES[name]
    folder = ROOT / "data/llama.cpp" if name == "llama-server" else TOOLS / name
    dest = folder / (name + ".exe")
    marker = folder / "installed.sha256"
    if dest.exists() and marker.exists() and marker.read_text() == digest:
        return dest
    TOOLS.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=TOOLS) as td:
        archive = Path(td) / (name + ".zip")
        download("https://github.com/" + source, archive, digest)
        unpacked = Path(td) / "payload"
        with zipfile.ZipFile(archive) as z:
            z.extractall(unpacked)
        for file in unpacked.rglob("*-x86_64-pc-windows-msvc.exe"):
            file.rename(file.with_name(file.name.replace("-x86_64-pc-windows-msvc", "")))
        exe = next(unpacked.rglob(dest.name))
        shutil.copytree(exe.parent, folder, dirs_exist_ok=True)
        marker.write_text(digest)
    return dest


def webview():
    for key in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        if key in os.environ and any(Path(os.environ[key]).glob(
                "Microsoft/EdgeWebView/Application/*/msedgewebview2.exe")):
            return
    print("Instalando o Microsoft Edge WebView2…")
    with tempfile.TemporaryDirectory() as td:
        exe = Path(td) / "MicrosoftEdgeWebview2Setup.exe"
        download("https://go.microsoft.com/fwlink/p/?LinkId=2124703", exe)
        powershell("""$sig=Get-AuthenticodeSignature -LiteralPath $env:WV
if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch 'O=Microsoft Corporation,') {throw 'Assinatura inválida'}""", WV=exe)
        run(exe, "/silent", "/install")


def online():
    try:
        with DIRECT.open(LOCAL + "/api/version", timeout=2) as response:
            return bool(json.load(response).get("version"))
    except (OSError, ValueError):
        return False


def pull(model):
    print(f"Preparando {model}…")
    request = Request(LOCAL + "/api/pull", data=json.dumps({"model": model}).encode(),
                      headers={"Content-Type": "application/json"})
    last = -1
    with DIRECT.open(request, timeout=300) as response:
        for line in response:
            event = json.loads(line)
            if event.get("error"):
                raise RuntimeError(event["error"])
            if event.get("status") == "success":
                return
            if event.get("total"):
                progress = int(100 * event.get("completed", 0) / event["total"])
                if progress != last:
                    print(f"{model}   ·   {progress}%")
                    last = progress
    raise RuntimeError(f"Download incompleto de {model}")


def local_models(models):
    server = None
    try:
        if not online():
            print("Preparando o Ollama…")
            exe = Path(os.environ["LOCALAPPDATA"]) / "Programs/Ollama/ollama.exe"
            if not exe.is_file():
                exe = shutil.which("ollama.exe") or package("ollama")
            server = subprocess.Popen([exe, "serve"], stdout=sys.stderr,
                                      env=dict(os.environ, OLLAMA_HOST="127.0.0.1:11434", OLLAMA_NO_CLOUD="1"))
            for _ in range(60):
                if online():
                    break
                time.sleep(.5)
            else:
                raise RuntimeError("Ollama não iniciou na porta 11434")
        for model in [*models, "nomic-embed-text"]:
            pull(model)
    finally:
        if server and server.poll() is None:
            server.terminate()
            server.wait(timeout=15)


def configure(models, llama=False):
    (ROOT / "data/codex-workspace").mkdir(parents=True, exist_ok=True)
    defaults = {
        "ASSISTANT_DEFAULT_BACKEND": "ollama" if models else ("llama-cpp" if llama else "codex"),
        "ASSISTANT_MODEL": models[0] if models else "qwen2.5:3b",
        "ASSISTANT_CODEX_WORKSPACE": ROOT / "data/codex-workspace",
        "ASSISTANT_AUTHORIZED_DIRS": ROOT / "data/documents",
        "ASSISTANT_LIBRARY_DEFAULTS": "0",
        "ASSISTANT_TTS_SPEAK": "0",
        "ASSISTANT_NUM_CTX": "4096",
        "VICTORIQUE_RESTART_LOCAL_SERVERS": "0",
    }
    env = ROOT / ".env"
    if not env.exists():
        with env.open("x", encoding="utf-8") as f:
            for key, value in defaults.items():
                print(f"{key}={value}", file=f)


def shortcuts():
    powershell(r"""
$shell=New-Object -ComObject WScript.Shell
$root=$env:VICTORIQUE_INSTALL
function Add-Link($folder, $label, $exe, $arguments) {
  $link=$shell.CreateShortcut((Join-Path ($shell.SpecialFolders.Item($folder)) ($label+'.lnk')))
  $link.TargetPath=Join-Path $root $exe
  $link.Arguments=$arguments
  $link.WorkingDirectory=$root
  $link.IconLocation=(Join-Path $root 'app\ui\img\victorique.ico')+',0'
  $link.Save()
}
Add-Link 'Programs' 'Victorique' '.venv\Scripts\pythonw.exe' 'run.py'
Add-Link 'Desktop' 'Victorique' '.venv\Scripts\pythonw.exe' 'run.py'
Add-Link 'Programs' 'Victorique - Componentes' 'Victorique-Setup.exe' ''
""", VICTORIQUE_INSTALL=ROOT)


def main():
    parser = argparse.ArgumentParser()
    for arg in [*MODELS, "llama", "advanced", "voice", "ocr", "codex", "smoke"]:
        parser.add_argument("--" + arg, action="store_true")
    args = parser.parse_args()
    os.chdir(ROOT)
    if os.name == "nt" and "PATH" not in os.environ:
        os.environ["PATH"] = str(Path(os.environ["SystemRoot"]) / "System32")
    run(sys.executable, "-c", "import webview, winrt.windows.media.control, app.main",
        env=dict(os.environ, ASSISTANT_TTS="0", ASSISTANT_STT="0",
                 ASSISTANT_DEFAULT_BACKEND="ollama", ASSISTANT_LIBRARY_DEFAULTS="0",
                 ASSISTANT_LLAMA_CPP_AUTO_START="0"))
    if args.smoke:
        run(sys.executable, "-m", "pip", "--version")
        run(ROOT / "uv.exe", "--no-config", "pip", "install", "--python", sys.executable,
            "-r", "requirements-voice.txt")
        run(sys.executable, "-c", "import pyaudio, piper_tts, vosk")
        return
    models = [name for key, name in MODELS.items() if getattr(args, key)]
    if not models and not args.codex and not args.llama:
        parser.error("Selecione um modelo ou o Codex.")
    webview()
    if args.codex:
        print("Preparando o Codex CLI…")
        run(package("codex"), "--version")
    if models:
        local_models(models)
    if args.llama:
        print("Instalando llama.cpp e o projetor visual do Qwen 3.5 9B…")
        server = ROOT / "data/llama.cpp/llama-server.exe"
        run(server if server.is_file() else package("llama-server"), "--version")
        subprocess.run([sys.executable, "scripts/setup_llama_vision.py"], check=True)
    if args.advanced:
        print("Preparando OmniVoice e Faster Whisper…")
        subprocess.run([sys.executable, "scripts/setup_voice.py"], check=True)
    if args.voice:
        print("Instalando voz e reconhecimento em português…")
        run(ROOT / "uv.exe", "--no-config", "pip", "install", "--python", sys.executable,
            "-r", "requirements-voice.txt")
        run(sys.executable, "scripts/voice_models.py")
    tesseract_roots = [Path(os.environ[key]) for key in ("ProgramFiles", "ProgramFiles(x86)") if key in os.environ]
    tesseract_roots.append(Path(os.environ["LOCALAPPDATA"]) / "Programs")
    if args.ocr and not shutil.which("tesseract") and not any(
            (folder / "Tesseract-OCR/tesseract.exe").exists() for folder in tesseract_roots):
        print("Instalando Tesseract pelo WinGet…")
        run("winget.exe", "install", "--id", "UB-Mannheim.TesseractOCR", "--exact",
            "--source", "winget", "--silent", "--disable-interactivity", "--accept-source-agreements")
    print("Salvando as configurações e os atalhos…")
    configure(models, args.llama)
    shortcuts()


if __name__ == "__main__":
    main()
