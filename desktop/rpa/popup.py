"""Jarvis's reply bubble: a small see-through box above the tray that updates in place
("শুনছি…" -> "একটু অপেক্ষা করো…" -> "ক্রোম খুলছি" -> "হয়ে গেছে ✓"). Never takes keyboard focus."""
from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget


class ResponsePopup(QWidget):
    def __init__(self):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint |
                         Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        box = QWidget(self)
        box.setObjectName("box")
        box.setStyleSheet("#box{background:rgba(22,27,38,215);border-radius:14px;border:1px solid rgba(255,255,255,40)}")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(14, 10, 14, 12)
        self.head = QLabel("🤖 Jarvis")
        self.head.setStyleSheet("color:#8fb3ff;font-size:12px;font-weight:bold;background:transparent")
        self.text = QLabel("")
        self.text.setWordWrap(True)
        self.text.setStyleSheet("color:white;font-size:15px;background:transparent")
        self.text.setFont(QGuiApplication.font())
        lay.addWidget(self.head)
        lay.addWidget(self.text)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(box)
        self.setFixedWidth(340)
        self.hide_timer = QTimer(self, singleShot=True, timeout=self.hide)

    def show_text(self, text, final=False):
        self.text.setText(text)
        self.adjustSize()
        g = QGuiApplication.primaryScreen().availableGeometry()
        self.move(g.right() - self.width() - 14, g.bottom() - self.height() - 70)  # above the usage box
        if not self.isVisible():
            self.show()
        self.raise_()
        self.hide_timer.start(5000 if final else 25000)

    def mousePressEvent(self, e):
        self.hide()
