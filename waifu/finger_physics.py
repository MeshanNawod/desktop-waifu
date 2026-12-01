"""Physics for every finger joint (10 fingers x 3 joints) and the toes.

Each joint is a damped angular spring sitting on top of whatever pose the animation asks for:
  * inertia: when her hand speeds up, slows down or changes direction, the fingers lag behind and then
    overshoot a little, and the outer joints swing more than the knuckles (follow-through down the chain);
  * coupling: a finger's middle and tip joints are dragged by the joint before them, and neighbouring fingers
    pull on each other a little (real tendons are shared, so the ring finger can't move on its own);
  * gravity: hanging hands and dangling feet droop, and the fingers settle under their own weight;
  * life: tiny independent drifts per finger, now and then a slow finger flex or a thumb tap, so the hands
    never look frozen;
  * toes: bend back on toe-off when walking, droop and swing when she is lifted, scrunch now and then while sitting.
The springs only add small offsets, so any hand shape (fist, peace sign, open hand) still reads clearly.
"""
from __future__ import annotations

import math
import random

import numpy as np

from .vrm.math3d import q_axis, q_mul

FINGERS = ("Thumb", "Index", "Middle", "Ring", "Little")
SEGMENTS = ("Proximal", "Intermediate", "Distal")
# per joint along the chain: stiffness (1/s^2), damping (1/s), how much hand acceleration moves it (deg per m/s^2)
CHAIN = ((210.0, 9.0, 0.55), (150.0, 7.0, 0.8), (110.0, 5.5, 1.0))
MAX_DEG = 28.0


def _rx(d): return q_axis((1, 0, 0), d)
def _ry(d): return q_axis((0, 1, 0), d)
def _rz(d): return q_axis((0, 0, 1), d)


class _Spring:
    __slots__ = ("x", "v", "k", "c")

    def __init__(self, k: float, c: float):
        self.x = 0.0
        self.v = 0.0
        self.k = k
        self.c = c

    def step(self, dt: float, force: float, target: float = 0.0) -> float:
        a = -self.k * (self.x - target) - self.c * self.v + force
        self.v += a * dt
        self.x += self.v * dt
        if abs(self.x) > MAX_DEG:                     # joints have limits: soft stop
            self.x = math.copysign(MAX_DEG, self.x)
            self.v *= -0.2
        return self.x


