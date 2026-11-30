"""First-run "Set up her brain" dialog, for anyone who installs her from GitHub.

Two ways to give her a brain (both can be set up; then the local model leads and Gemini is the backup):
  * Free & private, on this PC: installs Ollama (official winget package), starts it and downloads an
    open-source model that suits the PC (by RAM). An existing LM Studio server can be used instead.
  * Google Gemini, online: paste a free API key (checked before saving).
"""
from __future__ import annotations

import ctypes
import shutil
import subprocess
import time

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont
from PySide6.QtWidgets import (QComboBox, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QProgressBar,
                               QPushButton, QVBoxLayout)

from ..config import Config
from ..local_ai import OllamaEngine
from ..workers import run_async


def total_ram_gb() -> float:
    class MEMSTAT(ctypes.Structure):
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong), ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong), ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong), ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
    try:
        m = MEMSTAT()
        m.dwLength = ctypes.sizeof(MEMSTAT)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return m.ullTotalPhys / 1024 ** 3
    except Exception:
        return 8.0


MODELS = [  # (ollama tag, label, minimum RAM GB)
    ("gemma3:4b", "Gemma 3 4B: smart, can see pictures (~3.3 GB download)", 8),
    ("qwen3:4b", "Qwen 3 4B: very smart for its size (~2.6 GB)", 8),
    ("llama3.2:3b", "Llama 3.2 3B: fast and light (~2 GB)", 6),
    ("gemma3:1b", "Gemma 3 1B: tiny, for older PCs (~0.8 GB)", 4),
    ("gemma3:12b", "Gemma 3 12B: best quality, needs a strong PC (~8 GB)", 24),
]


