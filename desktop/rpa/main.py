"""Rongon's Personal Assistant: tray app, hotkeys and the voice pipeline (mic -> Gemini chat -> commands / screen mode)."""
import logging
import os
import sys
import threading
import time

from PySide6.QtCore import QLockFile, QObject, Qt, Signal
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

from . import APP_ID, APP_NAME, VERSION
from . import models as model_store
from .audio import beep, record_until_silence
from .chat import ChatLog
from .commands import Executor, parse
from .config import DATA, Settings, setup_logging
from .gemini import Gemini, GeminiError
from .memory import Memory
from .replies import reply
from .tts import Speaker

log = logging.getLogger("main")
# Exact typed phrases that work without Gemini (instant)
QUICK = {
    "gaan chalao": "MEDIA play", "গান চালাও": "MEDIA play", "gaan thamao": "MEDIA pause", "গান থামাও": "MEDIA pause",
    "volume barao": "VOLUME up", "ভলিউম বাড়াও": "VOLUME up", "volume komao": "VOLUME down", "ভলিউম কমাও": "VOLUME down",
    "screenshot nao": "SCREENSHOT", "স্ক্রিনশট নাও": "SCREENSHOT", "type koro": "DICTATE bn", "do type": "DICTATE en",
    "type bondho": "DICTATE stop", "stop typing": "DICTATE stop",
}
YES = ("haan", "ha", "hya", "ji", "yes", "ok", "okay", "pathao", "koro", "হ্যাঁ", "হাঁ", "জি", "পাঠাও", "করো", "ঠিক আছে")
NO = ("na", "no", "cancel", "thak", "bad dao", "না", "থাক", "বাদ দাও", "ক্যানসেল")


def make_icon(color="#3a7afe"):
    pm = QPixmap(64, 64)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor(color))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(2, 2, 60, 60)
    p.setPen(QColor("white"))
    p.setFont(QFont("Segoe UI", 30, QFont.Weight.Bold))
    p.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, "R")
    p.end()
    return QIcon(pm)


def set_autostart(on):
    if os.name != "nt" or not getattr(sys, "frozen", False):
        return
    import winreg
    key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0,
                         winreg.KEY_SET_VALUE)
    try:
        if on:
            winreg.SetValueEx(key, APP_ID, 0, winreg.REG_SZ, f'"{sys.executable}" --startup')
        else:
            try:
                winreg.DeleteValue(key, APP_ID)
            except FileNotFoundError:
                pass
    finally:
        winreg.CloseKey(key)


