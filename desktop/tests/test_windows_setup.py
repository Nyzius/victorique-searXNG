"""Exercise the installer with no downloads, credentials or Windows host required."""
import io
import json
from pathlib import Path
import zipfile

import pytest

from scripts import build_windows, windows_setup as setup


def test_code_only_bundle(tmp_path):
    dest = tmp_path / "app.zip"
    build_windows.bundle(dest)
    with zipfile.ZipFile(dest) as z:
        assert z.testzip() is None
        assert {"run.py", "scripts/windows_setup.py", "app/ui/index.html",
                "app/ui/vendor/katex/LICENSE", "requirements-windows.txt"} <= set(z.namelist())
        for item in z.namelist():
            assert not item.startswith(("data/", "tools/", "tests/", "."))
            assert Path(item).suffix not in {".log", ".db", ".exe", ".bin", ".pyc", ".key"}


@pytest.mark.parametrize("models,backend", [([], "codex"), (["qwen3:8b"], "ollama")])
def test_configure_first_install_and_repair(tmp_path, monkeypatch, models, backend):
    monkeypatch.setattr(setup, "ROOT", tmp_path)
    setup.configure(models)
    env = tmp_path / ".env"
    assert "ASSISTANT_DEFAULT_BACKEND=" + backend in env.read_text()
    assert "VICTORIQUE_RESTART_LOCAL_SERVERS=0" in env.read_text()
    assert (tmp_path / "data/codex-workspace").is_dir()
    env.write_text("ASSISTANT_MODEL=custom")
    setup.configure([])
    assert env.read_text() == "ASSISTANT_MODEL=custom"


def test_reuse_existing_ollama(monkeypatch):
    requested = []
    monkeypatch.setattr(setup, "online", lambda: True)
    monkeypatch.setattr(setup, "pull", requested.append)
    setup.local_models(["qwen3:8b"])
    assert requested == ["qwen3:8b", "nomic-embed-text"]


def test_rejects_incomplete_and_error_responses(monkeypatch):
    for status in ({"status": "pulling"}, {"error": "offline"}):
        monkeypatch.setattr(setup.DIRECT, "open", lambda *a, **kw: io.BytesIO(json.dumps(status).encode()))
        with pytest.raises(RuntimeError):
            setup.pull("qwen3:8b")


def test_verifies_archive_before_install(tmp_path, monkeypatch):
    monkeypatch.setattr(setup, "urlopen", lambda *a, **kw: FakeFile(b"corrupt"))
    with pytest.raises(ValueError, match="SHA-256"):
        setup.download("https://example.invalid", tmp_path / "demo.zip", "0" * 64)


class FakeFile(io.BytesIO):
    headers = {}


def test_codex_zip_and_repair(tmp_path, monkeypatch):
    monkeypatch.setattr(setup, "TOOLS", tmp_path)

    def download(url, path, digest):
        assert digest == setup.PACKAGES["codex"][1]
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("codex-x86_64-pc-windows-msvc.exe", b"cli")
            z.writestr("codex-command-runner.exe", b"runner")

    monkeypatch.setattr(setup, "download", download)
    cli = setup.package("codex")
    assert cli.read_bytes() == b"cli"
    assert cli.with_name("codex-command-runner.exe").is_file()
    monkeypatch.setattr(setup, "download", None)
    assert setup.package("codex") == cli


def test_standalone_llama_and_visual_bundle(tmp_path, monkeypatch):
    monkeypatch.setattr(setup, "ROOT", tmp_path)
    setup.configure([], llama=True)
    assert "ASSISTANT_DEFAULT_BACKEND=llama-cpp" in (tmp_path / ".env").read_text()
    assert setup.MODELS["vision"] == "qwen3.5:4b"
    build_windows.bundle(tmp_path / "app.zip")
    with zipfile.ZipFile(tmp_path / "app.zip") as archive:
        assert {"scripts/setup_voice.py", "scripts/setup_llama_vision.py"} <= set(archive.namelist())
        assert "app/ui/js/avatar-engine.js" not in archive.namelist()
