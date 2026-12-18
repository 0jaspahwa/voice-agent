"""FastAPI server: browser audio -> Whisper -> extract -> plain-code flow -> reply text.

Run:  python app.py   then open http://localhost:8000
"""
import json
import re
import time
import uuid
from datetime import date, datetime
from pathlib import Path
from typing import Optional

import uvicorn
from fastapi import FastAPI, File, Form, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from extract import extract, transcribe
from flow import GREETING, Session, step
from match import find_matches, save_card, summary, trip_card

ROOT = Path(__file__).parent
LOG_FILE = ROOT / "logs" / "turns.jsonl"

app = FastAPI()
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
sessions: dict[str, Session] = {}  # in memory: a restart forgets live chats, saved cards stay


# Phrases Whisper makes up from silence or noise (seen in our own logs: "Thank you.", "Gracias.", "아").
MADE_UP = {"thank you", "thanks for watching", "thank you for watching", "gracias", "you", "bye", "okay"}


def looks_made_up(text: str) -> bool:
    words = re.sub(r"[^\w\s]", "", text).strip().lower()
    has_letters = re.search(r"[a-zऀ-ॿ]", words)  # Latin or Devanagari
    return not has_letters or words in MADE_UP


def log(entry: dict) -> None:
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")


@app.get("/")
def home():
    # no-store: always send the latest page, so a code change shows up on reload
    return FileResponse(ROOT / "static" / "index.html", headers={"Cache-Control": "no-store"})


@app.post("/api/start")
def start():
    sid = uuid.uuid4().hex[:8]
    sessions[sid] = Session()
    log({"ts": datetime.now().isoformat(timespec="seconds"), "session": sid, "event": "start", "reply": GREETING})
    return {"session_id": sid, "reply": GREETING, "lang": "en"}


@app.post("/api/turn")
async def turn(session_id: str = Form(...), audio: Optional[UploadFile] = File(None), text: str = Form("")):
    s = sessions[session_id]
    entry = {"ts": datetime.now().isoformat(timespec="seconds"), "session": session_id, "turn": s.turns + 1,
             "asked": s.last_question}
    t0 = time.time()

    # 1. Speech to text (or typed text, used for tests and when the mic fails)
    if audio is not None:
        try:
            text = transcribe(await audio.read(), audio.filename or "audio.webm")
        except Exception as e:
            entry["error"] = f"stt: {e}"
            text = ""
    entry["transcript"] = text
    entry["stt_ms"] = int((time.time() - t0) * 1000)
    if text.strip() and looks_made_up(text):
        entry["dropped_as_noise"] = True  # treat as "didn't catch that", don't send to the LLM
        text = ""

    # 2. LLM pulls out fields. If it fails, info stays None and the flow asks again.
    info = None
    if text.strip():
        t1 = time.time()
        try:
            info, raw = extract(text, s.last_question)
            entry["llm_raw"] = raw
            entry["extracted"] = info.model_dump()
        except Exception as e:
            entry["error"] = f"llm: {e}"
        entry["llm_ms"] = int((time.time() - t1) * 1000)

    # 3. Plain code decides what happens next
    reply, slot = step(s, info, date.today())
    entry["next_slot"] = slot
    card, matches = None, []
    if s.done and s.city and s.start:
        card = trip_card(s, session_id)
        save_card(card)
        matches = find_matches(card)
        reply = " ".join(x for x in [reply, summary(card, matches, s.lang)] if x)
        entry["card"] = card
        entry["matches"] = [(m.get("name"), m["score"]) for m in matches]
    entry["state"] = {"city": s.city, "start": s.start, "end": s.end, "budget": s.budget,
                      "vibe": s.vibe, "company_for": s.company_for, "lang": s.lang}
    entry["reply"] = reply
    entry["total_ms"] = int((time.time() - t0) * 1000)
    log(entry)
    return {"transcript": text, "reply": reply, "lang": s.lang, "done": s.done,
            "card": card, "matches": matches, "ms": entry["total_ms"]}


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000)
