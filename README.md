# Solo travel buddy

A voice agent for people travelling alone in India. You tell it, in Hindi, English or both, where you're going,
when, and what you want company for. It asks short follow-up questions out loud, saves a trip card, and tells you
who else will be in the same place at the same time.

Built as a take-home for Comsync. It's a small piece of a bigger idea I'm building: a way for solo travellers to find
someone already at a place to go along with.

## Run it

Needs Python 3.11+ and a free Groq API key.

```powershell
pip install -r requirements.txt
Copy-Item .env.example .env   # then paste your key after GROQ_API_KEY=
python app.py
```

Open **http://localhost:8000 in Chrome**, click **Start talking**, and allow the mic.
(The mic is blocked inside some embedded browsers, like IDE preview panes. Use a normal Chrome window.)
If the mic doesn't work, the text box under the chat goes through the same code.

Tests:

```powershell
python test_extract.py   # 13 tricky sentences against the real LLM (uses ~13 of the 100 free requests a day)
```

## How it works

```
mic (browser) -> Groq Whisper (speech to text) -> noise filter (code)
   -> gpt-oss-120b fills a pydantic TripInfo (city, dates, budget, vibe, company_for, language, no_preference)
   -> flow.py (code): merge fields, check dates, pick the next question or finish
   -> match.py (code): save trip card, rank travellers, write the summary
   -> reply text -> browser speechSynthesis (Hindi or Indian-English voice)
```

**The model describes, the code decides.** The LLM is called in one place (`extract.py`) and only turns a sentence
into fields. It never chooses what to ask, never sees the traveller list, and never writes what the agent says.
Everything else is plain Python you can read top to bottom. No agent framework.

| File | What it does |
|---|---|
| `extract.py` | The prompt, the `TripInfo` model, and the Groq calls (LLM + Whisper). Values outside the fixed lists are dropped. |
| `flow.py` | Merges each turn into the session, checks dates (not past, end after start, max 60 days), picks the next question, echoes back what it understood. City and dates are required; company, vibe, budget are optional. |
| `match.py` | Saves the trip card to `data/trip_cards.jsonl` and scores everyone in the same city with overlapping dates. |
| `app.py` | FastAPI server. Logs every turn to `logs/turns.jsonl`. |
| `static/index.html` | Hands-free loop: speak, stop after ~1.3 s of quiet, send, speak the reply, repeat. |
| `data/travellers.json` | 16 made-up travellers in Goa, Rishikesh, Manali, Jaipur, Pondicherry, Varanasi. |

**Matching score** (only same city and at least 1 overlapping day):
`2 x overlapping days + 3 x shared "company for" + 2 x shared vibe + 1 if same budget`. Top 3 are shown.
Saved trip cards join the pool, so a second tester can find the first one.

**The prompt** is in `extract.py`, `build_prompt()`. Today's date goes into it so "kal" or "next Friday" can be
turned into real dates. The agent's last question goes in too, so a short answer like "kam" makes sense.

**Every turn is logged** with the raw transcript, the raw LLM output, the parsed fields, the chosen next question,
and how long speech-to-text and the LLM took. The "what broke" list below comes from those logs.

## Trade-offs I chose

- **Fixed reply templates, not LLM replies.** Less natural, but the agent can never say something the code didn't
  decide, and I can debug any reply by reading one dictionary. Replies are in Devanagari + English words when the
  person speaks Hindi or Hinglish, English otherwise.
- **The LLM turns dates into YYYY-MM-DD, code checks them.** Parsing "20 se 24 December" or "kal se teen din" in
  plain code would take a lot of rules. The model is good at this; the code still rejects past dates, reversed
  dates, and trips over 60 days.
- **No "is this right?" step before saving.** Faster for a demo. The spoken echo ("Got it: Goa, 20 to 24 December")
  is the only check, so a misheard city gets saved.
- **Browser voice, not a TTS API.** Free and instant, but the voice depends on the machine (see #10 below).
- **Groq free tier.** Fast (1-1.5 s per LLM call), but 100 requests a day on gpt-oss-120b. `LLM_MODEL` in `.env`
  swaps the model without code changes.

## What broke

From real runs, in the order they happened. Source in brackets.

1. **[test_extract] Rate limit.** 3 of 13 calls failed with `429`. The free tier allows 8,000 tokens a minute and
   each call used ~750, 268 of them hidden reasoning tokens. Fix: `reasoning_effort: "low"` + a pause between test calls.
2. **[test_extract] 100 requests a day.** About 15 full conversations. Not fixed, just known.
3. **[test_extract] Language label.** Roman Hinglish was labelled `hi` instead of `mix`. No effect (both get Hindi
   replies). Went away with low reasoning.
4. **[test_extract] Past month.** "Going to Goa on 10th November" became November next year, without asking.
5. **[typed run] Repeats itself.** When everything comes in one sentence, the last reply says the city and dates twice.
6. **[typed run] No confirm step.** See trade-offs.
7. **[voice run] Silent failure.** First spoken try did nothing: it was opened in an embedded browser that blocks the
   mic, the error was swallowed, and the screen sat on "Speaking...". Fix: catch it and show it on screen.
8. **[voice run] Old page cached.** After the fix, the browser kept the old page. Fix: `Cache-Control: no-store`.
9. **[voice run] I blamed the wrong thing.** While debugging #7 I thought Chrome's speech `onend` event wasn't firing
   and added a workaround. The greeting just took 9 seconds and I checked too early. Reverted it; shortened the greeting.
10. **[voice run] No Hindi voice on some machines.** One test browser only had English voices, so Devanagari replies
    are read badly. Chrome usually has "Google हिन्दी".
11. **[voice run] Misheard city.** "I am going to push good" / "push her". Took 3 turns to get a city.
    Adding city names to the Whisper prompt made no difference in a test, so left open.
12. **[voice run] Whisper invents words from noise** ("아", "Thank you."), and the flow counted them as answers, so two
    questions were skipped. Whisper's `no_speech_prob` couldn't tell noise from speech reliably (0.13 vs 0.03).
    Fix in plain code: drop transcripts with no Latin/Devanagari letters or known made-up phrases, and only count an
    optional question as done if answered, declined ("koi preference nahi"), or asked twice.

13. **[demo prep] "trek, trek".** "trek" is both a vibe and a company type, so a match showed "common: trek, trek".
    Fix: show each shared tag once. The score still counts both, since both really match.

## With one more week

- A confirm step for the city, with spelling it out as a fallback (fixes #11 and #6).
- Barge-in: let the person interrupt the agent while it's speaking.
- A proper TTS voice that handles Hinglish (the browser voice is the weakest part).
- A phone number (Exotel or Twilio) instead of the browser, since that's how most people would use it.
