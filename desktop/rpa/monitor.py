"""Measures this app's own CPU / GPU / NPU / RAM use and shows a see-through box above the tray when over limits."""
import logging
import os
import re
import time

import psutil
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

log = logging.getLogger("monitor")


class Usage:
    """Per-process GPU/NPU from Windows 'GPU Engine' counters (same data Task Manager uses)."""

    def __init__(self):
        self.proc = psutil.Process(os.getpid())
        self.proc.cpu_percent(None)
        self.ncpu = psutil.cpu_count() or 1
        self._pdh = None
        self._query = None
        self._counters = {}
        self._last_expand = 0
        self._npu_luids = set()
        try:
            import win32pdh
            self._pdh = win32pdh
        except Exception:
            pass

    def _procs(self):
        try:
            return [self.proc] + self.proc.children(recursive=True)
        except Exception:
            return [self.proc]

    def cpu_ram(self):
        cpu, ram = 0.0, 0
        for p in self._procs():
            try:
                cpu += p.cpu_percent(None)
                ram += p.memory_info().rss
            except Exception:
                pass
        return cpu / self.ncpu, ram / (1024 * 1024)

    def _expand(self):
        pdh = self._pdh
        all_paths = pdh.ExpandCounterPath(r"\GPU Engine(*)\Utilization Percentage")
        # adapters whose engines are all 'Compute' are treated as the NPU
        types = {}
        for path in all_paths:
            m = re.search(r"luid_(0x[0-9a-fA-F]+_0x[0-9a-fA-F]+).*engtype_([^)]*)\)", path)
            if m:
                types.setdefault(m.group(1), set()).add(m.group(2))
        self._npu_luids = {l for l, t in types.items() if t and all("compute" in x.lower() for x in t)}
        pids = {p.pid for p in self._procs()}
        if self._query:
            try:
                pdh.CloseQuery(self._query)
            except Exception:
                pass
        self._query = pdh.OpenQuery()
        self._counters = {}
        for path in all_paths:
            m = re.search(r"pid_(\d+)_luid_(0x[0-9a-fA-F]+_0x[0-9a-fA-F]+)", path)
            if m and int(m.group(1)) in pids:
                self._counters[path] = (pdh.AddCounter(self._query, path), m.group(2) in self._npu_luids)
        pdh.CollectQueryData(self._query)
        self._last_expand = time.time()

    def gpu_npu(self):
        if not self._pdh:
            return None, None
        try:
            if time.time() - self._last_expand > 10 or not self._query:
                self._expand()
                time.sleep(0.2)
            pdh = self._pdh
            pdh.CollectQueryData(self._query)
            gpu = npu = 0.0
            for h, is_npu in self._counters.values():
                try:
                    v = pdh.GetFormattedCounterValue(h, pdh.PDH_FMT_DOUBLE)[1]
                except Exception:
                    continue
                if is_npu:
                    npu = max(npu, v)
                else:
                    gpu = max(gpu, v)
            return min(gpu, 100.0), (min(npu, 100.0) if self._npu_luids else None)
        except Exception:
            log.debug("gpu counters failed", exc_info=True)
            return None, None


class Overlay(QWidget):
    def __init__(self, settings):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool | Qt.WindowType.WindowTransparentForInput)
        self.s = settings
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.usage = Usage()
        self.parts = []
        self.high_since = None
        self.low_since = None
        self.latest = {}
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(1500)

    def tick(self):
        cpu, ram = self.usage.cpu_ram()
        gpu, npu = self.usage.gpu_npu()
        self.latest = {"cpu": cpu, "gpu": gpu, "npu": npu, "ram": ram}
        over = {"cpu": cpu > self.s.get("monitor_cpu"), "gpu": (gpu or 0) > self.s.get("monitor_gpu"),
                "npu": (npu or 0) > self.s.get("monitor_npu"), "ram": ram > self.s.get("monitor_ram_mb")}
        now = time.time()
        if any(over.values()) and self.s.get("monitor_enabled"):
            self.low_since = None
            self.high_since = self.high_since or now
            if now - self.high_since >= 2:  # ignore 1-second spikes from each command
                self.parts = [
                    (f"CPU {cpu:.0f}%", over["cpu"]),
                    (f"GPU {gpu:.0f}%" if gpu is not None else "GPU —", over["gpu"]),
                    (f"NPU {npu:.0f}%" if npu is not None else "NPU —", over["npu"]),
                    (f"RAM {ram / 1024:.1f} GB" if ram >= 1024 else f"RAM {ram:.0f} MB", over["ram"]),
                ]
                self._place()
                self.show()
                self.update()
        else:
            self.high_since = None
            self.low_since = self.low_since or now
            if self.isVisible() and now - self.low_since >= 5:
                self.hide()

    def _place(self):
        scr = QGuiApplication.primaryScreen().availableGeometry()
        w, h = 430, 34
        self.setGeometry(scr.right() - w - 12, scr.bottom() - h - 10, w, h)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QColor(0, 0, 0, 110))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(self.rect(), 10, 10)
        f = QFont("Segoe UI", 10, QFont.Weight.DemiBold)
        x = 12
        for text, warn in self.parts:
            path = QPainterPath()
            path.addText(x, 22, f, text + ("  ⚠" if warn else ""))
            p.setPen(QPen(QColor(0, 0, 0, 200), 3))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 196, 0) if warn else QColor(255, 255, 255))
            p.drawPath(path)
            x += int(path.boundingRect().width()) + 18
