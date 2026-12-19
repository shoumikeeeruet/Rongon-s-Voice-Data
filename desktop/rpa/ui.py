"""Main window (status, settings, memory, models, about) and the small confirmation popup."""
import html

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QListWidget, QMainWindow, QMessageBox, QProgressBar, QPushButton, QSpinBox,
                               QTableWidget, QTableWidgetItem, QTabWidget, QTextBrowser, QVBoxLayout, QWidget)

from . import APP_NAME, VERSION, WHATS_NEW
from .memory import TYPES


class ConfirmPopup(QWidget):
    """Shows near the tray without taking focus. Yes / No / timeout (= No)."""
    answered = Signal(bool)

    def __init__(self, text, timeout):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setStyleSheet("QWidget{background:#1f2430;color:white;font-size:13px;border-radius:8px}"
                           "QPushButton{background:#3a7afe;padding:6px 14px;border-radius:6px}"
                           "QPushButton#no{background:#555}")
        self.left = timeout
        lay = QVBoxLayout(self)
        title = QLabel(f"🎙 {APP_NAME}")
        title.setStyleSheet("font-weight:bold")
        self.msg = QLabel(text)
        self.msg.setWordWrap(True)
        self.count = QLabel()
        row = QHBoxLayout()
        yes, no = QPushButton("Yes"), QPushButton("Cancel")
        no.setObjectName("no")
        yes.clicked.connect(lambda: self._done(True))
        no.clicked.connect(lambda: self._done(False))
        row.addWidget(yes)
        row.addWidget(no)
        for w in (title, self.msg, self.count):
            lay.addWidget(w)
        lay.addLayout(row)
        self.resize(360, 150)
        scr = QGuiApplication.primaryScreen().availableGeometry()
        self.move(scr.right() - 372, scr.bottom() - 210)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(1000)
        self._tick()
        self._sent = False

    def _tick(self):
        self.count.setText(f"Cancels in {self.left}s if no answer")
        if self.left <= 0:
            self._done(False)
        self.left -= 1

    def _done(self, ok):
        if not getattr(self, "_sent", False):
            self._sent = True
            self.answered.emit(ok)
        self.timer.stop()
        self.close()


