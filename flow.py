"""Plain code that decides: merge fields, check dates, pick the next question.

No LLM in this file. Every decision here can be read and changed by hand.
"""
from dataclasses import dataclass, field
from datetime import date
from typing import Optional

from extract import TripInfo

ASK_ORDER = ["city", "dates", "company_for", "vibe", "budget"]  # city and dates are required
REQUIRED = {"city", "dates"}
MAX_TURNS = 10
MAX_TRIP_DAYS = 60

CITY_ALIASES = {"pondy": "Pondicherry", "puducherry": "Pondicherry", "bombay": "Mumbai",
                "bengaluru": "Bangalore", "banaras": "Varanasi", "kashi": "Varanasi"}

QUESTIONS = {
    "city": {"en": "Where are you going solo?",
             "hi": "आप solo कहाँ जा रहे हो?"},
    "dates": {"en": "Which dates? Tell me the start and end.",
              "hi": "किस date से किस date तक?"},
    "company_for": {"en": "What do you want company for? A day trip, meals, nightlife, a trek, or sightseeing?",
                    "hi": "किस चीज़ के लिए साथ चाहिए? Day trip, खाना, nightlife, trek या sightseeing?"},
    "vibe": {"en": "And your vibe there? Beach, trek, party, culture, food, or chill?",
             "hi": "वहाँ आपका vibe क्या है? Beach, trek, party, culture, food या chill?"},
    "budget": {"en": "Last one. Is your budget low, mid, or high?",
               "hi": "आख़िरी सवाल। Budget low, mid या high?"},
}
DATE_PROBLEMS = {
    "past": {"en": "That date has already passed.", "hi": "वो date तो निकल गई।"},
    "end_before_start": {"en": "The end date comes before the start date.",
                         "hi": "End date, start date से पहले आ रही है।"},
    "too_long": {"en": f"That's more than {MAX_TRIP_DAYS} days.", "hi": f"ये {MAX_TRIP_DAYS} दिन से ज़्यादा है।"},
    "bad_format": {"en": "I didn't get the dates.", "hi": "Dates समझ नहीं आईं।"},
}
GREETING = "Hi! Hindi or English, both work. Where are you going solo?"
NOT_HEARD = {"en": "Sorry, I didn't catch that. Can you say it again?",
             "hi": "Sorry, समझ नहीं आया। एक बार फिर बोलो?"}
GIVE_UP = {"en": "Sorry, I couldn't get your city and dates. Please start again.",
           "hi": "Sorry, city और dates नहीं मिल पाईं। फिर से try करो।"}


@dataclass
class Session:
    city: Optional[str] = None
    start: Optional[date] = None
    end: Optional[date] = None
    budget: Optional[str] = None
    vibe: list = field(default_factory=list)
    company_for: list = field(default_factory=list)
    lang: str = "en"           # language of the agent's replies, follows the person
    asked: dict = field(default_factory=dict)  # optional slot -> times asked
    declined: set = field(default_factory=set)  # optional slots where the person said "no preference"
    last_slot: Optional[str] = "city"
    turns: int = 0
    last_question: str = GREETING
    done: bool = False


def clean_city(name: str) -> str:
    name = name.strip()
    return CITY_ALIASES.get(name.lower(), name.title())


def check_dates(start: str, end: str, today: date) -> tuple[Optional[date], Optional[date], Optional[str]]:
    """Return (start, end, problem). problem is None when the dates are fine."""
    try:
        s, e = date.fromisoformat(start), date.fromisoformat(end)
    except (TypeError, ValueError):
        return None, None, "bad_format"
    if s < today:
        return None, None, "past"
    if e < s:
        return None, None, "end_before_start"
    if (e - s).days + 1 > MAX_TRIP_DAYS:
        return None, None, "too_long"
    return s, e, None


def merge(s: Session, info: TripInfo, today: date) -> tuple[list[str], Optional[str]]:
    """Copy new fields into the session. Later answers overwrite earlier ones (so corrections work),
    lists are added to. Returns (what changed, date problem)."""
    changed, problem = [], None
    if info.city:
        s.city = clean_city(info.city)
        changed.append("city")
    if info.start_date or info.end_date:
        start, end, problem = check_dates(info.start_date, info.end_date or info.start_date, today)
        if not problem:
            s.start, s.end = start, end
            changed.append("dates")
    if info.budget:
        s.budget = info.budget
        changed.append("budget")
    for name in ("vibe", "company_for"):
        new = [x for x in getattr(info, name) if x not in getattr(s, name)]
        if new:
            getattr(s, name).extend(new)
            changed.append(name)
    if info.no_preference and s.last_slot not in REQUIRED:
        s.declined.add(s.last_slot)
    s.lang = "hi" if info.language in ("hi", "mix") else "en"
    return changed, problem


def next_slot(s: Session) -> Optional[str]:
    """The first slot that is still empty. An optional slot is given up after "no preference"
    or after being asked twice with no usable answer. None means we are done."""
    for slot in ASK_ORDER:
        filled = (s.start is not None) if slot == "dates" else bool(getattr(s, slot))
        if filled:
            continue
        if slot in REQUIRED:
            return slot
        if slot not in s.declined and s.asked.get(slot, 0) < 2:
            return slot
    return None


def nice_date(d: date) -> str:
    return f"{d.day} {d.strftime('%B')}"


def ack(s: Session, changed: list[str]) -> str:
    """Repeat back what we just understood, so the person can catch a mistake by ear."""
    parts = []
    if "city" in changed:
        parts.append(s.city)
    if "dates" in changed:
        parts.append(nice_date(s.start) if s.start == s.end else f"{nice_date(s.start)} to {nice_date(s.end)}")
    if "company_for" in changed:
        parts.append("company for " + ", ".join(x.replace("_", " ") for x in s.company_for))
    if "vibe" in changed:
        parts.append(", ".join(s.vibe))
    if "budget" in changed:
        parts.append(f"{s.budget} budget")
    if not parts:
        return ""
    return ("ठीक है: " if s.lang == "hi" else "Got it: ") + ", ".join(parts) + "."


def step(s: Session, info: Optional[TripInfo], today: date) -> tuple[str, Optional[str]]:
    """One turn of the conversation. Returns (reply text, slot asked). slot None + s.done means finish."""
    s.turns += 1
    if info is None:  # nothing heard, or the model output was unusable
        return NOT_HEARD[s.lang], None
    changed, problem = merge(s, info, today)
    slot = next_slot(s)
    if slot is None or (s.turns >= MAX_TURNS and slot not in REQUIRED):
        s.done = True
        return ack(s, changed), None
    if s.turns >= MAX_TURNS:  # still no city or dates after many tries
        s.done = True
        return GIVE_UP[s.lang], None
    if slot not in REQUIRED:
        s.asked[slot] = s.asked.get(slot, 0) + 1
    s.last_slot = slot
    reply = " ".join(x for x in [
        ack(s, changed),
        DATE_PROBLEMS[problem][s.lang] if problem else "",
        QUESTIONS[slot][s.lang],
    ] if x)
    s.last_question = QUESTIONS[slot][s.lang]
    return reply, slot
