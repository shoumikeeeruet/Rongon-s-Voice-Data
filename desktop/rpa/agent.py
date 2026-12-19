"""Jervis: the screen agent (ideas from Mikuda, MIT, github.com/ferdousmikdad/Mikuda).

Each step: a picture + the list of buttons/fields -> Gemini returns ONE action (JSON) -> safety checks -> do it -> repeat.
- Desktop mode: works in your apps with the real mouse/keyboard. If YOU touch the mouse or keyboard, Jervis pauses.
  Esc twice stops it. Risky steps wait for a real click on Yes.
- Background mode (websites only): works in its own Chrome window through Chrome's debugger, so your mouse,
  keyboard and other tabs stay free.
Positions are fractions of the picture (0..1), so clicks land right whatever the screen size.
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

RULES = """You are Jervis, the screen agent of {title}'s PC assistant. Finish ONE task, one action per turn.
Each turn you get: the task, the steps done so far (with results), a picture of the {where}, and a list of
clickable elements with ids. Reply with ONE next action as JSON:
{{"say": "<very short sentence about this step, in the language of the task ({lang} if unsure), {style} style>",
  "risky": "none|send|delete|install|settings|payment",
  "action": "<one of the actions below>", ...fields}}

Actions and fields:
- click_element {{"id": "e12" or "w5"}}        BEST: click a listed element (e = app element, w = web element)
- type_element {{"id": "...", "text": "...", "submit": true|false}}   type into a listed field (submit presses Enter)
- click {{"x": 0.0-1.0, "y": 0.0-1.0}}          position as a FRACTION of the picture from the top-left (0.5,0.5 = middle)
- double_click / right_click {{"x": .., "y": ..}}{desktop_only}
- type {{"text": "..."}}                        type at the cursor
- key {{"keys": "enter" | "ctrl+s" | "tab" | "esc" | "down" ...}}
- scroll {{"dy": -5..5}}                        negative = down
- open_url {{"url": "https://..."}}
- back {{}}                                     browser back
- wait {{"seconds": 1-5}}
- done {{"say": "what was done"}}               finished: check the picture first
- ask_user {{"question": "..."}}                you need information from {title} (also any password or login)
- fail {{"reason": "..."}}
{desktop_actions}
Rules:
- "risky": send = sending/posting any message or email; delete = deleting/moving files, emptying bin;
  install = install/uninstall, system settings, shutdown/restart; payment = buying/paying. Otherwise "none".
