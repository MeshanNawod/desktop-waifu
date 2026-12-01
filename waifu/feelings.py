"""How a touch makes her *feel*: every body part, soft or hard, mapped onto nine emotions.

    joy · fear · anger · sadness · disgust · surprise · guilt · shame · pride

The feeling depends on WHERE you touch, HOW (soft: click, stroke, head pat, gentle hold;
hard: smack, squeezing far too long), how fond she is of you, what just happened (did she just
do something good? something bad? was she asleep / looking away?), and how often you keep doing it.
Each feeling has its own face, body pose and little visual effect (see vrm_character.body_pose,
waifu_core._paint_feeling) and its own lines.
"""
from __future__ import annotations

import random
import time
from dataclasses import dataclass

FEELINGS = ("joy", "fear", "anger", "sadness", "disgust", "surprise", "guilt", "shame", "pride")

# which group of her body each touch zone belongs to
PART = {"head": "head", "hair": "hair", "eyes": "face", "nose": "face", "mouth": "face", "cheek": "face",
        "hand": "hand", "chest": "chest", "skirt": "chest", "body": "body", "legs": "legs", "scarf": "hair"}

# the face each feeling wears (existing expression names understood by every character)
FACE = {"joy": "happy", "fear": "fear", "anger": "angry", "sadness": "sad", "disgust": "disgust",
        "surprise": "surprised", "guilt": "guilt", "shame": "shame", "pride": "pride"}

LINES: dict[str, list[str]] = {
    # ---- joy
    "joy:head": ["Ehehe~ head pats are the best!", "Mmm~ more, please!", "*happy wiggle* That feels so nice~"],
    "joy:hair": ["You like my hair? Ehehe~", "It tickles when you play with my hair!"],
    "joy:face": ["Ehehe~", "Hehe, hi hi~"],
    "joy:nose": ["Boop! Hehe, you got me~", "Boop boop~!"],
    "joy:cheek": ["Ehehe, that tickles my cheek~", "Squishy, right? Hehe."],
    "joy:eyes": ["Peekaboo~! Hehe.", "Hey, I can't see~ hehe!"],
    "joy:mouth": ["Mmh? Hehe, are you shushing me?"],
    "joy:hand": ["Holding hands makes me so happy~", "Your hand is so warm!"],
    "joy:body": ["Ahaha! Stop, that tickles!", "Hehe, hi hi~!"],
    "joy:legs": ["Hehe, my feet are ticklish!"],
    "joy:*": ["Yay~!", "Ehehe, I'm so happy!"],
    # ---- fear
    "fear:head": ["Eek! P-please don't hit me...", "*flinches* I-I'll be good, okay?"],
    "fear:face": ["Ow! My eye! That's scary...", "D-don't do that, you scared me..."],
    "fear:hand": ["Ow, you're hurting my hand... please let go.", "*trembles* That hurts..."],
    "fear:legs": ["Waaah, don't, I'll fall!", "S-stop, that's scary!"],
    "fear:*": ["*shaking* P-please stop...", "I'm scared... why are you doing this?"],
    # ---- anger
    "anger:head": ["OW! Hey!! That hurt! Hmph!", "Don't hit my head, baka!"],
    "anger:hair": ["Owww, don't pull my hair! Hmph!", "Hey! My hair is not a rope!"],
    "anger:face": ["Did you just slap me?! Hmph!", "Hey! Not my face!"],
    "anger:hand": ["Ow! Don't slap my hand!", "Hmph! Rude!"],
    "anger:chest": ["Pervert!! Hands off! Hmph!", "W-what do you think you're doing?! Baka!"],
    "anger:body": ["Ouch! That's not funny!", "Hey! Stop that right now!"],
    "anger:*": ["Hmph! I'm mad at you!", "Grrr... stop it!"],
    # ---- sadness
    "sadness:head": ["*sniff*... that really hurt...", "Why are you being mean to me...?"],
    "sadness:face": ["*tears up* ...that really stung...", "Ow... *sniff*"],
    "sadness:eyes": ["*tears up* ...my eye hurts...", "Ow, my eye... *sniff*"],
    "sadness:mouth": ["Ow... my lip... *sniff*"],
    "fear:eyes": ["Ow! My eye! That's scary...", "D-don't poke my eyes, please..."],
    "anger:mouth": ["Hey! Not my mouth! Hmph!"],
    "surprise:eyes": ["Hwah?! My eye!", "Eek! Don't startle me like that!"],
    "sadness:body": ["Ow... *sniffle*", "I thought we were friends..."],
    "sadness:*": ["*sniff*... okay...", "That made me sad..."],
    # ---- disgust
    "disgust:face": ["Eww, don't put your cursor in my mouth!", "Bleh! Where has that cursor been?!"],
    "disgust:chest": ["Ew, no. Gross. Stop.", "...Seriously? Ewww."],
    "disgust:legs": ["Eww, not my feet!", "Why are you poking my feet? Weirdo."],
    "disgust:*": ["Ugh, okay, that's enough. Eww.", "Ew ew ew, stop it!"],
    # ---- surprise
    "surprise:head": ["Hwah?! Oh, it's you!", "Eek! You startled me!"],
    "surprise:face": ["Hyah! My nose!", "Wh-what? Did you just boop me?!"],
    "surprise:hand": ["Oh! You want to hold my hand?", "Huh?! My hand?"],
    "surprise:chest": ["Kyaa?! Wh-what was that?!", "Eh?! S-sudden!"],
    "surprise:body": ["Hyaa! Don't sneak up on me!", "Eep!"],
    "surprise:legs": ["Waah! My leg!", "Hm?! Oh!"],
    "surprise:*": ["Wah! You scared me!", "Hm?!"],
    # ---- guilt
    "guilt:*": ["...I'm sorry I yelled at you earlier.", "*looks down* ...sorry. I didn't mean it.",
                "You're being so nice even though I was mean... sorry."],
    "guilt:head": ["*looks down* ...you're not mad at me? I'm sorry...", "...Thank you. And sorry."],
    # ---- shame
    "shame:chest": ["Kyaa! D-don't touch there! *hides face*", "Th-that's embarrassing! Don't look at me!"],
    "shame:face": ["*hides face* D-don't stare at me like that...", "M-my face is so red right now..."],
    "shame:hand": ["H-holding hands... that's embarrassing...", "*covers face* Everyone can see us..."],
    "shame:hair": ["*hides* My hair is a mess, don't look...", "Eh... s-stop staring..."],
    "shame:legs": ["N-not my legs! That's embarrassing!", "*covers face* Wh-why there?!"],
    "shame:*": ["*hides face* So embarrassing...", "Uuu... don't look at me..."],
    # ---- pride
    "pride:head": ["Hehe~ I did a good job, right? Praise me more!", "Hmph~ of course, I'm amazing!",
                   "*puffs chest* I knew you'd notice~"],
    "pride:*": ["Hehe, I'm pretty great, huh?", "Hmph~ you may admire me."],
}


