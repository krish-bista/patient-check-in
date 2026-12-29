"""Starts the check-in at http://localhost:8000"""
import copy
import json
import secrets
from collections import defaultdict
from pathlib import Path
from threading import Lock

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from checkin import ai, languages
from checkin.engine import SECRET, SIGN_IN, CheckIn
from checkin.memory import Memory
from checkin.wording import SWEARS

ROOT = Path(__file__).resolve().parent
RECORDS = ROOT / "records"
app = FastAPI()
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
sessions = {}
memory = Memory(RECORDS / "patients.db")
past = {}  # each chat as it was before every question, for the Go back button
last = {}  # what each chat said last, to say again if the page never got it
shown = {}  # each chat as the page last showed it, and what the patient pressed there
locks = defaultdict(Lock)  # one thing at a time in each chat, so a retry waits for the first try to finish
OVER = ("done", "stopped")
GO_BACK = "Okay, let's go back."


class Unsent(BaseModel):
    text: str = ""
    heard: list[str] = []


class Said(BaseModel):
    text: str = ""
    key: str = ""
    value: float = 0
    patient: str = ""
    lang: str = "en"
    heard: list[str] = []
    turn: int | None = None  # how long the log was when the patient answered
    unsent: list[Unsent] = []  # typed before this, but the page could not send it
    secret: bool = False  # the text was typed as a password


def answer(sid, messages):
    c = sessions[sid]
    over = c.stage in OVER
    if messages:
        last[sid] = messages
    if over:
        past.pop(sid, None)
    if c.signed_in or not c.memory:  # for a guest, or before signing in, nothing is saved
        RECORDS.mkdir(exist_ok=True)
        # The latest chat, with how each reply was read, for working out what went wrong.
        (RECORDS / "last_chat.json").write_text(json.dumps(c.state(), indent=2, ensure_ascii=False), encoding="utf-8")
        if over:
            (RECORDS / f"{sid}.json").write_text(json.dumps(c.report(), indent=2, ensure_ascii=False), encoding="utf-8")
    return {"id": sid, "messages": messages, **c.state(), "can_go_back": bool(past.get(sid))}


def step(sid, said, path, action):
    """Do one thing in a chat, and remember how it was before if that moved the chat on.

    If the page missed our last answer, it still shows the question before. The same request again is a retry, so the
    last answer is repeated. A different one means the patient changed their mind, so it takes the place of the first."""
    if sid not in sessions:
        return ended(sid, said)
    with locks[sid]:
        c, was = sessions[sid], shown.get(sid)
        sent = (path, said.text, said.key, said.value, said.lang if path == "language" else "")
        missed = said.turn is not None and said.turn != len(c.log)
        same_page = missed and was and was["turn"] == said.turn
        private = said.secret or bool(same_page and was["chat"].stage in SECRET)  # typed as a password
        if path == "language" and said.lang in languages.NAMES:
            c.lang, c.picked = said.lang, True
        for lost in said.unsent[:20]:  # typed, but never got here. The patient has moved on, but an emergency still counts
            urgent = c.stop_if_urgent(lost.text, lost.heard[:20])
            if urgent:
                return {**answer(sid, urgent), "missed": True}
        if missed and path != "language":
            if same_page and was["sent"] == sent:
                return answer(sid, last[sid])
            if not same_page or c.stage in OVER or was["chat"].stage in SIGN_IN:  # these can't be undone
                urgent = c.stop_if_urgent(said.text, said.heard[:20], private)
                return answer(sid, urgent) if urgent else {**answer(sid, last[sid]), "missed": True}
            old, past[sid] = copy.deepcopy(was["chat"]), list(was["past"])
            old.lang, old.picked = c.lang, c.picked
            old.log = c.log + [{"reply": "(answered again)", "question": old.current or "summary",
                                "steps": ["The page never got our last answer, so the answer before this one was undone."]}]
            c = sessions[sid] = old
        elif not missed:
            shown[sid] = {"turn": len(c.log), "chat": copy.deepcopy(c), "past": list(past.get(sid, []))}
        if sid in shown:
            shown[sid]["sent"] = sent
        before = copy.deepcopy(c)
        messages = action(c)
        moved = (c.stage, c.current, c.asked_as) != (before.stage, before.current, before.asked_as)
        if moved and path != "back" and before.stage not in SIGN_IN:  # signing in has its own way back
            past.setdefault(sid, []).append(before)
        return answer(sid, messages)


def ended(sid, said):
    """This chat is gone, for example after a restart. An emergency is still answered, and nothing is saved."""
    c = CheckIn(lang=said.lang if said.lang in languages.NAMES else "en", memory=memory)
    urgent = c.stop_if_urgent(said.text, said.heard[:20], said.secret)
    for lost in said.unsent[:20]:
        urgent = urgent or c.stop_if_urgent(lost.text, lost.heard[:20])
    if not urgent:
        raise HTTPException(404, "This check-in has ended. Please start again.")
    return {"id": sid, "messages": urgent, **c.state(), "can_go_back": False}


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
    return step(sid, said, "reply", lambda c: c.reply(said.text, said.heard[:20]))


@app.post("/api/{sid}/language")
def language(sid: str, said: Said):
    return step(sid, said, "language", lambda c: c.set_language(said.lang))


@app.post("/api/{sid}/skip")
def skip(sid: str, said: Said = Said()):
    return step(sid, said, "skip", lambda c: c.skip())


@app.post("/api/{sid}/choose")
def choose(sid: str, said: Said):
    return step(sid, said, "choose", lambda c: c.choose(said.value))


@app.post("/api/{sid}/change")
def change(sid: str, said: Said):
    def action(c):
        messages = c.change(said.key)
        if messages:  # logged like every other step, so that a repeat can be told apart
            c.log.append({"reply": "(pressed Change)", "question": said.key, "steps": ["The answer was cleared, to be asked again."]})
        return messages
    return step(sid, said, "change", action)


@app.post("/api/{sid}/back")
def back(sid: str, said: Said = Said()):
    """Undo the last answer, for a slip of the hand. An emergency stop can't be undone."""
    def action(now):
        if now.stage in OVER or not past.get(sid):
            return []
        c = past[sid].pop()
        c.lang, c.picked = now.lang, now.picked  # going back never changes the language
        c.log = now.log + [{"reply": "(pressed Go back)", "question": now.current or "summary", "steps": ["The last answer was undone."]}]
        if c.typo and c.stage == "asking" and c.typo["field"] == c.current:  # the question is asked afresh
            c.answers.pop(c.current, None)
            c.words.pop(c.current, None)
            c.english.pop(c.current, None)
            c.ask_afresh()
        c.typo, c.typos, c.typos_asked, c.asked_again = None, [], set(), 0
        sessions[sid] = c
        return [c._t(GO_BACK) + " " + (c._ask() if c.current else c._t("Is this summary right?"))]
    return step(sid, said, "back", action)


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
