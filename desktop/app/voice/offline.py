"""Optional Piper and Vosk adapters. Models load on demand, never from the network."""
import io
import json
import logging
import os
from pathlib import Path
import re
import threading
import wave
from importlib.util import find_spec

ROOT = Path(__file__).resolve().parents[2] / ".local-models"
PIPER = Path(os.getenv("VICTORIQUE_PIPER", ROOT / "pt_BR-faber-medium.onnx"))
VOSK = Path(os.getenv("VICTORIQUE_VOSK", ROOT / "vosk-model-small-pt-0.3"))
log = logging.getLogger("voice")


class PiperEngine:
    def __init__(self):
        self._lock = threading.Lock()
        self._playback = threading.Lock()
        self._voice = None
        self._error = None

    @property
    def available(self):
        return (PIPER.is_file() and Path(str(PIPER)+".json").is_file()
                and find_spec("piper_tts") is not None)

    def status(self):
        return {"engine": "Piper", "available": self.available, "languages": ["pt"],
                "error": self._error, "audio": True}

    def audio(self, text, language="pt", emotion="normal"):
        if language != "pt":
            raise ValueError("O pacote Piper instalado oferece português do Brasil.")
        from piper_tts import PiperVoice, SynthesisConfig
        import onnxruntime
        onnxruntime.disable_telemetry_events()
        speed = {"empolgação": .9, "brava": .93, "tédio": 1.18, "séria": 1.06,
                 "explicação": 1.09, "depois de acordar": 1.14}.get(emotion, 1.)
        buf = io.BytesIO()
        with self._lock, wave.open(buf, "wb") as output:
            if self._voice is None:
                self._voice = PiperVoice.load(PIPER)
            self._voice.synthesize_wav(text, output, syn_config=SynthesisConfig(length_scale=speed))
        self._error = None
        return buf.getvalue()

    def speak(self, text):
        try:
            import pyaudio
            with self._playback:
                player = pyaudio.PyAudio()
                try:
                    for part in re.split(r"(?<=[.!?])\s+", text.strip()):
                        for i in range(0, len(part), 480):
                            wav = self.audio(part[i:i+480])
                            with wave.open(io.BytesIO(wav)) as f:
                                stream = player.open(format=player.get_format_from_width(f.getsampwidth()),
                                                     channels=f.getnchannels(), rate=f.getframerate(), output=True)
                                try:
                                    stream.write(f.readframes(f.getnframes()))
                                finally:
                                    stream.close()
                finally:
                    player.terminate()
            return True
        except Exception as exc:
            self._error = str(exc)
            log.warning("Reprodução indisponível: %s", exc)
            return False

    def speak_async(self, text):
        threading.Thread(target=self.speak, args=(text,), daemon=True).start()


class PiperProvider:
    name = "Piper"
    def __init__(self):
        self.engine = PiperEngine()

    def status(self):
        return {**self.engine.status(), "running": self.engine._voice is not None, "missing": []}

    def audio(self, text, profile, cancel):
        from app.voice.runtime import check_cancel
        check_cancel(cancel)
        return self.engine.audio(text, profile.language, profile.emotion)

    def close(self):
        with self.engine._lock:
            self.engine._voice = None


class VoskDecoder:
    def __init__(self):
        self._model = None
        self._lock = threading.Lock()

    @property
    def available(self):
        return VOSK.is_dir() and find_spec("vosk") is not None

    def decode(self, audio):
        if os.name == "nt" and "PATH" not in os.environ:
            # Vosk appends its DLL directory to PATH during import.
            os.environ["PATH"] = str(Path(os.environ["SystemRoot"]) / "System32")
        import vosk
        with self._lock:
            if self._model is None:
                self._model = vosk.Model(str(VOSK))
            decoder = vosk.KaldiRecognizer(self._model, 16000)
        pcm = audio.get_raw_data(convert_rate=16000, convert_width=2)
        parts = []
        for i in range(0, len(pcm), 8000):
            if decoder.AcceptWaveform(pcm[i:i+8000]):
                parts.append(json.loads(decoder.Result()).get("text", ""))
        parts.append(json.loads(decoder.FinalResult()).get("text", ""))
        return " ".join(filter(None, parts)).strip() or None
