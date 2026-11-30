"""Reinforcement learning from your reactions (a contextual multi-armed bandit with Thompson sampling).

She has many things she can do on her own (cute moves, activities, songs, starting a chat...). Every
choice is an *action* taken in a *context* (time of day + what you're doing). How you react in the next
~90 s is the *reward*:

    +  petting / head pats, chatting back, praise ("cute", "again", "love it"), laughing
    -  hitting her, "stop" / "annoying" / "go away", closing the chat on her
    ~  no reaction at all counts as a small "meh"

Each (context, action) keeps a Beta(successes, failures) belief. To choose, she samples from every
candidate's belief and picks the best sample (Thompson sampling): she still explores new things, but
increasingly does what *you* enjoy, when you enjoy it. A global per-action belief is blended in so
she generalises between contexts while she's still learning. Beliefs slowly forget (so your tastes can
change) and are saved to %APPDATA%/DesktopWaifu/learning.json.
"""
from __future__ import annotations

import json
import random
import re
import time
from datetime import datetime
from pathlib import Path

POSITIVE = re.compile(r"\b(cute|adorable|kawaii|love (it|that|you)|again|more|good girl|so sweet|beautiful|pretty|"
                      r"amazing|awesome|nice|great|yay|lol|haha+|hehe+|thank(s| you)|best|cool|wow)\b", re.I)
NEGATIVE = re.compile(r"\b(stop|annoying|go away|shut up|be quiet|quiet|enough|leave me|not now|boring|hate (it|that)|"
                      r"don'?t do that|cringe|ugh|no more)\b", re.I)
WINDOW = 90.0          # seconds after an action during which your reaction counts
DECAY = 0.995          # per update: old evidence slowly fades so tastes can change


def time_bucket(h: int | None = None) -> str:
    h = datetime.now().hour if h is None else h
    return "morning" if 5 <= h < 12 else "afternoon" if h < 17 else "evening" if h < 22 else "night"


class Learner:
    def __init__(self, path: Path):
        self.path = path
        self.arms: dict[str, list[float]] = {}        # "ctx|action" -> [alpha, beta]
        self.pending: list[dict] = []                 # recent actions waiting for your reaction
        self.recent: list[str] = []                   # what she did lately (variety: don't repeat yourself)
        try:
            self.arms = json.loads(path.read_text(encoding="utf-8")).get("arms", {})
        except Exception:
            self.arms = {}
        self._dirty = False

    # ------------------------------------------------------------------ context
    @staticmethod
    def context(activity: str = "") -> str:
        return f"{time_bucket()}/{activity or 'idle'}"

    def _ab(self, key: str) -> list[float]:
        return self.arms.setdefault(key, [1.0, 1.0])

    # ------------------------------------------------------------------ choosing
    def choose(self, candidates: list[str], ctx: str, weights: dict[str, float] | None = None) -> str:
        """Thompson sampling over the candidates (weights = how likely she'd pick it without learning)."""
        if not candidates:
            raise ValueError("no candidates")
        best, best_v = candidates[0], -1.0
        for a in candidates:
            ca, cb = self._ab(f"{ctx}|{a}")
            ga, gb = self._ab(f"*|{a}")
            # blend the context belief with the global one (half weight) while context evidence is thin
            alpha, beta = ca + 0.5 * (ga - 1), cb + 0.5 * (gb - 1)
            v = random.betavariate(max(0.05, alpha), max(0.05, beta))
            v *= (weights or {}).get(a, 1.0) ** 0.3
            v *= 0.6 ** self.recent[-8:].count(a)          # novelty: repeating the same thing gets boring
            if v > best_v:
                best, best_v = a, v
        return best

    def did(self, action: str, ctx: str) -> None:
        """She just did `action`: wait for your reaction."""
        now = time.time()
        self._settle(now)
        self.recent = (self.recent + [action])[-12:]
        self.pending.append({"a": action, "ctx": ctx, "t": now, "r": 0.0, "n": 0})

    # ------------------------------------------------------------------ rewards
    def reward(self, value: float, why: str = "") -> None:
        """Your reaction: +1 great, -1 bad. Credited to what she did recently (more to the most recent)."""
        now = time.time()
        self._settle(now)
        live = [p for p in self.pending if now - p["t"] <= WINDOW]
        for i, p in enumerate(reversed(live)):
            share = 1.0 if i == 0 else 0.4
            p["r"] += value * share
            p["n"] += 1

    def react_to_text(self, text: str) -> float:
        """Reward from what you typed / said. Returns the reward given."""
        v = 0.0
        if POSITIVE.search(text):
            v += 1.0
        if NEGATIVE.search(text):
            v -= 1.2
        if v == 0.0:
            v = 0.4                                   # you talked to her: mildly positive
        self.reward(v, "text")
        return v

    def _settle(self, now: float) -> None:
        """Close reaction windows that have run out and learn from them."""
        keep = []
        for p in self.pending:
            if now - p["t"] <= WINDOW:
                keep.append(p)
                continue
            r = p["r"] if p["n"] else -0.25            # no reaction at all: a small "meh"
            success = max(0.0, min(1.0, 0.5 + r / 2))
            for key in (f"{p['ctx']}|{p['a']}", f"*|{p['a']}"):
                ab = self._ab(key)
                ab[0] = 1 + (ab[0] - 1) * DECAY + success
                ab[1] = 1 + (ab[1] - 1) * DECAY + (1 - success)
            self._dirty = True
        self.pending = keep
        if self._dirty:
            self.save()

    # ------------------------------------------------------------------ insight
    def preferences(self, top: int = 4) -> tuple[list[str], list[str]]:
        """(things you clearly like, things you clearly don't), from the global beliefs."""
        scored = []
        for key, (a, b) in self.arms.items():
            if key.startswith("*|") and a + b >= 5:
                scored.append(((a / (a + b)), key[2:]))
        scored.sort(reverse=True)
        likes = [n for m, n in scored if m >= 0.62][:top]
        dislikes = [n for m, n in reversed(scored) if m <= 0.38][:top]
        return likes, dislikes

    def save(self) -> None:
        try:
            self.path.write_text(json.dumps({"arms": self.arms}), encoding="utf-8")
            self._dirty = False
        except OSError:
            pass

    def forget(self) -> None:
        self.arms, self.pending = {}, []
        self.save()


HUMAN = {   # how she describes actions to herself (for her prompt)
    "cute:jump": "jumping", "cute:hop_hop": "bunny hops", "cute:twirl": "twirling", "cute:nya": "cat paws 'nya~'",
    "cute:heart": "making hearts", "cute:kiss": "blowing kisses", "cute:wave": "waving at them",
    "act:pet": "petting her pets", "act:cuddle": "cuddling her pets", "act:treat": "giving treats", "act:throw": "playing fetch",
    "act:yarn": "playing with the kitten", "act:party": "dance parties", "act:read": "reading", "act:tea": "tea time",
    "act:exercise": "exercising", "act:plant": "gardening", "act:water": "watering plants", "act:hug": "hugging her teddy",
    "act:kick": "kicking the ball", "sing:song": "singing", "sing:hum": "humming", "sing:tune": "humming their songs",
    "talk:initiative": "starting conversations", "talk:memory": "bringing up old memories",
}


def describe(names: list[str]) -> str:
    return ", ".join(HUMAN.get(n, n.split(":")[-1].replace("_", " ")) for n in names)
