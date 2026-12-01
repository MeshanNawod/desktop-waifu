""""Add a 3D model" dialog: pick a .vrm / .fbx file, or paste a direct link to a .vrm. Shows the model's license."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QProgressBar, QPushButton, QVBoxLayout)

from .. import model_import as mi
from ..workers import run_async

FREE_SOURCES = [
    ("VRoid Hub", "https://hub.vroid.com/en/models?is_downloadable=true",
     "free avatars; check each one's \"Use as avatar\" conditions"),
    ("VRoid Studio", "https://vroid.com/en/studio", "make your own character for free (exports .vrm)"),
    ("VRM sample models", "https://vrm.dev/en/samples/", "official samples you may use"),
]


class AddModel(QDialog):
    imported = Signal(str)          # path of the new model, ready for choose_character

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Add a 3D character")
        self.setMinimumWidth(560)
        self._pending: Path | None = None      # file waiting for the license OK
        self._is_temp = False
        v = QVBoxLayout(self)
        v.addWidget(QLabel("<h2>Add a 3D character ♡</h2>"
                           "Use a <b>.vrm</b> avatar for the best result: it walks, poses, makes faces and shows "
                           "all nine feelings. An <b>.fbx</b> model works too, but it stays in the pose it was made in."))
        src = QLabel("Free places to get one: " + " · ".join(
            f"<a href='{u}'>{n}</a> <span style='color:gray'>({d})</span>" for n, u, d in FREE_SOURCES))
        src.setWordWrap(True)
        src.setOpenExternalLinks(True)
        v.addWidget(src)

        row = QHBoxLayout()
        pick = QPushButton("📁 Choose a file on this PC…")
        pick.clicked.connect(self._pick)
        row.addWidget(pick)
        row.addStretch(1)
        v.addLayout(row)

        v.addWidget(QLabel("…or paste a direct download link to a .vrm file:"))
        row = QHBoxLayout()
        self.url = QLineEdit()
        self.url.setPlaceholderText("https://example.com/my-character.vrm")
        self.dl = QPushButton("⬇ Download")
        self.dl.clicked.connect(self._download)
        row.addWidget(self.url, 1)
        row.addWidget(self.dl)
        v.addLayout(row)
        self.bar = QProgressBar()
        self.bar.hide()
        v.addWidget(self.bar)

        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        v.addWidget(line)
        self.info = QLabel("")
        self.info.setWordWrap(True)
        self.info.setTextFormat(Qt.TextFormat.RichText)
        self.info.setOpenExternalLinks(True)
        v.addWidget(self.info)
        self.ok_rights = QCheckBox("I'm allowed to use this model (I made it, or its license lets me use it)")
        self.ok_rights.hide()
        self.ok_rights.toggled.connect(lambda on: self.add.setEnabled(on))
        v.addWidget(self.ok_rights)
        row = QHBoxLayout()
        row.addStretch(1)
        self.add = QPushButton("Add her")
        self.add.setEnabled(False)
        self.add.hide()
        self.add.clicked.connect(self._add)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        row.addWidget(self.add)
        row.addWidget(close)
        v.addLayout(row)

    # ------------------------------------------------------------ steps
    def _pick(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Choose a 3D character", str(Path.home() / "Downloads"),
                                              "3D characters (*.vrm *.fbx)")
        if path:
            self._review(Path(path), temp=False)

    def _download(self) -> None:
        url = self.url.text().strip()
        if not url:
            return
        self.dl.setEnabled(False)
        self.bar.setRange(0, 0)
        self.bar.show()
        self.info.setText("Downloading…")

        def done(path) -> None:
            self.dl.setEnabled(True)
            self.bar.hide()
            self._review(Path(path), temp=True)

        def failed(msg: str) -> None:
            self.dl.setEnabled(True)
            self.bar.hide()
            self.info.setText(f"<span style='color:#c2185b'>{msg.split(': ', 1)[-1]}</span>")

        run_async(lambda: mi.download(url), done, failed)

    def _review(self, path: Path, temp: bool) -> None:
        self._cleanup()
        self._pending, self._is_temp = path, temp
        try:
            if path.suffix.lower() == ".vrm":
                meta = mi.vrm_meta(path)
                self.info.setText(mi.describe(meta))
            else:
                self.info.setText(f"<b>{path.name}</b><br>FBX files don't say who may use them. Check the license "
                                  "where you got it (for example the store page) before adding it.")
        except mi.ImportError_ as e:
            self.info.setText(f"<span style='color:#c2185b'>{e}</span>")
            self._cleanup()
            return
        self.ok_rights.setChecked(False)
        self.ok_rights.show()
        self.add.show()
        self.add.setEnabled(False)

    def _add(self) -> None:
        if not self._pending:
            return
        try:
            dst = mi.import_file(self._pending)
        except mi.ImportError_ as e:
            self.info.setText(f"<span style='color:#c2185b'>{e}</span>")
            return
        except OSError as e:
            self.info.setText(f"<span style='color:#c2185b'>Couldn't copy the model: {e}</span>")
            return
        self._cleanup()
        self.imported.emit(str(dst))
        self.accept()

    def _cleanup(self) -> None:
        if self._pending and self._is_temp:
            self._pending.unlink(missing_ok=True)
        self._pending, self._is_temp = None, False

    def done(self, r: int) -> None:   # noqa: D401 (Qt override)
        self._cleanup()
        super().done(r)

    @staticmethod
    def open_folder() -> None:
        mi.USER_MODELS.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(mi.USER_MODELS)))
