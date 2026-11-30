"""Her mind: a brain-inspired long-term memory (see waifu/ltm, adapted from ltm_for_llms by Sithij).

* Everything she lives through (chats, touches, songs, her pets, the garden...) is noted into the current
  *scene*; a scene becomes one short-term (hippocampus) episode after a few moments or a few minutes.
* When you talk, words in your message pull related long-term concepts (and their strongest neighbour in
  the memory graph) into her mind, with human-like fuzzy time ("a couple of weeks ago").
* When she sleeps, her own brain (open-source local model, or Gemini) consolidates the day's episodes into
  concept units + synapses, fuses duplicates and strengthens links. Then she may tell you a dream.
* A full head makes her drowsy (fatigue grows with unconsolidated episodes).
"""
from __future__ import annotations

import logging
import random
import re
import threading
import time
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, Signal

from .ltm.consolidation import SleepConsolidator
from .ltm.models import STMEpisode
from .ltm.storage import BrainStorage

log = logging.getLogger(__name__)

STOP = set("""a an the and or but if then so to of in on at by for with from up down out over under again about into
through during before after above below is am are was were be been being have has had do does did doing i me my mine
myself you your yours yourself he him his she her hers it its they them their what which who whom this that these those
can could would should will shall may might must just very really too also not no yes ok okay oh ah um uh hey hi hello
lol haha hehe like get got go going went come came make made know think want need let lets let's im i'm you're it's
dont don't cant can't wont won't didn't doesn't isn't wasn't one two some any all much many more most other such own
same than now today tonight here there when where why how well still even back way thing things something anything
please thanks thank sorry yeah yep nope gonna wanna gotta tell said say says see saw look looking""".split())


def keywords(text: str, limit: int = 8) -> list[str]:
    words = re.findall(r"[a-zA-Z][a-zA-Z'\-]{2,}", text.lower())
    out, seen = [], set()
    for w in words:
        w = w.strip("'-")
        if len(w) < 3 or w in STOP or w in seen:
            continue
        seen.add(w)
        out.append(w)
        if len(out) >= limit:
            break
    return out


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "companion"


