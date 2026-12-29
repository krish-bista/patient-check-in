"""Starts the check-in at http://localhost:8000"""
import copy
import json
import secrets
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from checkin import ai, languages
from checkin.engine import SIGN_IN, CheckIn
from checkin.memory import Memory
from checkin.wording import SWEARS

ROOT = Path(__file__).resolve().parent
RECORDS = ROOT / "records"
app = FastAPI()
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
sessions = {}
memory = Memory(RECORDS / "patients.db")
past = {}  # each chat as it was before every question, for the Go back button
GO_BACK = "Okay, let's go back."


class Said(BaseModel):
    text: str = ""
    key: str = ""
    value: float = 0
    patient: str = ""
    lang: str = "en"
    heard: list[str] = []


def answer(sid, messages):
    c = sessions[sid]
    over = c.stage in ("done", "stopped")
    if over:
        past.pop(sid, None)
    if c.signed_in or not c.memory:  # for a guest, or before signing in, nothing is saved
        RECORDS.mkdir(exist_ok=True)
        # The latest chat, with how each reply was read, for working out what went wrong.
        (RECORDS / "last_chat.json").write_text(json.dumps(c.state(), indent=2, ensure_ascii=False), encoding="utf-8")
        if over:
            (RECORDS / f"{sid}.json").write_text(json.dumps(c.report(), indent=2, ensure_ascii=False), encoding="utf-8")
    return {"id": sid, "messages": messages, **c.state(), "can_go_back": bool(past.get(sid))}


def step(sid, action):
    """Do one thing in a chat, and remember how it was before if that moved the chat on."""
    c = find(sid)
    before = copy.deepcopy(c)
    messages = action(c)
    moved = (c.stage, c.current, c.asked_as) != (before.stage, before.current, before.asked_as)
    if moved and before.stage not in SIGN_IN:  # signing in has its own way back
        past.setdefault(sid, []).append(before)
    return answer(sid, messages)


def find(sid):
    if sid not in sessions:
        raise HTTPException(404, "This check-in has ended. Please start again.")
    return sessions[sid]


@app.post("/api/start")
def start(said: Said):
    sid = secrets.token_hex(8)
    known = {p["id"] for p in patients()}  # made-up test patients only, never a real name
    # A test patient does one check-in, so there is nothing to remember. Everyone else can sign in.
    test = said.patient if said.patient in known else ""
    sessions[sid] = CheckIn(patient=test, lang=said.lang, memory=None if test else memory)
    return {**answer(sid, sessions[sid].start()), "ai_ready": ai.configured(), "model": ai.model_name(), "swears": SWEARS}


@app.post("/api/{sid}/reply")
def reply(sid: str, said: Said):
    return step(sid, lambda c: c.reply(said.text, said.heard[:20]))


@app.post("/api/{sid}/language")
def language(sid: str, said: Said):
    return answer(sid, find(sid).set_language(said.lang))


@app.post("/api/{sid}/skip")
def skip(sid: str):
    return step(sid, lambda c: c.skip())


@app.post("/api/{sid}/choose")
def choose(sid: str, said: Said):
    return step(sid, lambda c: c.choose(said.value))


@app.post("/api/{sid}/change")
def change(sid: str, said: Said):
    return step(sid, lambda c: c.change(said.key))


@app.post("/api/{sid}/back")
def back(sid: str):
    """Undo the last answer, for a slip of the hand. An emergency stop can't be undone."""
    c = find(sid)
    if c.stage in ("done", "stopped") or not past.get(sid):
        return answer(sid, [])
    c = past[sid].pop()
    c.lang, c.picked = sessions[sid].lang, sessions[sid].picked  # going back never changes the language
    c.log = sessions[sid].log + [{"reply": "(pressed Go back)", "question": sessions[sid].current or "summary",
                                  "steps": ["The last answer was undone."]}]
    if c.typo and c.stage == "asking" and c.typo["field"] == c.current:  # the question is asked afresh
        c.answers.pop(c.current, None)
        c.words.pop(c.current, None)
        c.english.pop(c.current, None)
        c.ask_afresh()
    c.typo, c.typos, c.typos_asked, c.asked_again = None, [], set(), 0
    sessions[sid] = c
    return answer(sid, [c._t(GO_BACK) + " " + (c._ask() if c.current else c._t("Is this summary right?"))])


@app.get("/api/languages")
def all_languages():
    """What the page needs to show itself in each language."""
    english = {"en": {"name": "English", "speech": "en-CA", "text": {}}}
    return english | {code: {k: p[k] for k in ("name", "speech", "text")} for code, p in languages.PACKS.items()}


@app.get("/api/results")
def results():
    f = ROOT / "results" / "results.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


@app.get("/api/patients")
def patients():
    return json.loads((ROOT / "data" / "patients.json").read_text(encoding="utf-8"))


@app.get("/")
def home():
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/results")
def results_page():
    return FileResponse(ROOT / "static" / "results.html")


if __name__ == "__main__":
    if not ai.configured():
        print("\nNo API key yet. Copy .env.example to .env and add one (see README.md).\n")
    print("Open http://localhost:8000")
    # Restarts by itself when the code in checkin/ changes. A chat in progress then has to start again.
    uvicorn.run("app:app", host="127.0.0.1", port=8000, log_level="warning",
                app_dir=str(ROOT), reload=True, reload_dirs=[str(ROOT / "checkin")])
