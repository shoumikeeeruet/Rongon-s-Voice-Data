"""Screen mode: Gemini looks at the screen (picture + list of buttons/fields) and does a task step by step.

Each step: screenshot + elements of the front window (Windows UI Automation) or of the Chrome page (extension)
-> Gemini returns one action as JSON -> we do it -> repeat. Asks before risky actions, never types passwords.
"""
import base64
import ctypes
import io
import json
import logging
import re
import threading
import time

log = logging.getLogger("agent")

AGENT_RULES = """You control a Windows PC for {title} to finish ONE task. Each turn you get: the task, the steps done so far,
a screenshot ({w}x{h} pixels), the front window, and a list of clickable elements with ids.
Reply with ONE next action as JSON:
{{"say": "<very short sentence about this step, in the language of the task ({lang} if unsure), {style} style>",
  "risky": "none|send|delete|install|settings|payment",
  "action": "<one of the actions below>", ...fields}}

Actions and fields:
- click_element {{"id": "e12" or "w5"}}     best choice: click a listed element (e = app element, w = web page element)
- type_element {{"id": "...", "text": "...", "submit": true|false}}   type into a listed field (submit presses Enter)
- click {{"x": int, "y": int}} / double_click / right_click   pixel position on the screenshot (only if no element fits)
- type {{"text": "..."}}                   type at the current cursor
- key {{"keys": "enter" | "ctrl+s" | "alt+tab" | "win" | "esc" | "tab" | "down" ...}}
- scroll {{"dy": -5..5}}                   negative = down
- open_app {{"name": "word"}}              start an app
- open_url {{"url": "https://..."}}        open a website in Chrome
- focus_window {{"title": "part of a window title"}}
- run_ps {{"command": "..."}}              a PowerShell command (for system info/settings when easier than clicking)
- wait {{"seconds": 1-5}}
- done {{"say": "what was done"}}          the task is finished (check the screenshot first)
- ask_user {{"question": "..."}}           you need information from {title} (also for any password or login)
- fail {{"reason": "..."}}                 impossible

Rules:
- Mark "risky": send (sending/posting any message or email), delete (deleting/moving files, emptying bin),
  install (install/uninstall, system settings, shutdown/restart), payment (buying/paying). Otherwise "none".
- NEVER type passwords, PINs, OTP codes or card numbers: use ask_user so {title} types them.
- Prefer keyboard shortcuts and listed elements over pixel clicks. Look at the screenshot to check the last step worked.
- Do not repeat the same failing action more than twice; try another way.
- Only do what the task asks.
"""

ACTION_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "say": {"type": "STRING"}, "risky": {"type": "STRING"}, "action": {"type": "STRING"},
        "id": {"type": "STRING"}, "text": {"type": "STRING"}, "submit": {"type": "BOOLEAN"},
        "x": {"type": "INTEGER"}, "y": {"type": "INTEGER"}, "keys": {"type": "STRING"}, "dy": {"type": "INTEGER"},
        "name": {"type": "STRING"}, "url": {"type": "STRING"}, "title": {"type": "STRING"},
        "command": {"type": "STRING"}, "seconds": {"type": "NUMBER"}, "question": {"type": "STRING"},
        "reason": {"type": "STRING"},
    },
    "required": ["say", "risky", "action"],
}

CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")
RISKY_WORDS = re.compile(r"\b(send|post|publish|delete|remove|uninstall|install|buy|pay|order|checkout|purchase|"
                         r"empty recycle|format|shut ?down|restart|পাঠান|মুছুন|কিনুন)\b", re.I)
INTERACTIVE = {"ButtonControl", "EditControl", "MenuItemControl", "ListItemControl", "TabItemControl",
               "HyperlinkControl", "CheckBoxControl", "RadioButtonControl", "ComboBoxControl", "TreeItemControl",
               "DocumentControl", "SplitButtonControl", "MenuBarControl", "DataItemControl", "SliderControl"}