class Controller(QObject):
    log_line = Signal(str)
    state = Signal(str)
    ask = Signal(str)          # show confirmation popup
    close_popup = Signal()
    tray_message = Signal(str)
    chat_switched = Signal()
    wake_changed = Signal()
    popup_text = Signal(str, bool)
    models_changed = Signal()
    memory_changed = Signal()

    def __init__(self, settings, memory):
        super().__init__()
        self.s, self.mem = settings, memory
        self.gem = Gemini(settings, memory)
        self.chat = ChatLog(self.gem.chats)
        self.last_state = "Starting…"
        self.phone = None  # PhoneLink, set in main()
        self.state.connect(lambda t: setattr(self, "last_state", t))
        self.speaker = Speaker()
        self.busy = threading.Lock()
        self.dictating = threading.Event()
        self._answer = None
        self._answer_event = threading.Event()
        from .browser import BrowserBridge
        self.browser = BrowserBridge()
        self.ex = Executor(settings, memory, self.say, self.confirm, self.notify, self.start_dictation,
                           self.stop_dictation)
        from .agent import ScreenAgent
        self.agent = ScreenAgent(self.gem, self.ex, self.browser, settings, self.say, self.confirm, self.chat, self.state,
                                 status=self.status)
        self.ex.browser, self.ex.agent = self.browser, self.agent
        from .wake import WakeListener
        self.wake = WakeListener(self._on_wake, self._on_wake_command,
                                 is_quiet_time=lambda: time.time() < self.speaker.quiet_until,
                                 can_listen=lambda: True, on_stop=self.stop_task,
                                 is_active=lambda: self.agent.running or time.time() < self.speaker.quiet_until)
        self.wake_streams = set()

    # ---------------- helpers
    @property
    def lang(self):
        return self.gem.last_lang or self.s.get("reply_language") or "bn"

    def say(self, key_or_text, wait=False, **kw):
        """Jarvis answers: in the pop-up, by voice, or both (Settings → Responses)."""
        text = reply(key_or_text, self.s, lang=self.lang, **kw) or key_or_text
        if not text:
            return
        self.chat.add("jarvis", text)
        mode = self.s.get("response_mode") or "both"
        if mode in ("popup", "both"):
            self.popup_text.emit(text, True)
        if mode in ("voice", "both"):
            self.speaker.say(text, wait=wait)

    def status(self, key, final=False):
        """Short progress line in the pop-up only ('শুনছি…', 'একটু অপেক্ষা করো…', 'হয়ে গেছে ✓')."""
        if (self.s.get("response_mode") or "both") in ("popup", "both"):
            self.popup_text.emit(reply(key, self.s, lang=self.lang) or key, final)

    def notify(self, text):
        log.info(text)
        self.log_line.emit(f"{time.strftime('%H:%M:%S')}  {text}")
        self.chat.add("action", text)
        self.tray_message.emit(text)

    def note(self, text):
        log.info(text)
        self.log_line.emit(f"{time.strftime('%H:%M:%S')}  {text}")

    # ---------------- startup
    def startup(self, greet):
        threading.Thread(target=self._load_all, args=(greet,), daemon=True).start()

    def _load_all(self, greet):
        self.state.emit("Loading voice…")
        try:
            self.speaker.load()
        except Exception as e:
            self.note(f"Voice not loaded: {e}")
        if greet:
            self.say("hello")
        if self.gem.ready():
            self.state.emit(f"Ready — press {self.s.get('hotkey_command')} and speak")
        else:
            self.note("Add your free Gemini API key in the Gemini tab to start")
            self.state.emit("Add your Gemini API key (Gemini tab)")

    # ---------------- voice command
    def on_talk(self):
        if self.dictating.is_set():
            return self.stop_dictation()
        threading.Thread(target=self._talk, daemon=True).start()

    def on_text(self, text, via="typed"):
        """A typed command (Chat tab or phone): same pipeline, without the microphone."""
        threading.Thread(target=self._talk, kwargs={"typed": text, "via": via}, daemon=True).start()

    def on_phone_audio(self, pcm, mode, device):
        """Voice recorded on the phone app. mode: command | dictate_bn | dictate_en."""
        if mode.startswith("dictate"):
            threading.Thread(target=self._phone_dictate, args=(pcm, mode[-2:], device), daemon=True).start()
        else:
            threading.Thread(target=self._talk, kwargs={"audio": pcm, "via": f"voice from {device}"},
                             daemon=True).start()

    def _phone_dictate(self, pcm, lang, device):
        import keyboard
        try:
            self.state.emit("Writing…")
            t = time.time()
            text = self.gem.transcribe(pcm, lang)
            if text:
                keyboard.write(text + " ", delay=0.003)
                self.chat.add("action", f"Typed ({device}): {text}  ({int((time.time() - t) * 1000)} ms)")
            else:
                self.chat.add("action", "Typing: nothing heard")
        except GeminiError as e:
            self.notify(str(e))
        except Exception as e:
            log.exception("phone dictation failed")
            self.notify(f"Error: {e}")
        finally:
            self.state.emit("Ready")

    def _talk(self, typed=None, audio=None, via=None):
        wake_path = (via or "").startswith("Jarvis")
        got = self.busy.acquire(timeout=4) if wake_path else self.busy.acquire(blocking=False)
        if not got:
            if typed:
                self.chat.add("action", "Jarvis is busy, try again in a moment")
            return
        try:
            if not self.gem.ready():
                self.say("no_models")
                self.notify("Add your free Gemini API key in the Gemini tab")
                return
            if typed:
                quick = QUICK.get(typed.strip().lower().rstrip("।.!?"))
                if quick:
                    self.chat.add("you", typed, via=via or "typed")
                    return self._run_commands([quick], 0)
                self.state.emit("Thinking…")
                self.status("s_thinking")
                heard, cmds, ms = self.gem.command(text=typed)
                self.chat.add("you", typed, via=via or "typed")
            else:
                if audio is None:
                    self.state.emit("🎙 Listening…")
                    self.status("s_listening")
                    beep(880)
                    audio = record_until_silence()
                    beep(660)
                    if audio is None:
                        self.state.emit("Ready")
                        return
                    via = "voice"
                self.state.emit("Thinking…")
                self.status("s_thinking")
                heard, cmds, ms = self.gem.command(audio=audio)
                self.note(f"You ({via}): {heard or '(nothing heard)'}  [{ms} ms]")
                self.chat.add("you", heard or "(nothing heard)", via=via, gemini_ms=ms)
            has_say = any(str(c).startswith("SAY") for c in cmds)
            if self.gem.last_reply and not has_say:
                self.say(self.gem.last_reply)
            elif not has_say:
                self.status("s_working")
            self._run_commands(cmds, ms)
            if not has_say and not any(str(c).startswith(("NONE", "SCREEN_TASK")) for c in cmds):
                self.status("s_done", final=True)
        except GeminiError as e:
            self.notify(str(e))
            self.say("not_understood")
        except Exception as e:
            log.exception("talk failed")
            self.notify(f"Error: {e}")
        finally:
            self.busy.release()
            if not self.dictating.is_set():
                self.state.emit("Ready")

    def _run_commands(self, lines, ms, rounds=0):
        cmds = parse("\n".join(lines))
        shown = " | ".join(c + (" " + " ".join(f'"{a}"' for a in args) if args else "") for c, args in cmds)
        if not any(c == "SAY" for c, _ in cmds) or len(cmds) > 1:
            self.chat.add("action", f"Commands: {shown or 'none'}" + (f"  ({ms} ms)" if ms else ""))
        if not cmds or all(c == "NONE" for c, _ in cmds):
            return self.say("not_understood")
        self.ex.results = []
        for cmd, args in cmds:
            if cmd == "NONE":
                continue
            if self.agent.stop_flag.is_set() and cmd == "SCREEN_TASK":
                break
            self.ex.run(cmd, args)
            time.sleep(0.4)  # let the previous window/tab open first
        if self.ex.results and rounds < 2:  # e.g. PowerShell output: let Gemini answer it
            out = "\n\n".join(self.ex.results)
            self.chat.add("action", "Result: " + out[:400])
            try:
                _, more, ms2 = self.gem.command(text="[RESULT]\n" + out[:3500])
                self._run_commands(more, ms2, rounds + 1)
            except GeminiError as e:
                self.notify(str(e))

    # ---------------- wake word ("Jarvis") from the phone's always-on mic
    def wake_stream(self, on, device):
        (self.wake_streams.add if on else self.wake_streams.discard)(device)
        if on and not self.wake.ready and self.s.get("wake_enabled"):
            threading.Thread(target=self._load_wake, daemon=True).start()
        self.note(f"{'👂 Always listening' if on else 'Stopped listening'} ({device})")
        self.wake_changed.emit()

    def _load_wake(self):
        if getattr(self, "_wake_loading", False):
            return
        self._wake_loading = True
        try:
            self.wake.load(lambda p: self.state.emit(f"Downloading wake word model… {p}%"))
            self.note(self.wake.status)
            self.state.emit("Ready — say 'Jarvis'")
        finally:
            self._wake_loading = False
            self.wake_changed.emit()

    def _on_wake(self):
        if self.agent.running:  # "Jarvis, …" while Jervis works = stop it and take the new request
            self.stop_task()
            for _ in range(30):
                if not self.busy.locked():
                    break
                time.sleep(0.1)
        if time.time() < self.speaker.quiet_until:  # "Jarvis" while talking = be quiet and listen
            self.speaker.stop()
        if self.dictating.is_set():
            return False
        self.state.emit("🎙 Listening (Jarvis)…")
        self.status("s_listening")
        if self.phone:
            self.phone.broadcast({"type": "wake"})
        if self.phone is None or self.phone.play_on_pc():
            threading.Thread(target=beep, args=(880,), daemon=True).start()
        return True

    def _on_wake_command(self, audio):
        self._talk(audio=audio, via="Jarvis (phone mic)")
        if self.wake_streams and not self.agent.running:
            # follow-up: speak again within 8 s (after Jarvis stops talking) without saying "Jarvis"
            def later():
                while time.time() < self.speaker.quiet_until:
                    time.sleep(0.1)
                self.wake.follow_up(8.0)
            threading.Thread(target=later, daemon=True).start()

    def stop_task(self):
        was = self.agent.running
        self.agent.stop()
        self.speaker.stop()
        if was:
            self.chat.add("action", "⏹ Stop requested")

    # ---------------- chats
    def new_chat(self):
        self.gem.chats.new()
        self.chat_switched.emit()

    def switch_chat(self, cid):
        if cid and cid != self.gem.chats.current:
            self.gem.chats.switch(cid)
            self.chat_switched.emit()

    def delete_chat(self, cid):
        self.gem.chats.delete(cid)
        self.chat_switched.emit()

    # ---------------- confirmation (popup + optional voice)
    def confirm(self, question, click_only=False):
        """Ask yes/no. click_only (Jervis's risky steps): only a real click on Yes on this PC counts."""
        self._answer, self._answer_event = None, threading.Event()
        self.ask.emit(question + ("\n(Click Yes on this PC to allow)" if click_only else ""))
        if self.phone and not click_only:
            self.phone.broadcast({"type": "ask", "q": question})
        self.say("confirm", q=question)
        if self.s.get("voice_confirm") and not click_only:
            threading.Thread(target=self._voice_answer, args=(self._answer_event,), daemon=True).start()
        self._answer_event.wait(int(self.s.get("confirm_timeout")) + 1)
        self.close_popup.emit()
        if self.phone:
            self.phone.broadcast({"type": "asked_done"})
        ok = bool(self._answer)
        if not ok:
            self.say("cancelled")
        self.note(f"Confirm '{question}': {'yes' if ok else 'no'}")
        self.chat.add("action", f"Confirm: {question} → {'yes' if ok else 'no'}")
        return ok

    def answer(self, ok):
        if not self._answer_event.is_set():
            self._answer = ok
            self._answer_event.set()

    def _voice_answer(self, ev):
        time.sleep(2.5)  # let the question finish playing
        while not ev.is_set():
            audio = record_until_silence(max_seconds=4, silence_seconds=0.6, start_timeout=8,
                                         stop_flag=ev.is_set)
            if ev.is_set() or audio is None:
                return
            try:
                text = self.gem.transcribe(audio)
            except GeminiError:
                return
            if text:
                self.chat.add("you", text, via="voice answer")
            t = text.lower()
            if any(w in t for w in NO):
                return self.answer(False)
            if any(w in t for w in YES):
                return self.answer(True)

    # ---------------- dictation
    def on_dictate(self):
        if self.dictating.is_set():
            self.stop_dictation()
        else:
            self.start_dictation("bn" if self.s.get("reply_language") == "bn" else "en")

    def start_dictation(self, lang):
        if self.dictating.is_set():
            return
        self.dictating.set()
        self.say("typing_bn" if lang == "bn" else "typing_en", wait=True)
        threading.Thread(target=self._dictate, args=(lang,), daemon=True).start()

    def stop_dictation(self):
        if self.dictating.is_set():
            self.dictating.clear()
            self.say("typing_stop")

    def _dictate(self, lang):
        import keyboard
        stop_words = ("stop typing", "type bondho", "টাইপ বন্ধ", "টাইপ করা বন্ধ")
        self.state.emit(f"⌨ Typing ({'Bangla' if lang == 'bn' else 'English'}) — press hotkey or say 'type bondho'")
        while self.dictating.is_set():
            audio = record_until_silence(max_seconds=20, silence_seconds=0.7, start_timeout=30,
                                         stop_flag=lambda: not self.dictating.is_set())
            if not self.dictating.is_set():
                break
            if audio is None:
                continue
            try:
                text = self.gem.transcribe(audio, lang)
            except GeminiError as e:
                self.notify(str(e))
                continue
            if not text:
                continue
            if any(w in text.lower() for w in stop_words):
                self.stop_dictation()
                break
            keyboard.write(text + " ", delay=0.003)
            self.note(f"Typed: {text}")
            self.chat.add("action", f"Typed: {text}")
        self.state.emit("Ready")

    # ---------------- models
    def import_models(self, path, progress):
        def run():
            try:
                added = model_store.import_zip(path, progress)
                self.notify(f"Imported: {', '.join(added) or 'nothing (wrong ZIP?)'}")
                if any(a.endswith(".onnx") or a.endswith(".json") for a in added):
                    self.speaker.load()
                self.models_changed.emit()
            except Exception as e:
                log.exception("import failed")
                self.notify(f"Import failed: {e}")
        threading.Thread(target=run, daemon=True).start()

