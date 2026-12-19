"""Wake word: listens to the phone's always-on mic stream for "Jarvis", then records your command.

Uses Vosk (small offline English model, ~40 MB, downloaded once) with a tiny grammar, so it only
tries to match "jarvis" and costs very little CPU. Nothing is sent to Gemini until "Jarvis" is heard.
"""
import collections
import json
import logging
import threading
import time
import urllib.request
import zipfile

import numpy as np

from .config import MODELS as MODELS_DIR

log = logging.getLogger("wake")
MODEL_NAME = "vosk-model-small-en-us-0.15"
MODEL_URL = f"https://alphacephei.com/vosk/models/{MODEL_NAME}.zip"
VOSK_DIR = MODELS_DIR / "vosk"
GRAMMAR = json.dumps(["jarvis", "hey jarvis", "ok jarvis", "jervis", "stop", "[unk]"])
WAKE_WORDS = ("jarvis", "jervis")
STOP_WORDS = ("stop",)
RATE = 16000


def model_path():
    return VOSK_DIR / MODEL_NAME


def ensure_model(progress=None):
    p = model_path()
    if (p / "am").exists() or (p / "conf").exists():
        return p
    VOSK_DIR.mkdir(parents=True, exist_ok=True)
    tmp = VOSK_DIR / "model.zip.part"
    log.info("downloading wake word model")
    with urllib.request.urlopen(MODEL_URL, timeout=60) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            b = r.read(256 * 1024)
            if not b:
                break
            f.write(b)
            done += len(b)
            if progress and total:
                progress(int(done * 100 / total))
    with zipfile.ZipFile(tmp) as z:
        z.extractall(VOSK_DIR)
    tmp.unlink(missing_ok=True)
    return p


class WakeListener:
    """feed() int16 PCM bytes (16 kHz mono). Calls on_wake() when 'Jarvis' is heard and
    on_command(float32 audio) when the command after it is finished."""

    def __init__(self, on_wake, on_command, is_quiet_time, can_listen, on_stop=None, is_active=None):
        self.on_wake, self.on_command = on_wake, on_command
        self.is_quiet_time = is_quiet_time   # True while Jarvis itself is speaking (don't hear ourselves)
        self.can_listen = can_listen         # False while a task is running
        self.on_stop = on_stop               # "stop" heard while Jarvis talks or Jervis works
        self.is_active = is_active or (lambda: False)
        self.follow_until = 0.0              # follow-up window: speak again without "Jarvis"
        self._follow_speech = 0
        self.rec = None
        self.ready = False
        self.status = "Wake word model not loaded"
        self.q = collections.deque(maxlen=400)
        self.ev = threading.Event()
        self.ring = collections.deque(maxlen=int(RATE * 1.2 / 1600) + 1)  # last ~1.2 s, 100 ms chunks
        self.capturing = False
        self.cap = []
        self.cap_started_speech = False
        self.cap_quiet_ms = 0
        self.cap_ms = 0
        self.noise = 300.0
        threading.Thread(target=self._loop, daemon=True, name="wake").start()

    def load(self, progress=None):
        try:
            from vosk import KaldiRecognizer, Model, SetLogLevel
            SetLogLevel(-1)
            self.status = "Downloading wake word model (40 MB, once)…"
            p = ensure_model(progress)
            self.status = "Loading wake word model…"
            self._model = Model(str(p))
            self.rec = KaldiRecognizer(self._model, RATE, GRAMMAR)
            self.ready = True
            self.status = "Listening for 'Jarvis'"
            log.info("wake word ready")
        except Exception as e:
            log.exception("wake word load failed")
            self.status = f"Wake word not available: {e}"

    def feed(self, pcm_bytes):
        self.q.append(pcm_bytes)
        self.ev.set()

    def follow_up(self, seconds=8.0):
        """After Jarvis answers, the next sentence within `seconds` needs no wake word."""
        self.follow_until = time.time() + seconds
        self._follow_speech = 0

    def manual_wake(self):
        """Mic button pressed while streaming: start recording a command now."""
        self._start_capture(include_ring=False)

    # ---------------- internals
    def _start_capture(self, include_ring=True):
        if self.on_wake() is False:  # e.g. "Jarvis" during a screen task = stop, no new command
            return
        self.capturing = True
        self.cap = list(self.ring) if include_ring else []
        self.cap_started_speech = include_ring  # the wake word itself counts as speech
        self.cap_quiet_ms = 0
        self.cap_ms = 0

    def _loop(self):
        while True:
            self.ev.wait(1)
            self.ev.clear()
            while self.q:
                chunk = self.q.popleft()
                try:
                    self._process(chunk)
                except Exception:
                    log.debug("wake process error", exc_info=True)

    def _heard(self, chunk, words):
        if self.rec.AcceptWaveform(chunk):
            text = json.loads(self.rec.Result()).get("text", "")
        else:
            text = json.loads(self.rec.PartialResult()).get("partial", "")
        if any(x in text.split() for x in words):
            self.rec.Reset()
            return True
        return False

    def _process(self, chunk):
        a = np.frombuffer(chunk, dtype=np.int16)
        if a.size == 0:
            return
        rms = float(np.sqrt(np.mean(a.astype(np.float32) ** 2)))
        ms = a.size * 1000 // RATE
        if self.capturing:
            self.cap.append(chunk)
            self.cap_ms += ms
            if rms > max(self.noise * 2.5, 350):
                self.cap_started_speech = True
                self.cap_quiet_ms = 0
            else:
                self.cap_quiet_ms += ms
            end = (self.cap_started_speech and self.cap_quiet_ms >= 900) or self.cap_ms > 15000 or \
                (not self.cap_started_speech and self.cap_ms > 6000)
            if end:
                self.capturing = False
                audio = np.frombuffer(b"".join(self.cap), dtype=np.int16).astype(np.float32) / 32768.0
                self.cap = []
                if self.cap_started_speech:
                    threading.Thread(target=self.on_command, args=(audio,), daemon=True).start()
                if self.rec:
                    self.rec.Reset()
            return
        # idle: track noise, look for the wake word
        self.noise = 0.95 * self.noise + 0.05 * min(rms, 3000)
        self.ring.append(chunk)
        if not self.ready:
            return
        if self.is_quiet_time():  # Jarvis is talking: only listen for "stop"
            if self.on_stop is not None and self._heard(chunk, STOP_WORDS):
                self.on_stop()
            return
        if not self.can_listen():
            return
        # follow-up: speech soon after Jarvis answered, no wake word needed
        if self.follow_until and time.time() < self.follow_until:
            if rms > max(self.noise * 3, 400):
                self._follow_speech += 1
                if self._follow_speech >= 2:
                    self.follow_until = 0
                    log.info("follow-up speech")
                    self._start_capture(include_ring=True)
                    return
            else:
                self._follow_speech = 0
        elif self.follow_until:
            self.follow_until = 0
        heard = ""
        if self.rec.AcceptWaveform(chunk):
            heard = json.loads(self.rec.Result()).get("text", "")
        else:
            heard = json.loads(self.rec.PartialResult()).get("partial", "")
        if self.is_active() and self.on_stop is not None and any(s in heard.split() for s in STOP_WORDS):
            log.info("stop heard")
            self.rec.Reset()
            self.on_stop()
            return
        if any(w in heard for w in WAKE_WORDS):
            log.info("wake word heard (%r)", heard)
            self.rec.Reset()
            self._start_capture(include_ring=True)
