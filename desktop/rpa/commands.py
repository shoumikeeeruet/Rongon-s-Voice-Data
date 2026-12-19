"""Parses Jarvis's command lines and carries them out on Windows."""
import difflib
import logging
import os
import shlex
import shutil
import subprocess
import time
import urllib.parse
import webbrowser
from datetime import datetime
from pathlib import Path

from .memory import norm

log = logging.getLogger("commands")

KNOWN = {"OPEN_APP", "NEW_TAB", "CLOSE_TAB", "SEARCH", "ASK_AI", "WHATSAPP_SEND", "OPEN_MEMORY", "TYPE_MEMORY",
         "OPEN_FOLDER", "COPY_FILE", "MOVE_FILE", "MEDIA", "VOLUME", "DICTATE", "SCREENSHOT", "TYPE_TEXT", "SAY", "NONE",
         "OPEN_URL", "PLAY_SONG", "SCREEN_TASK", "WEB_TASK", "RUN_PS"}

SITES = {
    "youtube": "https://www.youtube.com", "facebook": "https://www.facebook.com", "gmail": "https://mail.google.com",
    "deepseek": "https://chat.deepseek.com", "gemini": "https://gemini.google.com/app", "chatgpt": "https://chatgpt.com",
    "claude": "https://claude.ai/new", "github": "https://github.com", "drive": "https://drive.google.com",
    "kaggle": "https://www.kaggle.com", "google": "https://www.google.com", "linkedin": "https://www.linkedin.com",
}
# Start-menu names to look for, then a fallback command / protocol
APPS = {
    "chrome": (["Google Chrome"], "chrome"), "whatsapp": (["WhatsApp"], "whatsapp:"),
    "claude": (["Claude"], None), "word": (["Word"], "winword"), "excel": (["Excel"], "excel"),
    "powerpoint": (["PowerPoint"], "powerpnt"), "vscode": (["Visual Studio Code"], "code"),
    "explorer": ([], "explorer"), "calculator": ([], "calc"), "notepad": ([], "notepad"),
    "matlab": (["MATLAB"], "matlab"), "telegram": (["Telegram"], "tg://"), "settings": ([], "ms-settings:"),
    "spotify": (["Spotify"], "spotify:"),
}
KNOWN_FOLDERS = {"downloads": "Downloads", "desktop": "Desktop", "documents": "Documents", "pictures": "Pictures",
                 "music": "Music", "videos": "Videos"}


def parse(text):
    """'OPEN_APP chrome\\nSEARCH youtube "x"' -> [("OPEN_APP", ["chrome"]), ("SEARCH", ["youtube", "x"])]"""
    cmds = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            parts = shlex.split(line)
        except ValueError:
            parts = line.replace('"', "").split()
        if parts and parts[0] in KNOWN:
            cmds.append((parts[0], parts[1:]))
        else:
            log.warning("unknown command line: %r", line)
    return cmds


def _start(target):
    if os.name == "nt":
        os.startfile(target)  # noqa
    else:
        subprocess.Popen(["xdg-open", target])


