"""Rongon's Personal Assistant: tray app, hotkeys and the voice pipeline (mic -> Whisper -> command LLM -> actions)."""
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
from .llm import CommandLLM
from .memory import Memory
from .replies import reply
from .stt import SpeechToText
from .tts import Speaker

log = logging.getLogger("main")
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
    models_changed = Signal()
    memory_changed = Signal()

    def __init__(self, settings, memory):
        super().__init__()
        self.s, self.mem = settings, memory
        self.chat = ChatLog()
        self.last_state = "Starting…"
        self.phone = None  # PhoneLink, set in main()
        self.state.connect(lambda t: setattr(self, "last_state", t))
        self.speaker = Speaker()
        self.stt = SpeechToText(settings.get("whisper_model"))
        self.llm = CommandLLM(settings.get("llm_variant"), settings.get("llm_device"), settings)
        self.busy = threading.Lock()
        self.dictating = threading.Event()
        self._answer = None
        self._answer_event = threading.Event()
        self.ex = Executor(settings, memory, self.say, self.confirm, self.notify, self.start_dictation,
                           self.stop_dictation)

    # ---------------- helpers
    def say(self, key_or_text, wait=False, **kw):
        text = reply(key_or_text, self.s, **kw) or key_or_text
        self.chat.add("jarvis", text)
        self.speaker.say(text, wait=wait)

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
        if self.llm.available():
            self.state.emit("Loading command model…")
            try:
                dev = self.llm.load()
                self.note(f"Command model ready on {dev}")
            except Exception as e:
                self.note(f"Command model failed: {e}")
        else:
            self.note("Command model not imported yet (Models tab)")
        self.state.emit("Loading speech model (first time downloads ~0.5 GB)…")
        try:
            self.stt.load()
        except Exception as e:
            self.note(f"Speech model failed: {e}")
        self.state.emit(f"Ready — press {self.s.get('hotkey_command')} and speak")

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
            text, _ = self.stt.transcribe(pcm, language=lang)
            if text:
                keyboard.write(text + " ", delay=0.003)
                self.chat.add("action", f"Typed ({device}): {text}  ({int((time.time() - t) * 1000)} ms)")
            else:
                self.chat.add("action", "Typing: nothing heard")
        except Exception as e:
            log.exception("phone dictation failed")
            self.notify(f"Error: {e}")
        finally:
            self.state.emit("Ready")

    def _talk(self, typed=None, audio=None, via=None):
        if not self.busy.acquire(blocking=False):
            if typed:
                self.chat.add("action", "Jarvis is busy, try again in a moment")
            return
        try:
            if typed:
                text, lang, stt_ms, via = typed, None, None, via or "typed"
            elif audio is not None:
                self.state.emit("Understanding…")
                t = time.time()
                text, lang = self.stt.transcribe(audio)
                stt_ms = int((time.time() - t) * 1000)
                self.note(f"You ({via}): {text or '(nothing heard)'}  [{lang}, {stt_ms} ms]")
            else:
                self.state.emit("🎙 Listening…")
                beep(880)
                audio = record_until_silence()
                beep(660)
                if audio is None:
                    self.state.emit("Ready")
                    return
                self.state.emit("Understanding…")
                t = time.time()
                text, lang = self.stt.transcribe(audio)
                stt_ms = int((time.time() - t) * 1000)
                via = "voice"
                self.note(f"You: {text or '(nothing heard)'}  [{lang}, {stt_ms} ms]")
            self.chat.add("you", text or "(nothing heard)", lang=lang, stt_ms=stt_ms, via=via)
            if not text:
                return self.say("not_understood")
            if not self.llm.available() and self.llm.pipe is None:
                return self.say("no_models")
            self.state.emit("Thinking…")
            t = time.time()
            out = self.llm.parse(text)
            llm_ms = int((time.time() - t) * 1000)
            self.note(f"Commands: {out.replace(chr(10), ' | ')}  [{llm_ms} ms]")
            cmds = parse(out)
            shown = " | ".join(c + (" " + " ".join(f'"{a}"' for a in args) if args else "") for c, args in cmds)
            self.chat.add("action", f"Commands: {shown or out or 'none'}  ({llm_ms} ms)")
            if not cmds or all(c == "NONE" for c, _ in cmds):
                return self.say("not_understood")
            for cmd, args in cmds:
                if cmd == "NONE":
                    continue
                self.ex.run(cmd, args)
                time.sleep(0.4)  # let the previous window/tab open first
        except Exception as e:
            log.exception("talk failed")
            self.notify(f"Error: {e}")
        finally:
            self.busy.release()
            if not self.dictating.is_set():
                self.state.emit("Ready")

    # ---------------- confirmation (popup + optional voice)
    def confirm(self, question):
        self._answer, self._answer_event = None, threading.Event()
        self.ask.emit(question)
        if self.phone:
            self.phone.broadcast({"type": "ask", "q": question})
        self.say("confirm", q=question)
        if self.s.get("voice_confirm"):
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
            text, _ = self.stt.transcribe(audio)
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
            text, _ = self.stt.transcribe(audio, language=lang)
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
                is_llm = "jarvis" in os.path.basename(path).lower()
                if is_llm or self.llm.pipe is not None:
                    self.state.emit("Unloading command model to replace it…")
                    self.llm.unload()
                    self.s.set("llm_npu_failed", "")  # new model: try the NPU again
                added = model_store.import_zip(path, progress)
                self.notify(f"Imported: {', '.join(added) or 'nothing (wrong ZIP?)'}")
                if any(a.startswith("jarvis-cmd") for a in added) or (self.llm.pipe is None and self.llm.available()):
                    self.state.emit("Loading command model…")
                    dev = self.llm.load()
                    self.note(f"Command model ready on {dev}")
                if any(a.endswith(".onnx") or a.endswith(".json") for a in added):
                    self.speaker.load()
                self.models_changed.emit()
            except Exception as e:
                log.exception("import failed")
                self.notify(f"Import failed: {e}")
                if self.llm.pipe is None and self.llm.available():
                    try:
                        self.llm.load()
                    except Exception:
                        log.exception("reload after failed import")
            finally:
                self.state.emit("Ready")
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
    except Exception as e:
        ctl.note(f"Hotkeys not available: {e}")

    if "--startup" not in sys.argv:
        win.show()
    ctl.startup(settings.get("greet_on_start"))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