def line(feeling: str, part: str, zone: str = "") -> str:
    from .reactions import TRANSLATED          # her lines in your chosen language (language.py)
    pool = None
    if TRANSLATED:
        pool = (TRANSLATED.get(f"feel:{feeling}:{zone}") or TRANSLATED.get(f"feel:{feeling}:{part}")
                or TRANSLATED.get(f"feel:{feeling}:*"))
    pool = pool or (LINES.get(f"{feeling}:{zone}") or LINES.get(f"{feeling}:{part}") or LINES.get(f"{feeling}:*")
                    or ["..."])
    return random.choice(pool)


@dataclass
class Feeling:
    name: str           # one of FEELINGS
    intensity: float    # 0..1
    part: str
    hard: bool
    text: str
    valence: float      # how good it felt (-1..1)


class Heart:
    """Decides how each touch feels, remembering recent context."""

    def __init__(self):
        self.recent: list[tuple[float, str, bool]] = []      # (time, part, hard)
        self.last_touch = time.time()
        self.proud_until = 0.0            # she just did something good (cleaned up, planted, sang...)
        self.guilty_until = 0.0           # she was mean / made a mess recently
        self.last_feeling = ""

    def accomplished(self, seconds: float = 120) -> None:
        self.proud_until = time.time() + seconds

    def did_wrong(self, seconds: float = 300) -> None:
        self.guilty_until = time.time() + seconds

    def feel(self, zone: str, kind: str, affection: float, state: str = "awake", facing_away: bool = False) -> Feeling:
        now = time.time()
        part = PART.get(zone, "body")
        hard = kind == "rough"
        soft = not hard
        self.recent = [r for r in self.recent if now - r[0] < 25] + [(now, part, hard)]
        hard_hits = sum(1 for _t, _p, h in self.recent if h)
        same_soft = sum(1 for t, p, h in self.recent if not h and p == part and now - t < 15)
        idle = now - self.last_touch
        self.last_touch = now
        a = affection
        r = random.random()

        # ------- the touch came out of nowhere
        if (state == "sleeping" or facing_away or idle > 300) and r < 0.75:
            name = "surprise"
        # ------- hard touches
        elif hard:
            if hard_hits >= 3:
                name = "fear" if a < 50 or r < 0.5 else "sadness"
            elif part == "chest":
                name = "anger" if r < 0.6 else "shame"
            elif part == "face" and zone == "mouth":
                name = "disgust" if r < 0.5 else "anger"
            elif part == "face" and zone == "eyes":
                name = "fear" if r < 0.5 else "sadness"
            elif part in ("hand", "legs"):
                name = "fear" if a < 35 else "anger"
            elif part == "body":
                name = "sadness" if r < 0.45 else "anger"
            else:                                   # head, hair, cheek, nose
                name = "fear" if a < 25 else "anger"
        # ------- soft touches
        else:
            if same_soft >= 6:
                name = "disgust"                    # okay okay, that's enough
            elif now < self.guilty_until and part in ("head", "hand", "face") and r < 0.7:
                name = "guilt"
            elif now < self.proud_until and part in ("head", "hair") and r < 0.8:
                name = "pride"
            elif part == "chest":
                name = "shame" if a < 70 or r < 0.5 else "joy"
                if a < 15:
                    name = "disgust"
            elif part == "legs":
                name = "shame" if r < 0.5 else "surprise"
            elif part == "hand":
                name = "shame" if a < 45 and r < 0.6 else "joy"
            elif part == "face":
                if zone == "mouth" and same_soft >= 2:
                    name = "disgust"
                elif zone in ("eyes", "nose") and r < 0.6:
                    name = "surprise"
                else:
                    name = "shame" if a < 40 and r < 0.5 else "joy"
            elif part == "hair":
                name = "shame" if r < 0.25 else "joy"
            elif part == "head":
                name = "pride" if a > 70 and r < 0.15 else "joy"
            else:
                name = "joy" if r < 0.7 else "surprise"
        intensity = (0.75 + 0.25 * min(1.0, hard_hits / 3)) if hard else (0.45 + 0.1 * min(4, same_soft))
        valence = {"joy": 0.8, "pride": 0.7, "surprise": 0.1, "guilt": -0.2, "shame": -0.1, "disgust": -0.4,
                   "sadness": -0.7, "anger": -0.7, "fear": -0.9}[name]
        self.last_feeling = name
        if name in ("anger",):
            self.did_wrong(240)                     # she may feel bad about snapping at you later
        return Feeling(name, min(1.0, intensity), part, hard, line(name, part, zone), valence)
