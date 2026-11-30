from datetime import datetime, timezone
import math

def calculate_time_perception(iso_timestamp: str, importance: float = 0.5) -> tuple[str, str]:
    """
    Transforms a precise timestamp into a human-like fuzzy time description.
    The further back in time a memory is, the vaguer the temporal perception becomes.
    
    Returns:
        (perceived_time_str, fuzziness_level)
    """
    try:
        dt = datetime.fromisoformat(iso_timestamp)
        if dt.tzinfo is not None:
            now = datetime.now(dt.tzinfo)
        else:
            now = datetime.now()
    except Exception:
        return ("at some uncertain point in the past", "vague_echo")

    delta = now - dt
    seconds = delta.total_seconds()

    if seconds < 0:
        return ("in this very moment", "vivid_recent")

    minutes = seconds / 60
    hours = seconds / 3600
    days = seconds / 86400

    # Human-like fuzzy thresholds
    if minutes < 5:
        return ("just moments ago", "vivid_recent")
    elif minutes < 60:
        rounded_mins = int(math.ceil(minutes / 5.0) * 5)
        return (f"about {rounded_mins} minutes ago", "vivid_recent")
    elif hours < 6:
        # Part of day
        hour_part = "morning" if dt.hour < 12 else ("afternoon" if dt.hour < 18 else "evening")
        return (f"earlier this {hour_part}", "vivid_recent")
    elif hours < 24 and dt.date() == now.date():
        return ("earlier today", "clear")
    elif days < 2:
        return ("yesterday", "clear")
    elif days < 4:
        return ("a couple of days ago", "clear")
    elif days < 7:
        return ("several days ago, earlier this week", "softened")
    elif days < 14:
        return ("about a week ago", "softened")
    elif days < 28:
        weeks = int(round(days / 7))
        return (f"about {weeks} weeks ago", "distant")
    elif days < 60:
        return ("about a month ago", "distant")
    elif days < 180:
        months = int(round(days / 30))
        month_name = dt.strftime("%B")
        return (f"a few months ago, around {month_name}", "distant")
    elif days < 365:
        return ("sometime late last year", "vague_echo")
    elif days < 730:
        return ("about a year or two ago", "vague_echo")
    elif days < 1800:
        years = int(round(days / 365))
        return (f"a long time ago, around {years} years back", "vague_echo")
    else:
        return ("long, long ago... in the distant past", "vague_echo")


def apply_fuzziness_to_memory(
    raw_sensory: dict, 
    raw_story: str, 
    fuzziness: str, 
    importance: float
) -> tuple[dict, str]:
    """
    Simulates how human memory retains high-level emotional themes while
    fine-grained sensory details become blurred over time, unless protected by high emotional salience.
    """
    # Flashbulb memory preservation (importance >= 0.85 retains vivid details despite time)
    if importance >= 0.85 or fuzziness in ("vivid_recent", "clear"):
        return (raw_sensory, raw_story)

    sensory_copy = dict(raw_sensory)
    story_note = raw_story

    if fuzziness == "softened":
        # Slight fading of minor details
        if "temperature" in sensory_copy and sensory_copy["temperature"]:
            sensory_copy["temperature"] = f"{sensory_copy['temperature']} (faint impression)"
            
    elif fuzziness in ("distant", "vague_echo"):
        # Older memories: exact sensory perception blurs into generalized impressions
        for key in ["tactile", "temperature", "olfactory"]:
            if sensory_copy.get(key):
                sensory_copy[key] = f"vaguely remember it was {sensory_copy[key]}"
        
        if fuzziness == "vague_echo" and importance < 0.7:
            story_note = f"[Memory feels distant and hazy] {raw_story}"

    return (sensory_copy, story_note)
