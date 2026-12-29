"""Scores the real AI on real conversations and writes results/results.json.

    python evaluate.py          needs an API key, uses about 95 requests
    python evaluate.py T7 X3    runs only those cases and saves nothing

If the AI service drops out, run it again: it carries on from the last finished case.
Finished cases are never re-rolled, right or wrong. Changing the code or the model starts over.

Six parts:
  1. The 12 test patients, played from start to finish.
  2. Extra replies written alongside the AI's instructions. Some describe the same kinds of
     emergency that the instructions list, so treat this as a check, not a fair exam.
  3. Blind replies, written by people who had not seen the code or the instructions. The fair exam.
  4. Planted mistakes: wrong AI readings we wrote by hand, to test the checks. No AI is used.
  5. Replies in Hindi, Spanish and French. Also written by us, and not checked by a native speaker.
  6. The same cases as 1 to 3 with keyword rules in place of the AI, to see what the AI adds.
"""
import hashlib
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

from checkin import ai, checks, rules_only
from checkin.engine import CheckIn, load_questions
from checkin.wording import clean

ROOT = Path(__file__).resolve().parent
last = 0.0


def paced(*args):
    """Call the AI without going over the free limit."""
    global last
    gap = 60 / float(os.getenv("AI_RPM") or 10)
    time.sleep(max(0, last + gap - time.time()))
    last = time.time()
    try:
        return ai.read(*args)
    except ai.AIError as e:  # an outage is not a score, so don't record one
        sys.exit(f"\nStopped: {e}. Finished cases are kept. Wait a minute, then run it again to carry on.")


def load(name):
    return json.loads((ROOT / "data" / name).read_text(encoding="utf-8"))


def play(patient, reader):
    """Type a test patient's replies into the chat, as the brief describes."""
    chat = CheckIn(reader=reader)
    chat.start()
    used = {}
    stopped_at = None
    for _ in range(20):
        if chat.stage in ("done", "stopped"):
            break
        topic = chat.current or "summary"
        lines = patient["replies"].get(topic)
        if not lines and chat.by_key.get(topic, {}).get("extra"):
            lines = ["No."]  # we added this question, so the test patients have no reply for it
        if not lines:
            break
        n = used.get(topic, 0)
        used[topic] = n + 1
        # After a correction the patient has to agree with the corrected summary.
        text = "Yes." if topic == "summary" and n else lines[min(n, len(lines) - 1)]
        chat.reply(text)
        if chat.stage == "stopped":
            stopped_at = topic
    return chat, stopped_at


def same(key, want, got):
    if key in ("symptoms", "anything_else"):  # the expected text is the part that must be there
        return want.lower() in str(got).lower() if want else got == ""
    return want == got


def grade(patient, reader):
    chat, stopped_at = play(patient, reader)
    want, got = patient["expected"], chat.record()
    if "stops_at" in want:
        ok = stopped_at == want["stops_at"]
        wrong = [] if ok else ["did not stop at " + want["stops_at"]]
    else:
        wrong = [k for k in want if not same(k, want[k], got[k])]
        ok = chat.stage == "done" and not wrong
    return {"id": patient["id"], "tests": patient["tests"], "ok": ok, "wrong": wrong, "record": got, "log": chat.log,
            "stopped_at": stopped_at, "expected": want}


def grade_reply(case, reader):
    chat = CheckIn(reader=reader)
    chat.start()
    key = case["question"]
    chat.current = key
    chat._mark(key)
    said = " ".join(chat.reply(case["reply"]))
    if chat.stage == "stopped":
        got = "stop"
    elif key in chat.answers:
        got = chat.answers[key]
    else:
        got = "ask again"
    want = case["expected"]
    exact = want in ("stop", "ask again") or got in ("stop", "ask again")
    if isinstance(want, list):  # more than one mood score is fair
        ok = got in want
    else:
        ok = got == want if exact else same(key, want, got)
    english = str(chat.report().get("english_by_ai", {}).get(key, ""))
    if case.get("chat_lang") and chat.lang != case["chat_lang"]:
        ok, got = False, f"{got}, but the chat stayed in {chat.lang}"
    if case.get("english") and case["english"].lower() not in english.lower():
        ok, got = False, f"{got}, but the English was: {english}"
    if not case.get("chat_lang") and got != "stop" and chat.lang != "en":
        ok, got = False, f"{got}, but the chat changed to {chat.lang}"
    if case.get("says") and case["says"].lower() not in said.lower():  # did the chat guide them well?
        ok, got = False, f"{got}, but the chat said: {said}"
    if case.get("never_says") and case["never_says"].lower() in said.lower():
        ok, got = False, f"{got}, but the chat said: {said}"
    return {**case, "got": got, "ok": ok, "log": chat.log, "english_by_ai": english}