# ---------------- mouse / screen
def _mouse(x, y, kind="left", double=False):
    u = ctypes.windll.user32
    u.SetCursorPos(int(x), int(y))
    time.sleep(0.05)
    down, up = {"left": (0x0002, 0x0004), "right": (0x0008, 0x0010)}[kind]
    for _ in range(2 if double else 1):
        u.mouse_event(down, 0, 0, 0, 0)
        u.mouse_event(up, 0, 0, 0, 0)
        time.sleep(0.08)


def _scroll(dy):
    ctypes.windll.user32.mouse_event(0x0800, 0, 0, int(dy) * 120, 0)


def screenshot(max_w=1280):
    from PIL import ImageGrab
    img = ImageGrab.grab()  # primary screen, real pixels
    scale = 1.0
    if img.width > max_w:
        scale = img.width / max_w
        img = img.resize((max_w, int(img.height / scale)))
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=70)
    return base64.b64encode(buf.getvalue()).decode(), img.width, img.height, scale


def front_window():
    try:
        import win32gui
        import win32process
        import psutil
        h = win32gui.GetForegroundWindow()
        _, pid = win32process.GetWindowThreadProcessId(h)
        return win32gui.GetWindowText(h), psutil.Process(pid).name()
    except Exception:
        return "", ""


def window_titles():
    try:
        import win32gui
        out = []

        def cb(h, _):
            t = win32gui.GetWindowText(h)
            if t and win32gui.IsWindowVisible(h) and not win32gui.GetParent(h):
                out.append(t)
        win32gui.EnumWindows(cb, None)
        return out[:25]
    except Exception:
        return []


def focus_window(part):
    import win32gui
    import win32con
    found = []

    def cb(h, _):
        t = win32gui.GetWindowText(h)
        if t and part.lower() in t.lower() and win32gui.IsWindowVisible(h):
            found.append(h)
    win32gui.EnumWindows(cb, None)
    if not found:
        return False
    h = found[0]
    win32gui.ShowWindow(h, win32con.SW_RESTORE)
    try:
        import keyboard
        keyboard.send("alt")  # lets SetForegroundWindow work
        win32gui.SetForegroundWindow(h)
    except Exception:
        pass
    return True


