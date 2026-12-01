"""Climbing: she climbs the edges of your windows (and their scroll bars) and the sides of the screen, stands and walks
on top of windows, lands on a window when she falls or is dropped onto one, and peeks down upside-down from the top
of the screen.

Only window rectangles are used (never titles or contents). Coordinates here are Qt logical pixels.
"""
from __future__ import annotations

import math
import random
import time

from PySide6.QtCore import QObject, QRectF, Signal
from PySide6.QtGui import QGuiApplication

from .hide_seek import app_windows

CLIMB_SPEED = 75.0          # px per second up a wall
SIDE_GAP = 6.0              # how far her body stays from the wall


class Climber(QObject):
    said = Signal(str)          # line key for a little comment ("climb_start", "on_window", "peek", ...)

    def __init__(self, c, parent=None):
        super().__init__(parent)
        self.c = c
        self.mode = ""                    # "", "approach", "wall", "peek"
        self.surface: tuple[int, QRectF] | None = None     # (hwnd, rect) of the window she's standing on
        self._goal = None                 # where the climb ends: ("window", hwnd, rect) or ("top", None, None)
        self._wall_x = 0.0
        self._dir = -1                    # climbing: -1 up, +1 down
        self._peek_t = 0.0
        self._peek_dir = 1
        self._saved_yaw = 0.0
        self._win_cache: tuple[float, list] = (0.0, [])

    # ------------------------------------------------------------------ windows (logical px, topmost first)
    def _dpr(self) -> float:
        scr = self.c.screen() or QGuiApplication.primaryScreen()
        return scr.devicePixelRatio() if scr else 1.0

    def windows(self) -> list[tuple[int, QRectF]]:
        now = time.monotonic()
        if now - self._win_cache[0] < 0.4:
            return self._win_cache[1]
        d = self._dpr()
        mine = {int(self.c.winId())} | {int(w.winId()) for w in getattr(self.c, "companions", [])}
        out = []
        for hwnd, (l, t, r, b) in app_windows(mine):
            out.append((hwnd, QRectF(l / d, t / d, (r - l) / d, (b - t) / d)))
        self._win_cache = (now, out)
        return out

    def _screen(self) -> QRectF:
        c = self.c
        scr = QGuiApplication.screenAt(c.global_rect().center()) or QGuiApplication.primaryScreen()
        return QRectF(scr.availableGeometry())

    def _visible_top(self, idx: int, rect: QRectF, x: float) -> bool:
        """Is the top edge of window #idx visible at x (not under a window that's in front of it)?"""
        y = rect.top() + 2
        for _h, r in self.windows()[:idx]:
            if r.left() <= x <= r.right() and r.top() <= y <= r.bottom():
                return False
        return True

    def standable(self) -> list[tuple[int, QRectF]]:
        """Windows whose top edge she can stand on: not maximised, inside the screen, with room above."""
        scr = self._screen()
        h = self.c.height()
        out = []
        for i, (hwnd, r) in enumerate(self.windows()):
            if r.top() <= scr.top() + h * 0.6 or r.top() >= scr.bottom() - 120 or r.width() < 160:
                continue
            if r.left() > scr.right() or r.right() < scr.left():
                continue
            if self._visible_top(i, r, r.center().x()):
                out.append((hwnd, r))
        return out

    # ------------------------------------------------------------------ standing on a window
    def floor(self) -> tuple[float, float, float] | None:
        """(left, right, ground) while she stands on a window; None = the normal taskbar floor."""
        if self.surface is None:
            return None
        hwnd, old = self.surface
        cur = next((r for h, r in self.windows() if h == hwnd), None)
        c = self.c
        if cur is None or abs(cur.top() - old.top()) > 3 or abs(cur.left() - old.left()) > 3:
            if cur is not None and abs(cur.top() - old.top()) < 200:      # the window moved: ride along with it
                c.px += cur.left() - old.left()
                self.surface = (hwnd, cur)
            else:
                self.surface = None                                       # it closed / minimised: she falls
                return None
        r = self.surface[1]
        ground = r.top() - c.height() + c.sprites.foot_offset()
        return r.left() - c.width() * 0.35, r.right() - c.width() * 0.65, ground

    def catch(self, prev_py: float, py: float) -> bool:
        """Falling: did her feet just pass the top of a window under her? Then she lands on it."""
        c = self.c
        foot = c.sprites.foot_offset()
        x = c.px + c.width() / 2
        for hwnd, r in self.standable():
            if r.left() + 12 < x < r.right() - 12:
                top = r.top() - c.height() + foot
                if prev_py <= top <= py:
                    self.surface = (hwnd, r)
                    self.said.emit("land_window")
                    return True
        return False

    def jump_down(self) -> None:
        c = self.c
        self.surface = None
        c.vx = random.choice((-1, 1)) * random.uniform(60, 160)
        c.vy = -random.uniform(250, 380)
        c._set_state("fall")
        self.said.emit("jump_down")

    # ------------------------------------------------------------------ climbing
    @property
    def active(self) -> bool:
        return self.mode in ("wall", "peek")

    def climb_window(self) -> bool:
        """Walk to the side of a window (its scroll-bar side, or the other edge) and climb up onto it."""
        c = self.c
        if self.mode or c.state in ("drag", "fall", "sleep", "knocked"):
            return False
        if self.surface is not None:                  # already up on a window
            return False
        opts = self.standable()
        if not opts:
            return False
        cx = c.px + c.width() / 2
        hwnd, r = min(opts, key=lambda o: min(abs(o[1].left() - cx), abs(o[1].right() - cx)))
        right_side = abs(r.right() - cx) <= abs(r.left() - cx)        # the right edge is where the scroll bar is
        self._goal = ("window", hwnd, r)
        self._wall_x = (r.right() + SIDE_GAP - c.width() * 0.5) if right_side else (r.left() - SIDE_GAP - c.width() * 0.5)
        self._start_approach()
        return True

    def climb_to_top(self) -> bool:
        """Climb the side of the screen all the way up, then peek down at you upside-down from the top."""
        c = self.c
        if self.mode or c.state in ("drag", "fall", "sleep", "knocked"):
            return False
        scr = self._screen()
        cx = c.px + c.width() / 2
        left_side = cx - scr.left() < scr.right() - cx
        self._goal = ("top", None, None)
        self._wall_x = (scr.left() - c.width() * 0.5 + 14) if left_side else (scr.right() - c.width() * 0.5 - 14)
        self._start_approach()
        return True

    def _start_approach(self) -> None:
        c = self.c
        self.mode = "approach"
        self._tries = 0
        c.walk_free = True
        c.target_x = self._wall_x
        c.ctx.facing_left = self._wall_x < c.px
        c._walk_mul = 1.3
        c._set_state("walk", duration=60)
        self.said.emit("climb_start")

    def _start_wall(self) -> None:
        c = self.c
        self.mode = "wall"
        self._dir = -1
        c.px = self._wall_x
        self._saved_yaw = c.ctx.user_yaw
        c.ctx.user_yaw = 180.0                       # she faces the wall: you see her back as she climbs
        c.ctx.pose = "climb"
        c._set_state("idle", duration=1e9)

    def cancel(self) -> None:
        """Stop whatever climbing is going on (you grabbed her, etc.)."""
        c = self.c
        if self.mode in ("wall", "peek"):
            c.ctx.user_yaw = self._saved_yaw
        if c.ctx.pose in ("climb", "hang"):
            c.ctx.pose = ""
        c.upside_down = False
        c.walk_free = False
        self.mode = ""
        self._goal = None

    def tick(self, dt: float) -> bool:
        """Called every frame by the character. True = climbing moved her this frame (skip normal physics)."""
        c = self.c
        if self.mode == "approach":
            if abs(c.px - self._wall_x) < 30 and (c.state != "walk" or abs(c.px - self._wall_x) < 4):
                c.walk_free = False
                self._start_wall()
            elif c.state in ("drag", "fall", "sleep", "knocked"):
                self.cancel()                         # picked up / fell asleep on the way: forget it
            elif c.state != "walk":                   # something interrupted her walk: keep going to the wall
                self._tries = getattr(self, "_tries", 0) + 1
                if self._tries > 8:
                    self.cancel()
                    self._tries = 0
                else:
                    c.walk_free = True
                    c.target_x = self._wall_x
                    c.ctx.facing_left = self._wall_x < c.px
                    c._set_state("walk", duration=60)
            return False
        if self.mode == "wall":
            c.py += self._dir * CLIMB_SPEED * dt * (0.75 + 0.25 * abs(math.sin(c.ctx.t * 6)))   # grab, pull, grab
            c.move(round(c.px), round(c.py))
            kind, hwnd, r = self._goal
            foot = c.py + c.height() - c.sprites.foot_offset()
            if kind == "window":
                cur = next((rr for h, rr in self.windows() if h == hwnd), None)
                if cur is None:                      # the window went away mid-climb: she lets go
                    self.cancel()
                    c._set_state("fall")
                    return True
                if foot <= cur.top():                # pull herself up and step onto the top
                    self.cancel()
                    self.surface = (hwnd, cur)
                    inward = 1 if c.px + c.width() / 2 < cur.center().x() else -1
                    c.px += inward * c.width() * 0.35
                    c.py = cur.top() - c.height() + c.sprites.foot_offset()
                    c.move(round(c.px), round(c.py))
                    c._set_state("react", duration=1.5)
                    self.said.emit("on_window")
                return True
            scr = self._screen()
            if c.py + c.height() * 0.45 <= scr.top():  # reached the top of the screen: flip over and peek down
                self.mode = "peek"
                c.ctx.user_yaw = 0.0
                c.ctx.pose = "hang"
                c.upside_down = True
                self._peek_t = random.uniform(7.0, 13.0)
                self._peek_dir = 1 if c.px < scr.center().x() else -1
                self.said.emit("peek")
            return True
        if self.mode == "peek":
            scr = self._screen()
            self._peek_t -= dt
            c.py = scr.top() - c.height() * 0.5           # only her head and shoulders hang below the top edge
            if self._peek_t > 3.0:                        # creeps along the top edge for a bit, then stops to look
                c.px += self._peek_dir * 35 * dt
                c.px = max(scr.left() - c.width() * 0.3, min(scr.right() - c.width() * 0.7, c.px))
            c.move(round(c.px), round(c.py))
            if self._peek_t <= 0:                         # lets go: falls down (and may land on a window!)
                self.cancel()
                c.vy, c.vx = 60.0, 0.0
                c._set_state("fall")
                self.said.emit("drop_from_top")
            return True
        return False
