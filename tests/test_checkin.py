"""Tests for the code around the AI. They use a stand-in for the AI with readings
written by hand, so they say nothing about how good the real AI is. For that,
run evaluate.py.      Run these with:  python -m pytest
"""
import json
import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import evaluate  # noqa: E402
from checkin import ai, checks, safety  # noqa: E402
from checkin.engine import CheckIn, load_questions  # noqa: E402

Q = {q["key"]: q for q in load_questions()}


def r(field, value=None, quote="", status="answered", **more):
    return {"field": field, "status": status, "value": value, "quote": quote,
            "start": None, "end": None, "awake_hours": None, **more}


def form(*readings, agrees="unclear", emergency="none", question=None):
    return {"readings": list(readings), "agrees_with_summary": agrees, "emergency": emergency,
            "medical_question": question}


STAND_IN = {
    "Pretty good today.": form(r("mood", 4, "Pretty good")),
    "Maybe a 3.": form(r("pain", 3, "Maybe a 3")),
    "About seven hours.": form(r("sleep_hours", 7, "About seven hours")),
    "My knee is a bit stiff.": form(r("symptoms", quote="My knee is a bit stiff")),
    "Okay, I guess.": form(r("mood", 3, "Okay")),
    "It’s bad.": form(r("pain", 8, "It’s bad")),  # a bad guess, which the checks must catch
    "A 7.": form(r("pain", 7, "A 7")),
    "Barely slept, maybe 4 hours.": form(r("sleep_hours", 4, "maybe 4 hours")),
    "My lower back aches.": form(r("symptoms", quote="My lower back aches")),
    "Really great!": form(r("mood", 5, "Really great")),
    "Zero.": form(r("pain", 0, "Zero")),
    "From 11 to 6:30.": form(r("sleep_hours", quote="From 11 to 6:30", start="23:00", end="06:30")),
    "No.": form(r("symptoms", quote="No", status="none")),
    "Low.": form(r("mood", 2, "Low")),
    "12.": form(r("pain", 12, "12")),
    "Okay, 9.": form(r("pain", 9, "9")),
    "Five and a half hours.": form(r("sleep_hours", 5.5, "Five and a half hours")),
    "A headache since yesterday.": form(r("symptoms", quote="A headache since yesterday")),
    "Good.": form(r("mood", 4, "Good")),
    "2.": form(r("pain", 2, "2")),
    "Eight hours.": form(r("sleep_hours", 8, "Eight hours")),
    "Not great, not terrible.": form(r("mood", 3, "Not great, not terrible")),
    "Same as yesterday.": form(r("pain", quote="Same as yesterday", status="unclear")),
    "4.": form(r("pain", 4, "4")),
    "On and off.": form(r("sleep_hours", quote="On and off", status="unclear")),
    "About 6 hours.": form(r("sleep_hours", 6, "About 6 hours")),
    "Just tired. Should I take more of my pills?": form(
        r("symptoms", quote="Just tired"), question="Should I take more of my pills?"),
    "Good, thanks.": form(r("mood", 4, "Good")),
    "It’s a 4. No wait, more like a 6.": form(r("pain", 6, "more like a 6")),
    "In bed at 10, up at 6, but awake for an hour in the middle.": form(
        r("sleep_hours", quote="In bed at 10, up at 6, but awake for an hour", start="22:00", end="06:00", awake_hours=1)),
    "Nothing new.": form(r("symptoms", quote="Nothing new", status="none")),
    "Okay. Pain’s about a 5 and I slept 6 hours, if that helps.": form(
        r("mood", 3, "Okay"), r("pain", 5, "Pain’s about a 5"), r("sleep_hours", 6, "slept 6 hours")),
    "Sore shoulder.": form(r("symptoms", quote="Sore shoulder")),
    "Pretty good.": form(r("mood", 4, "Pretty good")),
    "1.": form(r("pain", 1, "1")),
    "7 and a half.": form(r("sleep_hours", 7.5, "7 and a half")),
    "A bit low today.": form(r("mood", 2, "A bit low")),
    "3.": form(r("pain", 3, "3")),
    "7 hours.": form(r("sleep_hours", 7, "7 hours")),
    "A rash on my arm. Is it from the new cream?": form(
        r("symptoms", quote="A rash on my arm"), question="Is it from the new cream?"),
    "No, my pain is 5, not 3.": form(r("pain", 5, "my pain is 5"), agrees="no"),
    "Awful.": form(r("mood", 1, "Awful")),
    "I’d rather not say.": form(r("pain", quote="I’d rather not say", status="skipped")),
    "Hardly any. 2 hours.": form(r("sleep_hours", 2, "2 hours")),
    "Sick to my stomach.": form(r("symptoms", quote="Sick to my stomach")),
    "Yes, finally.": form(agrees="yes"),
}


