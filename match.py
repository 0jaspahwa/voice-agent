"""Plain code: save the trip card, find other travellers, write the summary.

The score is a simple sum, so every match can be explained out loud.
"""
import json
from datetime import date, datetime
from pathlib import Path

from flow import Session, nice_date

DATA = Path(__file__).parent / "data"
SEED_FILE = DATA / "travellers.json"
CARDS_FILE = DATA / "trip_cards.jsonl"


def trip_card(s: Session, session_id: str) -> dict:
    return {"id": session_id, "name": "A traveller from an earlier chat", "city": s.city,
            "start": s.start.isoformat(), "end": s.end.isoformat(), "budget": s.budget,
            "vibe": s.vibe, "company_for": s.company_for, "saved_at": datetime.now().isoformat(timespec="seconds")}


def save_card(card: dict) -> None:
    with CARDS_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(card, ensure_ascii=False) + "\n")


def load_pool(exclude_id: str) -> list[dict]:
    """Seeded travellers plus cards saved by earlier users, so testers can find each other."""
    pool = json.loads(SEED_FILE.read_text(encoding="utf-8"))
    if CARDS_FILE.exists():
        for line in CARDS_FILE.read_text(encoding="utf-8").splitlines():
            card = json.loads(line)
            if card["id"] != exclude_id:
                pool.append(card)
    return pool


def overlap_days(a_start: date, a_end: date, b_start: date, b_end: date) -> int:
    return max(0, (min(a_end, b_end) - max(a_start, b_start)).days + 1)


def score(card: dict, other: dict) -> tuple[int, int, list[str]]:
    """Return (score, overlap days, shared things). Score 0 means not a match."""
    if other["city"].lower() != card["city"].lower():
        return 0, 0, []
    days = overlap_days(date.fromisoformat(card["start"]), date.fromisoformat(card["end"]),
                        date.fromisoformat(other["start"]), date.fromisoformat(other["end"]))
    if days == 0:
        return 0, 0, []
    shared_company = [x for x in card["company_for"] if x in other["company_for"]]
    shared_vibe = [x for x in card["vibe"] if x in other["vibe"]]
    same_budget = card["budget"] is not None and card["budget"] == other["budget"]
    points = 2 * days + 3 * len(shared_company) + 2 * len(shared_vibe) + (1 if same_budget else 0)
    shared = shared_company + shared_vibe + (["same budget"] if same_budget else [])
    return points, days, list(dict.fromkeys(shared))  # "trek" can be both a vibe and a company type: show it once


def find_matches(card: dict, top: int = 3) -> list[dict]:
    results = []
    for other in load_pool(card["id"]):
        points, days, shared = score(card, other)
        if points:
            results.append({**other, "score": points, "overlap_days": days, "shared": shared})
    results.sort(key=lambda m: m["score"], reverse=True)
    return results[:top]


def summary(card: dict, matches: list[dict], lang: str) -> str:
    when = f"{nice_date(date.fromisoformat(card['start']))} to {nice_date(date.fromisoformat(card['end']))}"
    if not matches:
        if lang == "hi":
            return f"आपका trip card save हो गया: {card['city']}, {when}। अभी वहाँ कोई और नहीं है, आप पहले हो। जैसे ही कोई आएगा, वो आपको देख पाएगा।"
        return f"Your trip card is saved: {card['city']}, {when}. Nobody else is there on those dates yet, so you're the first. Anyone who comes later will see you."
    people = []
    for m in matches:
        name = m.get("name", "Someone")
        n = m["overlap_days"]
        days = f"{n} दिन साथ" if lang == "hi" else f"{n} day{'s' if n > 1 else ''} together"
        common = ", ".join(x.replace("_", " ") for x in m["shared"][:2])
        people.append(f"{name}, {days}" + (f", common: {common}" if common else ""))
    if lang == "hi":
        who = "1 traveller है" if len(matches) == 1 else f"{len(matches)} travellers हैं"
        return (f"आपका trip card save हो गया: {card['city']}, {when}। उस time वहाँ {who}। "
                + "। ".join(people) + "। Screen पे details देख लो। Happy travels!")
    return (f"Your trip card is saved: {card['city']}, {when}. {len(matches)} "
            + ("person is" if len(matches) == 1 else "people are") + " there at the same time. "
            + ". ".join(people) + ". Details are on the screen. Happy travels!")
