"""Chat history: everything you say to Jarvis and everything Jarvis says or does, saved in chat.jsonl."""
import json
import logging
import threading
import time

from .config import DATA

log = logging.getLogger("chat")
CHAT_FILE = DATA / "chat.jsonl"
KEEP = 2000  # lines kept in the file


class ChatLog:
    """who: 'you' | 'jarvis' | 'action'.  extra: language, timings, commands."""

    def __init__(self):
        self._lock = threading.Lock()
        self.listeners = []

    def add(self, who, text, **extra):
        if not text:
            return
        item = {"t": time.strftime("%Y-%m-%d %H:%M:%S"), "who": who, "text": text}
        item.update({k: v for k, v in extra.items() if v is not None})
        with self._lock:
            try:
                with open(CHAT_FILE, "a", encoding="utf-8") as f:
                    f.write(json.dumps(item, ensure_ascii=False) + "\n")
            except Exception:
                log.exception("chat write failed")
        for fn in list(self.listeners):
            try:
                fn(item)
            except Exception:
                log.debug("listener failed", exc_info=True)

    def recent(self, n=300):
        if not CHAT_FILE.exists():
            return []
        with self._lock:
            lines = CHAT_FILE.read_text(encoding="utf-8", errors="replace").splitlines()
            if len(lines) > KEEP:
                lines = lines[-KEEP:]
                CHAT_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
        out = []
        for ln in lines[-n:]:
            try:
                out.append(json.loads(ln))
            except Exception:
                pass
        return out

    def clear(self):
        with self._lock:
            CHAT_FILE.write_text("", encoding="utf-8")