class UIElements:
    """Clickable things in the front window, through Windows UI Automation."""

    def __init__(self):
        self.items = {}

    def collect(self, limit=150, max_secs=1.5):
        self.items = {}
        lines = []
        try:
            import uiautomation as auto
            with auto.UIAutomationInitializerInThread():
                return self._walk(auto, limit, max_secs, lines)
        except Exception:
            log.debug("UIA failed", exc_info=True)
        return "\n".join(lines)

    def _walk(self, auto, limit, max_secs, lines):
        try:
            auto.SetGlobalSearchTimeout(1)
            root = auto.GetForegroundControl()
            if root is None:
                return ""
            top = root.GetTopLevelControl() or root
            t0 = time.time()
            n = 0
            for c, depth in auto.WalkControl(top, includeTop=False, maxDepth=14):
                if time.time() - t0 > max_secs or n >= limit:
                    break
                try:
                    if c.ControlTypeName not in INTERACTIVE or not c.IsEnabled or c.IsOffscreen:
                        continue
                    r = c.BoundingRectangle
                    if r.width() < 3 or r.height() < 3:
                        continue
                    name = (c.Name or c.AutomationId or "").strip().replace("\n", " ")[:70]
                    n += 1
                    eid = f"e{n}"
                    pw = False
                    try:
                        pw = bool(c.GetPropertyValue(30019))  # IsPassword
                    except Exception:
                        pass
                    self.items[eid] = (c, ((r.left + r.right) // 2, (r.top + r.bottom) // 2), pw)
                    kind = c.ControlTypeName.replace("Control", "")
                    lines.append(f"{eid} {kind} \"{name}\"" + (" (password box)" if pw else ""))
                except Exception:
                    continue
        except Exception:
            log.debug("UIA failed", exc_info=True)
        return "\n".join(lines)


class ScreenAgent:
    def __init__(self, gemini, executor, browser, settings, say, confirm, chat, state):
        self.gem, self.ex, self.browser, self.s = gemini, executor, browser, settings
        self.say, self.confirm, self.chat, self.state = say, confirm, chat, state
        self.stop_flag = threading.Event()
        self.running = False

    def stop(self):
        self.stop_flag.set()

    def _system(self, w, h):
        lang = "Bangla" if self.s.get("reply_language") == "bn" else "English"
        return AGENT_RULES.format(title=self.s.get("user_title") or "Boss", w=w, h=h, lang=lang,
                                  style=self.s.get("jarvis_style") or "tumi")

    def run(self, task):
        if self.running:
            self.say("Ekta kaj cholche, ektu opekkha koro." if self.s.get("reply_language") == "bn" else "Busy with a task.")
            return
        self.running = True
        self.stop_flag.clear()
        limit = int(self.s.get("agent_step_limit") or 15)
        history, step, fails = [], 0, 0
        self.chat.add("action", f"🖥 Screen mode: {task}")
        try:
            while not self.stop_flag.is_set():
                if step and step % limit == 0:
                    if not self.confirm(f"{step} steps done. Continue the task"):
                        self.chat.add("action", "Stopped (step limit)")
                        break
                step += 1
                self.state.emit(f"🖥 Screen mode — step {step}")
                img, w, h, scale = screenshot()
                title, proc = front_window()
                ui = UIElements()
                web = ""
                if proc.lower() == "chrome.exe" and self.browser.connected:
                    try:
                        page = self.browser.call("page_elements", timeout=8)
                        web = f"Chrome page: {page.get('title')} — {page.get('url')}\n" + "\n".join(
                            f"{e['id']} {e.get('role') or e['tag']}{'[' + e['type'] + ']' if e.get('type') else ''} "
                            f"\"{e.get('text', '')}\"" for e in page.get("elements", []))
                    except Exception as e:
                        log.debug("page elements failed: %s", e)
                elems = ui.collect()
                done_txt = "\n".join(f"{i + 1}. {d}" for i, d in enumerate(history[-10:])) or "(none yet)"
                prompt = (f"TASK: {task}\n\nSteps so far:\n{done_txt}\n\nFront window: {title} ({proc})\n"
                          f"Open windows: {'; '.join(window_titles())}\n\n"
                          + (f"Web page elements:\n{web}\n\n" if web else "")
                          + f"App elements:\n{elems or '(none found)'}\n\nWhat is the next action?")
                contents = [{"role": "user", "parts": [{"inlineData": {"mimeType": "image/jpeg", "data": img}},
                                                       {"text": prompt}]}]
                raw = self.gem.agent_step(contents, self._system(w, h), ACTION_SCHEMA)
                try:
                    a = json.loads(raw)
                except Exception:
                    log.warning("agent bad JSON: %r", raw)
                    fails += 1
                    if fails > 2:
                        break
                    continue
                act = a.get("action", "")
                desc = self._describe(a)
                log.info("step %d: %s", step, desc)
                if a.get("say"):
                    self.say(a["say"], wait=False)
                self.chat.add("action", f"Step {step}: {desc}")
                if act == "done":
                    break
                if act in ("ask_user", "fail"):
                    msg = a.get("question") or a.get("reason") or ""
                    self.say(msg)
                    break
                # safety checks
                text = a.get("text") or ""
                if CARD.search(text.replace(" ", "")) and len(re.sub(r"\D", "", text)) >= 13:
                    self.say("Card number ami type korbo na, apni nije type korun." if self.s.get("reply_language") == "bn"
                             else "I won't type card numbers. Please type it yourself.")
                    break
                target_name = self._target_name(a, ui, web)
                if act == "type_element" and a.get("id", "").startswith("e") and ui.items.get(a["id"], (0, 0, False))[2]:
                    self.say("Password apni nije din." if self.s.get("reply_language") == "bn" else "Please type the password yourself.")
                    break
                risky = (a.get("risky") or "none").lower()
                if risky == "none" and act in ("click_element", "click", "key") and RISKY_WORDS.search(target_name or ""):
                    risky = "action"
                if act == "run_ps":
                    risky = risky if risky != "none" else "ps"
                if risky != "none" and act not in ("wait", "done"):
                    if act == "run_ps":
                        from .powershell import is_safe
                        need = not is_safe(a.get("command", ""))
                    else:
                        need = True
                    if act == "run_ps":
                        question = f"Run PowerShell: {a.get('command', '')}"
                    else:
                        question = (a.get("say") or desc) + (f" — '{target_name[:60]}'" if target_name else "")
                    if need and not self.confirm(question):
                        self.chat.add("action", "Cancelled by you")
                        break
                result = self._do(a, ui, scale)
                history.append(f"{desc} -> {result}")
                time.sleep(0.8)
        except Exception as e:
            log.exception("screen mode failed")
            self.chat.add("action", f"Screen mode error: {e}")
            self.say(str(e)[:120])
        finally:
            self.running = False
            self.state.emit("Ready")

    def _target_name(self, a, ui, web):
        i = a.get("id", "")
        if i.startswith("e") and i in ui.items:
            try:
                return ui.items[i][0].Name or ""
            except Exception:
                return ""
        if i.startswith("w") and web:
            m = re.search(rf"^{re.escape(i)} .*$", web, re.M)
            return m.group(0) if m else ""
        return a.get("keys", "")

    @staticmethod
    def _describe(a):
        act = a.get("action")
        bits = {k: a[k] for k in ("id", "text", "x", "y", "keys", "dy", "name", "url", "title", "command", "question",
                                  "reason") if a.get(k) not in (None, "")}
        return f"{act} {json.dumps(bits, ensure_ascii=False)}" if bits else str(act)

    def _do(self, a, ui, scale):
        import keyboard
        act = a.get("action")
        try:
            if act in ("click_element", "type_element"):
                i = a.get("id", "")
                if i.startswith("w"):
                    if act == "click_element":
                        return self.browser.call("page_click", id=i)
                    return self.browser.call("page_type", id=i, text=a.get("text", ""), submit=bool(a.get("submit")))
                item = ui.items.get(i)
                if not item:
                    return "element not found"
                ctl, (x, y), _ = item
                if act == "click_element":
                    try:
                        ctl.Click(simulateMove=False, waitTime=0.2)
                    except Exception:
                        _mouse(x, y)
                    return "clicked"
                _mouse(x, y)
                time.sleep(0.2)
                keyboard.send("ctrl+a")
                keyboard.write(a.get("text", ""), delay=0.004)
                if a.get("submit"):
                    keyboard.send("enter")
                return "typed"
            if act in ("click", "double_click", "right_click"):
                x, y = a.get("x", 0) * scale, a.get("y", 0) * scale
                _mouse(x, y, "right" if act == "right_click" else "left", double=act == "double_click")
                return "clicked"
            if act == "type":
                keyboard.write(a.get("text", ""), delay=0.004)
                return "typed"
            if act == "key":
                keyboard.send(a.get("keys", "enter"))
                return "pressed"
            if act == "scroll":
                _scroll(a.get("dy", -3))
                return "scrolled"
            if act == "open_app":
                self.ex.do_open_app(a.get("name", ""))
                time.sleep(2.5)
                return "opened"
            if act == "open_url":
                self.ex.do_open_url(a.get("url", ""))
                time.sleep(2.5)
                return "opened"
            if act == "focus_window":
                return "focused" if focus_window(a.get("title", "")) else "window not found"
            if act == "run_ps":
                from .powershell import run
                ok, out = run(a.get("command", ""))
                return ("ok: " if ok else "failed: ") + out[:600]
            if act == "wait":
                time.sleep(min(5, float(a.get("seconds") or 1)))
                return "waited"
        except Exception as e:
            return f"error: {e}"
        return "unknown action"
