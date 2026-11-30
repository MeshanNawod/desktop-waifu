"""3D animated pets: glTF animals rendered with the same toon renderer as her.

Models: CC0 (public domain) animals by Quaternius (assets/pets/*.glb, from poly.pizza).
Each model carries animation clips (Idle, Walk, Run, Eating, Jump...). This module samples those
clips (linear keyframes on translation / rotation / scale), crossfades between them, and renders the
animal from a 3/4 side view into an image the pet's little window draws.
"""
from __future__ import annotations

import logging
import math
import re
from pathlib import Path

import numpy as np
from PySide6.QtGui import QImage

from .vrm.math3d import q_axis, q_mul, q_slerp, rot_m4, translate
from .vrm.model import VrmModel
from .vrm.renderer import VrmRenderer

log = logging.getLogger(__name__)
PETS_DIR = Path(__file__).resolve().parent.parent / "assets" / "pets"

# what each behaviour looks like for each animal (first clip name that exists wins)
CLIPS = {
    "idle": ["Idle", "Idle_2"],
    "idle_alt": ["Idle_2", "Idle_Eating", "Idle_2_HeadLow", "Idle"],
    "walk": ["Walk"],
    "run": ["Run", "Gallop", "Walk"],
    "sleep": ["Idle_2_HeadLow", "Idle"],
    "eat": ["Eating", "Idle_Eating", "Idle"],
    "happy": ["Yes", "Jump_Loop", "Gallop_Jump", "Jump", "Jump_ToIdle"],
    "dance": ["Dance", "Yes", "Gallop_Jump", "Jump"],
    "hurt": ["Idle_HitReact_Left", "HitReact", "HitRecieve", "Headbutt"],
    "held": ["Jump_Loop", "Jump_Idle", "Idle"],
    "wave": ["Wave", "Idle"],
}


def _ortho(l, r, b, t, n, f):
    M = np.eye(4)
    M[0, 0], M[1, 1], M[2, 2] = 2 / (r - l), 2 / (t - b), -2 / (f - n)
    M[0, 3], M[1, 3], M[2, 3] = -(r + l) / (r - l), -(t + b) / (t - b), -(f + n) / (f - n)
    return M


class Clip:
    def __init__(self, name: str, channels: list):
        self.name = name
        self.channels = channels            # [(node, path, times, values)]
        self.duration = max((float(t[-1]) for _n, _p, t, _v in channels if len(t)), default=1.0) or 1.0

    def sample(self, t: float) -> dict:
        """{node: {"translation"|"rotation"|"scale": value}} at time t (looping)."""
        t = t % self.duration
        out: dict[int, dict] = {}
        for node, path, times, vals in self.channels:
            if len(times) == 1:
                v = vals[0]
            else:
                i = int(np.searchsorted(times, t, side="right")) - 1
                i = max(0, min(len(times) - 2, i))
                t0, t1 = times[i], times[i + 1]
                k = 0.0 if t1 <= t0 else max(0.0, min(1.0, (t - t0) / (t1 - t0)))
                a, b = vals[i], vals[i + 1]
                v = q_slerp(a, b, k) if path == "rotation" else a + (b - a) * k
            out.setdefault(node, {})[path] = v
        return out


def load_clips(model: VrmModel) -> dict[str, Clip]:
    g = model.g
    clips: dict[str, Clip] = {}
    for a in g.j.get("animations", []):
        name = re.sub(r"^.*\|", "", a.get("name", "clip"))        # 'AnimalArmature|...|Walk' -> 'Walk'
        if name in clips:
            continue                                              # duplicate exports: keep the first
        chans = []
        for c in a["channels"]:
            tgt = c["target"]
            if "node" not in tgt or tgt.get("path") not in ("translation", "rotation", "scale"):
                continue
            s = a["samplers"][c["sampler"]]
            times = np.asarray(g.accessor(s["input"]), float).reshape(-1)
            vals = np.asarray(g.accessor(s["output"]), float).reshape(len(times), -1)
            chans.append((tgt["node"], tgt["path"], times, vals))
        if chans:
            clips[name] = Clip(name, chans)
    return clips


