"""Starts the check-in at http://localhost:8000"""
import json
import secrets
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from checkin import ai
from checkin.engine import CheckIn

ROOT = Path(__file__).resolve().parent
RECORDS = ROOT / "records"
app = FastAPI()
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
sessions = {}


class Said(BaseModel):
    text: str = ""
    key: str = ""
    heard: list[str] = []


def answer(sid, messages):
    c = sessions[sid]
    RECORDS.mkdir(exist_ok=True)
    # The latest chat, with how each reply was read, for working out what went wrong.
    (RECORDS / "last_chat.json").write_text(json.dumps(c.state(), indent=2, ensure_ascii=False), encoding="utf-8")
    if c.stage in ("done", "stopped"):
        s = c.state()
        saved = {k: s[k] for k in ("date", "stage", "record", "stop", "for_care_team")}
        (RECORDS / f"{sid}.json").write_text(json.dumps(saved, indent=2, ensure_ascii=False), encoding="utf-8")
    return {"id": sid, "messages": messages, **c.state()}


def find(sid):
    if sid not in sessions:
        raise HTTPException(404, "This check-in has ended. Please start again.")
    return sessions[sid]


@app.post("/api/start")
def start():
    sid = secrets.token_hex(8)
    sessions[sid] = CheckIn()
    return {**answer(sid, sessions[sid].start()), "ai_ready": ai.configured(), "model": ai.model_name()}


@app.post("/api/{sid}/reply")
def reply(sid: str, said: Said):
    return answer(sid, find(sid).reply(said.text, said.heard[:20]))


@app.post("/api/{sid}/skip")
def skip(sid: str):
    return answer(sid, find(sid).skip())


@app.post("/api/{sid}/change")
def change(sid: str, said: Said):
    return answer(sid, find(sid).change(said.key))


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
