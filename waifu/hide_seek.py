"""Hide and seek: she vanishes with a poof and pops up somewhere else ("Boo!"), or slips behind one of your open
windows near the taskbar and peeks out from its edge until you find her.

Only window rectangles are used (never titles or contents). Windows z-order does the hiding: her window is moved
to sit just below the chosen app window, so the app window really covers her.
"""
from __future__ import annotations

import ctypes
import random
from ctypes import wintypes

from PySide6.QtCore import QEasingCurve, QObject, QPropertyAnimation, QTimer, Signal

user32 = ctypes.windll.user32 if hasattr(ctypes, "windll") else None
dwm = ctypes.windll.dwmapi if hasattr(ctypes, "windll") else None
HWND_TOPMOST, HWND_NOTOPMOST = -1, -2
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = 0x0001, 0x0002, 0x0010
GWL_EXSTYLE, WS_EX_TOOLWINDOW, WS_EX_TOPMOST = -20, 0x00000080, 0x00000008
DWMWA_CLOAKED = 14


def app_windows(exclude: set[int]) -> list[tuple[int, tuple[int, int, int, int]]]:
    """Visible, normal app windows (hwnd, (l, t, r, b)) in physical pixels, top-most first."""
    if user32 is None:
        return []
    out = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _lp):
        if hwnd in exclude or not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return True
        ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if ex & (WS_EX_TOOLWINDOW | WS_EX_TOPMOST) or user32.GetWindowTextLengthW(hwnd) == 0:
            return True
        cloaked = ctypes.c_int(0)
        if dwm is not None:
            dwm.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
        if cloaked.value:
            return True
        r = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(r))
        if r.right - r.left > 200 and r.bottom - r.top > 150:
            out.append((int(hwnd), (r.left, r.top, r.right, r.bottom)))
        return True

    user32.EnumWindows(cb, 0)
    return out


def place_below(my_hwnd: int, other_hwnd: int | None) -> None:
    """Put her window just under other_hwnd in the z-order (None = back on top of everything)."""
    if user32 is None:
        return
    flags = SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE
    if other_hwnd is None:
        user32.SetWindowPos(my_hwnd, HWND_TOPMOST, 0, 0, 0, 0, flags)
    else:
        user32.SetWindowPos(my_hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, flags)
        user32.SetWindowPos(my_hwnd, other_hwnd, 0, 0, 0, 0, flags)


class HideAndSeek(QObject):
    found = Signal(str)        # "peek" / "boo": she was found or popped out
    hid = Signal(str)          # "vanish" / "behind"

    def __init__(self, character, parent=None):
        super().__init__(parent)
        self.c = character
        self.mode = ""             # "", "vanish", "behind"
        self._behind: int | None = None
        self._timer = QTimer(self, singleShot=True, timeout=self.come_out)
        self._anim: QPropertyAnimation | None = None

    @property
    def active(self) -> bool:
        return bool(self.mode)

    # ------------------------------------------------------------------ walk off the screen and come back
    def vanish(self, seconds: float | None = None) -> bool:
        """She walks out past the nearest edge of the screen, stays away a while, then walks back in."""
        c = self.c
        if self.active or not c.isVisible() or c.state in ("drag", "fall", "knocked", "sleep"):
            return False
        left, right, _ = c._floor()
        go_left = (c.px - left) < (right - c.px)
        self.mode = "vanish"
        self._exit_left = go_left
        c.walk_free = True
        c.target_x = (left - c.width() * 1.1) if go_left else (right + c.width() * 1.1)
        c.ctx.facing_left = go_left
        c._walk_mul = 1.3
        c._set_state("walk", duration=60)
        c.set_emotion("playful", 4.0)
        self._away = seconds or random.uniform(8.0, 20.0)
        self._poll = QTimer(self, interval=150, timeout=self._check_gone)
        self._poll.start()
        self.hid.emit("vanish")
        return True

    def _check_gone(self) -> None:
        c = self.c
        if c.walk_free and c.state == "walk":
            return
        self._poll.stop()
        if not self.active:
            return
        c.hide()                                   # out of sight, past the edge
        c._walk_mul = 1.0
        self._timer.start(int(self._away * 1000))

    # ------------------------------------------------------------------ hide behind a window
    def hide_behind(self, seconds: float | None = None) -> bool:
        c = self.c
        if self.active or user32 is None or not c.isVisible():
            return False
        my = int(c.winId())
        scr = c.screen()
        d = scr.devicePixelRatio() if scr else 1.0
        floor = c.global_rect().bottom() * d
        mine = {my} | {int(w.winId()) for w in getattr(c, "companions", [])}
        spots = []
        for hwnd, (l, t, r, b) in app_windows(mine):
            if b < floor - 40 * d or t > floor - 120 * d:      # must reach down to where she stands
                continue
            for edge, side in ((l, -1), (r, 1)):
                spots.append((hwnd, edge / d, side))
        if not spots:
            return False
        hwnd, edge_x, side = random.choice(spots)
        self.mode = "behind"
        c.busy = True                  # stay put while hiding
        self._behind = hwnd
        # stand so that most of her is behind the window and a sliver (her face) sticks out past its edge
        w = c.width()
        x = edge_x - w * 0.5 - side * w * 0.2
        c.px = max(0.0, x)
        c.move(round(c.px), round(c.py))
        place_below(my, hwnd)
        c.ctx.facing_left = side > 0
        c.set_emotion("playful", 30.0)
        self._timer.start(int((seconds or random.uniform(20.0, 45.0)) * 1000))
        self.hid.emit("behind")
        return True

    # ------------------------------------------------------------------ found / pop out
    def come_out(self) -> None:
        c = self.c
        mode, self.mode = self.mode, ""
        self._timer.stop()
        if mode == "behind":
            place_below(int(c.winId()), None) if c.cfg.always_on_top else None
            self._behind = None
            c.set_emotion("happy", 3.0)
            c.jump(0.5) if hasattr(c, "jump") else None
            self.found.emit("peek")
        elif mode == "vanish":
            # she comes walking back in from an edge (usually the other one: she went all the way round!)
            if getattr(self, "_poll", None) is not None and self._poll.isActive():
                self._poll.stop()
            left, right, _ = c._floor()
            from_left = (not self._exit_left) if random.random() < 0.6 else self._exit_left
            c.px = (left - c.width()) if from_left else (right + c.width())
            c.move(round(c.px), round(c.py))
            c.show()
            if c.cfg.always_on_top:
                c.raise_()
            c.walk_free = True
            c.target_x = random.uniform(left + (right - left) * 0.15, right - (right - left) * 0.15)
            c.ctx.facing_left = not from_left
            c._walk_mul = 1.4
            c._set_state("walk", duration=60)
            c.set_emotion("excited", 4.0)
            self.found.emit("boo")

    def _fade(self, a: float, b: float, ms: int, then=None) -> None:
        self._anim = QPropertyAnimation(self.c, b"windowOpacity", self)
        self._anim.setStartValue(a)
        self._anim.setEndValue(b)
        self._anim.setDuration(ms)
        self._anim.setEasingCurve(QEasingCurve.Type.InOutQuad)
        if then:
            self._anim.finished.connect(then)
        self._anim.start()
