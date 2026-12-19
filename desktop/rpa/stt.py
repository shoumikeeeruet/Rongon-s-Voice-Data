"""Speech to text with faster-whisper (runs on the CPU, downloads the model once)."""
import logging
import threading

from .config import WHISPER_DIR

log = logging.getLogger("stt")


class SpeechToText:
    def __init__(self, size="small"):
        self.size = size
        self.model = None
        self._lock = threading.Lock()

    def load(self):
        from faster_whisper import WhisperModel
        log.info("loading whisper %s", self.size)
        self.model = WhisperModel(self.size, device="cpu", compute_type="int8", download_root=str(WHISPER_DIR))

    def transcribe(self, audio, language=None):
        """Returns (text, language). language=None lets Whisper detect bn/en."""
        if self.model is None:
            self.load()
        with self._lock:
            segments, info = self.model.transcribe(
                audio, language=language, beam_size=1, vad_filter=False, condition_on_previous_text=False,
                initial_prompt="Jarvis, Chrome, YouTube, WhatsApp, Claude, Gemini, ডিপসিক, খোলো, করো, সার্চ" if language != "en" else None)
            text = " ".join(s.text.strip() for s in segments).strip()
        return text, (language or info.language)
