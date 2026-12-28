"""No session bus, microphone, speakers or external downloads required."""
import json
from types import SimpleNamespace

import httpx
import pytest

from app.config import model_tools_enabled, settings
from app.models.ollama_client import OllamaClient
from app.platforms import idle, mac_media, mpris
from app.spotify.control import SpotifyControl
from app.voice.offline import PiperEngine


def test_model_switch_changes_tools_without_restart(monkeypatch):
    monkeypatch.delenv("ASSISTANT_TOOL_CALLING", raising=False)
    monkeypatch.setattr(settings, "tool_calling_enabled", True)
    assert not model_tools_enabled("ollama", "qwen2.5:0.5b")
    assert model_tools_enabled("ollama", "qwen2.5:3b")
    monkeypatch.setattr(settings, "tool_calling_enabled", False)
    assert not model_tools_enabled("ollama", "qwen2.5:3b")


@pytest.mark.asyncio
@pytest.mark.parametrize("vram, expected", [(0, "CPU"), (100, "GPU"), (25, "GPU + CPU")])
async def test_inference_reports_actual_vram_not_embeddings(monkeypatch, vram, expected):
    async def reply(self, url):
        assert url.endswith("/api/ps")
        return httpx.Response(200, request=httpx.Request("GET",url), json={"models":[
            {"name":"nomic-embed-text", "size":100, "size_vram":50},
            {"name":"local:latest", "size":100, "size_vram":vram}]})
    monkeypatch.setattr(httpx.AsyncClient, "get", reply)
    client = OllamaClient()
    assert (await client.acceleration("local"))["mode"] == expected
    assert (await client.acceleration("other"))["mode"] == "idle"


def test_kwin_snapshot_has_stable_geometry_only():
    kwin = pytest.importorskip("app.platforms.kwin")
    data = {"rows":[["key", -100, 20, 900, 500, False, True],
                   ["other", 100, 80, 400, 250, True, False]],
            "fg":{"fullscreen":True, "own":False, "process":"test", "title":"private"}}
    before = kwin.parse_snapshot(json.dumps(data))
    assert before.boxes[0].app == "spotify"
    assert before.boxes[0].right == 800
    assert before.boxes[1].maximized
    assert "title" not in before.foreground
    data["rows"][0][1] += 5
    after = kwin.parse_snapshot(json.dumps(data))
    assert before.boxes[0].hwnd == after.boxes[0].hwnd
    assert after.boxes[0].left == -95


def test_idle_threshold_and_resume(monkeypatch):
    monitor = idle.IdleMonitor()
    monkeypatch.setattr(idle, "_connected", True)
    monkeypatch.setattr(idle, "_since", None)
    monitor._idle()
    assert idle.seconds() >= 15
    monitor._resume()
    assert idle.seconds() == 0
    monitor.close()
    assert idle.seconds() is None


def test_native_media_metadata():
    state = mpris.decode({"PlaybackStatus":"Playing", "Metadata":{
        "xesam:title":"Song", "xesam:artist":["a", "b"], "xesam:album":"Album",
        "xesam:url":"private"}, "Volume":0.8, "Shuffle":False, "LoopStatus":"Playlist"})
    assert state["now"]["source"] == "mpris" and state["now"]["artist"] == "a, b"
    assert "private" not in str(state)
    assert mpris.change("volume", {"delta":50},state) == ("Volume","d",1)
    assert mpris.change("shuffle", {},state) == ("Shuffle","b",True)
    assert mpris.change("repeat", {},state) == ("LoopStatus","s","Track")
    assert mpris.decode({"Metadata":{"xesam:title":"Advertisement"}})["now"] is None


@pytest.mark.asyncio
async def test_spotify_commands_only_go_to_spotify(monkeypatch):
    from app.spotify import control
    monkeypatch.setattr(control, "sys", SimpleNamespace(platform="linux"))
    calls = []
    async def dispatch(action, args):
        calls.append((action,args))
        return {"sent": True, "volume": 35}
    monkeypatch.setattr(mpris, "request", dispatch)
    music = SpotifyControl(bridge=SimpleNamespace(linked=False))
    for action in ["pausar","continuar","próxima","anterior"]:
        assert (await music.control(action))["ok"]
    assert (await music.control("volume","35%"))["ok"]
    assert [c[0] for c in calls] == ["pause","resume","next","previous","volume"]
    assert calls[-1][1] == {"level":35}


def test_mac_transport_does_not_send_arbitrary_commands(monkeypatch):
    monkeypatch.setattr(mac_media, "_script", lambda code:"ok" if code.startswith("pause") else "")
    assert mac_media.control("pause")
    with pytest.raises(KeyError):
        mac_media.control("user text")


def test_voice_pack_rejects_unsupported_language():
    with pytest.raises(ValueError):
        PiperEngine().audio("Olá", "ja")


def test_local_speech_roundtrip(client, monkeypatch):
    from app.voice import stt_engine, tts_engine
    if not tts_engine.piper.engine.available or not stt_engine._vosk.available:
        pytest.skip("Pacote de voz opcional ausente")
    monkeypatch.setattr(settings, "tts_enabled", True)
    monkeypatch.setattr(settings, "stt_enabled", True)
    audio = client.post("/api/tts/audio", json={"text":"Bom dia. Hoje o tempo está muito bom."})
    assert audio.content.startswith(b"RIFF")
    transcription = client.post("/api/stt/upload-audio", files={
        "file": ("voice.wav", audio.content, "audio/wav")})
    assert transcription.json()["status"] == "ok"
    assert transcription.json()["text"].strip()


def test_quartz_filters_overlays_and_handles_negative_coordinates():
    from app.platforms.geometry import mac_snapshot
    rows = [{"kCGWindowLayer": 3}, {"kCGWindowLayer": 0, "kCGWindowNumber": 42,
             "kCGWindowOwnerName": "Spotify", "kCGWindowName": "private",
             "kCGWindowBounds": {"X":-1280,"Y":0,"Width":1280,"Height":720}}]
    state = mac_snapshot(rows, [(-1280,0,1280,720)])
    assert state.foreground["fullscreen"] and len(state.boxes) == 1
    assert state.boxes[0].right == 0 and state.boxes[0].app == "spotify"
    assert "private" not in str(state)


@pytest.mark.asyncio
@pytest.mark.parametrize("model,think", [("qwen3:8b", False), ("qwen3.5:4b", False), ("qwen2.5-coder:7b", None)])
async def test_large_models_chat_uses_supported_options(monkeypatch, model, think):
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def stream(self, method, url, **kwargs):
        assert method == "POST" and url.endswith("/api/chat")
        assert kwargs["json"]["model"] == model
        assert kwargs["json"].get("think") is think
        yield httpx.Response(200, content=b'{"message":{"content":"17"},"done":true}\n')

    monkeypatch.setattr(httpx.AsyncClient, "stream", stream)
    tokens = [t async for t in OllamaClient().chat_stream(
        [{"role": "user", "content": "9+8"}], model=model)]
    assert "".join(tokens) == "17"


def test_microphone_is_not_opened_on_startup(monkeypatch):
    import app.voice as voice
    monkeypatch.setenv("ASSISTANT_STT", "1")
    calls = []
    monkeypatch.setattr(voice, "open_microphone", lambda: calls.append("open"))
    from app.voice.offline import VoskDecoder
    monkeypatch.setattr(VoskDecoder, "available", property(lambda self: True))
    engine = voice.STTEngine()
    assert engine.available and calls == []
