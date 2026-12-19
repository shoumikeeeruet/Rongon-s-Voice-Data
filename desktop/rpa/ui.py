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
        lay.addWidget(self.chat_state)
        lay.addWidget(self.chat_view, 1)
        lay.addLayout(row)
        self.chat_item.connect(self._show_chat_item)
        return w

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
        for k, label in (("lang", ""), ("stt_ms", "heard in {} ms"), ("llm_ms", "understood in {} ms"),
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
        combo("jarvis_style", ["apni", "tumi", "tui"], "Jarvis talks to you with")
        combo("reply_language", ["bn", "en"], "Reply language")
        combo("claude_opens", ["app", "browser"], "'Claude khulo' opens")
        check("greet_on_start", "Say hello at startup")
        check("start_with_windows", "Start with Windows")
        check("voice_confirm", "Answer confirmations by voice (haan / na)")
        text("hotkey_command", "Talk hotkey (restart app)")
        text("hotkey_dictate", "Dictation hotkey (restart app)")
        combo("whisper_model", ["tiny", "base", "small", "medium"], "Speech model (restart app)")
        combo("llm_variant", ["int4", "int8"], "Command model (restart app)")
        combo("llm_device", ["AUTO", "NPU", "GPU", "CPU"], "Command model runs on (restart app)")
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
        lay.addStretch()
        self.phone_count.connect(lambda n: self.phone_status.setText(
            "No phone connected" if n == 0 else f"📱 {n} phone{'s' if n > 1 else ''} connected"))
        return w

    def set_phone_info(self, name, ips, code):
        self.phone_code.setText(code)
        self.phone_info.setText(f"PC name: {name}\nPC address (if the phone can't find it): "
                                f"{', '.join(ips) or 'unknown'}  ·  port 8765")

    # ---------------- models
    def _models_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel("Import the ZIPs you downloaded from Kaggle:\n"
                             "• rongon_voice_models.zip (your voice)\n• jarvis_cmd_models.zip (command model)\n"
                             "Only the needed files are copied. The ZIPs can be deleted afterwards."))
        btn = QPushButton("Import model ZIP…")
        btn.clicked.connect(self._pick_zip)
        self.progress = QProgressBar()
        self.models_info = QLabel("")
        self.models_info.setWordWrap(True)
        lay.addWidget(btn)
        lay.addWidget(self.progress)
        lay.addWidget(self.models_info)
        lay.addStretch()
        return w

    def _pick_zip(self):
        path, _ = QFileDialog.getOpenFileName(self, "Select model ZIP", "", "ZIP files (*.zip)")
        if path:
            self.import_clicked.emit(path)

    def show_models(self, voices, llms):
        self.models_info.setText("Voices: " + (", ".join(voices) or "none") + "\nCommand models: "
                                 + (", ".join(llms) or "none"))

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
