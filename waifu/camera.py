"""Webcam awareness: local face/presence detection + on-demand snapshots for Gemini vision.

Presence, where your face is and whether you are smiling are worked out locally, a few times a second, so she
can look at you, smile back and notice when you lean in. Frames never
leave the PC unless she is asked to look ("look at me", "what is this?") or greets you
when you come back, and then a single JPEG goes to Gemini.
"""
from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, Signal

log = logging.getLogger(__name__)
CASCADE = Path(__file__).resolve().parent.parent / "assets" / "models" / "haarcascade_frontalface_default.xml"
SMILE = CASCADE.with_name("haarcascade_smile.xml")    # by Oscar Deniz Suarez / M. Castrillon-Santana (BSD licence)


class CameraWatcher(QObject):
    presence_changed = Signal(bool)    # True when your face appears, False when you've been gone a while
    face_moved = Signal(float, float, float)   # face centre x, y (0..1 of the camera image) and width (0..1)
    smile_changed = Signal(bool)       # you started / stopped smiling
    started = Signal()
    stopped = Signal()
    error = Signal(str)

    def __init__(self, index: int = 0, interval: float = 0.3, absent_after: float = 20.0):
        super().__init__()
        self.index = index
        self.interval = interval
        self.absent_after = absent_after
        self.present = False
        self.last_seen = 0.0
        self.faces = 0
        self.smiling = False
        self._smiles: list[bool] = []
        self._frame = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.running:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="webcam", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
        self._thread = None
        with self._lock:
            self._frame = None

    def _loop(self) -> None:
        try:
            import cv2
        except Exception as e:  # noqa: BLE001
            self.error.emit(f"OpenCV unavailable: {e}")
            return
        cap = cv2.VideoCapture(self.index, cv2.CAP_DSHOW)
        if not cap.isOpened():
            self.error.emit("Couldn't open the webcam (in use by another app, or blocked in Windows privacy settings).")
            return
        cascade = cv2.CascadeClassifier(str(CASCADE)) if CASCADE.exists() and hasattr(cv2, "CascadeClassifier") else None
        if cascade is not None and cascade.empty():
            cascade = None
        smile = cv2.CascadeClassifier(str(SMILE)) if SMILE.exists() and cascade is not None else None
        if smile is not None and smile.empty():
            smile = None
        prev = None
        self.started.emit()
        try:
            while not self._stop.is_set():
                ok, frame = cap.read()
                if not ok:
                    time.sleep(0.5)
                    continue
                with self._lock:
                    self._frame = frame
                small = cv2.resize(frame, (320, int(320 * frame.shape[0] / frame.shape[1])))
                gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
                if cascade is not None:
                    faces = cascade.detectMultiScale(gray, scaleFactor=1.15, minNeighbors=5, minSize=(40, 40))
                    seen = len(faces) > 0
                    self.faces = len(faces)
                    if seen:
                        x, y, w, h = max(faces, key=lambda f: f[2] * f[3])     # the closest face
                        W, H = gray.shape[1], gray.shape[0]
                        self.face_moved.emit((x + w / 2) / W, (y + h / 2) / H, w / W)
                        if smile is not None:
                            roi = gray[y + h // 2: y + h, x: x + w]           # mouth area
                            s_ = smile.detectMultiScale(roi, scaleFactor=1.6, minNeighbors=20,
                                                        minSize=(max(8, w // 4), max(5, h // 10)))
                            self._smiles = (self._smiles + [len(s_) > 0])[-3:]
                            now_smiling = sum(self._smiles) >= 2              # 2 of the last 3 frames: no flicker
                            if now_smiling != self.smiling:
                                self.smiling = now_smiling
                                self.smile_changed.emit(now_smiling)
                else:  # fallback: noticeable motion = someone is there
                    seen = prev is not None and float(cv2.absdiff(gray, prev).mean()) > 4.0
                    prev = gray
                now = time.monotonic()
                if seen:
                    self.last_seen = now
                    if not self.present:
                        self.present = True
                        self.presence_changed.emit(True)
                elif self.present and now - self.last_seen > self.absent_after:
                    self.present = False
                    self.presence_changed.emit(False)
                self._stop.wait(self.interval)
        finally:
            cap.release()
            self.stopped.emit()

    def snapshot_jpeg(self, max_side: int = 768) -> bytes | None:
        import cv2
        with self._lock:
            frame = None if self._frame is None else self._frame.copy()
        if frame is None:
            return None
        h, w = frame.shape[:2]
        s = min(1.0, max_side / max(h, w))
        if s < 1:
            frame = cv2.resize(frame, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
        return buf.tobytes() if ok else None
