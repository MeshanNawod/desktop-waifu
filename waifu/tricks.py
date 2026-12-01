"""Tricks you teach her: "when I say good night, wave" -> from then on "good night" makes her wave.

Saved in %APPDATA%\\DesktopWaifu\\tricks.json. "Forget the trick good night" removes one; "what tricks do you know?"
lists them.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .poses import parse_command

HEAD_RE = re.compile(r"^\s*(?:when|whenever|if)\s+i\s+say\s+(.+)$", re.I)
FORGET_RE = re.compile(r"^\s*(?:forget|unlearn|remove)\s+(?:the\s+)?trick\s+[\"'“”]?(.+?)[\"'“”]?\s*[.!]*\s*$", re.I)
LIST_RE = re.compile(r"\b(what|which) tricks\b|\blist (your|the) tricks\b", re.I)


def _action(text: str) -> str | None:
    """The thing to do, from words like "wave", "you should jump", "do a heart"."""
    t = re.sub(r"^(?:then\s+)?(?:you\s+)?(?:should|must|can|please|have to|need to|do a|do the|do)?\s*", "",
               text.strip(), flags=re.I)
    return parse_command(t) or parse_command(text)


def _norm(s: str) -> str:
    return re.sub(r"[^\w\s']", "", s.lower()).strip()


class Tricks:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        try:
            self.tricks: dict[str, str] = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            self.tricks = {}

    def save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.tricks, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass

    def teach(self, text: str) -> tuple[str, str] | None | str:
        """("good night", "wave") when taught; "unknown" when the action isn't something she can do; else None."""
        m = HEAD_RE.match(text)
        if not m:
            return None
        rest = m.group(1).strip().rstrip(".!")
        phrase = action = None
        if re.search(r"[,:;]", rest):                        # "good night, wave"
            phrase, action_text = re.split(r"\s*[,:;]\s*", rest, maxsplit=1)
            action = _action(action_text)
        else:                                                # "good night wave": find the split that's an action
            words = rest.split()
            for k in range(len(words) - 1, 0, -1):
                a = _action(" ".join(words[k:]))
                if a:
                    phrase, action = " ".join(words[:k]), a
                    break
            if phrase is None:
                phrase = rest
        q = re.match(r"^[\"'“”](.+?)[\"'“”]\s*,?\s*(.+)$", rest)          # "I love you" make a heart
        if q and _action(q.group(2)):
            phrase, action = q.group(1), _action(q.group(2))
        # drop filler left between the phrase and the action: "banana you should" -> "banana"
        if not q:
            phrase = re.sub(r"(\s+(you should|you must|you can|you have to|should|must|please|then|"
                            r"make an?|make the|make|do an?|do the|do))+\s*$", "", (phrase or "").strip(), flags=re.I)
        phrase = _norm(re.sub(r"^[\"'“”]|[\"'“”]$", "", phrase))
        if not phrase or not action:
            return "unknown"
        self.tricks[phrase] = action
        self.save()
        return phrase, action

    def forget(self, text: str) -> str | None:
        m = FORGET_RE.match(text)
        if not m:
            return None
        phrase = _norm(m.group(1))
        self.tricks.pop(phrase, None)
        self.save()
        return phrase

    def lookup(self, text: str) -> str | None:
        """A learned phrase said on its own (or with a little extra like 'Doni, good night!') -> its action."""
        low = _norm(text)
        if not low:
            return None
        for phrase, action in sorted(self.tricks.items(), key=lambda kv: -len(kv[0])):
            if low == phrase or (re.search(rf"\b{re.escape(phrase)}\b", low) and len(low.split()) <= len(phrase.split()) + 2):
                return action
        return None

    def describe(self) -> str:
        if not self.tricks:
            return ""
        return ", ".join(f"\"{p}\" → {a.replace('_', ' ')}" for p, a in self.tricks.items())

    def wipe(self) -> None:
        self.tricks = {}
        self.save()