class Mind(QObject):
    slept = Signal(dict)            # consolidation result (emitted on the GUI thread via queued connection)
    dreamt = Signal(str)

    SCENE_NOTES = 6                 # moments per scene
    SCENE_SECONDS = 8 * 60          # or this long

    def __init__(self, path: Path, name: str, user: str = ""):
        super().__init__()
        self.store = BrainStorage(str(path))
        self.profile = slug(name)
        self.store.set_active_profile(self.profile, name, f"Desktop companion of {user or 'the user'}")
        self.name, self.user = name, user or "the user"
        self.private = False
        self._scene: list[tuple[str, str, float, str | None, list[str]]] = []
        self._scene_t0 = 0.0
        self._sleeping = False
        self._recent_recall: dict[str, float] = {}
        self.last_result: dict | None = None

    # ------------------------------------------------------------------ living (short-term memory)
    def note(self, kind: str, text: str, valence: float = 0.0, opinion: str | None = None,
             tags: list[str] | None = None, important: bool = False) -> None:
        """Something happened. It goes into the current scene; scenes become short-term episodes."""
        if self.private or not text.strip():
            return
        now = time.time()
        if not self._scene:
            self._scene_t0 = now
        self._scene.append((kind, text.strip(), max(-1.0, min(1.0, valence)), opinion, tags or keywords(text, 5)))
        if important or len(self._scene) >= self.SCENE_NOTES or now - self._scene_t0 > self.SCENE_SECONDS:
            self.flush()

    def flush(self) -> None:
        if not self._scene:
            return
        scene, self._scene = self._scene, []
        tags: list[str] = []
        for _k, _t, _v, _o, tg in scene:
            for t in tg:
                if t not in tags:
                    tags.append(t)
        kinds = sorted({k for k, *_ in scene})
        content = " ".join(t if t.endswith((".", "!", "?")) else t + "." for _k, t, *_ in scene)
        opinion = next((o for *_x, o, _tg in reversed(scene) if o), None)
        val = sum(v for _k, _t, v, *_ in scene) / len(scene)
        ep = STMEpisode(raw_content=content[:1800], tags=(kinds + tags)[:14], immediate_opinion=opinion,
                        emotional_valence=round(val, 2))
        try:
            self.store.save_stm_episode(ep, profile_id=self.profile)
        except Exception as e:  # noqa: BLE001
            log.warning("could not save memory episode: %s", e)

    # ------------------------------------------------------------------ remembering (long-term memory)
    def recall(self, text: str, k: int = 3) -> str:
        """Long-term memories that surface when she hears `text` (a block for her prompt, or '')."""
        if self.private:
            return ""
        tags = keywords(text, 8)
        if not tags:
            return ""
        try:
            hits = self.store.search_by_tags(tags, profile_id=self.profile, limit=k)
        except Exception as e:  # noqa: BLE001
            log.info("memory search failed: %s", e)
            return ""
        lines = []
        for unit, score in hits:
            if score < 0.08:
                continue
            story = re.sub(r"\s+", " ", unit.opinion_and_story or "").strip()
            if len(story) > 260:
                story = story[:257] + "..."
            line = f"- {unit.name} ({unit.perceived_time}; memory feels {unit.fuzziness.replace('_', ' ')})"
            if story:
                line += f": {story}"
            if unit.connected_concepts_summary:
                line += f" [linked in your mind to: {', '.join(unit.connected_concepts_summary[:3])}]"
            lines.append(line)
            self._recent_recall[unit.id] = time.time()
        if not lines:
            return ""
        return ("\nMemories that come to mind right now (your own long-term memory; times are how far back they "
                "feel, older ones are fuzzier; bring them up only if they fit naturally):\n" + "\n".join(lines) + "\n")

    def reminisce(self) -> dict | None:
        """A meaningful memory to bring up by herself (not one she talked about recently)."""
        try:
            concepts = self.store.get_all_concepts(profile_id=self.profile)
        except Exception:  # noqa: BLE001
            return None
        now = time.time()
        pool = [c for c in concepts if c.importance >= 0.5 and now - self._recent_recall.get(c.id, 0) > 3 * 3600]
        if not pool:
            return None
        w = [c.importance * (1.0 + c.access_count * 0.1) * (1.3 if c.emotional_valence > 0.2 else 1.0) for c in pool]
        c = random.choices(pool, weights=w)[0]
        p = self.store.get_perceived_concept(c.id, profile_id=self.profile, touch=True)
        self._recent_recall[c.id] = now
        return None if p is None else {"name": p.name, "when": p.perceived_time, "story": p.opinion_and_story[:300]}

    # ------------------------------------------------------------------ tiredness
    def fatigue(self) -> dict:
        try:
            return self.store.get_fatigue_status(profile_id=self.profile)
        except Exception:  # noqa: BLE001
            return {"fatigue_score": 0.0, "sleep_urgency": "alert", "unconsolidated_memories_count": 0}

    # ------------------------------------------------------------------ sleeping, consolidating, dreaming
    def sleep(self, llm: Callable[[str, str], str] | None, dream_llm: Callable[[str, str], str] | None = None) -> bool:
        """Consolidate short-term episodes into long-term memory in the background. False if nothing to do."""
        self.flush()
        if self._sleeping or self.private:
            return False
        if not self.store.get_unconsolidated_stm(profile_id=self.profile, limit=1):
            return False
        self._sleeping = True

        def work():
            try:
                res = SleepConsolidator(self.store, llm).run_sleep_cycle(profile_id=self.profile, max_episodes=20)
                self.last_result = res
                log.info("Slept: %s", res.get("details") or res.get("message"))
                self.slept.emit(res)
                if res.get("status") == "consolidated":
                    d = self._dream(dream_llm or llm)
                    if d:
                        self.dreamt.emit(d)
            except Exception as e:  # noqa: BLE001
                log.warning("sleep consolidation failed: %s", e)
            finally:
                self._sleeping = False

        threading.Thread(target=work, name="mind-sleep", daemon=True).start()
        return True

    def _dream(self, llm: Callable[[str, str], str] | None) -> str:
        concepts = self.store.get_all_concepts(profile_id=self.profile)
        if not concepts:
            return ""
        recent = sorted(concepts, key=lambda c: c.updated_at, reverse=True)[:6]
        picks = random.sample(recent, min(3, len(recent)))
        bits = "\n".join(f"- {c.name}: {(c.opinion_and_story or '')[:200]}" for c in picks)
        if llm is not None:
            try:
                out = llm(f"You are {self.name}, a cute anime girl who lives on {self.user}'s desktop. You just woke "
                          "up from a nap during which your brain sorted today's memories.",
                          "Your memories from today:\n" + bits + "\n\nTell " + self.user + " about the dream you just had, "
                          "in ONE or TWO short, whimsical, first-person sentences that mix these memories in a "
                          "dream-like way. No emoji, no stage directions, no lists.")
                out = re.sub(r"<think>[\s\S]*?</think>", "", out or "").strip().strip('"')
                out = re.sub(r"^\[[a-z]+\]\s*", "", out)
                if 10 < len(out) < 400:
                    return out
            except Exception as e:  # noqa: BLE001
                log.info("dream failed: %s", e)
        names = [c.name.lower() for c in picks]
        if len(names) >= 2:
            return f"*yawn* I dreamed that {names[0]} and {names[1]} were floating on clouds... it was so strange~"
        return f"*yawn* I dreamed about {names[0]}..."

    # ------------------------------------------------------------------ housekeeping
    def seed_from_facts(self, facts: list[str]) -> int:
        """First run: what she already knew about you becomes short-term memories to consolidate."""
        n = 0
        for f in facts:
            if f.strip():
                self.store.save_stm_episode(STMEpisode(raw_content=f"Something I know about {self.user}: {f}",
                                                       tags=["about_user"] + keywords(f, 6),
                                                       emotional_valence=0.3), profile_id=self.profile)
                n += 1
        return n

    def stats(self) -> dict:
        try:
            c = len(self.store.get_all_concepts(profile_id=self.profile))
            a = len(self.store.get_all_associations(profile_id=self.profile))
        except Exception:  # noqa: BLE001
            c = a = 0
        f = self.fatigue()
        return {"concepts": c, "associations": a, "pending": f.get("unconsolidated_memories_count", 0),
                "fatigue": f.get("fatigue_score", 0.0), "urgency": f.get("sleep_urgency", "alert")}

    def forget_everything(self) -> None:
        self._scene = []
        try:
            self.store.clear_memory(scope="everything", profile_id=self.profile)
        except TypeError:
            self.store.clear_memory("everything", profile_id=self.profile)
