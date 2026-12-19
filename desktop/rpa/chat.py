"""Chat history: everything you say to Jarvis and everything Jarvis says or does, saved in chat.jsonl."""
import json
import logging
import threading
import time

from .config import DATA

log = logging.getLogger("chat")
OLD_FILE = DATA / "chat.jsonl"   # v1.1.x single chat
KEEP = 2000  # lines kept per chat


class ChatLog:
    """What is shown in the Chat tab, one file per Gemini chat: chats/<id>.jsonl.
    who: 'you' | 'jarvis' | 'action'.  extra: timings, how it came in."""

    def __init__(self, chats=None):
        self._lock = threading.Lock()
        self.listeners = []
        self.chats = chats
        if chats is not None and OLD_FILE.exists():  # keep the old history in the first chat
            try:
                target = self.path()
                if not target.exists():
                    OLD_FILE.replace(target)
                else:
                    OLD_FILE.unlink()
            except Exception:
                log.debug("old chat move failed", exc_info=True)

    def path(self):
        if self.chats is None:
            return OLD_FILE
        return self.chats_dir() / f"{self.chats.current}.jsonl"

    @staticmethod
    def chats_dir():
        d = DATA / "chats"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def add(self, who, text, **extra):
        if not text:
            return
        item = {"t": time.strftime("%Y-%m-%d %H:%M:%S"), "who": who, "text": text}
        item.update({k: v for k, v in extra.items() if v is not None})
        with self._lock:
            try:
                with open(self.path(), "a", encoding="utf-8") as f:
                    f.write(json.dumps(item, ensure_ascii=False) + "\n")
            except Exception:
                log.exception("chat write failed")
        for fn in list(self.listeners):
            try:
                fn(item)
            except Exception:
                log.debug("listener failed", exc_info=True)

    def recent(self, n=300):
        p = self.path()
        if not p.exists():
            return []
        with self._lock:
            lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
            if len(lines) > KEEP:
                lines = lines[-KEEP:]
                p.write_text("\n".join(lines) + "\n", encoding="utf-8")
        out = []
        for ln in lines[-n:]:
            try:
                out.append(json.loads(ln))
            except Exception:
                pass
        return out

    def clear(self):
        with self._lock:
            self.path().write_text("", encoding="utf-8")
