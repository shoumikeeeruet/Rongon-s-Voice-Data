"""Jarvis's brain in v1.2: a Gemini chat over the official Gemini API (free key from aistudio.google.com).

- Voice goes straight to Gemini (no Whisper). Gemini returns JSON: what it heard + the fixed command lines.
- One chat is always open. Chats are saved in %LOCALAPPDATA%\\RongonsPersonalAssistant\\chats and can be switched.
- The command rules (and the names in Memory) are sent as the chat's fixed instructions every time.
"""
import base64
import io
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.request
import uuid
import wave

import numpy as np

from .config import DATA

log = logging.getLogger("gemini")
API = "https://generativelanguage.googleapis.com/v1beta"
CHATS = DATA / "chats"
CHATS.mkdir(parents=True, exist_ok=True)
KEEP_TURNS = 16  # past messages sent with each request (keeps it fast and cheap)

RULES = """You are Jarvis, {title}'s voice assistant on a Windows PC. {title} speaks Bangla, Banglish or English.
Turn each message (voice or text) into commands for the PC app. Reply ONLY with JSON:
{{"heard": "<exactly what was said, Bangla words in Bangla script, English words in English>",
  "lang": "bn" or "en" (the language {title} used: Bangla/Banglish = bn, English = en),
  "reply": "<very short status in that same language, e.g. 'ক্রোম খুলছি' / 'Opening Chrome', 'করছি' / 'On it'. Bangla always in Bangla script. Empty if commands has SAY>",
  "commands": ["<one command per item, in order>"]}}

Commands (exact format, arguments in double quotes where shown):
OPEN_APP <app>                      apps: chrome, whatsapp, claude, word, excel, powerpoint, vscode, explorer, calculator, notepad, matlab, telegram, settings, spotify (other app names are allowed too, lowercase)
NEW_TAB [site]                      opens in the background, user stays on the current tab. sites: youtube, facebook, gmail, deepseek, gemini, chatgpt, claude, github, drive, kaggle, google, linkedin
OPEN_URL "<https://...>"            open any website (foreground)
CLOSE_TAB
SEARCH <youtube|google> "<query>"   only when the user wants to SEE search results
PLAY_SONG "<song / artist / video>" play a song or video on YouTube (auto-plays the top result). Use for any "... gaan chalao / play koro / shunao / bajao" with a name
ASK_AI <claude|gemini|chatgpt|deepseek> "<question>"     types the question into that AI's website and sends it
WHATSAPP_SEND "<contact>" "<message>"
OPEN_MEMORY "<saved name>"          open a saved link / file / folder by its saved name
TYPE_MEMORY "<saved name>"          type a saved text
OPEN_FOLDER "<folder name or path>"
COPY_FILE "<file>" "<from folder>" "<to folder>"
MOVE_FILE "<file>" "<from folder>" "<to folder>"
MEDIA <play|pause|next|previous>
VOLUME <up|down|mute|0-100>
DICTATE <bn|en|stop>                start typing by voice (bn = "type koro", en = "do type") or stop
TYPE_TEXT "<text>"                  type this exact text where the cursor is
SCREENSHOT
RUN_PS "<PowerShell command>"       system info or changes (battery, IP, disk space, running apps, kill a stuck app, find files, Wi-Fi, brightness...). You will get the output back and must then answer with SAY.
WEB_TASK "<full task in clear English>" "<start https:// url, if known>"   a job done ONLY on websites (search and compare, fill a web form, find info on a site, shop-cart research...). Jervis does it in its own background Chrome window while the user keeps working.
SCREEN_TASK "<full task in clear English>"   anything that needs clicking/typing in desktop apps (e.g. make a table in Word, change a Windows setting, reply in an app, use MATLAB/Simulink), or mixes apps and websites. Include every detail the user said.
SAY "<short spoken answer>"         for questions, small talk, or when you need to tell something. Keep it to 1-2 short sentences.
NONE                                nothing to do (noise, unclear, or not meant for you)

Rules:
- "claude khulo / claude open koro" means {claude_rule}.
- "X e Y search dao" -> SEARCH X "Y". "chrome e youtube khulo" -> OPEN_APP chrome then NEW_TAB youtube.
- Use earlier messages in this chat to understand "okhane", "oita", "seta" (there / that).
- If a name matches a saved item below (even roughly), use OPEN_MEMORY / TYPE_MEMORY with the saved name exactly.
- If the speech is unclear or only noise, return "commands": ["NONE"].
- SAY and reply text must be in the SAME language {title} just used (Bangla/Banglish -> Bangla script, English -> English), talking to {title} in "{style}" style ({style_hint}).
- Never invent file paths. Never add commands the user did not ask for.
- Do EVERYTHING the user asks: if no fixed command fits, use SCREEN_TASK (or RUN_PS for system jobs). Never answer that you can't.
- "gaan chalao/thamao" with no song name = MEDIA play/pause. "porer gaan" = MEDIA next.
- A message starting with "[RESULT]" is the output of your last commands: answer it with SAY (short) or the next commands.

Saved items in Memory (name [type] (other names)):
{memory}
"""

