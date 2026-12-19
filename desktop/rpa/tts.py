"""Replies in the user's trained Piper voice (Bangla + English). Falls back to Windows' voice for English."""
import io
import logging
import queue
import re
import threading
import time
import wave

import numpy as np

from .audio import play
from .config import VOICE_DIR

log = logging.getLogger("tts")
BN = re.compile(r"[\u0980-\u09FF]")


class Speaker:
    def __init__(self):
        self.voices = {}
        self.q = queue.Queue()
        self.enabled = True
        self.quiet_until = 0.0          # wake word ignores sound until then (Jarvis is talking)
        self.sinks = []                 # fn(pcm_int16_bytes, rate, text): e.g. send to the phone
        self.play_local = lambda: True  # False when the phone wants replies only on the phone
        threading.Thread(target=self._loop, daemon=True).start()

    def load(self):
        try:
            from piper_tts import PiperVoice
        except ImportError:
            from piper import PiperVoice  # older package name
        for lang, pattern in (("bn", "bn_*.onnx"), ("en", "en_*.onnx")):
            files = sorted(VOICE_DIR.glob(pattern))
            if files:
                try:
                    self.voices[lang] = PiperVoice.load(str(files[0]))
                    log.info("voice %s loaded: %s", lang, files[0].name)
                except Exception:
                    log.exception("could not load voice %s", files[0])

    def has_voice(self, lang):
        return lang in self.voices

    def say(self, text, wait=False):
        if not self.enabled or not text:
            return
        done = threading.Event()
        self.q.put((text, done))
        if wait:
            done.wait(30)

    def stop(self):
        """Stop talking now and drop anything waiting to be said."""
        try:
            while True:
                _, d = self.q.get_nowait()
                d.set()
        except Exception:
            pass
        try:
            import sounddevice as sd
            sd.stop()
        except Exception:
            pass
        self.quiet_until = 0.0

    def _loop(self):
        while True:
            text, done = self.q.get()
            try:
                self._speak(text)
            except Exception:
                log.exception("speak failed")
            done.set()

    def _speak(self, text):
        lang = "bn" if BN.search(text) else "en"
        voice = self.voices.get(lang)
        if voice is None:
            if lang == "en":
                self._sapi(text)
            return
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            voice.synthesize_wav(text, wf)
        buf.seek(0)
        with wave.open(buf, "rb") as wf:
            rate = wf.getframerate()
            raw = wf.readframes(wf.getnframes())
        self.quiet_until = time.time() + len(raw) / (2 * rate) + 1.0
        for fn in list(self.sinks):
            try:
                fn(raw, rate, text)
            except Exception:
                log.debug("sink failed", exc_info=True)
        if self.play_local():
            play(np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768, rate)

    @staticmethod
    def _sapi(text):
        try:
            import pyttsx3
            e = pyttsx3.init()
            e.say(text)
            e.runAndWait()
        except Exception:
            log.debug("no fallback voice", exc_info=True)