class BrainSetup(QDialog):
    finished_setup = Signal()

    def __init__(self, cfg: Config, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.setWindowTitle(f"Give {cfg.name} a brain")
        self.setMinimumWidth(560)
        self.eng = OllamaEngine(cfg.ollama_url, cfg.local_model, "ollama", cfg.lmstudio_url)
        v = QVBoxLayout(self)
        title = QLabel(f"<h2>Give {cfg.name} a brain ♡</h2>"
                       "Choose how she thinks. You can set up both: then the model on your PC is her brain "
                       "and Gemini is only a backup.")
        title.setWordWrap(True)
        v.addWidget(title)

        # ---------------- local, private
        box = QFrame()
        box.setFrameShape(QFrame.Shape.StyledPanel)
        lv = QVBoxLayout(box)
        lv.addWidget(QLabel("<b>🖥 Free &amp; private: an open-source AI on this PC</b><br>"
                            "Works offline, nothing leaves your computer. Needs a few GB of disk."))
        self.model = QComboBox()
        ram = total_ram_gb()
        best = next((i for i, (_t, _l, need) in enumerate(MODELS) if ram >= need), len(MODELS) - 2)
        for tag, label, need in MODELS:
            self.model.addItem(label + ("" if ram >= need else "  (needs more RAM)"), tag)
        self.model.setCurrentIndex(best)
        row = QHBoxLayout()
        row.addWidget(QLabel(f"Model (your PC has {ram:.0f} GB RAM):"))
        row.addWidget(self.model, 1)
        lv.addLayout(row)
        row = QHBoxLayout()
        self.local_btn = QPushButton("Install && download")
        self.local_btn.clicked.connect(self._setup_local)
        self.lms_btn = QPushButton("I use LM Studio")
        self.lms_btn.clicked.connect(self._use_lmstudio)
        row.addWidget(self.local_btn)
        row.addWidget(self.lms_btn)
        row.addStretch(1)
        lv.addLayout(row)
        self.progress = QProgressBar()
        self.progress.setVisible(False)
        lv.addWidget(self.progress)
        self.local_status = QLabel("")
        self.local_status.setWordWrap(True)
        self.local_status.setOpenExternalLinks(True)
        lv.addWidget(self.local_status)
        v.addWidget(box)

        # ---------------- Gemini
        box = QFrame()
        box.setFrameShape(QFrame.Shape.StyledPanel)
        gv = QVBoxLayout(box)
        gv.addWidget(QLabel("<b>☁ Google Gemini (online)</b><br>Very smart, needs internet and a free API key."))
        row = QHBoxLayout()
        self.key = QLineEdit(cfg.api_key)
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setPlaceholderText("Paste your Gemini API key")
        get = QPushButton("Get a free key")
        get.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("https://aistudio.google.com/apikey")))
        self.key_btn = QPushButton("Check && save")
        self.key_btn.clicked.connect(self._save_key)
        row.addWidget(self.key, 1)
        row.addWidget(get)
        row.addWidget(self.key_btn)
        gv.addLayout(row)
        self.key_status = QLabel("")
        self.key_status.setWordWrap(True)
        gv.addWidget(self.key_status)
        v.addWidget(box)
        if cfg.local_only:
            box.setEnabled(False)
            self.key_status.setText("🔒 Local AI only is on (Privacy menu), so she won't use the cloud.")

        done = QPushButton("Done")
        done.clicked.connect(self._finish)
        f = done.font()
        f.setBold(True)
        done.setFont(f)
        v.addWidget(done, alignment=Qt.AlignmentFlag.AlignRight)
        QTimer.singleShot(200, self._refresh)

    # ------------------------------------------------------------------ status
    def _refresh(self) -> None:
        def work():
            return OllamaEngine.installed(), self.eng.running(), self.eng.models()

        def done(res):
            inst, running, models = res
            if models:
                self.local_status.setText("✅ Ollama is running. Models on this PC: " + ", ".join(models))
            elif inst:
                self.local_status.setText("Ollama is installed. Click <b>Install &amp; download</b> to get a model.")
            else:
                self.local_status.setText("Ollama isn't installed yet. <b>Install &amp; download</b> sets everything "
                                          "up (from the official winget package), or get it at "
                                          '<a href="https://ollama.com/download">ollama.com/download</a>.')
        run_async(work, done, lambda m: None)

    # ------------------------------------------------------------------ local
    def _setup_local(self) -> None:
        tag = self.model.currentData()
        self.local_btn.setEnabled(False)
        self.progress.setVisible(True)
        self.progress.setRange(0, 0)
        self._msg = "Getting ready…"
        self._frac = -1.0
        timer = QTimer(self)

        def tick():
            self.local_status.setText(self._msg)
            if self._frac >= 0:
                self.progress.setRange(0, 1000)
                self.progress.setValue(int(self._frac * 1000))
        timer.timeout.connect(tick)
        timer.start(250)
        eng = self.eng

        def work():
            if not OllamaEngine.installed():
                if not shutil.which("winget"):
                    raise RuntimeError("winget isn't available. Install Ollama from ollama.com/download, then try again.")
                self._msg = "Installing Ollama… (a few minutes, about 1 GB)"
                rc = subprocess.run(["winget", "install", "--id", "Ollama.Ollama", "-e", "--source", "winget",
                                     "--accept-package-agreements", "--accept-source-agreements", "--silent"],
                                    capture_output=True, text=True, creationflags=0x08000000).returncode
                if rc != 0 and not OllamaEngine.installed():
                    raise RuntimeError(f"Installing Ollama failed (winget code {rc}). Try ollama.com/download.")
            self._msg = "Starting Ollama…"
            eng.start_server()
            for _ in range(40):
                if eng.running():
                    break
                time.sleep(0.5)
            if not eng.running():
                raise RuntimeError("Ollama didn't start. Open the Ollama app once, then try again.")
            names = eng.models()
            if tag not in names and f"{tag}:latest" not in names:
                def prog(status, frac):
                    self._msg = f"Downloading {tag}: {status}"
                    self._frac = frac
                eng.pull(tag, prog)
            return tag

        def done(t):
            timer.stop()
            self.progress.setRange(0, 1000)
            self.progress.setValue(1000)
            c = self.cfg
            c.local_backend, c.local_model, c.ai_engine = "ollama", t, "local_first"
            c.save()
            self.local_status.setText(f"✅ Ready! {c.name} now thinks with <b>{t}</b> on your PC.")
            self.local_btn.setEnabled(True)

        def fail(m):
            timer.stop()
            self.progress.setVisible(False)
            self.local_status.setText(f"⚠ {m}")
            self.local_btn.setEnabled(True)
        run_async(work, done, fail)

    def _use_lmstudio(self) -> None:
        eng = OllamaEngine(self.cfg.ollama_url, "", "lmstudio", self.cfg.lmstudio_url)

        def done(models):
            if models:
                c = self.cfg
                c.local_backend, c.local_model, c.ai_engine = "lmstudio", "", "local_first"
                c.save()
                self.local_status.setText(f"✅ Using LM Studio (model: {models[0]}).")
            else:
                self.local_status.setText("LM Studio isn't serving yet: open LM Studio, load a model, and start the "
                                          "server in the Developer tab (localhost:1234). Then click again.")
        run_async(eng.models, done, lambda m: self.local_status.setText(f"⚠ {m}"))

    # ------------------------------------------------------------------ Gemini
    def _save_key(self) -> None:
        key = self.key.text().strip()
        if not key:
            return
        self.key_status.setText("Checking your key…")
        self.key_btn.setEnabled(False)

        def work():
            from google import genai
            client = genai.Client(api_key=key)
            next(iter(client.models.list()), None)        # a cheap call that fails on a bad key
            return True

        def done(_):
            self.cfg.api_key = key
            if self.cfg.ai_engine not in ("local_first", "auto", "gemini"):
                self.cfg.ai_engine = "local_first"
            self.cfg.save()
            self.key_status.setText("✅ Key works and is saved on this PC.")
            self.key_btn.setEnabled(True)

        def fail(m):
            self.key_status.setText("⚠ That key didn't work (check it, or your internet). " + str(m)[:120])
            self.key_btn.setEnabled(True)
        run_async(work, done, fail)

    def _finish(self) -> None:
        self.finished_setup.emit()
        self.accept()
