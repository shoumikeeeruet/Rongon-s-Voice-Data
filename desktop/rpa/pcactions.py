"""PC actions the phone app can trigger: power, volume, media, screenshot, clipboard, links, received files."""
import base64
import io
import logging
import os
import re
import subprocess
import webbrowser
from pathlib import Path

log = logging.getLogger("pcactions")
RECEIVED = Path.home() / "Downloads" / "Rongon's Remote"
URL = re.compile(r"^(https?://|www\.)\S+$", re.I)


def _endpoint():
    from pycaw.pycaw import AudioUtilities
    return AudioUtilities.GetSpeakers().EndpointVolume


def volume_get():
    try:
        v = _endpoint()
        return {"value": round(v.GetMasterVolumeLevelScalar() * 100), "muted": bool(v.GetMute())}
    except Exception:
        log.debug("volume get failed", exc_info=True)
        return {"value": -1, "muted": False}


def volume_set(value=None, mute=None):
    try:
        v = _endpoint()
        if value is not None:
            v.SetMasterVolumeLevelScalar(max(0, min(100, int(value))) / 100, None)
        if mute is not None:
            v.SetMute(bool(mute), None)
    except Exception:
        log.debug("volume set failed", exc_info=True)
    return volume_get()


def media(key):
    import keyboard
    keyboard.send({"playpause": "play/pause media", "next": "next track", "prev": "previous track"}.get(key, key))


def lock():
    import ctypes
    ctypes.windll.user32.LockWorkStation()


def sleep():
    # Note: if hibernation is on, Windows may hibernate instead of sleep.
    subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])


def shutdown(cancel=False):
    flags = 0x08000000  # CREATE_NO_WINDOW
    if cancel:
        subprocess.Popen(["shutdown", "/a"], creationflags=flags)
    else:
        subprocess.Popen(["shutdown", "/s", "/t", "30", "/c", "Shutdown from Rongon's Remote (30 s)"],
                         creationflags=flags)


def screenshot_jpeg(max_width=1600):
    from PIL import ImageGrab
    img = ImageGrab.grab(all_screens=True)
    if img.width > max_width:
        img = img.resize((max_width, int(img.height * max_width / img.width)))
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=80)
    return base64.b64encode(buf.getvalue()).decode()


def clipboard_get():
    try:
        import win32clipboard
        win32clipboard.OpenClipboard()
        try:
            if win32clipboard.IsClipboardFormatAvailable(win32clipboard.CF_UNICODETEXT):
                return win32clipboard.GetClipboardData(win32clipboard.CF_UNICODETEXT)
        finally:
            win32clipboard.CloseClipboard()
    except Exception:
        log.debug("clipboard get failed", exc_info=True)
    return ""


def clipboard_set(text):
    try:
        import win32clipboard
        win32clipboard.OpenClipboard()
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardData(win32clipboard.CF_UNICODETEXT, text)
        win32clipboard.CloseClipboard()
        return True
    except Exception:
        log.debug("clipboard set failed", exc_info=True)
        return False


def share_text(text, target="auto"):
    """auto: a single link opens in the browser, anything else goes to the clipboard."""
    t = text.strip()
    if target == "auto" and URL.match(t):
        webbrowser.open(t if t.lower().startswith("http") else "https://" + t)
        return "Opened link on PC"
    clipboard_set(t)
    return "Copied to PC clipboard"


def safe_name(name):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", os.path.basename(name or "file")).strip(". ") or "file"
    RECEIVED.mkdir(parents=True, exist_ok=True)
    p = RECEIVED / name
    stem, suf, k = p.stem, p.suffix, 1
    while p.exists():
        p = RECEIVED / f"{stem} ({k}){suf}"
        k += 1
    return p


def system_usage():
    try:
        import psutil
        return {"sys_cpu": round(psutil.cpu_percent(None)), "sys_ram": round(psutil.virtual_memory().percent)}
    except Exception:
        return {}