class FingerPhysics:
    def __init__(self, model):
        self.m = m = model
        self.bones: dict[str, list[str]] = {}         # "left/Index" -> bone names that exist, base to tip
        for side in ("left", "right"):
            for f in FINGERS:
                segs = ("Metacarpal", "Proximal", "Distal") if f == "Thumb" and f"{side}ThumbMetacarpal" in m.humanoid \
                    else SEGMENTS
                chain = [f"{side}{f}{s}" for s in segs if f"{side}{f}{s}" in m.humanoid]
                if chain:
                    self.bones[f"{side}/{f}"] = chain
        self.curl = {b: _Spring(*CHAIN[min(i, 2)][:2]) for ch in self.bones.values() for i, b in enumerate(ch)}
        self.spread = {ch[0]: _Spring(170.0, 8.0) for ch in self.bones.values()}
        self.toes = {s: _Spring(120.0, 7.0) for s in ("left", "right") if f"{s}Toes" in m.humanoid}
        self.enabled = bool(self.bones)
        self._prev: dict[str, list[np.ndarray]] = {}  # last two world positions of each hand
        self._phase = {b: random.uniform(0, math.tau) for b in self.curl}
        self._rate = {b: random.uniform(0.35, 0.9) for b in self.curl}
        self._next_flex = random.uniform(4.0, 9.0)
        self._flex: tuple[str, float] | None = None   # (finger key, time left)
        self._toe_next = random.uniform(6.0, 14.0)
        self._axes = self._palm_axes() if self.enabled else {}

    # -------------------------------------------------------------- setup
    def _palm_axes(self) -> dict:
        """For each hand, in the hand's own frame: which way the fingertips move when the fingers curl (n),
        and which way they move when the fingers spread (l). Measured on the model itself, so it works for
        VRM 0 and 1 and any bone orientation."""
        m, out = self.m, {}
        eye = np.eye(4)
        for side, s in (("left", 1), ("right", -1)):
            tip, base, hand = f"{side}MiddleDistal", f"{side}MiddleProximal", f"{side}Hand"
            if tip not in m.humanoid or hand not in m.humanoid:
                continue
            m.reset_pose()
            W0 = m.world_matrices(eye)
            t0 = W0[m.humanoid[tip]][:3, 3].copy()
            R = W0[m.humanoid[hand]][:3, :3]
            m.set_bone(base, _rz(-s * 30))
            t1 = m.world_matrices(eye)[m.humanoid[tip]][:3, 3]
            m.reset_pose()
            m.set_bone(base, _ry(s * 20))
            t2 = m.world_matrices(eye)[m.humanoid[tip]][:3, 3]
            m.reset_pose()
            n, l = t1 - t0, t2 - t0
            if np.linalg.norm(n) < 1e-6:
                continue
            out[side] = (R.T @ (n / np.linalg.norm(n)), R.T @ (l / max(1e-6, np.linalg.norm(l))))
        return out

    # -------------------------------------------------------------- per frame
    def update(self, dt: float, W: np.ndarray | None, state: str, walk_phase: float = 0.0,
               walk_amp: float = 0.0, dangling: bool = False, energy: float = 1.0) -> dict:
        """Advance the springs; returns {bone: extra rotation} to multiply onto the animated pose."""
        if not self.enabled or dt <= 0:
            return {}
        dt = min(dt, 1 / 20)
        m = self.m
        drive: dict[str, tuple[float, float]] = {}
        for side in ("left", "right"):
            hand = m.humanoid.get(f"{side}Hand")
            if W is None or hand is None or side not in self._axes:
                drive[side] = (0.0, 0.0)
                continue
            p = W[hand][:3, 3].copy()
            hist = self._prev.setdefault(side, [])
            hist.append(p)
            if len(hist) > 3:
                hist.pop(0)
            acc = np.zeros(3)
            if len(hist) == 3:
                acc = (hist[2] - 2 * hist[1] + hist[0]) / (dt * dt)
                acc *= min(1.0, 80.0 / max(1e-6, float(np.linalg.norm(acc))))   # ignore teleports / jumps
            acc = acc + np.array([0.0, -9.81 * 0.18, 0.0])                       # their own weight, softened
            R = W[hand][:3, :3]
            n_l, l_l = self._axes[side]
            n_w, l_w = R @ n_l, R @ l_l
            # the pseudo-force on the fingertips is opposite to the hand's acceleration
            drive[side] = (-float(acc @ n_w) / max(1e-6, float(np.linalg.norm(n_w))),
                           -float(acc @ l_w) / max(1e-6, float(np.linalg.norm(l_w))))

        # now and then one finger flexes slowly, or a thumb taps (only when calm)
        self._next_flex -= dt
        if self._next_flex <= 0 and state in ("idle", "sit", "pet") and self._flex is None:
            self._flex = (random.choice(list(self.bones)), 0.9)
            self._next_flex = random.uniform(5.0, 12.0) / max(0.4, energy)
        flex_key, flex_amt = None, 0.0
        if self._flex:
            key, left = self._flex
            left -= dt
            self._flex = (key, left) if left > 0 else None
            flex_key, flex_amt = key, math.sin(max(0.0, left) / 0.9 * math.pi) * 12.0

        t = getattr(self, "_t", 0.0) + dt
        self._t = t
        out = {}
        for key, chain in self.bones.items():
            side, finger = key.split("/")
            s = 1 if side == "left" else -1
            dc, ds = drive[side]
            parent_x = 0.0
            for i, b in enumerate(chain):
                k, c, gain = CHAIN[min(i, 2)]
                sp = self.curl[b]
                life = math.sin(t * self._rate[b] + self._phase[b]) * (3.5 if i == 0 else 2.2)
                target = life + (flex_amt * (1.0, 1.3, 0.9)[min(i, 2)] if key == flex_key else 0.0)
                force = dc * gain * 22.0 + parent_x * k * 0.35          # inertia + pulled by the joint before
                x = sp.step(dt, force, target)
                parent_x = x
                if finger == "Thumb":
                    q = _ry(s * x * 0.8)
                else:
                    q = _rz(-s * x)
                if i == 0 and b in self.spread:
                    sx = self.spread[b].step(dt, ds * 5.0)
                    q = q_mul(_ry(s * sx * 0.5), q)
                out[b] = q
        # tendons are shared: the ring finger follows its neighbours a little
        for side in ("left", "right"):
            r = f"{side}RingProximal"
            mp, lp = f"{side}MiddleProximal", f"{side}LittleProximal"
            if r in self.curl and mp in self.curl and lp in self.curl:
                avg = (self.curl[mp].x + self.curl[lp].x) * 0.5
                self.curl[r].x += (avg - self.curl[r].x) * min(1.0, dt * 3.0)

        # toes
        self._toe_next -= dt
        scrunch = 0.0
        if self._toe_next <= 0:
            self._toe_next = random.uniform(7.0, 16.0)
            self._toe_scrunch = 1.2
        sc = getattr(self, "_toe_scrunch", 0.0)
        if sc > 0:
            self._toe_scrunch = sc - dt
            scrunch = math.sin(max(0.0, sc) / 1.2 * math.pi) * 18.0
        for side, sp in self.toes.items():
            sgn = 1 if side == "left" else -1
            if state == "walk":
                ph = math.sin(walk_phase) * sgn
                target = -max(0.0, ph) * 34.0 * (walk_amp / 26.0)          # bend back on toe-off
            elif dangling:
                target = 14.0                                                # feet hang, toes point down
            elif state in ("sit", "sleep"):
                target = scrunch
            else:
                target = 0.0
            force = 0.0
            foot = m.humanoid.get(f"{side}Foot")
            if dangling and W is not None and foot is not None:
                hist = self._prev.setdefault(f"foot_{side}", [])
                hist.append(W[foot][:3, 3].copy())
                if len(hist) > 3:
                    hist.pop(0)
                if len(hist) == 3:
                    a = (hist[2] - 2 * hist[1] + hist[0]) / (dt * dt)
                    force = float(np.clip(-a[0] * 6.0 * sgn - a[1] * 4.0, -400, 400))
            out[f"{side}Toes"] = _rx(sp.step(dt, force, target))
        return out

    def kick(self, side: str, amount: float = 1.0) -> None:
        """A touch on her hand: the fingers flinch and wobble."""
        for key, chain in self.bones.items():
            if key.startswith(side):
                for i, b in enumerate(chain):
                    self.curl[b].v += amount * (60.0 + 25.0 * i) * random.uniform(0.7, 1.2)

