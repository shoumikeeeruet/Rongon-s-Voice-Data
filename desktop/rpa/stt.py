"""Speech to text with faster-whisper (runs on the CPU, downloads the model once).

v1.1.1: a 2.6 s command took 44 s and gave empty text. Cause: Whisper's "temperature fallback" retried
the decode up to 6 times (each up to 448 tokens) when it was unsure, then threw the result away.
Now: one decode only, short token limit, quiet mic audio is boosted, silence is cut, and the language is
picked only between Bangla and English.
"""
import logging
import threading
import time
import wave

import numpy as np

from .config import LOG_DIR, WHISPER_DIR

log = logging.getLogger("stt")
PROMPT_BN = "জার্ভিস, ক্রোম খোলো, ইউটিউবে সার্চ দাও, হোয়াটসঅ্যাপ, ক্লড, জেমিনি, ডিপসিক, টাইপ করো।"
PROMPT_EN = "Jarvis, open Chrome, search on YouTube, WhatsApp, Claude, Gemini, DeepSeek, do type."


def _prepare(audio):
    """Trim silence at both ends and raise quiet recordings to a normal level."""
    a = np.asarray(audio, dtype=np.float32).flatten()
    if a.size == 0:
        return a
    frame = 480
    n = a.size // frame
    if n > 4:
        rms = np.sqrt(np.mean(a[: n * frame].reshape(n, frame) ** 2, axis=1))
        thr = max(np.median(rms) * 0.5, rms.max() * 0.08, 1e-4)
        idx = np.where(rms > thr)[0]
        if idx.size:
            start = max(idx[0] - 5, 0) * frame
            end = min(idx[-1] + 8, n) * frame
            a = a[start:end]
    peak = float(np.max(np.abs(a))) if a.size else 0.0
    if 1e-4 < peak < 0.5:
        a = a * (0.5 / peak)  # earbud mics are often very quiet
    return np.clip(a, -1.0, 1.0)


def save_wav(path, audio, rate=16000):
    try:
        pcm = (np.clip(audio, -1, 1) * 32767).astype(np.int16)
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(pcm.tobytes())
    except Exception:
        log.debug("could not save wav", exc_info=True)


class SpeechToText:
    def __init__(self, size="small"):
        self.size = size
        self.model = None
        self._lock = threading.Lock()

    def load(self):
        from faster_whisper import WhisperModel
        log.info("loading whisper %s", self.size)
        t = time.time()
        self.model = WhisperModel(self.size, device="cpu", compute_type="int8", cpu_threads=4,
                                  download_root=str(WHISPER_DIR))
        log.info("whisper ready in %.1fs", time.time() - t)

    def _pick_language(self, audio):
        """Bangla or English only (Whisper sometimes guesses Hindi/Assamese for Bangla speech)."""
        try:
            _, _, probs = self.model.detect_language(audio)
            p = dict(probs)
        except Exception:
            try:
                feats = self.model.feature_extractor(audio[: 16000 * 30])
                p = dict(self.model.detect_language(features=feats)[2])
            except Exception:
                log.debug("language detect failed", exc_info=True)
                return "bn"
        bn = p.get("bn", 0) + p.get("as", 0) + p.get("hi", 0) * 0.5
        en = p.get("en", 0)
        return "en" if en > bn else "bn"

    def transcribe(self, audio, language=None):
        """Returns (text, language). language=None picks bn or en automatically."""
        if self.model is None:
            self.load()
        audio = _prepare(audio)
        if audio.size < 16000 * 0.3:
            return "", language or "bn"
        save_wav(LOG_DIR / "last_audio.wav", audio)
        with self._lock:
            t = time.time()
            lang = language or self._pick_language(audio)
            t_lang = time.time() - t
            segments, info = self.model.transcribe(
                audio, language=lang, task="transcribe",
                beam_size=1, best_of=1, temperature=0.0,          # one decode, no retries
                condition_on_previous_text=False, without_timestamps=True,
                vad_filter=False, max_new_tokens=96,
                no_speech_threshold=0.8, log_prob_threshold=None, compression_ratio_threshold=None,
                initial_prompt=PROMPT_BN if lang == "bn" else PROMPT_EN)
            text = " ".join(s.text.strip() for s in segments).strip()
            log.info("stt %.0f ms (lang pick %.0f ms) %s: %r", (time.time() - t) * 1000, t_lang * 1000, lang, text)
        # drop the prompt if Whisper echoed it back
        for p in (PROMPT_BN, PROMPT_EN):
            if text == p or text == p.rstrip("।."):
                text = ""
        return text, lang