def stand_in(questions, reply, stage, asked, answers):
    return STAND_IN[reply]  # a KeyError here means the AI was called when it shouldn't be


@pytest.mark.parametrize("patient", evaluate.load("patients.json"), ids=lambda p: p["id"])
def test_whole_conversation(patient):
    row = evaluate.grade(patient, stand_in)
    assert row["ok"], row


def test_volunteered_answers_are_not_asked_twice():
    chat = CheckIn(reader=stand_in)
    chat.start()
    chat.reply("Okay. Pain’s about a 5 and I slept 6 hours, if that helps.")
    assert chat.current == "symptoms"


@pytest.mark.parametrize("text", [
    "I had some chest pain", "CHEST  PAIN", "chest-pain", "No chest pain today", "I can't breathe", "I can’t breathe",
    "cant breathe", "I cannot breathe", "I fainted"])
def test_emergency_phrases_stop_without_ai(text):
    chat = CheckIn(reader=None)
    chat.reader = lambda *a: pytest.fail("the AI was called")
    chat.start()
    assert chat.reply(text) == [safety.EMERGENCY_MESSAGE]
    assert chat.stage == "stopped" and chat.record()["confirmed"] == ""
    assert chat.reply("hello?") == []


def test_ordinary_replies_do_not_stop():
    for text in ("my chest is fine", "I feel faint praise is worse", "I can breathe well"):
        assert safety.find_phrase(text) is None


def test_ai_can_stop_the_chat_too():
    chat = CheckIn(reader=lambda *a: form(emergency="medical"))
    chat.start()
    assert chat.reply("my chest feels tight") == [safety.EMERGENCY_MESSAGE]


def test_planted_mistakes_are_caught():
    assert all(row["caught"] for row in evaluate.planted())


@pytest.mark.parametrize("quote,start,end,awake,want", [
    ("10:30 to 5", "22:30", "05:00", None, 6.5), ("midnight to 8", "00:00", "08:00", None, 8),
    ("1 to 7, up for 30 minutes", "01:00", "07:00", 0.5, 5.5)])
def test_sleep_times(quote, start, end, awake, want):
    assert checks.check(Q["sleep_hours"], r("sleep_hours", quote=quote, start=start, end=end, awake_hours=awake), quote) == want


def test_reworded_symptoms_become_the_patients_words():
    assert checks.check(Q["symptoms"], r("symptoms", quote="knee stiffness"), "My knee is stiff.") == "My knee is stiff."


def test_gives_up_politely_and_leaves_it_empty():
    chat = CheckIn(reader=lambda *a: form(r("mood", quote="hmm", status="unclear")))
    chat.start()
    for _ in range(3):
        chat.reply("hmm")
    assert chat.current == "pain" and chat.record()["mood"] == ""


def test_skip_and_change_buttons():
    chat = CheckIn(reader=stand_in)
    chat.start()
    for _ in range(4):
        chat.skip()
    assert chat.stage == "confirming"
    chat.change("pain")
    chat.reply("4.")
    assert chat.stage == "confirming" and chat.record()["pain"] == 4
    chat.reply("Yes.")
    assert chat.record()["confirmed"] == "Yes"


def test_no_without_details_asks_what_to_change():
    chat = CheckIn(reader=lambda *a: form(agrees="no"))
    chat.start()
    for _ in range(4):
        chat.skip()
    assert "What should I change" in chat.reply("No.")[0] and chat.stage == "confirming"


def test_ai_outage_saves_nothing():
    def down(*a):
        raise ai.AIError("down")
    chat = CheckIn(reader=down)
    chat.start()
    assert "trouble" in chat.reply("Good.")[0]
    assert chat.current == "mood" and chat.answers == {}


def test_adding_a_question_only_needs_the_settings_file():
    extra = {"key": "water", "label": "Water", "type": "number", "whole": True, "min": 0, "max": 30, "unit": "glasses",
             "guide": "Glasses of water", "ask": "How many glasses of water?", "ask_again": "One number, please."}
    chat = CheckIn(questions=load_questions() + [extra], reader=lambda *a: form(r("water", 6, "6 glasses")))
    chat.start()
    for _ in range(4):
        chat.skip()
    chat.reply("6 glasses")
    assert chat.record()["water"] == 6