class Pet3D:
    """One animated 3D animal, rendered into a QImage of the given size."""

    def __init__(self, species: str, width: int, height: int, dpr: float = 1.0):
        path = PETS_DIR / f"{species}.glb"
        self.m = VrmModel(str(path), overrides={"plain": True})
        self.clips = load_clips(self.m)
        self.W, self.H, self.dpr = width, height, dpr
        self.gl = VrmRenderer(self.m, round(width * dpr), round(height * dpr), realism=0.7)
        self.t = 0.0
        self.cur, self.prev, self.fade = None, None, 1.0
        self.cur_t = self.prev_t = 0.0
        self.yaw = 70.0
        self.image: QImage | None = None
        lo, hi = self._bounds()
        self.size = float(max(hi[1] - lo[1], hi[2] - lo[2], hi[0] - lo[0]))   # the animal's longest extent
        self.ground = float(lo[1])
        self.center = (lo + hi) / 2
        self.play("idle")
        self._calibrate()

    def _calibrate(self) -> None:
        """Render once per side with a very wide frame, measure what's actually drawn, and frame the pet from that
        (some rigs place their mesh far from their skeleton, so bounding boxes alone can't be trusted)."""
        big = self.size * 4.0
        aspect = self.W / self.H
        s = 0.62 * big
        y0 = -s                                    # frame centred on the ground line: the whole animal fits
        self._apply(0.0, 0.0)
        found = {}
        for sign in (1, -1):
            root = rot_m4(q_axis((0, 1, 0), 70.0 * sign)) @ translate(-self.center[0], -self.ground, -self.center[2])
            W = self.m.world_matrices(root)
            vp = _ortho(-s * aspect, s * aspect, y0, y0 + 2 * s, -50 * big, 50 * big)
            img = self.gl.render(W, vp, {}).convertToFormat(QImage.Format.Format_ARGB32)
            w, h = img.width(), img.height()
            a = np.frombuffer(img.constBits(), np.uint8).reshape(h, img.bytesPerLine() // 4, 4)[:, :w, 3]
            ys, xs = np.nonzero(a > 8)
            if len(xs) < 10:
                return
            px_w, px_h = 2 * s * aspect / w, 2 * s / h
            found[sign] = ((xs.max() - xs.min() + 1) * px_w, (ys.max() - ys.min() + 1) * px_h,
                           y0 + (h - 1 - ys.max()) * px_h, -s * aspect + (xs.min() + xs.max() + 1) / 2 * px_w)
        wx = max(f[0] for f in found.values())
        wy = max(f[1] for f in found.values())
        self.size = max(wy, wx / aspect) / (0.86 * 1.24)          # fill ~86% of the window
        self.ground += min(f[2] for f in found.values())           # feet on the window floor
        self._shift = {sign: f[3] for sign, f in found.items()}    # keep it centred, facing either way

    def _bounds(self):
        """True rest-pose bounding box: every vertex skinned once on the CPU (robust for any rig)."""
        g, j = self.m.g, self.m.g.j
        W = self.m.world_matrices(np.eye(4))
        chunks = []
        for ni, node in enumerate(j["nodes"]):
            if "mesh" not in node:
                continue
            for prim in j["meshes"][node["mesh"]]["primitives"]:
                at = prim["attributes"]
                pos = np.asarray(g.accessor(at["POSITION"]), float).reshape(-1, 3)
                pos4 = np.c_[pos, np.ones(len(pos))]
                if "skin" in node and "JOINTS_0" in at and "WEIGHTS_0" in at:
                    sk = j["skins"][node["skin"]]
                    ibm = np.asarray(g.accessor(sk["inverseBindMatrices"]), float).reshape(-1, 4, 4).transpose(0, 2, 1)
                    mats = np.stack([W[jn] @ ibm[k] for k, jn in enumerate(sk["joints"])])      # (J,4,4)
                    J = np.asarray(g.accessor(at["JOINTS_0"]), int).reshape(-1, 4)
                    Wt = np.asarray(g.accessor(at["WEIGHTS_0"]), float).reshape(-1, 4)
                    Wt = Wt / np.maximum(Wt.sum(1, keepdims=True), 1e-9)
                    out = np.zeros((len(pos), 3))
                    for k in range(4):
                        out += Wt[:, k:k + 1] * np.einsum("nij,nj->ni", mats[J[:, k]], pos4)[:, :3]
                    chunks.append(out)
                else:
                    chunks.append((pos4 @ W[ni].T)[:, :3])
        if not chunks:
            P = W[:, :3, 3]
            return P.min(0), P.max(0)
        P = np.concatenate(chunks)
        return np.percentile(P, 0.5, axis=0), np.percentile(P, 99.5, axis=0)

    # ------------------------------------------------------------------ clips
    def clip_for(self, action: str) -> str | None:
        for name in CLIPS.get(action, [action]):
            if name in self.clips:
                return name
        return "Idle" if "Idle" in self.clips else (next(iter(self.clips), None))

    def play(self, action: str) -> None:
        name = self.clip_for(action)
        if name is None or name == self.cur:
            return
        self.prev, self.prev_t = self.cur, self.cur_t
        self.cur, self.cur_t, self.fade = name, 0.0, 0.0

    # ------------------------------------------------------------------ pose + render
    def _apply(self, dt: float, speed: float) -> None:
        m = self.m
        m.reset_pose()
        for n in m.nodes:
            n.s = None
        self.cur_t += dt * speed
        self.prev_t += dt * speed
        self.fade = min(1.0, self.fade + dt / 0.25)
        cur = self.clips[self.cur].sample(self.cur_t) if self.cur else {}
        prev = self.clips[self.prev].sample(self.prev_t) if self.prev and self.fade < 1.0 else {}
        k = self.fade * self.fade * (3 - 2 * self.fade)
        for node in set(cur) | set(prev):
            a, b = prev.get(node, {}), cur.get(node, {})
            n = m.nodes[node]
            for path in ("translation", "rotation", "scale"):
                va, vb = a.get(path), b.get(path)
                if va is None and vb is None:
                    continue
                rest = {"translation": n.rest_t, "rotation": n.rest_r, "scale": n.rest_s}[path]
                va = rest if va is None else va
                vb = rest if vb is None else vb
                if path == "rotation":
                    v = q_slerp(va, vb, k) if prev else vb
                    n.r = v / (np.linalg.norm(v) or 1.0)
                elif path == "translation":
                    n.t = va + (vb - va) * k if prev else np.asarray(vb, float)
                else:
                    n.s = va + (vb - va) * k if prev else np.asarray(vb, float)

    def render(self, dt: float, facing: float, speed: float = 1.0, bob: float = 0.0) -> QImage:
        """facing: +1 looks right, -1 looks left. Returns the frame (premultiplied ARGB)."""
        self.t += dt
        self._apply(dt, speed)
        # turn smoothly to a 3/4 side view (a little toward you, so you see its face)
        target = 70.0 * (1 if facing >= 0 else -1)
        self.yaw += (target - self.yaw) * min(1.0, dt * 8)
        root = rot_m4(q_axis((0, 1, 0), self.yaw)) @ translate(-self.center[0], -self.ground, -self.center[2])
        W = self.m.world_matrices(root)
        shift = getattr(self, "_shift", {})
        if shift:
            k = (self.yaw / 70.0 + 1) / 2                          # blend the centring while it turns
            sx = shift.get(-1, 0.0) * (1 - k) + shift.get(1, 0.0) * k
            W = translate(-sx, 0, 0)[None] @ W
        s = self.size * 0.62
        aspect = self.W / self.H
        vp = _ortho(-s * aspect, s * aspect, -0.05 * self.size - bob, 2 * s - 0.05 * self.size - bob, -50 * self.size,
                    50 * self.size)
        img = self.gl.render(W, vp, {})
        img.setDevicePixelRatio(self.dpr)
        self.image = img
        return img
