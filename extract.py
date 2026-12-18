"""The only place the LLM is used: pull trip fields out of what the person said.

The model describes. It never decides what to ask next or who to match.
"""
import json
import os
import sys
from datetime import date
from typing import Literal, Optional

import httpx
from dotenv import load_dotenv
from pydantic import BaseModel, field_validator

load_dotenv()

GROQ_URL = "https://api.groq.com/openai/v1"
LLM_MODEL = os.getenv("LLM_MODEL", "openai/gpt-oss-120b")  # can swap in .env without code changes
STT_MODEL = "whisper-large-v3"

VIBES = ["beach", "trek", "party", "culture", "food", "chill", "spiritual", "adventure"]
COMPANY = ["day_trip", "meals", "nightlife", "trek", "sightseeing"]


class TripInfo(BaseModel):
    city: Optional[str] = None
    start_date: Optional[str] = None  # YYYY-MM-DD, checked later by plain code
    end_date: Optional[str] = None
    budget: Optional[Literal["low", "mid", "high"]] = None
    vibe: list[str] = []
    company_for: list[str] = []
    language: Literal["en", "hi", "mix"] = "en"
    no_preference: bool = False  # "koi preference nahi", "anything", "skip"

    # If the model returns a value outside our fixed lists, drop it instead of crashing.
    @field_validator("vibe", mode="before")
    @classmethod
    def keep_known_vibes(cls, v):
        return [x for x in (v or []) if x in VIBES]

    @field_validator("company_for", mode="before")
    @classmethod
    def keep_known_company(cls, v):
        return [x for x in (v or []) if x in COMPANY]

    @field_validator("budget", mode="before")
    @classmethod
    def known_budget(cls, v):
        return v if v in ("low", "mid", "high") else None

    @field_validator("language", mode="before")
    @classmethod
    def known_language(cls, v):
        return v if v in ("en", "hi", "mix") else "en"


def build_prompt(today: date) -> str:
    return f"""You extract travel details from one message of a person planning a solo trip in India.
Today is {today.isoformat()} ({today.strftime('%A')}).
The person may speak English, Hindi, or a mix (Hinglish), in Roman or Devanagari script.

Return ONLY a JSON object with these keys:
- city: the destination city or place, in English spelling (e.g. "Goa", "Rishikesh"), or null
- start_date, end_date: "YYYY-MM-DD" or null. Resolve words like "next Friday", "20 se 24 December", "kal" using today's date. If only one day is given, use it for both. If only a length is given ("5 din"), leave dates null.
- budget: "low", "mid", "high", or null
- vibe: list, only from {VIBES}
- company_for: what they want company for, list, only from {COMPANY}
- language: "en" if they spoke English, "hi" if mostly Hindi, "mix" if Hinglish
- no_preference: true only if they say they have no preference, don't mind, or want to skip the question

Rules:
- Only include what THIS message says. Use null or [] for anything not said. Never guess.
- The agent's last question is given for context, so a short answer like "kam" or "3 din baad" can be understood."""


def extract(user_text: str, last_question: str = "", today: Optional[date] = None) -> tuple[TripInfo, str]:
    """Return (fields, raw model output). Raw output is kept for the log."""
    today = today or date.today()
    body = {
        "model": LLM_MODEL,
        "temperature": 0,
        "reasoning_effort": "low",  # field extraction needs little thinking; saves tokens and time
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": build_prompt(today)},
            {"role": "user", "content": f"Agent's last question: {last_question}\nPerson said: {user_text}"},
        ],
    }
    headers = {"Authorization": f"Bearer {os.environ['GROQ_API_KEY']}"}
    r = httpx.post(f"{GROQ_URL}/chat/completions", json=body, headers=headers, timeout=30)
    r.raise_for_status()
    raw = r.json()["choices"][0]["message"]["content"]
    return TripInfo.model_validate(json.loads(raw)), raw


def transcribe(audio_bytes: bytes, filename: str = "audio.webm") -> str:
    """Speech to text with Groq Whisper. No language is forced, so Hindi and English both work."""
    headers = {"Authorization": f"Bearer {os.environ['GROQ_API_KEY']}"}
    files = {"file": (filename, audio_bytes)}
    data = {
        "model": STT_MODEL,
        "temperature": "0",
        # A hint in Hinglish nudges Whisper to keep mixed speech in Roman script.
        "prompt": "Main solo trip pe Goa ja raha hoon, 20 se 24 December, budget low hai.",
    }
    r = httpx.post(f"{GROQ_URL}/audio/transcriptions", headers=headers, files=files, data=data, timeout=60)
    r.raise_for_status()
    return r.json()["text"].strip()


if __name__ == "__main__":
    text = " ".join(sys.argv[1:]) or "Main 20 se 24 December Goa ja raha hoon, beach aur khana, budget kam hai"
    info, raw = extract(text)
    print("raw   :", raw)
    print("parsed:", info.model_dump())