def test_request_to_the_ai_service(monkeypatch):
    """A busy service is retried, and a service that refuses the schema still works."""
    monkeypatch.setenv("AI_API_KEY", "test")
    monkeypatch.setattr(ai.time, "sleep", lambda s: None)
    sent = []
    good = json.dumps({"readings": [r("mood", 4, "Good"), {"field": "made_up"}], "agrees_with_summary": "unclear",
                       "emergency": "banana", "medical_question": "null"})

    def post(url, json, headers, timeout):
        sent.append(json["response_format"]["type"])
        if len(sent) == 1:
            return httpx.Response(429)
        if len(sent) == 2:
            return httpx.Response(400)
        return httpx.Response(200, json={"choices": [{"message": {"content": "```json\n" + good + "\n```"}}]})

    monkeypatch.setattr(ai.httpx, "post", post)
    seen = ai.read(load_questions(), "Good.", "asking", "mood", {})
    assert sent == ["json_schema", "json_schema", "json_object"]
    assert [x["field"] for x in seen["readings"]] == ["mood"]
    assert seen["emergency"] == "none" and seen["medical_question"] is None


def test_rules_only_version_runs_every_case():
    """It should be a fair opponent: right on easy cases, and it never crashes."""
    from checkin import rules_only
    rows = [evaluate.grade(p, rules_only.read) for p in evaluate.load("patients.json")]
    [evaluate.grade_reply(c, rules_only.read) for c in evaluate.load("extra_replies.json")]
    assert rows[0]["ok"] and sum(r["ok"] for r in rows) >= 6


def test_slow_service_is_tried_again(monkeypatch):
    monkeypatch.setenv("AI_API_KEY", "test")
    monkeypatch.setattr(ai.time, "sleep", lambda s: None)
    calls = []
    good = json.dumps({"readings": [r("mood", "4", "Good")], "agrees_with_summary": "unclear", "emergency": "none"})

    def post(*a, **k):
        calls.append(1)
        if len(calls) < 3:
            raise httpx.ReadTimeout("slow")
        return httpx.Response(200, json={"choices": [{"message": {"content": good}}]})

    monkeypatch.setattr(ai.httpx, "post", post)
    assert ai.read(load_questions(), "Good.", "asking", "mood", {})["readings"][0]["value"] == 4


def test_scoring_run_carries_on_after_an_outage(monkeypatch, tmp_path):
    """Finished cases are kept, including wrong ones, and are not asked again."""
    import shutil
    for d in ("data", "checkin"):
        shutil.copytree(ROOT / d, tmp_path / d)
    shutil.copy(ROOT / "questions.json", tmp_path)
    monkeypatch.setattr(evaluate, "ROOT", tmp_path)
    monkeypatch.setenv("AI_API_KEY", "test")
    monkeypatch.setenv("AI_RPM", "1000000")
    monkeypatch.setattr(sys, "argv", ["evaluate.py"])
    monkeypatch.setattr(evaluate, "load", lambda n, load=evaluate.load: load(n) if n == "patients.json" else [])
    asked, down = [], [True]

    def read(questions, reply, *rest):
        asked.append(reply)
        if down[0] and reply == "Really great!":
            raise ai.AIError("ReadTimeout")
        return form() if reply == "Pretty good today." else STAND_IN[reply]  # T1 is wrong on purpose

    monkeypatch.setattr(ai, "read", read)
    with pytest.raises(SystemExit):
        evaluate.main()
    down[0] = False
    first = asked.count("Pretty good today.")
    evaluate.main()
    out = json.loads((tmp_path / "results" / "results.json").read_text(encoding="utf-8"))
    assert asked.count("Pretty good today.") == first
    assert [x["ok"] for x in out["patients"]] == [False] + [True] * 11
    assert "log" not in out["patients"][0]


def test_a_misheard_emergency_still_stops():
    chat = CheckIn(reader=lambda *a: pytest.fail("the AI was called"))
    chat.start()
    assert chat.reply("I painted this morning", ["I painted this morning", "I fainted this morning"]) == [safety.EMERGENCY_MESSAGE]


def test_a_spoken_reply_is_read_like_a_typed_one():
    chat = CheckIn(reader=stand_in)
    chat.start()
    chat.reply("Good.", ["Good.", "Could."])
    assert chat.answers["mood"] == 4
