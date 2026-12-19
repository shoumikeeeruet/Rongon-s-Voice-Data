"""User's saved items: links, folders, files, texts and WhatsApp contacts, with fuzzy name lookup."""
import difflib
import json
import re
import threading

from .config import MEMORY_FILE

TYPES = ("link", "folder", "file", "text", "contact")

EXAMPLE = [
    {"name": "rishi vai er drive link", "aliases": ["ঋষি ভাইয়ের ড্রাইভ লিংক", "rishi bhai drive"], "type": "link",
     "value": "https://drive.google.com/"},
    {"name": "amar roll number", "aliases": ["আমার রোল নম্বর", "roll number"], "type": "text", "value": "2201180"},
    {"name": "communication folder", "aliases": ["কমিউনিকেশন ফোল্ডার", "communication er folder"], "type": "folder",
     "value": "D:\\RUET\\Communication"},
    {"name": "Sudipto", "aliases": ["সুদীপ্ত", "sudipta"], "type": "contact", "value": "8801XXXXXXXXX"},
]

_STOP = {"er", "ta", "ti", "the", "my", "amar", "ের", "এর", "টা", "টি", "আমার"}


def norm(s: str) -> str:
    s = s.lower().strip().strip('"').strip("'")
    s = re.sub(r"[\s_\-.,!?।]+", " ", s)
    return " ".join(w for w in s.split() if w not in _STOP)


class Memory:
    def __init__(self):
        self._lock = threading.Lock()
        self.items = []
        self.load()

    def load(self):
        if MEMORY_FILE.exists():
            try:
                self.items = json.loads(MEMORY_FILE.read_text(encoding="utf-8"))
                return
            except Exception:
                pass
        self.items = list(EXAMPLE)
        self.save()

    def save(self):
        with self._lock:
            tmp = MEMORY_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.items, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(MEMORY_FILE)

    def find(self, name: str, types=None, cutoff=0.6):
        """Best match by name or alias. Returns (item, score) or (None, 0)."""
        target = norm(name)
        best, best_score = None, 0.0
        for it in self.items:
            if types and it.get("type") not in types:
                continue
            for cand in [it.get("name", "")] + list(it.get("aliases", [])):
                c = norm(cand)
                if not c:
                    continue
                score = 1.0 if c == target else difflib.SequenceMatcher(None, c, target).ratio()
                if target and (target in c or c in target):
                    score = max(score, 0.85)
                if score > best_score:
                    best, best_score = it, score
        return (best, best_score) if best_score >= cutoff else (None, best_score)

    def add(self, name, type_, value, aliases=()):
        with self._lock:
            self.items.append({"name": name, "aliases": list(aliases), "type": type_, "value": value})
        self.save()
