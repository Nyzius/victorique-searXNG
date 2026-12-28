"""Entrada de áudio local usada pelas rotas existentes da Victorique."""
import logging
from threading import Event
from time import monotonic

import speech_recognition as sr

from app.voice.events import audio_events
from app.voice.provider import tts_engine
from app.voice.recording import open_microphone
from app.voice.resources import scheduler
from app.voice.runtime import AudioError, check_cancel
from app.voice.speech_text import valid_transcription
from app.voice.whisper import FileAudio, WhisperProvider

logger = logging.getLogger("voice")


class MicrophoneSource(sr.AudioSource):
    def __init__(self, source, cancel):
        self.source = source
        self.cancel = cancel
        self.SAMPLE_RATE = int(source.samplerate)
        self.SAMPLE_WIDTH = 2
        self.CHUNK = max(1, self.SAMPLE_RATE // 50)
        self.stream = self

    def read(self, size):
        check_cancel(self.cancel)
        data, _ = self.source.read(size)
        return bytes(data)


class STTEngine:
    def __init__(self):
        from app.voice.offline import VoskDecoder
        self._vosk = VoskDecoder()
        self.whisper = WhisperProvider()
        self.last_latency = None

    @property
    def available(self):
        return self._vosk.available or self.whisper.status()["available"]

    def models(self):
        return [*self.whisper.models(), *(["vosk"] if self._vosk.available else [])]

    @property
    def microphone_available(self):
        try:
            import sounddevice
            return sounddevice.query_devices(kind="input")["max_input_channels"] > 0
        except (ImportError, OSError, ValueError, RuntimeError):
            return False

    def status(self):
        whisper = self.whisper.status()
        use_vosk = self._vosk.available and not whisper["available"]
        return {"available": self.available,
                "microphone_available": self.microphone_available,
                "engine": "Vosk" if use_vosk else "faster-whisper", "whisper": whisper,
                "latency_seconds": self.last_latency,
                "error": None if use_vosk else whisper["error"] or ", ".join(whisper["missing"]) or None}

    def ouvir(self, timeout=5.0, phrase_time_limit=15.0, language=None, cancel=None):
        if not self.available or not self.microphone_available:
            return None
        cancel = cancel or Event()
        try:
            with scheduler.capture(), audio_events.activity("listening"), open_microphone() as stream:
                source = MicrophoneSource(stream, cancel)
                recognizer = sr.Recognizer()
                recognizer.adjust_for_ambient_noise(source, duration=0.5)
                audio = recognizer.listen(source, timeout=timeout, phrase_time_limit=phrase_time_limit)
        except sr.WaitTimeoutError:
            return None
        except AudioError:
            raise
        except Exception as exc:
            logger.warning("Falha no microfone: %s", exc)
            raise AudioError("microphone_failed", "Falha ao acessar o microfone local.") from exc
        return self._transcrever_audio(audio, language, cancel)

    def transcrever_arquivo(self, file_path, language=None, cancel=None, model_id=None):
        return self._transcrever_audio(FileAudio(file_path), language, cancel, model_id)

    def _transcrever_audio(self, audio, language=None, cancel=None, model_id=None):
        cancel = cancel or Event()
        with scheduler.inference("stt", cancel), audio_events.activity("transcription"):
            started = monotonic()
            try:
                from app.voice.settings import audio_settings
                chosen = model_id or audio_settings.current.recognition_model
                if chosen == "vosk" or (chosen == "configured" and self._vosk.available and not self.whisper.status()["available"]):
                    if language not in (None, "pt", "auto") or not self._vosk.available:
                        raise AudioError("invalid_voice", "Vosk local requer o modelo em português.")
                    if isinstance(audio, FileAudio):
                        import av
                        from app.voice.whisper_worker import read_audio
                        try:
                            samples = read_audio(audio.path)
                        except OverflowError as exc:
                            raise AudioError("audio_too_long", "A gravação deve ter até 60 segundos.") from exc
                        except (OSError, ValueError, av.error.FFmpegError) as exc:
                            raise AudioError("invalid_audio", "Não foi possível ler o arquivo de áudio.") from exc
                        check_cancel(cancel)
                        if samples is None:
                            return None
                        audio = sr.AudioData((samples * 32768).astype("<i2").tobytes(), 16000, 2)
                    return self._vosk.decode(audio)
                return valid_transcription(self.whisper.transcribe(audio, language, cancel, model_id))
            finally:
                self.last_latency = monotonic() - started

    def transcrever_pcm(self, data, rate, language, model_id, cancel):
        if data:
            return self._transcrever_audio(sr.AudioData(data, rate, 2), language, cancel, model_id)


stt_engine = STTEngine()