class MainWindow(QMainWindow):
    talk_clicked = Signal()
    dictate_clicked = Signal()
    import_clicked = Signal(str)
    settings_changed = Signal()
    text_command = Signal(str)
    chat_item = Signal(dict)
    clear_chat = Signal()
    phone_count = Signal(int)
    chat_new = Signal()
    chat_pick = Signal(str)
    chat_delete = Signal(str)
    chat_rename = Signal(str, str)
    gemini_key_saved = Signal(str)
    gemini_test = Signal()
    gemini_models = Signal(list)
    gemini_result = Signal(str)
    ext_status = Signal(bool)
    new_code_clicked = Signal()
    forget_phones_clicked = Signal()

    def __init__(self, settings, memory):
        super().__init__()
        self.s, self.mem = settings, memory
        self.setWindowTitle(f"{APP_NAME} v{VERSION}")
        self.resize(720, 560)
        tabs = QTabWidget()
        tabs.addTab(self._chat_tab(), "Chat")
        tabs.addTab(self._status_tab(), "Status")
        tabs.addTab(self._gemini_tab(), "Gemini")
        tabs.addTab(self._settings_tab(), "Settings")
        tabs.addTab(self._memory_tab(), "Memory")
        tabs.addTab(self._phone_tab(), "Phone")
        tabs.addTab(self._models_tab(), "Models")
        tabs.addTab(self._about_tab(), "About")
        self.setCentralWidget(tabs)

    # ---------------- chat
    def _chat_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        self.chat_state = QLabel("Starting…")
        self.chat_state.setStyleSheet("font-weight:bold")
        self.chat_view = QTextBrowser()
        self.chat_view.setOpenExternalLinks(True)
        self.chat_view.setStyleSheet("QTextBrowser{background:#f4f6fb;border:none;font-size:14px}")
        row = QHBoxLayout()
        self.chat_input = QLineEdit()
        self.chat_input.setPlaceholderText("Type a command to Jarvis (e.g. 'chrome khulo, youtube e lofi search dao') "
                                           "and press Enter")
        self.chat_input.returnPressed.connect(self._send_text)
        send, talk, clear = QPushButton("Send"), QPushButton("🎙 Talk"), QPushButton("Clear")
        send.clicked.connect(self._send_text)
        talk.clicked.connect(self.talk_clicked)
        clear.clicked.connect(self._clear_chat)
        row.addWidget(self.chat_input, 1)
        for b in (send, talk, clear):
            row.addWidget(b)
        top = QHBoxLayout()
        self.chat_combo = QComboBox()
        self.chat_combo.setMinimumWidth(260)
        self.chat_combo.activated.connect(lambda i: self.chat_pick.emit(self.chat_combo.itemData(i)))
        newb, ren, dele = QPushButton("+ New chat"), QPushButton("Rename"), QPushButton("Delete chat")
        newb.clicked.connect(self.chat_new)
        ren.clicked.connect(self._rename_chat)
        dele.clicked.connect(self._delete_chat)
        top.addWidget(QLabel("Gemini chat:"))
        top.addWidget(self.chat_combo, 1)
        for b in (newb, ren, dele):
            top.addWidget(b)
        lay.addLayout(top)
        lay.addWidget(self.chat_state)
        lay.addWidget(self.chat_view, 1)
        lay.addLayout(row)
        self.chat_item.connect(self._show_chat_item)
        return w

    def set_chats(self, chats, current):
        self.chat_combo.blockSignals(True)
        self.chat_combo.clear()
        for c in chats:
            self.chat_combo.addItem(c["title"], c["id"])
            if c["id"] == current:
                self.chat_combo.setCurrentIndex(self.chat_combo.count() - 1)
        self.chat_combo.blockSignals(False)

    def _rename_chat(self):
        from PySide6.QtWidgets import QInputDialog
        cid = self.chat_combo.currentData()
        t, ok = QInputDialog.getText(self, APP_NAME, "Chat name:", text=self.chat_combo.currentText())
        if ok and t.strip() and cid:
            self.chat_rename.emit(cid, t.strip())

    def _delete_chat(self):
        cid = self.chat_combo.currentData()
        if cid and QMessageBox.question(self, APP_NAME, f"Delete the chat '{self.chat_combo.currentText()}'?") \
                == QMessageBox.StandardButton.Yes:
            self.chat_delete.emit(cid)

    # ---------------- gemini
    def _gemini_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        info = QLabel("<h3>Gemini (Jarvis's brain)</h3>"
                      "Your voice and typed commands go to a Gemini chat. Gemini replies with fixed commands and the "
                      "app does the work. No local model, so very little RAM.<br><br>"
                      "<b>Get a free API key:</b> open <a href='https://aistudio.google.com/apikey'>"
                      "aistudio.google.com/apikey</a>, sign in with Google, click <i>Create API key</i>, copy it, "
                      "paste it below.<br><span style='color:#777'>Free tier note: Google may use free-tier requests "
                      "to improve its products. Needs internet.</span>")
        info.setOpenExternalLinks(True)
        info.setWordWrap(True)
        lay.addWidget(info)
        f = QFormLayout()
        self.key_edit = QLineEdit()
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_edit.setPlaceholderText("Paste your Gemini API key" if not self.s.get("gemini_key")
                                         else "Key saved (paste a new one to replace)")
        save = QPushButton("Save key")
        save.clicked.connect(self._save_key)
        row = QHBoxLayout()
        row.addWidget(self.key_edit, 1)
        row.addWidget(save)
        f.addRow("API key", row)
        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        self.model_combo.addItem(self.s.get("gemini_model") or "gemini-flash-lite-latest")
        self.model_combo.currentTextChanged.connect(lambda v: v.strip() and self._set("gemini_model", v.strip()))
        f.addRow("Model (fast 'flash-lite' is best)", self.model_combo)
        lay.addLayout(f)
        test = QPushButton("Test Gemini (also loads the model list)")
        test.clicked.connect(lambda: (self.gemini_result_label.setText("Testing…"), self.gemini_test.emit()))
        self.gemini_result_label = QLabel("")
        self.gemini_result_label.setWordWrap(True)
        lay.addWidget(test)
        lay.addWidget(self.gemini_result_label)
        lay.addWidget(QLabel("Extra rules for Gemini (optional, one per line), e.g. 'notun gaan = MEDIA next':"))
        from PySide6.QtWidgets import QPlainTextEdit
        self.rules_edit = QPlainTextEdit(self.s.get("gemini_extra_rules") or "")
        self.rules_edit.setMaximumHeight(120)
        rsave = QPushButton("Save rules")
        rsave.clicked.connect(lambda: (self._set("gemini_extra_rules", self.rules_edit.toPlainText()),
                                       QMessageBox.information(self, APP_NAME, "Rules saved.")))
        lay.addWidget(self.rules_edit)
        lay.addWidget(rsave)

        lay.addWidget(QLabel("<h3>Chrome extension (Jarvis Bridge)</h3>"
                             "Lets Jarvis play YouTube songs, type into Gemini/ChatGPT/Claude/DeepSeek and press Send, "
                             "open background tabs and click on web pages exactly.<br>"
                             "<b>Install once:</b> 1) click <i>Open extension folder</i>  2) in Chrome open "
                             "<b>chrome://extensions</b>  3) turn on <b>Developer mode</b> (top right)  4) click "
                             "<b>Load unpacked</b> and choose that folder."))
        erow = QHBoxLayout()
        self.ext_label = QLabel("⚪ Chrome extension not connected")
        self.ext_label.setStyleSheet("font-weight:bold")
        ob = QPushButton("Open extension folder")
        ob.clicked.connect(self._open_ext_folder)
        erow.addWidget(self.ext_label, 1)
        erow.addWidget(ob)
        lay.addLayout(erow)
        self.ext_status.connect(lambda ok: self.ext_label.setText(
            "🟢 Chrome extension connected" if ok else "⚪ Chrome extension not connected"))
        lay.addStretch()
        self.gemini_result.connect(self.gemini_result_label.setText)
        self.gemini_models.connect(self._fill_models)
        return w

    def _open_ext_folder(self):
        import os
        import sys
        from pathlib import Path
        base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
        for p in (Path(sys.executable).parent / "chrome-extension", base / "chrome-extension",
                  Path(__file__).resolve().parent.parent / "chrome-extension"):
            if p.exists():
                os.startfile(str(p))  # noqa
                return
        QMessageBox.warning(self, APP_NAME, "Extension folder not found. Reinstall the app.")

    def _save_key(self):
        k = self.key_edit.text().strip()
        if k:
            self.gemini_key_saved.emit(k)
            self.key_edit.clear()
            self.key_edit.setPlaceholderText("Key saved (paste a new one to replace)")
            self.gemini_result_label.setText("Key saved. Click Test.")

    def _fill_models(self, models):
        cur = self.s.get("gemini_model") or ""
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        self.model_combo.addItems(models)
        if cur and cur in models:
            self.model_combo.setCurrentText(cur)
        elif models:
            self.model_combo.setCurrentIndex(0)
            self._set("gemini_model", models[0])
        self.model_combo.blockSignals(False)

    def _send_text(self):
        t = self.chat_input.text().strip()
        if t:
            self.chat_input.clear()
            self.text_command.emit(t)

    def _clear_chat(self):
        if QMessageBox.question(self, APP_NAME, "Clear the whole chat history?") == QMessageBox.StandardButton.Yes:
            self.chat_view.clear()
            self.clear_chat.emit()

    def load_chat(self, items):
        for it in items:
            self._show_chat_item(it)

    def _show_chat_item(self, it):
        who, text = it.get("who"), html.escape(it.get("text", "")).replace("\n", "<br>")
        when = it.get("t", "")[11:16]
        meta = []
        for k, label in (("lang", ""), ("stt_ms", "heard in {} ms"), ("gemini_ms", "Gemini {} ms"),
                         ("via", "by {}")):
            v = it.get(k)
            if v is not None:
                meta.append(label.format(v) if label else str(v))
        info = f"{when}" + (" · " + " · ".join(meta) if meta else "")
        if who == "you":
            bubble = (f'<table width="100%"><tr><td width="25%"></td><td align="right">'
                      f'<div style="background:#3a7afe;color:white;padding:8px;border-radius:10px">{text}</div>'
                      f'<span style="color:#888;font-size:11px">You · {info}</span></td></tr></table>')
        elif who == "action":
            bubble = (f'<p align="center" style="color:#5a6475;font-size:12px">⚙ {text}'
                      f' <span style="color:#aaa">{when}</span></p>')
        else:
            bubble = (f'<table width="100%"><tr><td align="left">'
                      f'<div style="background:white;color:#1f2430;padding:8px;border-radius:10px">{text}</div>'
                      f'<span style="color:#888;font-size:11px">Jarvis · {info}</span></td>'
                      f'<td width="25%"></td></tr></table>')
        self.chat_view.append(bubble)
        sb = self.chat_view.verticalScrollBar()
        sb.setValue(sb.maximum())

    # ---------------- status
    def _status_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        self.state = QLabel("Starting…")
        self.state.setStyleSheet("font-size:15px;font-weight:bold")
        self.usage = QLabel("")
        row = QHBoxLayout()
        talk = QPushButton(f"🎙 Talk to Jarvis  ({self.s.get('hotkey_command')})")
        dic = QPushButton(f"⌨ Dictate  ({self.s.get('hotkey_dictate')})")
        talk.clicked.connect(self.talk_clicked)
        dic.clicked.connect(self.dictate_clicked)
        row.addWidget(talk)
        row.addWidget(dic)
        self.log = QListWidget()
        lay.addWidget(self.state)
        lay.addWidget(self.usage)
        lay.addLayout(row)
        lay.addWidget(QLabel("Activity:"))
        lay.addWidget(self.log)
        return w

    def add_log(self, text):
        self.log.insertItem(0, text)
        while self.log.count() > 300:
            self.log.takeItem(self.log.count() - 1)

    # ---------------- settings
    def _settings_tab(self):
        w = QWidget()
        f = QFormLayout(w)
        self._fields = {}

        def combo(key, options, label):
            c = QComboBox()
            c.addItems(options)
            c.setCurrentText(str(self.s.get(key)))
            c.currentTextChanged.connect(lambda v: self._set(key, v))
            f.addRow(label, c)

        def text(key, label):
            e = QLineEdit(str(self.s.get(key)))
            e.editingFinished.connect(lambda: self._set(key, e.text().strip()))
            f.addRow(label, e)

        def check(key, label):
            c = QCheckBox()
            c.setChecked(bool(self.s.get(key)))
            c.toggled.connect(lambda v: self._set(key, v))
            f.addRow(label, c)

        def spin(key, label, lo, hi):
            sp = QSpinBox()
            sp.setRange(lo, hi)
            sp.setValue(int(self.s.get(key)))
            sp.valueChanged.connect(lambda v: self._set(key, v))
            f.addRow(label, sp)

        text("user_title", "What Jarvis calls you")
        jb = QCheckBox("Jervis does website-only tasks in its own background Chrome window (needs the extension)")
        jb.setChecked(bool(self.s.get("jervis_background")))
        jb.toggled.connect(lambda v: self._set("jervis_background", v))
        f.addRow("Jervis", jb)
        combo("response_mode", ["both", "popup", "voice"], "Jarvis replies (pop-up / voice / both)")
        combo("jarvis_style", ["apni", "tumi", "tui"], "Jarvis talks to you with")
        combo("reply_language", ["bn", "en"], "Reply language")
        combo("claude_opens", ["app", "browser"], "'Claude khulo' opens")
        check("greet_on_start", "Say hello at startup")
        check("start_with_windows", "Start with Windows")
        check("voice_confirm", "Answer confirmations by voice (haan / na)")
        text("hotkey_command", "Talk hotkey (restart app)")
        text("hotkey_dictate", "Dictation hotkey (restart app)")
        spin("confirm_timeout", "Confirmation timeout (s)", 5, 120)
        check("monitor_enabled", "Show usage box when over limits")
        spin("monitor_cpu", "CPU limit (%)", 1, 100)
        spin("monitor_gpu", "GPU limit (%)", 1, 100)
        spin("monitor_npu", "NPU limit (%)", 1, 100)
        spin("monitor_ram_mb", "RAM limit (MB)", 100, 16000)
        return w

    def _set(self, key, value):
        self.s.set(key, value)
        self.settings_changed.emit()

    # ---------------- memory
    def _memory_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel("Saved items. Say e.g. 'Rishi vai er drive link khulo', 'amar roll number type koro', "
                             "'Sudipto ke msg dao …'. Contacts: value = WhatsApp number with country code."))
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Name", "Other names (comma)", "Type", "Value (link / path / text / number)"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        for it in self.mem.items:
            self._add_row(it)
        row = QHBoxLayout()
        add, rem, save = QPushButton("Add"), QPushButton("Remove selected"), QPushButton("Save")
        add.clicked.connect(lambda: self._add_row({"name": "", "aliases": [], "type": "link", "value": ""}))
        rem.clicked.connect(lambda: [self.table.removeRow(r.row()) for r in
                                     sorted(self.table.selectionModel().selectedRows(), key=lambda x: -x.row())])
        save.clicked.connect(self._save_memory)
        for b in (add, rem, save):
            row.addWidget(b)
        lay.addWidget(self.table)
        lay.addLayout(row)
        return w

    def reload_memory(self):
        self.table.setRowCount(0)
        for it in self.mem.items:
            self._add_row(it)

    def _add_row(self, it):
        r = self.table.rowCount()
        self.table.insertRow(r)
        self.table.setItem(r, 0, QTableWidgetItem(it.get("name", "")))
        self.table.setItem(r, 1, QTableWidgetItem(", ".join(it.get("aliases", []))))
        c = QComboBox()
        c.addItems(TYPES)
        c.setCurrentText(it.get("type", "link"))
        self.table.setCellWidget(r, 2, c)
        self.table.setItem(r, 3, QTableWidgetItem(str(it.get("value", ""))))

    def _save_memory(self):
        items = []
        for r in range(self.table.rowCount()):
            name = (self.table.item(r, 0).text() if self.table.item(r, 0) else "").strip()
            if not name:
                continue
            aliases = [a.strip() for a in (self.table.item(r, 1).text() if self.table.item(r, 1) else "").split(",")
                       if a.strip()]
            items.append({"name": name, "aliases": aliases, "type": self.table.cellWidget(r, 2).currentText(),
                          "value": (self.table.item(r, 3).text() if self.table.item(r, 3) else "").strip()})
        self.mem.items = items
        self.mem.save()
        QMessageBox.information(self, APP_NAME, f"Saved {len(items)} items.")

    # ---------------- phone
    def _phone_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel("<h3>Rongon's Remote (phone app)</h3>"
                             "Talk to Jarvis from your phone, type on the PC by voice, and see this chat on the phone. "
                             "The phone and PC must be on the same Wi-Fi.<br><br>"
                             "<b>First time:</b> open the phone app, pick this PC, and type the code below. "
                             "If Windows asks about the firewall, allow <b>Private networks</b>."))
        self.phone_code = QLabel("")
        self.phone_code.setStyleSheet("font-size:34px;font-weight:bold;letter-spacing:6px;color:#3a7afe")
        self.phone_code.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.phone_info = QLabel("")
        self.phone_info.setWordWrap(True)
        self.phone_status = QLabel("No phone connected")
        self.phone_status.setStyleSheet("font-weight:bold")
        row = QHBoxLayout()
        new, forget = QPushButton("New code"), QPushButton("Unpair all phones")
        new.clicked.connect(self.new_code_clicked)
        forget.clicked.connect(lambda: QMessageBox.question(self, APP_NAME, "Unpair all phones? They will need a new "
                               "code.") == QMessageBox.StandardButton.Yes and self.forget_phones_clicked.emit())
        row.addWidget(new)
        row.addWidget(forget)
        row.addStretch()
        lay.addWidget(QLabel("Pairing code:"))
        lay.addWidget(self.phone_code)
        lay.addWidget(self.phone_info)
        lay.addWidget(self.phone_status)
        lay.addLayout(row)
        lay.addWidget(QLabel("<h3>Always listening — say “Jarvis”</h3>In the phone app, turn on <b>👂 Always listen</b>. "
                             "The phone mic then stays on (also with the screen off) and Jarvis wakes up when you say "
                             "<b>“Jarvis …”</b>. Saying “Jarvis” during a screen task stops it. Only the word “Jarvis” is "
                             "checked on this PC (offline); nothing goes to Gemini before you say it."))
        wcb = QCheckBox("Listen for “Jarvis” when the phone streams its mic")
        wcb.setChecked(bool(self.s.get("wake_enabled")))
        wcb.toggled.connect(lambda v: self._set("wake_enabled", v))
        self.wake_info = QLabel("Wake word: not active")
        self.wake_info.setStyleSheet("font-weight:bold")
        lay.addWidget(wcb)
        lay.addWidget(self.wake_info)
        lay.addStretch()
        self.phone_count.connect(lambda n: self.phone_status.setText(
            "No phone connected" if n == 0 else f"📱 {n} phone{'s' if n > 1 else ''} connected"))
        return w

    def set_wake_info(self, text):
        self.wake_info.setText(text)

    def set_phone_info(self, name, ips, code):
        self.phone_code.setText(code)
        self.phone_info.setText(f"PC name: {name}\nPC address (if the phone can't find it): "
                                f"{', '.join(ips) or 'unknown'}  ·  port 8765")

    # ---------------- models
    def _models_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel("Import your voice ZIP from Kaggle (rongon_voice_models.zip).\n"
                             "Only the needed files are copied. The ZIP can be deleted afterwards.\n"
                             "(The local command model is not used any more — Gemini does that job now.)"))
        btn = QPushButton("Import model ZIP…")
        btn.clicked.connect(self._pick_zip)
        self.progress = QProgressBar()
        self.models_info = QLabel("")
        self.models_info.setWordWrap(True)
        lay.addWidget(btn)
        lay.addWidget(self.progress)
        lay.addWidget(self.models_info)
        old = QPushButton("Delete old command + speech models (frees disk space)")
        old.clicked.connect(self._delete_old_models)
        lay.addWidget(old)
        lay.addStretch()
        return w

    def _pick_zip(self):
        path, _ = QFileDialog.getOpenFileName(self, "Select model ZIP", "", "ZIP files (*.zip)")
        if path:
            self.import_clicked.emit(path)

    def _delete_old_models(self):
        import shutil
        from .config import LLM_DIR, WHISPER_DIR
        size = sum(f.stat().st_size for d in (LLM_DIR, WHISPER_DIR) for f in d.rglob("*") if f.is_file())
        if size == 0:
            return QMessageBox.information(self, APP_NAME, "Nothing to delete.")
        if QMessageBox.question(self, APP_NAME, f"Delete the old local command model and Whisper files "
                                f"({size / 1e9:.1f} GB)? They are not used in this version.") \
                != QMessageBox.StandardButton.Yes:
            return
        for d in (LLM_DIR, WHISPER_DIR):
            shutil.rmtree(d, ignore_errors=True)
            d.mkdir(parents=True, exist_ok=True)
        QMessageBox.information(self, APP_NAME, "Deleted.")

    def show_models(self, voices, llms):
        self.models_info.setText("Voices: " + (", ".join(voices) or "none"))

    # ---------------- about
    def _about_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        txt = f"<h2>{APP_NAME}</h2><p>Version {VERSION}</p><h3>What's new</h3>"
        for ver, items in WHATS_NEW.items():
            txt += f"<b>v{ver}</b><ul>" + "".join(f"<li>{i}</li>" for i in items) + "</ul>"
        lab = QLabel(txt)
        lab.setWordWrap(True)
        lay.addWidget(lab)
        lay.addStretch()
        return w

    def closeEvent(self, e):  # closing the window keeps Jarvis running in the tray
        e.ignore()
        self.hide()
