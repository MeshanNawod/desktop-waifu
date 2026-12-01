"""Her language: what she speaks, her voice for it, and her own little lines translated.

Pick a language (right-click → 🌐 Language). Then:
  * her AI brain replies in that language;
  * her voice switches to a Microsoft neural voice for it (online, nothing to install);
  * her built-in lines (reactions, quips, reminders...) are translated once by her own AI brain and saved in
    %APPDATA%\\DesktopWaifu\\lines\\<code>.json, so after that they work offline too ("downloaded" when you choose);
  * if Windows has no offline voice for that language, she tells you where to download one (Settings → Speech).
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Callable

from .config import APP_DIR

log = logging.getLogger(__name__)
LINES_DIR = APP_DIR / "lines"

# code: (menu label, name for her AI, Microsoft neural voice, pitch, words that identify a Windows offline voice)
LANGUAGES: dict[str, tuple[str, str, str, str, tuple[str, ...]]] = {
    "auto": ("Same as I write (auto)", "", "", "", ()),
    "en": ("English", "English", "", "", ("english",)),
    "si": ("සිංහල  Sinhala", "Sinhala (in Sinhala script)", "si-LK-ThiliniNeural", "+12Hz", ("sinhala",)),
    "singlish": ("Singlish (Sinhala in English letters)",
                 "Singlish: Sinhala written in English letters, mixed naturally with English words, the way young "
                 "Sri Lankans text (e.g. \"mata hari sathutui~ oyata kohomada?\")", "", "", ("english",)),
    "ta": ("தமிழ்  Tamil", "Tamil", "ta-LK-SaranyaNeural", "+12Hz", ("tamil",)),
    "ja": ("日本語  Japanese", "Japanese", "ja-JP-NanamiNeural", "+20Hz", ("japanese", "haruka", "ayumi")),
    "ko": ("한국어  Korean", "Korean", "ko-KR-SunHiNeural", "+15Hz", ("korean",)),
    "zh": ("中文  Chinese", "Simplified Chinese", "zh-CN-XiaoyiNeural", "+12Hz", ("chinese", "huihui")),
    "hi": ("हिन्दी  Hindi", "Hindi", "hi-IN-SwaraNeural", "+12Hz", ("hindi",)),
    "bn": ("বাংলা  Bengali", "Bengali", "bn-IN-TanishaaNeural", "+12Hz", ("bengali", "bangla")),
    "ur": ("اردو  Urdu", "Urdu", "ur-PK-UzmaNeural", "+10Hz", ("urdu",)),
    "ne": ("नेपाली  Nepali", "Nepali", "ne-NP-HemkalaNeural", "+10Hz", ("nepali",)),
    "th": ("ไทย  Thai", "Thai", "th-TH-PremwadeeNeural", "+12Hz", ("thai",)),
    "vi": ("Tiếng Việt  Vietnamese", "Vietnamese", "vi-VN-HoaiMyNeural", "+12Hz", ("vietnamese",)),
    "id": ("Bahasa Indonesia", "Indonesian", "id-ID-GadisNeural", "+12Hz", ("indonesian",)),
    "ms": ("Bahasa Melayu  Malay", "Malay", "ms-MY-YasminNeural", "+12Hz", ("malay",)),
    "fil": ("Filipino", "Filipino (Tagalog)", "fil-PH-BlessicaNeural", "+12Hz", ("filipino", "tagalog")),
    "ar": ("العربية  Arabic", "Arabic", "ar-SA-ZariyahNeural", "+10Hz", ("arabic",)),
    "tr": ("Türkçe  Turkish", "Turkish", "tr-TR-EmelNeural", "+12Hz", ("turkish",)),
    "ru": ("Русский  Russian", "Russian", "ru-RU-SvetlanaNeural", "+12Hz", ("russian", "irina")),
    "es": ("Español  Spanish", "Spanish", "es-ES-ElviraNeural", "+12Hz", ("spanish", "helena", "sabina")),
    "pt": ("Português  Portuguese", "Brazilian Portuguese", "pt-BR-FranciscaNeural", "+12Hz", ("portuguese", "maria")),
    "fr": ("Français  French", "French", "fr-FR-DeniseNeural", "+12Hz", ("french", "hortense")),
    "de": ("Deutsch  German", "German", "de-DE-KatjaNeural", "+12Hz", ("german", "hedda", "katja")),
    "it": ("Italiano  Italian", "Italian", "it-IT-ElsaNeural", "+12Hz", ("italian", "elsa")),
}


def prompt_rule(code: str) -> str:
    """The sentence for her system prompt."""
    if code in ("", "auto"):
        return "Reply in the same language the user writes in (Sinhala, Singlish, English or anything else)."
    name = LANGUAGES.get(code, LANGUAGES["en"])[1]
    return f"Always reply in {name}, whatever language the user writes in. Keep the same cute personality."


def has_offline_voice(code: str) -> bool:
    """Does Windows have an offline (SAPI) voice for this language?"""
    words = LANGUAGES.get(code, ("", "", "", "", ()))[4]
    if not words:
        return True
    try:
        import pyttsx3
        eng = pyttsx3.init()
        names = " ".join((v.name or "") + " " + " ".join(map(str, getattr(v, "languages", []) or []))
                         for v in eng.getProperty("voices")).lower()
        eng.stop()
        return any(w in names for w in words)
    except Exception:  # noqa: BLE001
        return True


# ------------------------------------------------------------------ her built-in lines, translated
def translated_path(code: str) -> Path:
    return LINES_DIR / f"{code}.json"


BUNDLED_DIR = Path(__file__).resolve().parent.parent / "assets" / "lang"   # ready-made lines that ship with the app


def load_translation(code: str) -> dict[str, list[str]]:
    """Ready-made lines that ship with the app (Sinhala, Singlish), plus any her AI translated on this PC."""
    out: dict[str, list[str]] = {}
    for f in (BUNDLED_DIR / f"{code}.json", translated_path(code)):
        try:
            out.update(json.loads(f.read_text(encoding="utf-8")))
        except Exception:  # noqa: BLE001
            pass
    return out


def translate_lines(code: str, lines: dict[str, list[str]], complete: Callable[[str, str], str],
                    progress: Callable[[float], None] | None = None, chunk: int = 25) -> dict[str, list[str]]:
    """Translate every line with her AI brain, in chunks; keeps what's already done so it can resume."""
    name = LANGUAGES[code][1]
    done = load_translation(code)
    todo = [k for k in lines if k not in done]
    system = ("You translate short lines spoken by Doni, a cute anime girl desktop companion. Translate into "
              f"{name}. Keep the meaning, the cute tone, '~' and '...' and names (Mochi, Kuri, Usa, Doni). "
              "Keep {placeholders} exactly. Answer with JSON only: the same keys, each a list of translated lines.")
    total = max(1, len(todo))
    for i in range(0, len(todo), chunk):
        part = {k: lines[k] for k in todo[i:i + chunk]}
        try:
            raw = complete(system, json.dumps(part, ensure_ascii=False))
            raw = raw.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
            got = json.loads(raw)
            for k, v in got.items():
                if k in part and isinstance(v, list) and v and all(isinstance(x, str) for x in v):
                    done[k] = v
        except Exception as e:  # noqa: BLE001
            log.warning("translating lines to %s failed for a chunk: %s", code, e)
        LINES_DIR.mkdir(parents=True, exist_ok=True)
        translated_path(code).write_text(json.dumps(done, ensure_ascii=False, indent=0), encoding="utf-8")
        if progress:
            progress(min(1.0, (i + chunk) / total))
    return done
