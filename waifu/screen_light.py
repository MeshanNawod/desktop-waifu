"""Screen light: the colours on your screen around her light her up, like a real person sitting in front of a monitor.

A few times a second a tiny, blurred sample of the screen just beside her window (left, right and above, never her own
window) is averaged into three colours. They are sent to the renderer, which adds them as bounced light and as glossy
reflections along her edges (see uEnvL/uEnvR/uEnvU in vrm/renderer.py). Nothing is saved or sent anywhere, and it is
off whenever screen access is off or the privacy lock is on.
"""
from __future__ import annotations

import logging

import numpy as np
from PySide6.QtCore import QObject, QRect, QTimer

log = logging.getLogger(__name__)


def sample(rect: tuple[int, int, int, int], margin: int) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    """Average colour (0..1, linear-ish) of the strips left of, right of and above rect=(x, y, w, h)."""
    import mss
    x, y, w, h = rect
    with mss.mss() as sct:
        virt = sct.monitors[0]
        L = max(virt["left"], x - margin)
        T = max(virt["top"], y - margin)
        R = min(virt["left"] + virt["width"], x + w + margin)
        B = min(virt["top"] + virt["height"], y + h)
        if R - L < 8 or B - T < 8:
            return None
        shot = sct.grab({"left": L, "top": T, "width": R - L, "height": B - T})
    img = np.frombuffer(shot.bgra, np.uint8).reshape(shot.height, shot.width, 4)[::6, ::6, 2::-1]   # RGB, 1/6 size
    img = img.astype(np.float32) / 255.0
    ox, oy, s = x - L, y - T, 6
    left = img[:, : max(1, ox // s)]
    right = img[:, min(img.shape[1] - 1, (ox + w) // s):]
    top = img[: max(1, oy // s), max(0, ox // s): (ox + w) // s]

    def avg(a):
        if a.size == 0:
            return np.zeros(3, np.float32)
        a = a.reshape(-1, 3)
        return (a ** 2.2).mean(axis=0) ** (1 / 2.2)     # average in linear light
    return avg(left), avg(right), avg(top)


class ScreenLight(QObject):
    """Samples the screen around the character window and feeds the renderer's screen-light uniforms."""

    def __init__(self, cfg, window, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.win = window
        self.cur = [np.zeros(3), np.zeros(3), np.zeros(3)]
        self.goal = [np.zeros(3), np.zeros(3), np.zeros(3)]
        self.amt = 0.0
        self._busy = False
        self._sample_t = QTimer(self, interval=600, timeout=self._sample)
        self._blend_t = QTimer(self, interval=50, timeout=self._blend)
        self._sample_t.start()
        self._blend_t.start()

    def enabled(self) -> bool:
        return bool(getattr(self.cfg, "screen_light", True)) and self.cfg.can("screen")

    def _sample(self) -> None:
        if self._busy or not self.enabled() or not self.win.isVisible():
            return
        g: QRect = self.win.frameGeometry()
        scr = self.win.screen()
        d = scr.devicePixelRatio() if scr is not None else 1.0       # mss works in physical pixels
        rect = (round(g.x() * d), round(g.y() * d), round(g.width() * d), round(g.height() * d))
        margin = max(120, rect[2])
        self._busy = True
        from .workers import run_async

        def done(res) -> None:
            self._busy = False
            if res:
                self.goal = list(res)

        def failed(_msg) -> None:
            self._busy = False

        run_async(lambda: sample(rect, margin), done, failed)

    def _blend(self) -> None:
        on = self.enabled()
        self.amt += ((1.0 if on else 0.0) - self.amt) * 0.12
        for i in range(3):
            self.cur[i] += (self.goal[i] - self.cur[i]) * 0.15     # colours change smoothly, like real light
        gl = getattr(getattr(self.win, "sprites", None), "gl", None)
        if gl is not None and hasattr(gl, "env"):
            gl.env = (tuple(map(float, self.cur[0])), tuple(map(float, self.cur[1])),
                      tuple(map(float, self.cur[2])), self.amt if self.amt > 0.01 else 0.0)