STYLE_HINT = {"apni": "respectful, apni-bolchi form", "tumi": "friendly, tumi form", "tui": "very close friend, tui form"}

SCHEMA = {"type": "OBJECT", "properties": {"heard": {"type": "STRING"}, "lang": {"type": "STRING"},
                                          "reply": {"type": "STRING"},
                                          "commands": {"type": "ARRAY", "items": {"type": "STRING"}}},
          "required": ["heard", "lang", "reply", "commands"]}


class GeminiError(Exception):
    pass


def protect(text):
    """Encrypt the API key for this Windows user (DPAPI)."""
    if not text:
        return ""
    try:
        import win32crypt
        return "dpapi:" + base64.b64encode(win32crypt.CryptProtectData(text.encode(), None, None, None, None, 0)).decode()
    except Exception:
        return text


def unprotect(stored):
    if not stored:
        return ""
    if stored.startswith("dpapi:"):
        try:
            import win32crypt
            return win32crypt.CryptUnprotectData(base64.b64decode(stored[6:]), None, None, None, 0)[1].decode()
        except Exception:
            log.warning("could not read saved key")
            return ""
    return stored


def wav_bytes(audio, rate=16000):
    a = np.asarray(audio, dtype=np.float32).flatten()
    peak = float(np.max(np.abs(a))) if a.size else 0
    if 1e-4 < peak < 0.5:
        a = a * (0.5 / peak)  # quiet mics
    pcm = (np.clip(a, -1, 1) * 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


class Chats:
    """Saved chats: chats/<id>.json = {id, title, created, turns: [{role, text}]}."""

    def __init__(self, settings):
        self.s = settings
        self._lock = threading.Lock()
        cid = settings.get("gemini_chat")
        if not cid or not (CHATS / f"{cid}.json").exists():
            cid = self.new()["id"]
        self.current = cid

    def list(self):
        out = []
        for f in CHATS.glob("*.json"):
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
                out.append({"id": d["id"], "title": d.get("title", "Chat"), "created": d.get("created", 0)})
            except Exception:
                pass
        return sorted(out, key=lambda x: -x["created"])

    def load(self, cid=None):
        cid = cid or self.current
        try:
            return json.loads((CHATS / f"{cid}.json").read_text(encoding="utf-8"))
        except Exception:
            return {"id": cid, "title": "Chat", "created": time.time(), "turns": []}

    def save(self, d):
        with self._lock:
            tmp = CHATS / f"{d['id']}.tmp"
            tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(CHATS / f"{d['id']}.json")

    def new(self, title=None):
        cid = uuid.uuid4().hex[:10]
        d = {"id": cid, "title": title or time.strftime("Chat %d %b %H:%M"), "created": time.time(), "turns": []}
        self.save(d)
        self.switch(cid)
        return d

    def switch(self, cid):
        self.current = cid
        self.s.set("gemini_chat", cid)

    def rename(self, cid, title):
        d = self.load(cid)
        d["title"] = title.strip() or d["title"]
        self.save(d)

    def delete(self, cid):
        (CHATS / f"{cid}.json").unlink(missing_ok=True)
        (CHATS / f"{cid}.jsonl").unlink(missing_ok=True)
        if cid == self.current:
            rest = self.list()
            if rest:
                self.switch(rest[0]["id"])
            else:
                self.new()

    def add_turns(self, user_text, model_text):
        d = self.load()
        d["turns"] += [{"role": "user", "text": user_text}, {"role": "model", "text": model_text}]
        d["turns"] = d["turns"][-200:]
        if d.get("title", "").startswith("Chat ") and len(d["turns"]) == 2 and user_text:
            d["title"] = user_text[:40]
        self.save(d)


class Gemini:
    def __init__(self, settings, memory):
        self.s, self.mem = settings, memory
        self.chats = Chats(settings)
        self._no_thinking_cfg = set()  # models that refused our thinking setting
        self.last_reply, self.last_lang = "", None

    # ---------------- setup
    @property
    def key(self):
        return unprotect(self.s.get("gemini_key"))

    def set_key(self, key):
        self.s.set("gemini_key", protect(key.strip()))

    def ready(self):
        return bool(self.key)

    def list_models(self):
        """Models this key can use for chat (text + audio in), best first."""
        data = self._http("GET", f"{API}/models?pageSize=200")
        names = []
        for m in data.get("models", []):
            n = m.get("name", "").replace("models/", "")
            if "generateContent" not in m.get("supportedGenerationMethods", []):
                continue
            if not n.startswith("gemini") or any(x in n for x in ("image", "tts", "live", "embedding", "audio", "robotics",
                                                                   "computer-use", "native")):
                continue
            names.append(n)

        def score(n):
            v = re.findall(r"gemini-(\d+(?:\.\d+)?)", n)
            ver = float(v[0]) if v else 0
            return ("latest" not in n, "preview" in n or "exp" in n, "flash" not in n, "lite" not in n, -ver, n)
        out = sorted(set(names), key=score)
        full = [n for n in out if "flash" in n and "lite" not in n]
        if full:
            self.s.set("gemini_best_flash", full[0])  # stronger model for screen mode
        return out

    def model(self):
        return self.s.get("gemini_model") or "gemini-flash-lite-latest"

    # ---------------- requests
    def _http(self, method, url, body=None, timeout=30):
        if not self.key:
            raise GeminiError("No Gemini API key. Add it in Settings → Gemini.")
        req = urllib.request.Request(url, method=method, headers={"x-goog-api-key": self.key,
                                                                  "Content-Type": "application/json"},
                                     data=None if body is None else json.dumps(body).encode())
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            msg = e.read().decode(errors="replace")
            try:
                msg = json.loads(msg)["error"]["message"]
            except Exception:
                pass
            if e.code == 429:
                raise GeminiError("Gemini free limit reached for now. Wait a minute (or until tomorrow) and try again.")
            if e.code in (401, 403):
                raise GeminiError(f"Gemini key problem: {msg}")
            raise GeminiError(f"Gemini error {e.code}: {msg}")
        except urllib.error.URLError as e:
            raise GeminiError(f"No internet / can't reach Gemini ({e.reason})")

    def _thinking(self, model):
        if model in self._no_thinking_cfg:
            return None
        if re.match(r"gemini-2\.", model):
            return {"thinkingBudget": 0} if "pro" not in model else None
        if "pro" in model:
            return {"thinkingLevel": "low"}
        return {"thinkingLevel": "minimal"}

    def agent_model(self):
        return self.s.get("gemini_agent_model") or self.s.get("gemini_best_flash") or "gemini-flash-latest"

    def agent_step(self, contents, system, schema):
        return self._generate(contents, system=system, schema=schema, max_tokens=700, model=self.agent_model())

    def _generate(self, contents, system=None, schema=None, max_tokens=512, model=None):
        model = model or self.model()
        cfg = {"temperature": 0.1, "maxOutputTokens": max_tokens}
        if schema:
            cfg.update({"responseMimeType": "application/json", "responseSchema": schema})
        th = self._thinking(model)
        if th:
            cfg["thinkingConfig"] = th
        body = {"contents": contents, "generationConfig": cfg}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        url = f"{API}/models/{model}:generateContent"
        try:
            data = self._http("POST", url, body)
        except GeminiError as e:
            if th and "think" in str(e).lower():
                self._no_thinking_cfg.add(model)
                cfg.pop("thinkingConfig", None)
                data = self._http("POST", url, body)
            else:
                raise
        try:
            parts = data["candidates"][0]["content"]["parts"]
            return "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
        except Exception:
            reason = (data.get("promptFeedback") or {}).get("blockReason") or \
                (data.get("candidates") or [{}])[0].get("finishReason")
            raise GeminiError(f"Gemini gave no answer ({reason or 'empty'})")

    def _system(self):
        items = []
        for it in self.mem.items[:300]:
            al = ", ".join(it.get("aliases", [])[:5])
            items.append(f"- {it.get('name')} [{it.get('type')}]" + (f" ({al})" if al else ""))
        lang = "Bangla" if self.s.get("reply_language") == "bn" else "English"
        style = self.s.get("jarvis_style") or "tumi"
        claude_rule = ("OPEN_APP claude (the Claude desktop app)" if self.s.get("claude_opens") == "app"
                       else "NEW_TAB claude (claude.ai in the browser)")
        extra = (self.s.get("gemini_extra_rules") or "").strip()
        return RULES.format(title=self.s.get("user_title") or "Boss", claude_rule=claude_rule, lang=lang, style=style,
                            style_hint=STYLE_HINT.get(style, ""), memory="\n".join(items) or "(none)") + \
            (f"\nExtra rules from {self.s.get('user_title') or 'Boss'}:\n{extra}\n" if extra else "")

    def command(self, text=None, audio=None):
        """Send a voice clip or a typed message into the open chat. Returns (heard, [command lines], ms)."""
        chat = self.chats.load()
        contents = [{"role": t["role"], "parts": [{"text": t["text"]}]} for t in chat["turns"][-KEEP_TURNS:]]
        if audio is not None:
            b64 = base64.b64encode(wav_bytes(audio)).decode()
            parts = [{"inlineData": {"mimeType": "audio/wav", "data": b64}},
                     {"text": "(voice message — write what was said in 'heard', then the commands)"}]
        else:
            parts = [{"text": text}]
        contents.append({"role": "user", "parts": parts})
        t = time.time()
        raw = self._generate(contents, system=self._system(), schema=SCHEMA)
        ms = int((time.time() - t) * 1000)
        try:
            j = json.loads(raw)
            heard = str(j.get("heard") or "").strip() or (text or "")
            self.last_reply = str(j.get("reply") or "").strip()
            self.last_lang = "en" if str(j.get("lang", "")).lower().startswith("en") else "bn"
            cmds = [str(c).strip() for c in j.get("commands", []) if str(c).strip()]
        except Exception:
            log.warning("not JSON: %r", raw)
            heard, cmds = text or "", [ln.strip() for ln in raw.splitlines() if ln.strip()]
            self.last_reply = ""
        self.chats.add_turns(heard if audio is not None else text,
                             json.dumps({"heard": heard, "commands": cmds}, ensure_ascii=False))
        log.info("gemini %d ms heard=%r cmds=%r", ms, heard, cmds)
        return heard, cmds, ms

    def transcribe(self, audio, lang=None):
        """Dictation / yes-no answers: just the words (outside the chat)."""
        if lang == "bn":
            how = ("Write exactly what is said, in Bangla script. Write English words the way Bangla speakers write "
                   "them in Bangla script. Use Bangla punctuation (।). Output only the text.")
        elif lang == "en":
            how = "Write exactly what is said, in English, with normal punctuation. Output only the text."
        else:
            how = "Write exactly what is said (Bangla in Bangla script, English in English). Output only the text."
        b64 = base64.b64encode(wav_bytes(audio)).decode()
        contents = [{"role": "user", "parts": [{"inlineData": {"mimeType": "audio/wav", "data": b64}}, {"text": how}]}]
        out = self._generate(contents, max_tokens=400)
        out = out.strip().strip('"').strip()
        return "" if out.upper() in ("", "NONE", "(SILENCE)", "[SILENCE]") else out
