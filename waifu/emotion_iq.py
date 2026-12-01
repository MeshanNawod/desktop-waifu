"""Emotional intelligence: noticing how YOU feel, remembering it, and responding like a caring friend.

* read(text)        -> how you seem to feel in a message: emotion, intensity, and what you might need
                       (comfort, calm, celebration, encouragement, rest, company). Works offline with a small
                       lexicon that understands negation ("not happy"), intensifiers ("so tired"), emoji,
                       laughter, Sinhala/Singlish words and shouting.
* observe(...)      -> adds a reading (from text, or from the webcam when you smile) to a mood history.
* guidance()        -> a short note for her AI brain: how you feel now, how that compares with your usual
                       mood at this time of day, and how a good friend would respond.
* reaction(reading) -> how her body and face respond straight away, before the AI has even answered.

Inspired by the emotion-tag approach of Open-LLM-VTuber and the companion design of AIRI (moeru-ai). Everything
stays on this PC in %APPDATA%\\DesktopWaifu\\user_mood.json, and "Forget me" wipes it.
"""
from __future__ import annotations

import json
import math
import re
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

# emotion -> words (lower case; * = prefix match)
LEXICON = {
    "joy": ["happy", "glad", "great", "awesome", "amazing", "yay", "love it", "excited", "fun", "wonderful", "nice",
            "good day", "best", "proud of me", "finally", "woo*", "lol", "haha*", "hehe*", "lmao", "sathutu*",
            "hari hondai", "niyamai", "maru"],
    "sadness": ["sad", "unhappy", "depress*", "cry*", "crying", "tears", "lonely", "alone", "miss*", "heartbroken",
                "hurts", "down", "empty", "lost", "hopeless", "worthless", "dukai", "duka*", "a*dano", "palu"],
    "anger": ["angry", "mad", "furious", "hate", "annoy*", "pissed", "rage", "unfair", "stupid", "idiot", "sick of",
              "tharaha*", "kenti"],
    "fear": ["scared", "afraid", "anxious", "anxiety", "nervous", "worried", "worry", "panic*", "terrified",
             "what if", "bayai", "baya*"],
    "stress": ["stress*", "overwhelm*", "deadline", "pressure", "too much", "can't handle", "exam*", "busy",
               "so much work", "burn* out", "burnout"],
    "tired": ["tired", "exhausted", "sleepy", "no sleep", "drained", "worn out", "mahansi*", "nidimatha*"],
    "shame": ["embarrass*", "ashamed", "awkward", "cringe", "humiliat*", "laja*"],
    "guilt": ["my fault", "sorry", "i messed up", "i failed", "regret*", "guilty"],
    "pride": ["i did it", "passed", "got the job", "won", "accepted", "promoted", "finished", "achieved", "nailed it"],
    "love": ["love you", "adore", "my favorite", "you're cute", "you are cute", "aadarei", "aadarey"],
    "bored": ["bored", "boring", "nothing to do", "kammali"],
}
NEGATION = re.compile(r"\b(not|no|never|isn't|wasn't|don't|didn't|can't|nah|neither)\b(\W+\w+){0,2}\W*$")
INTENSIFY = re.compile(r"\b(so|very|really|extremely|super|too|totally|soooo*|sooo*|godak|hari)\b")
EMOJI = {"joy": "😀😃😄😁😊🥰😍🤗🎉✨💕❤😂🤣", "sadness": "😢😭😞😔💔🥺😿", "anger": "😠😡🤬💢",
         "fear": "😨😰😱", "tired": "😴🥱😪", "shame": "😳🙈", "love": "😘💖💗💓💞"}
VALENCE = {"joy": 1.0, "pride": 1.0, "love": 1.0, "sadness": -1.0, "anger": -0.8, "fear": -0.8, "stress": -0.7,
           "tired": -0.4, "shame": -0.6, "guilt": -0.6, "bored": -0.3}