def _start_menu_dirs():
    dirs = []
    for env in ("APPDATA", "PROGRAMDATA"):
        base = os.environ.get(env)
        if base:
            dirs.append(Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
    return dirs


def find_shortcut(names):
    want = [n.lower() for n in names]
    best = None
    for d in _start_menu_dirs():
        if not d.exists():
            continue
        for lnk in d.rglob("*.lnk"):
            stem = lnk.stem.lower()
            if "uninstall" in stem:
                continue
            for w in want:
                if stem == w:
                    return lnk
                if stem.startswith(w) and best is None:
                    best = lnk
    return best


class Executor:
    def __init__(self, settings, memory, say, confirm, notify, start_dictation, stop_dictation):
        self.s, self.mem, self.say, self.confirm, self.notify = settings, memory, say, confirm, notify
        self.start_dictation, self.stop_dictation = start_dictation, stop_dictation
        self.browser = None   # BrowserBridge (Chrome extension)
        self.agent = None     # ScreenAgent
        self.results = []     # outputs to send back to Gemini (RUN_PS)

    def _ext(self, method, timeout=30, **params):
        """Call the Chrome extension; returns None if it isn't connected or fails."""
        if self.browser is None or not self.browser.connected:
            return None
        try:
            return self.browser.call(method, timeout=timeout, **params)
        except Exception as e:
            log.warning("extension %s failed: %s", method, e)
            return None

    # ------------------------------------------------------------ run
    def run(self, cmd, args):
        fn = getattr(self, "do_" + cmd.lower(), None)
        if fn is None:
            return False
        try:
            log.info("run %s %s", cmd, args)
            fn(*args)
            return True
        except TypeError:
            log.exception("bad arguments for %s: %s", cmd, args)
        except Exception as e:
            log.exception("%s failed", cmd)
            self.notify(f"{cmd} failed: {e}")
        return False

    # ------------------------------------------------------------ apps and web
    def do_open_app(self, app):
        if app == "claude" and self.s.get("claude_opens") == "browser":
            return webbrowser.open_new_tab(SITES["claude"])
        names, fallback = APPS.get(app, ([app], app))
        lnk = find_shortcut(names or [app])
        if lnk:
            _start(str(lnk))
        elif fallback:
            subprocess.Popen(["cmd", "/c", "start", "", fallback], creationflags=0x08000000)
        else:
            self.notify(f"App not found: {app}")

    def do_new_tab(self, site=None):
        if site == "claude" and self.s.get("claude_opens") == "app":
            return self.do_open_app("claude")
        url = SITES.get(site, site if site and site.startswith("http") else "https://www.google.com") if site \
            else "https://www.google.com"
        if self._ext("open_tab", url=url, active=False) is None:  # background tab: you stay where you are
            webbrowser.open_new_tab(url)

    def do_open_url(self, url):
        if not url.startswith(("http://", "https://")):
            url = "https://" + url
        if self._ext("open_tab", url=url, active=True) is None:
            webbrowser.open_new_tab(url)

    def do_close_tab(self):
        if self._ext("close_tab") is None:
            import keyboard
            keyboard.send("ctrl+w")

    def do_play_song(self, *query):
        q = " ".join(query).strip()
        r = self._ext("youtube_play", timeout=40, query=q)
        if r and r.get("played"):
            self.notify(f"Playing: {r.get('title') or q}")
            return
        if self.agent is not None:  # no extension: let screen mode click the first video
            webbrowser.open_new_tab(f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(q)}")
            time.sleep(4)
            self.agent.run(f"On the open YouTube results page, click the first real video (not an ad or Short) for '{q}' so it plays.")
        else:
            webbrowser.open_new_tab(f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(q)}")

    def do_screen_task(self, *task):
        if self.agent is None:
            return self.notify("Screen mode not available")
        self.agent.run(" ".join(task))

    def do_web_task(self, task, url=None, *rest):
        """Websites only: Jervis works in its own background Chrome window (your mouse stays free)."""
        if self.agent is None:
            return self.notify("Jervis not available")
        bg = bool(self.s.get("jervis_background"))
        self.agent.run(task, web=bg, start_url=url if url and url.startswith("http") else None)

    def do_run_ps(self, *command):
        from . import powershell
        cmd = " ".join(command)
        if not powershell.is_safe(cmd) and not self.confirm(f"Run this PowerShell command: {cmd}"):
            self.results.append(f"RUN_PS cancelled by user: {cmd}")
            return
        ok, out = powershell.run(cmd)
        self.results.append(f"RUN_PS {cmd}\n{out}")

    def do_search(self, engine, query):
        q = urllib.parse.quote_plus(query)
        url = (f"https://www.youtube.com/results?search_query={q}" if engine == "youtube"
               else f"https://www.google.com/search?q={q}")
        webbrowser.open_new_tab(url)

    def do_ask_ai(self, ai, question):
        r = self._ext("ask_ai", timeout=45, site=ai, text=question)
        if r is not None:
            if not r.get("sent"):
                self.notify(f"{ai}: {r.get('reason') or 'could not send'}")
            return
        q = urllib.parse.quote(question)
        if ai == "chatgpt":
            return webbrowser.open_new_tab(f"https://chatgpt.com/?q={q}")
        if ai == "claude":
            return webbrowser.open_new_tab(f"https://claude.ai/new?q={q}")
        # Gemini / DeepSeek: open the site and put the question on the clipboard
        self._clipboard(question)
        webbrowser.open_new_tab(SITES.get(ai, "https://www.google.com"))
        self.notify(f"Question copied. Press Ctrl+V in {ai}.")

    def do_whatsapp_send(self, contact, message):
        item, _ = self.mem.find(contact, types=("contact",))
        if not item:
            self.notify(f"No WhatsApp number saved for '{contact}'. Add it in Memory.")
            return
        if not self.confirm(f"{contact} ke WhatsApp: \"{message}\""):
            return
        phone = "".join(ch for ch in str(item["value"]) if ch.isdigit())
        _start(f"whatsapp://send?phone={phone}&text={urllib.parse.quote(message)}")
        time.sleep(4)
        import keyboard
        keyboard.send("enter")

    # ------------------------------------------------------------ memory and files
    def do_open_memory(self, name):
        item, _ = self.mem.find(name, types=("link", "folder", "file"))
        if not item:
            return self.notify(f"Not in Memory: {name}")
        v = item["value"]
        webbrowser.open_new_tab(v) if item["type"] == "link" else _start(v)

    def do_type_memory(self, name):
        item, _ = self.mem.find(name, types=("text", "contact", "link"))
        if not item:
            return self.notify(f"Not in Memory: {name}")
        import keyboard
        keyboard.write(str(item["value"]), delay=0.005)

    def folder_path(self, name):
        key = norm(name)
        for k, sub in KNOWN_FOLDERS.items():
            if key == k or key.rstrip("s") == k.rstrip("s"):
                return Path.home() / sub
        item, _ = self.mem.find(name, types=("folder",))
        return Path(item["value"]) if item else None

    def do_open_folder(self, name):
        p = self.folder_path(name)
        if p and p.exists():
            _start(str(p))
        else:
            self.notify(f"Folder not found: {name}")

    def _find_file(self, folder, name):
        files = [f for f in folder.iterdir() if f.is_file()]
        if not files:
            return None
        target = norm(name)
        scored = sorted(((difflib.SequenceMatcher(None, norm(f.stem), target).ratio()
                          + (0.3 if target in norm(f.stem) else 0), f) for f in files), reverse=True)
        return scored[0][1] if scored[0][0] >= 0.5 else None

    def _copy_or_move(self, move, name, src, dst):
        sp, dp = self.folder_path(src), self.folder_path(dst)
        if not sp or not sp.exists() or not dp or not dp.exists():
            return self.notify(f"Folder not found: {src if not sp or not sp.exists() else dst}")
        f = self._find_file(sp, name)
        if not f:
            return self.notify(f"File '{name}' not found in {sp}")
        target = dp / f.name
        verb = "Move" if move else "Copy"
        if (move or target.exists()) and not self.confirm(
                f"{verb} '{f.name}' to {dp.name}" + (" (replace existing file)" if target.exists() else "")):
            return
        shutil.move(str(f), str(target)) if move else shutil.copy2(f, target)
        self.notify(f"{verb} done: {f.name} -> {dp}")

    def do_copy_file(self, name, src, dst):
        self._copy_or_move(False, name, src, dst)

    def do_move_file(self, name, src, dst):
        self._copy_or_move(True, name, src, dst)

    # ------------------------------------------------------------ media, volume, misc
    def do_media(self, action):
        r = self._ext("media", action=action)
        if r not in (None, "no_tab", "no_video"):
            return
        import keyboard
        keyboard.send({"play": "play/pause media", "pause": "play/pause media", "next": "next track",
                       "previous": "previous track"}.get(action, "play/pause media"))

    def do_volume(self, value):
        try:
            from pycaw.pycaw import AudioUtilities
            vol = AudioUtilities.GetSpeakers().EndpointVolume
            if value == "mute":
                vol.SetMute(not vol.GetMute(), None)
            elif value in ("up", "down"):
                cur = vol.GetMasterVolumeLevelScalar()
                vol.SetMasterVolumeLevelScalar(min(1.0, max(0.0, cur + (0.1 if value == "up" else -0.1))), None)
            else:
                vol.SetMasterVolumeLevelScalar(max(0, min(100, int(value))) / 100, None)
        except Exception:
            import keyboard
            key = {"up": "volume up", "down": "volume down", "mute": "volume mute"}.get(value)
            if key:
                for _ in range(1 if key == "volume mute" else 5):
                    keyboard.send(key)

    def do_dictate(self, mode):
        self.stop_dictation() if mode == "stop" else self.start_dictation(mode)

    def do_screenshot(self):
        from PIL import ImageGrab
        folder = Path.home() / "Pictures" / "Screenshots"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"Jarvis {datetime.now():%Y-%m-%d %H-%M-%S}.png"
        ImageGrab.grab(all_screens=True).save(path)
        self.notify(f"Screenshot saved: {path.name}")

    def do_type_text(self, *text):
        import keyboard
        time.sleep(0.3)
        keyboard.write(" ".join(text), delay=0.003)

    def do_say(self, *text):
        self.say(" ".join(text))

    def do_none(self):
        pass

    @staticmethod
    def _clipboard(text):
        try:
            import win32clipboard
            win32clipboard.OpenClipboard()
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardData(win32clipboard.CF_UNICODETEXT, text)
            win32clipboard.CloseClipboard()
        except Exception:
            log.debug("clipboard failed", exc_info=True)
