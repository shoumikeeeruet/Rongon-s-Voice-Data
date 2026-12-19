"""Microphone recording at 16 kHz mono, stopping automatically after the user stops speaking."""
import logging
import queue
import time

import numpy as np

RATE = 16000
BLOCK = 480  # 30 ms
log = logging.getLogger("audio")


def record_until_silence(max_seconds=15.0, silence_seconds=0.8, start_timeout=6.0, stop_flag=None):
    """Returns float32 audio, or None if nobody spoke before start_timeout."""
    import sounddevice as sd

    q = queue.Queue()

    def cb(indata, frames, t, status):
        q.put(indata[:, 0].copy())

    chunks, noise, started, last_voice = [], [], False, 0.0
    t0 = time.time()
    with sd.InputStream(samplerate=RATE, channels=1, dtype="float32", blocksize=BLOCK, callback=cb):
        while True:
            if stop_flag is not None and stop_flag():
                break
            try:
                block = q.get(timeout=0.5)
            except queue.Empty:
                continue
            now = time.time() - t0
            rms = float(np.sqrt(np.mean(block ** 2)) + 1e-9)
            if len(noise) < 10:  # first 0.3 s: learn the room noise
                noise.append(rms)
                chunks.append(block)
                continue
            floor = max(float(np.median(noise)), 0.002)
            voiced = rms > floor * 3.0
            chunks.append(block)
            if voiced:
                if not started:
                    started = True
                    chunks = chunks[-10:]  # keep 0.3 s before speech
                last_voice = now
            if not started and now > start_timeout:
                return None
            if started and now - last_voice > silence_seconds:
                break
            if now > max_seconds:
                break
    if not started:
        return None
    return np.concatenate(chunks)


def play(audio: np.ndarray, rate: int):
    import sounddevice as sd
    sd.play(audio, rate)
    sd.wait()


def beep(freq=880, ms=90):
    t = np.linspace(0, ms / 1000, int(22050 * ms / 1000), False)
    tone = (0.2 * np.sin(2 * np.pi * freq * t)).astype(np.float32)
    try:
        play(tone, 22050)
    except Exception:
        log.debug("beep failed", exc_info=True)