WEIGHT = {"pride": 1.4, "love": 1.2}      # good news wins over the context words around it ("passed my exam")
NEED = {"joy": "celebrate", "pride": "celebrate", "love": "affection", "sadness": "comfort", "anger": "calm",
        "fear": "reassure", "stress": "calm", "tired": "rest", "shame": "reassure", "guilt": "reassure",
        "bored": "play"}
HOW = {
    "celebrate": "share the happiness: be genuinely excited, ask what happened, praise them specifically",
    "affection": "be warm and a little shy; return the affection sincerely",
    "comfort": "slow down and be gentle: name the feeling, validate it, say you're here; ask one soft question; "
               "no jokes, no quick fixes, no toxic positivity",
    "calm": "stay calm and on their side; acknowledge the frustration first, don't argue or lecture; "
            "suggest one small, doable step only if it fits",
    "reassure": "reassure them kindly; it's okay, mistakes and worries are human; remind them of their strengths",
    "rest": "be soft and caring; suggest a short break, water or sleep without nagging",
    "play": "be playful; suggest a fun thing you could do together (a game of catch, a song, a dance)",
}


@dataclass
class Reading:
    emotion: str = "neutral"
    intensity: float = 0.0       # 0..1
    valence: float = 0.0         # -1..1
    need: str = ""

    @property
    def strong(self) -> bool:
        return self.intensity >= 0.55


def _matches(low: str, word: str) -> list[int]:
    if word.endswith("*"):
        pat = r"\b" + re.escape(word[:-1]).replace(r"\*", r"\w*") + r"\w*"
    else:
        pat = r"\b" + re.escape(word).replace(r"\*", r"\w*") + r"\b"
    return [m.start() for m in re.finditer(pat, low)]


