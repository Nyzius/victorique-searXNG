"""Build the GUI installer from a checkout (Python 3.11+, Go 1.22+)."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def bundle(path):
    files = ["run.py", "requirements-common.txt", "requirements-windows.txt",
             "requirements-voice.txt", "scripts/voice_models.py", "scripts/windows_setup.py",
             "scripts/setup_voice.py", "scripts/setup_llama_vision.py"]
    # Include only source and UI assets. Never bundle local databases or models.
    for file in sorted((ROOT / "app").rglob("*")):
        if file.is_file() and not file.is_symlink() and "__pycache__" not in file.parts:
            if not any(part.startswith(".") for part in file.relative_to(ROOT).parts):
                if file.name == "LICENSE" or file.suffix.lower() in {".py", ".js", ".json", ".svg", ".html", ".css",
                                          ".webp", ".png", ".ico", ".jpg", ".woff2", ".txt", ".md"}:
                    files.append(file.relative_to(ROOT).as_posix())
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in files:
            archive.write(ROOT / name, name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist" / "Victorique-Setup.exe")
    output = parser.parse_args().output.resolve()
    output.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        for src in (ROOT / "scripts/windows").glob("*.go"):
            shutil.copyfile(src, path / src.name)
        bundle(path / "app.zip")
        subprocess.run(["go", "build", "-trimpath", "-ldflags=-s -w -H=windowsgui",
                        "-o", str(output), "."], cwd=path, check=True,
                       env=dict(os.environ, GOOS="windows", GOARCH="amd64",
                                GO111MODULE="off", CGO_ENABLED="0"))
    print(output)


if __name__ == "__main__":
    main()