def main():
    setup_logging()
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName(APP_NAME)
    lock = QLockFile(str(DATA / "app.lock"))
    if not lock.tryLock(100):
        QMessageBox.information(None, APP_NAME, f"{APP_NAME} is already running (see the tray).")
        return 0

    from .monitor import Overlay
    from .ui import ConfirmPopup, MainWindow

    settings, memory = Settings(), Memory()
    log.info("starting %s v%s", APP_NAME, VERSION)
    set_autostart(settings.get("start_with_windows"))
    ctl = Controller(settings, memory)
    win = MainWindow(settings, memory)
    overlay = Overlay(settings)

    tray = QSystemTrayIcon(make_icon())
    tray.setToolTip(f"{APP_NAME} v{VERSION}")
    menu = QMenu()
    for label, fn in ((f"Talk ({settings.get('hotkey_command')})", ctl.on_talk),
                      (f"Dictate ({settings.get('hotkey_dictate')})", ctl.on_dictate),
                      (f"Stop task ({settings.get('hotkey_stop')})", ctl.stop_task),
                      ("Open window", lambda: (win.show(), win.raise_(), win.activateWindow())),
                      ("Quit", app.quit)):
        a = QAction(label, menu)
        a.triggered.connect(fn)
        menu.addAction(a)
    tray.setContextMenu(menu)
    tray.activated.connect(lambda r: (win.show(), win.raise_()) if r == QSystemTrayIcon.ActivationReason.Trigger
                           else None)
    tray.show()

    def refresh_models():
        win.show_models(*model_store.status())

    popups = []

    def show_popup(q):
        p = ConfirmPopup(q, int(settings.get("confirm_timeout")))
        p.answered.connect(ctl.answer)
        popups.append(p)
        p.show()

    def close_popups():
        while popups:
            popups.pop().close()

    def tooltip_usage():
        u = overlay.latest
        if u:
            gpu = "—" if u.get("gpu") is None else f"{u['gpu']:.0f}%"
            npu = "—" if u.get("npu") is None else f"{u['npu']:.0f}%"
            txt = f"CPU {u['cpu']:.0f}%  GPU {gpu}  NPU {npu}  RAM {u['ram']:.0f} MB"
            tray.setToolTip(f"{APP_NAME} v{VERSION}\n{txt}")
            win.usage.setText("App usage: " + txt)

    overlay.timer.timeout.connect(tooltip_usage)
    ctl.log_line.connect(win.add_log)
    ctl.state.connect(win.state.setText)
    ctl.state.connect(win.chat_state.setText)
    win.load_chat(ctl.chat.recent())
    win.set_chats(ctl.gem.chats.list(), ctl.gem.chats.current)

    def on_chat_switched():
        win.chat_view.clear()
        win.load_chat(ctl.chat.recent())
        win.set_chats(ctl.gem.chats.list(), ctl.gem.chats.current)
        if ctl.phone:
            ctl.phone.broadcast({"type": "history", "items": ctl.chat.recent(200)})
    ctl.chat_switched.connect(on_chat_switched)
    win.chat_new.connect(ctl.new_chat)
    win.chat_pick.connect(ctl.switch_chat)
    win.chat_delete.connect(ctl.delete_chat)
    win.chat_rename.connect(lambda cid, t: (ctl.gem.chats.rename(cid, t), on_chat_switched()))
    win.gemini_key_saved.connect(lambda k: (ctl.gem.set_key(k), ctl.note("Gemini key saved"),
                                            ctl.state.emit(f"Ready — press {settings.get('hotkey_command')} and speak")))
    win.gemini_test.connect(lambda: threading.Thread(target=gemini_test, daemon=True).start())

    def gemini_test():
        try:
            models = ctl.gem.list_models()
            win.gemini_models.emit(models)
            t = time.time()
            heard, cmds, ms = ctl.gem.command(text="chrome khulo, youtube e lofi search dao")
            win.gemini_result.emit(f"✅ Works ({ms} ms): {' | '.join(cmds)}")
            ctl.chat.add("action", "Gemini test OK")
        except Exception as e:
            win.gemini_result.emit(f"❌ {e}")
    ctl.chat.listeners.append(win.chat_item.emit)  # thread-safe: Qt queues the signal to the UI thread
    win.text_command.connect(ctl.on_text)

    from .remote import PhoneLink, lan_ips
    phone = PhoneLink(settings, ctl)
    ctl.phone = phone
    ctl.chat.listeners.append(lambda it: phone.broadcast({"type": "chat", "item": it}))
    ctl.state.connect(lambda t: phone.broadcast({"type": "state", "text": t}))
    phone.listeners.append(win.phone_count.emit)
    win.set_phone_info(phone.pc_name, lan_ips(), phone.code)
    win.new_code_clicked.connect(lambda: win.set_phone_info(phone.pc_name, lan_ips(), phone.new_code()))
    win.forget_phones_clicked.connect(phone.forget_all)
    ctl.speaker.sinks.append(phone.send_speech)
    ctl.speaker.play_local = phone.play_on_pc
    ctl.memory_changed.connect(win.reload_memory)

    def usage_to_phone():
        if phone.clients and overlay.latest:
            from .pcactions import system_usage
            phone.broadcast(dict(type="usage", **{k: (None if v is None else round(v)) for k, v in overlay.latest.items()},
                                 **system_usage()))
    overlay.timer.timeout.connect(usage_to_phone)
    if settings.get("phone_enabled"):
        phone.start()
    from .popup import ResponsePopup
    bubble = ResponsePopup()
    ctl.popup_text.connect(bubble.show_text)
    ctl.wake_changed.connect(lambda: win.set_wake_info(
        f"👂 {ctl.wake.status} — phone mic: {', '.join(ctl.wake_streams)}" if ctl.wake_streams
        else f"Wake word: phone not streaming ({ctl.wake.status})"))
    ctl.browser.listeners.append(win.ext_status.emit)
    ctl.browser.start()
    win.clear_chat.connect(ctl.chat.clear)
    ctl.ask.connect(show_popup)
    ctl.close_popup.connect(close_popups)
    ctl.tray_message.connect(lambda m: tray.showMessage(APP_NAME, m, QSystemTrayIcon.MessageIcon.Information, 4000))
    ctl.models_changed.connect(refresh_models)
    win.talk_clicked.connect(ctl.on_talk)
    win.dictate_clicked.connect(ctl.on_dictate)
    win.import_clicked.connect(lambda path: ctl.import_models(path, win.progress.setValue))
    win.settings_changed.connect(lambda: set_autostart(settings.get("start_with_windows")))
    refresh_models()

    try:
        import keyboard
        keyboard.add_hotkey(settings.get("hotkey_command"), ctl.on_talk)
        keyboard.add_hotkey(settings.get("hotkey_dictate"), ctl.on_dictate)
        keyboard.add_hotkey(settings.get("hotkey_stop"), ctl.stop_task)
    except Exception as e:
        ctl.note(f"Hotkeys not available: {e}")

    if "--startup" not in sys.argv:
        win.show()
    ctl.startup(settings.get("greet_on_start"))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