class EmotionIQ:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.history: list[dict] = []      # {"t": epoch, "e": emotion, "i": intensity, "v": valence, "src": ...}
        try:
            self.history = json.loads(self.path.read_text(encoding="utf-8")).get("history", [])[-600:]
        except Exception:  # noqa: BLE001
            self.history = []
        self.last: Reading = Reading()

    # ------------------------------------------------------------------ understanding a message
    def read(self, text: str) -> Reading:
        low = " " + text.lower() + " "
        scores: dict[str, float] = {}
        for emo, words in LEXICON.items():
            for w in words:
                for pos in _matches(low, w):
                    before = low[max(0, pos - 28):pos]
                    neg = bool(NEGATION.search(before))
                    boost = 1.5 if INTENSIFY.search(before[-14:]) else 1.0
                    if neg and emo == "joy":            # "not happy" reads as sad
                        scores["sadness"] = scores.get("sadness", 0) + 0.8 * boost
                    elif neg:                           # "not scared" = calmer, ignore
                        continue
                    else:
                        scores[emo] = scores.get(emo, 0) + WEIGHT.get(emo, 1.0) * boost
        for emo, chars in EMOJI.items():
            n = sum(text.count(ch) for ch in chars)
            if n:
                scores[emo] = scores.get(emo, 0) + 0.9 * n
        if not scores:
            self.last = Reading()
            return self.last
        emo = max(scores, key=scores.get)
        raw = scores[emo]
        caps = sum(1 for w in re.findall(r"[A-Za-z]{3,}", text) if w.isupper())
        bangs = min(3, text.count("!"))
        stretched = len(re.findall(r"(\w)\1{2,}", text))           # "nooooo", "yaaay"
        raw += 0.35 * caps + 0.2 * bangs + 0.25 * stretched
        intensity = 1 - math.exp(-raw * 0.75)
        self.last = Reading(emo, round(intensity, 2), VALENCE.get(emo, 0.0), NEED.get(emo, ""))
        return self.last

    def observe(self, r: Reading, source: str = "text") -> None:
        if r.emotion == "neutral":
            return
        self.history.append({"t": time.time(), "e": r.emotion, "i": r.intensity, "v": r.valence, "src": source})
        self.history = self.history[-600:]
        self.save()

    def smiled(self) -> None:
        """The webcam saw you smile."""
        self.observe(Reading("joy", 0.45, 1.0, "celebrate"), source="webcam")

    # ------------------------------------------------------------------ remembering patterns
    def _recent(self, hours: float) -> list[dict]:
        cut = time.time() - hours * 3600
        return [h for h in self.history if h["t"] >= cut]

    def mood_now(self) -> float:
        """Your mood over the last ~2 hours, -1..1 (recent readings count more)."""
        now = time.time()
        num = den = 0.0
        for h in self._recent(2.0):
            w = math.exp(-(now - h["t"]) / 2400.0) * (0.4 + h["i"])
            num += h["v"] * w
            den += w
        return num / den if den else 0.0

    def usual_at_this_time(self) -> tuple[str, int]:
        """The feeling you most often have around this hour (from up to the last 30 days)."""
        hr = datetime.now().hour
        cut = time.time() - 30 * 86400
        counts: dict[str, int] = {}
        for h in self.history:
            if h["t"] >= cut and abs(datetime.fromtimestamp(h["t"]).hour - hr) <= 1 and h["src"] == "text":
                counts[h["e"]] = counts.get(h["e"], 0) + 1
        if not counts:
            return "", 0
        e = max(counts, key=counts.get)
        return e, counts[e]

    def streak(self, emotion: str, hours: float = 24.0) -> int:
        return sum(1 for h in self._recent(hours) if h["e"] == emotion)

    def guidance(self, user: str = "they") -> str:
        """A note for her AI brain about the user's feelings and how to respond."""
        r = self.last
        parts = []
        if r.emotion != "neutral":
            word = {"stress": "stressed", "tired": "tired", "bored": "bored", "love": "affectionate toward you",
                    "pride": "proud", "joy": "happy", "sadness": "sad", "anger": "angry or frustrated",
                    "fear": "worried or scared", "shame": "embarrassed", "guilt": "guilty"}.get(r.emotion, r.emotion)
            level = "very " if r.intensity > 0.75 else "" if r.intensity > 0.4 else "a little "
            parts.append(f"{user} seems {level}{word} right now.")
            n = self.streak(r.emotion)
            if n >= 3 and r.valence < 0:
                parts.append(f"This is the {n}th time today they've felt this way: gently check in on how they're "
                             "really doing, and remember it.")
            parts.append("Respond like a caring friend: " + HOW.get(r.need, "be natural") + ".")
        mood = self.mood_now()
        if mood < -0.35 and r.valence >= 0:
            parts.append(f"Earlier {user} seemed down; be extra kind, and glad if they're feeling better.")
        usual, n = self.usual_at_this_time()
        if usual and n >= 4 and VALENCE.get(usual, 0) < 0 and r.emotion == "neutral":
            parts.append(f"Around this time of day {user} often feels {usual}; be supportive without mentioning it "
                         "unless it fits.")
        if not parts:
            return ""
        return "Emotional awareness: " + " ".join(parts)

    # ------------------------------------------------------------------ her immediate, visible response
    @staticmethod
    def reaction(r: Reading) -> tuple[str, str | None]:
        """(her face emotion, a body pose or gesture or None) shown at once while she thinks of a reply."""
        if r.emotion == "neutral" or r.intensity < 0.3:
            return "", None
        return {
            "joy": ("happy", "cheer" if r.strong else None),
            "pride": ("excited", "clap" if r.strong else "thumbs_up"),
            "love": ("shy", "heart" if r.strong else None),
            "sadness": ("sad", "hug_self" if r.strong else None),
            "anger": ("surprised", None),
            "fear": ("sad", None),
            "stress": ("thinking", None),
            "tired": ("sleepy", None),
            "shame": ("shy", None),
            "guilt": ("sad", None),
            "bored": ("playful", None),
        }.get(r.emotion, ("", None))

    # ------------------------------------------------------------------ storage
    def save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps({"history": self.history[-600:]}), encoding="utf-8")
        except OSError:
            pass

    def forget(self) -> None:
        self.history = []
        self.last = Reading()
        self.save()