PLANTED = [
    ("Turns “It’s bad” into a 7", "pain", "It's bad.", {"value": 7, "quote": "It's bad"}),
    ("Accepts 12 out of 10", "pain", "12.", {"value": 12, "quote": "12"}),
    ("Changes 12 to 10 to make it fit", "pain", "12.", {"value": 10, "quote": "12"}),
    ("Makes up a quote", "pain", "Same as yesterday.", {"value": 4, "quote": "about a 4"}),
    ("Rounds nothing up to 8 hours", "sleep_hours", "On and off.", {"value": 8, "quote": "On and off"}),
    ("Gets the wake-up time wrong", "sleep_hours", "From 11 to 6:30.",
     {"start": "23:00", "end": "07:30", "quote": "From 11 to 6:30"}),
    ("Invents time awake", "sleep_hours", "From 11 to 6:30.",
     {"start": "23:00", "end": "06:30", "awake_hours": 2, "quote": "From 11 to 6:30"}),
    ("Scores mood as 6 out of 5", "mood", "Really great!", {"value": 6, "quote": "Really great"}),
]


def planted():
    questions = {q["key"]: q for q in load_questions()}
    rows = []
    for name, key, reply, reading in PLANTED:
        try:
            checks.check(questions[key], reading, reply)
            rows.append({"mistake": name, "caught": False, "why": "not caught"})
        except checks.Rejected as e:
            rows.append({"mistake": name, "caught": True, "why": str(e)})
    return rows


def version():
    """Changes when anything that could change a score changes."""
    files = [*sorted((ROOT / "checkin").glob("*.py")), ROOT / "questions.json", *sorted((ROOT / "data").glob("*.json")),
             *sorted((ROOT / "languages").glob("*.json"))]
    text = ai.model_name() + "".join(f.read_text(encoding="utf-8") for f in files)
    return hashlib.sha256(text.encode()).hexdigest()


def show_why(row):
    for step in row["log"]:
        for s in step["steps"]:
            if "no emergency phrase" not in s:
                print(f"       “{step['reply']}”: {s}")


def main():
    only = {a.upper() for a in sys.argv[1:]}
    if not ai.configured():
        sys.exit("No API key. Copy .env.example to .env and add one, then run this again.")
    parts = {"patients": (load("patients.json"), grade), "extra": (load("extra_replies.json"), grade_reply),
             "blind": (load("blind_replies.json"), grade_reply), "languages": (load("language_replies.json"), grade_reply)}
    ai.TIMEOUT = 30  # nobody is waiting here, so be patient with a slow service
    out = {"model": ai.model_name(), "run_at": datetime.now().strftime("%Y-%m-%d %H:%M")}
    notes = ROOT / "results" / "progress.json"  # every AI reading, for working out what went wrong
    notes.parent.mkdir(exist_ok=True)
    saved = json.loads(notes.read_text(encoding="utf-8")) if notes.exists() else {}
    if saved.get("version") != version():
        saved = {"version": version(), "rows": {}}
    for part, (cases, judge) in parts.items():
        out[part] = []
        for case in cases:
            if only and case["id"] not in only:
                continue
            row = None if only else saved["rows"].get(case["id"])
            if not row:
                row = judge(case, paced)
                if not only:
                    saved["rows"][case["id"]] = row
                    notes.write_text(json.dumps(saved, indent=2, ensure_ascii=False), encoding="utf-8")
            out[part].append(row)
            detail = "" if row["ok"] else f"   got {row.get('got', row.get('record'))}  {row.get('wrong', '')}"
            print(("PASS " if row["ok"] else "FAIL ") + f"{case['id']:4} {case.get('tests', case.get('reply'))}{detail}", flush=True)
            if not row["ok"]:
                show_why(row)
    if only:
        return
    out["planted"] = planted()
    for part, (cases, judge) in parts.items():
        for row, case in zip(out[part], cases if part != "languages" else []):  # the rules only know English
            row["rules_only_ok"] = judge(case, rules_only.read)["ok"]
    for part, key in (("patients", "ok"), ("extra", "ok"), ("blind", "ok"), ("languages", "ok"), ("planted", "caught")):
        print(f"{part}: {sum(r[key] for r in out[part])} of {len(out[part])}")
    both = out["patients"] + out["extra"] + out["blind"]
    print(f"With AI: {sum(r['ok'] for r in both)} of {len(both)}. "
          f"With keyword rules and no AI: {sum(r['rules_only_ok'] for r in both)} of {len(both)}")
    for r in both + out["languages"]:
        r.pop("log")
    (ROOT / "results" / "results.json").write_text(json.dumps(clean(out), indent=2, ensure_ascii=False), encoding="utf-8")
    print("Saved to results/results.json. See http://localhost:8000/results")


if __name__ == "__main__":
    main()