- NEVER type passwords, PINs, OTP codes or card numbers: use ask_user.
- Prefer listed elements and keyboard shortcuts over clicking positions. Check in the picture that the last step worked.
- Do not repeat a failing action more than twice; try another way. Only do what the task asks.
"""
DESKTOP_ACTIONS = """- open_app {{"name": "word"}}                  start an app
- focus_window {{"title": "part of a window title"}}
- run_ps {{"command": "..."}}                  PowerShell, for system info/settings when easier than clicking
"""

ACTION_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "say": {"type": "STRING"}, "risky": {"type": "STRING"}, "action": {"type": "STRING"},
        "id": {"type": "STRING"}, "text": {"type": "STRING"}, "submit": {"type": "BOOLEAN"},
        "x": {"type": "NUMBER"}, "y": {"type": "NUMBER"}, "keys": {"type": "STRING"}, "dy": {"type": "INTEGER"},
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




class _LastInput(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]


def last_input_tick():
    try:
        li = _LastInput(ctypes.sizeof(_LastInput), 0)
        ctypes.windll.user32.GetLastInputInfo(ctypes.byref(li))
        return li.dwTime
    except Exception:
        return 0


def cursor_pos():
    try:
        class P(ctypes.Structure):
            _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
        p = P()
        ctypes.windll.user32.GetCursorPos(ctypes.byref(p))
        return p.x, p.y
    except Exception:
        return 0, 0


class ScreenAgent:
    """Jervis."""

    def __init__(self, gemini, executor, browser, settings, say, confirm, chat, state, status=None):
        self.gem, self.ex, self.browser, self.s = gemini, executor, browser, settings
        self.say, self.confirm, self.chat, self.state = say, confirm, chat, state
        self.status = status or (lambda *a, **k: None)
        self.stop_flag = threading.Event()
        self.running = False
        self._acting = False
        self._esc_times = []
        self._mark = (0, (0, 0))

    # ---------------- control
    def stop(self):
        self.stop_flag.set()

    def _bn(self):
        return (self.gem.last_lang or self.s.get("reply_language")) == "bn"

    def _on_esc(self):
        if self._acting or not self.running:
            return
        now = time.time()
        self._esc_times = [t for t in self._esc_times if now - t < 0.8] + [now]
        if len(self._esc_times) >= 2:
            self.chat.add("action", "⏹ Esc twice: Jervis stopped")
            self.stop()

    def _set_mark(self):
        time.sleep(0.25)
        self._mark = (last_input_tick(), cursor_pos())

    def _user_touched(self):
        tick, pos = self._mark
        now_tick, now_pos = last_input_tick(), cursor_pos()
        moved = abs(now_pos[0] - pos[0]) + abs(now_pos[1] - pos[1]) > 6
        return moved or (tick and now_tick != tick)

    # ---------------- main loop
    def run(self, task, web=False, start_url=None):
        if self.running:
            self.say("একটা কাজ চলছে, একটু অপেক্ষা করো।" if self._bn() else "Jervis is busy with a task.")
            return
        if web and not (self.browser and self.browser.connected):
            web = False  # no extension: do it on the screen instead
        self.running = True
        self.stop_flag.clear()
        limit = int(self.s.get("agent_step_limit") or 15)
        history, step, fails = [], 0, 0
        hook = None
        self.chat.add("action", f"🤖 Jervis{' (background Chrome)' if web else ''}: {task}")
        try:
            import keyboard
            hook = keyboard.on_press_key("esc", lambda e: self._on_esc())
        except Exception:
            pass
        try:
            if web:
                self.browser.call("bg_open", timeout=40, url=start_url or "https://www.google.com")
            self._set_mark()
            while not self.stop_flag.is_set():
                if step and step % limit == 0:
                    if not self.confirm(f"Jervis: {step} steps done. Continue?", click_only=True):
                        self.chat.add("action", "Jervis stopped (step limit)")
                        break
                    self._set_mark()
                step += 1
                self.state.emit(f"🤖 Jervis — step {step}")
                ctx = self._see(web)
                if ctx is None:
                    fails += 1
                    if fails > 2:
                        break
                    continue
                img, prompt_ctx, ui, web_txt = ctx
                done_txt = "\n".join(f"{i + 1}. {d}" for i, d in enumerate(history[-10:])) or "(none yet)"
                prompt = f"TASK: {task}\n\nSteps so far:\n{done_txt}\n\n{prompt_ctx}\n\nWhat is the next action?"
                contents = [{"role": "user", "parts": [{"inlineData": {"mimeType": "image/jpeg", "data": img}},
                                                       {"text": prompt}]}]
                raw = self.gem.agent_step(contents, self._system(web), ACTION_SCHEMA)
                if self.stop_flag.is_set():
                    break
                if not web and self._user_touched():  # you moved the mouse / typed while Jervis was thinking
                    self.chat.add("action", "⏸ Jervis paused: you used the mouse or keyboard")
                    self.status("s_paused", final=False)
                    if not self.confirm("Jervis paused because you used the mouse/keyboard. Continue the task?",
                                        click_only=True):
                        break
                    self._set_mark()
                    continue
                try:
                    a = json.loads(raw)
                except Exception:
                    fails += 1
                    if fails > 2:
                        break
                    continue
                act = a.get("action", "")
                desc = self._describe(a)
                log.info("step %d: %s", step, desc)
                if a.get("say"):
                    self.say(a["say"])
                self.chat.add("action", f"Step {step}: {desc}")
                if act == "done":
                    break
                if act in ("ask_user", "fail"):
                    self.say(a.get("question") or a.get("reason") or "")
                    break
                if not self._safe(a, act, desc, ui, web_txt, web):
                    break
                self._acting = True
                try:
                    result = self._do_web(a) if web else self._do(a, ui)
                finally:
                    self._acting = False
                history.append(f"{desc} -> {result}")
                time.sleep(0.6)
                if not web:
                    self._set_mark()
        except Exception as e:
            log.exception("Jervis failed")
            self.chat.add("action", f"Jervis error: {e}")
            self.say(str(e)[:120])
        finally:
            if hook is not None:
                try:
                    import keyboard
                    keyboard.unhook(hook)
                except Exception:
                    pass
            if web:
                try:
                    self.browser.call("bg_end", timeout=5, close=False)
                except Exception:
                    pass
            stopped = self.stop_flag.is_set()
            self.running = False
            if stopped:
                self.status("s_stopped", final=True)
            self.state.emit("Ready")

    # ---------------- seeing
    def _system(self, web):
        lang = "Bangla" if self._bn() else "English"
        return RULES.format(title=self.s.get("user_title") or "Boss", lang=lang, style=self.s.get("jarvis_style") or "tumi",
                            where="web page (Jervis's own Chrome window)" if web else "screen",
                            desktop_only="" if web else "", desktop_actions="" if web else DESKTOP_ACTIONS.replace("{{", "{").replace("}}", "}"))

    def _see(self, web):
        if web:
            try:
                r = self.browser.call("bg_see", timeout=25)
            except Exception as e:
                log.warning("bg_see failed: %s", e)
                return None
            els = "\n".join(f"{e['id']} {e.get('role') or e['tag']}{'[' + e['type'] + ']' if e.get('type') else ''} "
                            f"\"{e.get('text', '')}\"" for e in r.get("elements", []))
            ctx = f"Page: {r.get('title')} — {r.get('url')}\nWeb elements:\n{els or '(none)'}"
            return r["image"], ctx, UIElements(), els
        img, w, h, scale = screenshot()
        self._scale = (w * scale, h * scale)  # real screen size
        title, proc = front_window()
        ui = UIElements()
        web_txt = ""
        if proc.lower() == "chrome.exe" and self.browser and self.browser.connected:
            try:
                page = self.browser.call("page_elements", timeout=8)
                web_txt = f"Chrome page: {page.get('title')} — {page.get('url')}\n" + "\n".join(
                    f"{e['id']} {e.get('role') or e['tag']}{'[' + e['type'] + ']' if e.get('type') else ''} "
                    f"\"{e.get('text', '')}\"" for e in page.get("elements", []))
            except Exception:
                pass
        elems = ui.collect()
        ctx = (f"Front window: {title} ({proc})\nOpen windows: {'; '.join(window_titles())}\n\n"
               + (f"Web page elements:\n{web_txt}\n\n" if web_txt else "")
               + f"App elements:\n{elems or '(none found)'}")
        return img, ctx, ui, web_txt

    # ---------------- safety
    def _safe(self, a, act, desc, ui, web_txt, web):
        text = a.get("text") or ""
        if len(re.sub(r"\D", "", text)) >= 13 and CARD.search(text.replace(" ", "")):
            self.say("কার্ড নম্বর আমি টাইপ করব না, তুমি নিজে দাও।" if self._bn() else "I won't type card numbers.")
            return False
        i = a.get("id", "")
        if act == "type_element" and i.startswith("e") and ui.items.get(i, (0, 0, False))[2]:
            self.say("পাসওয়ার্ড তুমি নিজে দাও।" if self._bn() else "Please type the password yourself.")
            return False
        if act == "type_element" and i.startswith("w") and re.search(rf"^{re.escape(i)} \S*\[password\]", web_txt, re.M):
            self.say("পাসওয়ার্ড তুমি নিজে দাও।" if self._bn() else "Please type the password yourself.")
            return False
        target = self._target_name(a, ui, web_txt)
        risky = (a.get("risky") or "none").lower()
        if risky == "none" and act in ("click_element", "click", "key", "type_element") and \
                (RISKY_WORDS.search(target or "") or (act == "type_element" and a.get("submit") and
                                                      RISKY_WORDS.search(target or ""))):
            risky = "action"
        if act == "run_ps":
            from .powershell import is_safe
            if is_safe(a.get("command", "")):
                return True
            return self.confirm(f"Jervis wants to run PowerShell: {a.get('command', '')}", click_only=True)
        if risky != "none" and act not in ("wait", "done", "scroll"):
            q = (a.get("say") or desc) + (f" — '{target[:60]}'" if target else "")
            if not self.confirm(f"Jervis: {q}", click_only=True):
                self.chat.add("action", "Cancelled by you")
                return False
            self._set_mark()
        return True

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

    # ---------------- doing
    def _xy(self, a):
        x, y = float(a.get("x", 0.5)), float(a.get("y", 0.5))
        W, H = getattr(self, "_scale", (1920, 1080))
        if x > 1.5 or y > 1.5:  # old style pixels of the 1280-wide picture
            return x * W / 1280, y * W / 1280
        return x * W, y * H

    def _do_web(self, a):
        act = a.get("action")
        c = self.browser.call
        try:
            if act == "click_element":
                return c("bg_click", id=a.get("id"))
            if act == "type_element":
                return c("bg_type", id=a.get("id"), text=a.get("text", ""), submit=bool(a.get("submit")))
            if act in ("click", "double_click", "right_click"):
                return c("bg_click", x=float(a.get("x", 0.5)), y=float(a.get("y", 0.5)))
            if act == "type":
                return c("bg_type", text=a.get("text", ""))
            if act == "key":
                return c("bg_key", keys=a.get("keys", "enter"))
            if act == "scroll":
                return c("bg_scroll", dy=int(a.get("dy", -3)))
            if act == "open_url":
                return c("bg_open", timeout=40, url=a.get("url", ""))
            if act == "back":
                return c("bg_back")
            if act == "wait":
                time.sleep(min(5, float(a.get("seconds") or 1)))
                return "waited"
        except Exception as e:
            return f"error: {e}"
        return "unknown action"

    def _do(self, a, ui):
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
                x, y = self._xy(a)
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
            if act == "back":
                keyboard.send("alt+left")
                return "back"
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
