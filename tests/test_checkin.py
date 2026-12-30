"""Tests for the code around the AI. They use a stand-in for the AI with readings
written by hand, so they say nothing about how good the real AI is. For that,
run evaluate.py.      Run these with:  python -m pytest
"""
import json
import re
import sqlite3
import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import evaluate  # noqa: E402
from checkin import ai, checks, languages, safety, wording  # noqa: E402
from checkin.engine import CheckIn, load_questions  # noqa: E402
from checkin.memory import Memory, find_id  # noqa: E402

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


def to_summary(chat):
    while chat.stage == "asking":
        chat.skip()


def at(key, reader=None):
    """A chat waiting on one question. With no reader, using the AI fails the test."""
    chat = CheckIn(reader=reader or (lambda *a: pytest.fail("the AI was called")))
    chat.start()
    while chat.current != key:
        chat.skip()
    return chat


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
    to_summary(chat)
    assert chat.stage == "confirming"
    chat.change("pain")
    chat.reply("4.")
    assert chat.stage == "confirming" and chat.record()["pain"] == 4
    chat.reply("Yes.")
    assert chat.record()["confirmed"] == "Yes"


def test_no_without_details_asks_what_to_change():
    chat = CheckIn(reader=lambda *a: form(agrees="no"))
    chat.start()
    to_summary(chat)
    assert "What should I change" in chat.reply("No.")[0] and chat.stage == "confirming"


def test_ai_outage_saves_nothing():
    def down(*a):
        raise ai.AIError("down")
    chat = CheckIn(reader=down)
    chat.start()
    assert "trouble" in chat.reply("Pretty good today.")[0]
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


# ---- plain answers, sliders and zero ---------------------------------------
@pytest.mark.parametrize("key,text,want", [
    ("pain", "0", 0), ("pain", "zero", 0), ("pain", "Zero.", 0), ("pain", "O", 0), ("pain", "nil", 0), ("pain", "0/10", 0),
    ("pain", "7 out of 10", 7), ("pain", "ten", 10), ("sleep_hours", "0", 0), ("sleep_hours", "zero hours", 0),
    ("sleep_hours", "7.5", 7.5), ("sleep_hours", "8 hrs", 8), ("mood", "Very low", 1), ("mood", "good", 4)])
def test_plain_answers_need_no_ai(key, text, want):
    chat = at(key)
    chat.reply(text)
    assert chat.record()[key] == want and chat.current != key


@pytest.mark.parametrize("text", ["-3", "7-8", "3 or 4", "eighth", "2 Tylenol"])
def test_anything_less_plain_goes_to_the_ai(text):
    assert checks.plain_answer(Q["pain"], text) is None


@pytest.mark.parametrize("text", ["12", "3.5"])
def test_plain_numbers_are_still_checked(text):
    chat = at("pain")
    said = chat.reply(text)[0]
    assert chat.current == "pain" and "pain" not in chat.answers and "from 0" in said


def test_off_scale_number_is_explained():
    assert at("pain").reply("12.")[0].startswith("12 isn't on the scale, which goes from 0 to 10.")


def test_slider():
    chat = at("pain")
    chat.choose(0)
    assert chat.record()["pain"] == 0 and chat.current == "sleep_hours"
    assert "picked" in chat.report()["patient_words"]["pain"]
    for wrong in (25, -1, 7.3, float("nan"), float("inf")):
        chat.choose(wrong)
        assert chat.current == "sleep_hours"
    chat.choose(7.5)
    assert chat.record()["sleep_hours"] == 7.5
    assert chat.choose(3) == []  # symptoms has no slider


# ---- guiding the patient back ----------------------------------------------
def test_off_topic_replies_are_guided_back_and_not_saved():
    chat = at("mood", lambda *a: {**form(r("mood", status="unclear")), "intent": "off_topic"})
    first, second = chat.reply("Who won the game?")[0], chat.reply("Tell me a joke")[0]
    assert "only help with your daily check-in" in first and "mood" in first and first != second
    assert "leave that one empty" in chat.reply("What about the news?")[0] and chat.record()["mood"] == ""


def test_confused_and_frustrated_patients_get_help():
    chat = at("pain", lambda *a: {**form(), "intent": "needs_help"})
    assert chat.reply("What do you mean?")[0] == Q["pain"]["help"]
    chat = at("pain", lambda *a: {**form(), "intent": "frustrated"})
    assert "sorry this is frustrating" in chat.reply("This is stupid")[0]


def test_an_answer_wins_over_off_topic():
    chat = at("pain", lambda *a: {**form(r("pain", 4, "a 4")), "intent": "off_topic"})
    chat.reply("a 4, did you see the game")
    assert chat.record()["pain"] == 4


# ---- swear words -----------------------------------------------------------
def test_swear_words_are_hidden_everywhere_but_the_answer_counts():
    heard = []

    def reader(questions, reply, *rest):
        heard.append(reply)
        return form(r("symptoms", quote="my back fucking hurts"))
    chat = at("symptoms", reader)
    assert chat.reply("my back fucking hurts")[0].startswith("I hear you.")
    assert heard == ["my back fucking hurts"]  # the AI reads the real words
    assert chat.record()["symptoms"] == "my back f****** hurts"
    assert "fuck" not in json.dumps([chat.state(), chat.report()]).lower()


def test_ordinary_words_are_not_hidden():
    text = "I assessed the class, passed the grass, a shiitake cocktail, Dickens and a scrap of Scunthorpe assistance"
    assert wording.clean(text) == text


# ---- anything else ---------------------------------------------------------
def test_anything_else_goes_in_the_report_only_when_given():
    chat = at("anything_else", lambda *a: form(r("anything_else", quote="moving house")))
    chat.reply("I'm moving house on Friday")
    assert chat.stage == "confirming"
    chat.reply("Yes")
    assert chat.report()["anything_else"] == "I'm moving house on Friday"
    assert "anything_else" not in chat.record()  # the record keeps the fields from the Record tab
    chat = at("anything_else")
    chat.reply("No, nothing else")
    assert chat.stage == "confirming" and "anything_else" not in chat.report()
    assert "Anything else" not in [row["label"] for row in chat.summary()]


def test_a_question_at_the_end_goes_to_the_care_team():
    ask = "Can I get a new cream?"
    chat = at("anything_else", lambda *a: form(r("anything_else", quote=ask), question=ask))
    said = chat.reply(ask)
    assert "medical advice" in said[0] and chat.report()["for_care_team"] == [ask]
    assert "anything_else" not in chat.report()


# ---- the record ------------------------------------------------------------
def test_report_says_who_when_and_in_what_words():
    chat = CheckIn(reader=stand_in, patient="T7")
    chat.start()
    for text in ("Good, thanks.", "It’s a 4. No wait, more like a 6."):
        chat.reply(text)
    to_summary(chat)
    chat.reply("Yes")
    report = chat.report()
    assert report["patient"] == "T7" and report["finished_at"] >= report["started_at"]
    assert report["patient_words"]["pain"] == "It’s a 4. No wait, more like a 6."
    assert report["patient_words"]["sleep_hours"] == "(pressed Skip)"


def test_a_corrected_symptom_replaces_the_old_one_and_an_added_one_joins_it():
    for adds, want in ((False, "left knee"), (True, "Sore shoulder; left knee")):
        chat = at("symptoms", lambda *a: form(r("symptoms", quote="Sore shoulder")))
        chat.reply("Sore shoulder.")
        to_summary(chat)
        chat.reader = lambda *a: form(r("symptoms", quote="left knee", adds=adds), agrees="no")
        chat.reply("It's my left knee")
        assert chat.record()["symptoms"] == want


def test_two_symptoms_in_one_reply_are_both_kept():
    chat = at("symptoms", lambda *a: form(r("symptoms", quote="My knee hurts"), r("symptoms", quote="Also a cough")))
    chat.reply("My knee hurts. Also a cough.")
    assert chat.record()["symptoms"] == "My knee hurts; Also a cough"


def test_impossible_sleep_is_asked_again():
    with pytest.raises(checks.Rejected):
        checks.check(Q["sleep_hours"], r("sleep_hours", quote="From 11 to 6:30", start="11:00", end="06:30"), "From 11 to 6:30.")
    with pytest.raises(checks.Rejected):
        checks.check(Q["sleep_hours"], r("sleep_hours", quote="In bed at 10, up at 6", start="22:00", end="06:00"),
                     "In bed at 10, up at 6, but awake for an hour in the middle.")


# ---- emergencies in other words --------------------------------------------
@pytest.mark.parametrize("text", [
    "my chest feels tight", "pain in my chest", "I can't catch my breath", "i cant breath", "short of breath",
    "I passed out earlier", "I'm fainting"])
def test_backup_phrases_work_when_the_ai_is_down_or_misses_it(text):
    def down(*a):
        raise ai.AIError("down")
    for reader in (down, lambda *a: form()):
        chat = at("mood", reader)
        assert chat.reply(text) == [safety.EMERGENCY_MESSAGE] and chat.stage == "stopped"


def test_backup_phrases_leave_ordinary_replies_alone():
    for text in ("really tight shoulders after gardening", "I have a chest cold", "sore knee", "the air is dry",
                 "I collapse the chairs", "I collapsed into bed at 10", "can't stand this hot air", "trouble sleeping, dry air", "my chest cold makes my head hurt",
                 "I hurt myself gardening", "heavy legs", "I went out for fresh air"):
        assert safety.find_backup(text) is None, text


def test_an_emergency_phrase_after_the_cut_off_still_stops():
    assert at("symptoms").reply("so " * 300 + "and chest pain") == [safety.EMERGENCY_MESSAGE]


def test_a_new_question_still_comes_before_anything_else():
    chat = CheckIn(questions=load_questions() + [{**Q["mood"], "key": "energy"}])
    assert [q["key"] for q in chat.questions][-2:] == ["energy", "anything_else"]


# ---- "Did you mean ...?" ---------------------------------------------------
def typo_chat(reply="sour throat", typed="sour", meant="sore"):
    chat = at("symptoms", lambda *a: {**form(r("symptoms", quote=reply)), "typos": [{"typed": typed, "meant": meant}]})
    return chat, chat.reply(reply)


@pytest.mark.parametrize("answer,want", [
    ("Yes", "sore throat"), ("yes that's what I meant", "sore throat"), ("sore throat", "sore throat"),
    ("No, keep my words", "sour throat"), ("no", "sour throat"), ("sour throat", "sour throat")])
def test_a_typo_is_checked_with_the_patient(answer, want):
    chat, said = typo_chat()
    assert said == ["Just checking: did you mean “sore throat”?"] and chat.state()["choices"]
    chat.reader = lambda *a: pytest.fail("the AI was called")
    chat.reply(answer)
    assert chat.record()["symptoms"] == want and chat.current == "anything_else"
    assert chat.report()["patient_words"]["symptoms"].startswith("sour throat")  # what they typed is still there


def test_a_different_answer_to_did_you_mean_is_read_as_a_new_answer():
    chat, _ = typo_chat()
    chat.reader = lambda *a: form(r("symptoms", quote="my stomach"))
    chat.reply("No, I meant my stomach")
    assert chat.record()["symptoms"] == "my stomach" and chat.current == "anything_else"


def test_a_typo_is_only_asked_about_once_and_nothing_is_lost():
    chat, _ = typo_chat()
    assert "did you mean" not in " ".join(chat.reply("sour throat i said ok"))
    chat, _ = typo_chat()
    chat.skip()
    assert chat.record()["symptoms"] == "sour throat"


def test_the_ai_cannot_swap_in_a_diagnosis():
    for typed, meant in (("sour", "strep"), ("throat", "tonsillitis"), ("sour throat", "influenza"), ("sour", "call 911")):
        chat, said = typo_chat(typed=typed, meant=meant)
        assert "did you mean" not in said[0] and chat.record()["symptoms"] == "sour throat"


def test_a_typo_in_an_emergency_phrase_still_stops():
    assert typo_chat("bad chest pian", "pian", "pain")[1] == [safety.EMERGENCY_MESSAGE]


def test_a_typo_in_a_correction_is_checked_too():
    chat = at("symptoms")
    to_summary(chat)
    chat.reader = lambda *a: {**form(r("symptoms", quote="sour throat"), agrees="no"), "typos": [{"typed": "sour", "meant": "sore"}]}
    assert "did you mean" in chat.reply("I have a sour throat")[0]
    assert "summary right" in chat.reply("Yes")[0] and chat.record()["symptoms"] == "sore throat"


# ---- found by playing with the chat ----------------------------------------
@pytest.mark.parametrize("said,start,end,want", [
    ("i slept from 10pm to 3.30 am", "22:00", "03:30", 5.5), ("10 pm to 330am", "22:00", "03:30", 5.5),
    ("10.15 to 6.45", "22:15", "06:45", 8.5), ("2230 to 0530", "22:30", "05:30", 7), ("ten thirty to six", "22:30", "06:00", 7.5),
    ("quarter to 11 until quarter past 6", "22:45", "06:15", 7.5), ("10 30 pm to 5 am", "22:30", "05:00", 6.5)])
def test_times_can_be_written_in_many_ways(said, start, end, want):
    assert checks.check(Q["sleep_hours"], r("sleep_hours", quote=said, start=start, end=end), said) == want


def test_a_made_up_time_is_still_caught():
    for start, end in (("22:00", "04:30"), ("23:00", "03:30")):
        with pytest.raises(checks.Rejected):
            checks.check(Q["sleep_hours"], r("sleep_hours", quote="from 10pm to 3.30 am", start=start, end=end), "from 10pm to 3.30 am")


def test_a_second_symptom_with_a_new_typo_is_checked_too():
    """The patient types another symptom instead of answering "did you mean"."""
    chat = at("symptoms")
    having = {"typed": "havinf", "meant": "having"}
    say = lambda text, *typos: setattr(chat, "reader", lambda *a: {**form(r("symptoms", quote=text)), "typos": list(typos)}) or chat.reply(text)[0]
    assert "“im having fever”" in say("im havinf fevre", having, {"typed": "fevre", "meant": "fever"})
    assert "“im having fever; im having sore throat”" in say("im havinf soor throat", having, {"typed": "soor", "meant": "sore"})
    chat.reply("Yes")
    assert chat.record()["symptoms"] == "im having fever; im having sore throat" and chat.current == "anything_else"


def test_one_typo_can_hide_another():
    def reader(questions, reply, *rest):
        pair = ("throst", "throat") if "throst" in reply else ("sour", "sore")
        return {**form(r("symptoms", quote=reply)), "typos": [dict(zip(("typed", "meant"), pair))]}
    chat = at("symptoms", reader)
    assert "did you mean “sore throat”" in chat.reply("sour throst")[0]
    chat.reply("Yes")
    assert chat.record()["symptoms"] == "sore throat"


def test_an_outage_on_the_second_look_still_asks():
    calls = []

    def reader(questions, reply, *rest):
        calls.append(reply)
        if len(calls) > 1:
            raise ai.AIError("down")
        return {**form(r("symptoms", quote=reply)), "typos": [{"typed": "stif", "meant": "stiff"}]}
    assert "stiff neck" in at("symptoms", reader).reply("stif neck")[0]


# ---- found by the testing session ------------------------------------------
@pytest.mark.parametrize("text", ["yes my chest feels tight", "yes and I can't catch my breath", "right, I passed out earlier"])
def test_an_emergency_in_reply_to_did_you_mean_stops(text):
    chat, _ = typo_chat()
    chat.reader = lambda *a: form()
    assert chat.reply(text) == [safety.EMERGENCY_MESSAGE]


def test_a_new_symptom_in_reply_to_did_you_mean_is_not_lost():
    chat, _ = typo_chat()
    chat.reader = lambda *a: form(r("symptoms", quote="right knee hurts"))
    chat.reply("right knee hurts")
    assert "right knee hurts" in chat.record()["symptoms"]


def test_yes_but_is_not_a_yes_when_the_change_cannot_be_made():
    for value, quote in ((12, "my pain is 12"), (7, "my pain is worse")):
        chat = at("symptoms")
        to_summary(chat)
        chat.reader = lambda *a: form(r("pain", value, quote), agrees="yes")
        chat.reply("yes but " + quote)
        assert chat.stage != "done" and not chat.confirmed


def test_an_off_scale_change_asks_that_question_again():
    chat = at("sleep_hours")
    to_summary(chat)
    chat.reader = lambda *a: form(r("pain", 12, "my pain is 12"), agrees="yes")
    assert "from 0 to 10" in chat.reply("yes but my pain is 12")[0] and chat.current == "pain"
    chat.reply("7")
    assert chat.stage == "confirming" and chat.record()["pain"] == 7


def test_a_lone_number_at_the_summary_is_not_guessed():
    chat = at("sleep_hours")
    to_summary(chat)
    chat.reader = lambda *a: form(r("mood", 7, "7"))
    assert "What should I change" in chat.reply("7")[0]


@pytest.mark.parametrize("text", [
    "I passed out at 11 and slept till 7", "passed out on the couch", "I have a chest cold and my back aches",
    "My chest is fine but my knee hurts"])
def test_false_alarms_from_the_testing_session(text):
    assert safety.find_backup(text) is None


def test_passing_out_is_never_ignored_when_the_ai_is_down():
    def down(*a):
        raise ai.AIError("down")
    assert at("mood", down).reply("I passed out at 11") == [safety.EMERGENCY_MESSAGE]


def test_hours_and_minutes():
    assert checks.check(Q["sleep_hours"], r("sleep_hours", 7.5, "7 hours and 30 minutes"), "7 hours and 30 minutes") == 7.5


def test_an_earlier_answer_can_be_corrected_part_way():
    chat = at("pain")
    chat.reply("3")
    chat.reader = lambda *a: form(r("pain", 6, "my pain is 6"), r("sleep_hours", status="unclear"))
    said = chat.reply("Actually my pain is 6")[0]
    assert chat.record()["pain"] == 6 and "changed your pain to 6 out of 10" in said and chat.current == "sleep_hours"
    chat.reader = lambda *a: form(r("sleep_hours", 6, "6 hours"), r("pain", 2, "2"))  # no sign of a correction
    chat.reply("6 hours, up 2 times")
    assert chat.record()["pain"] == 6 and chat.record()["sleep_hours"] == 6


@pytest.mark.parametrize("text,kind", [
    ("chest pian", "medical"), ("chestpain", "medical"), ("it hurts in my chest", "medical"), ("my chest is killing me", "medical"),
    ("throat is closing up", "medical"), ("I want to end it all", "crisis"), ("suicide", "crisis"), ("I want to hurt myself", "crisis")])
def test_emergencies_and_crises_still_stop_with_no_ai(text, kind):
    def down(*a):
        raise ai.AIError("down")
    assert at("symptoms", down).reply(text) == [safety.MESSAGES[kind]]


def test_a_symptom_given_at_the_last_question_is_kept():
    late = "just this cough I forgot to mention"
    chat = at("anything_else", lambda *a: form(r("anything_else", quote="no", status="none"), r("symptoms", quote=late)))
    chat.reply("no, " + late)
    assert chat.record()["symptoms"] == late and chat.stage == "confirming" and not chat.extras()


def test_a_late_symptom_and_a_message_are_both_kept():
    text = "I also have a cough and my son has the spare key"
    chat = at("anything_else", lambda *a: form(r("symptoms", quote="a cough"), r("anything_else", quote="my son has the spare key")))
    chat.reply(text)
    assert chat.record()["symptoms"] == "a cough" and "spare key" in chat.extras()["anything_else"]


def test_a_correction_at_the_last_question_changes_the_record():
    chat = at("pain")
    chat.reply("3")
    while chat.current != "anything_else":
        chat.skip()
    chat.reader = lambda *a: form(r("pain", 7, "my pain is 7"), r("anything_else", quote="actually my pain is 7"))
    assert "changed your pain to 7" in chat.reply("actually my pain is 7")[0]
    assert chat.record()["pain"] == 7 and not chat.extras()


def test_something_to_pass_on_is_kept_even_when_said_early():
    chat = at("mood", lambda *a: form(r("mood", 3, "fine I guess"), r("anything_else", quote="my wife fell yesterday")))
    chat.reply("fine I guess, but my wife fell yesterday")
    chat.reader = lambda *a: pytest.fail("the AI was called")
    while chat.current != "anything_else":
        chat.skip()
    chat.reply("No")
    assert chat.extras() == {"anything_else": "my wife fell yesterday"}


@pytest.mark.parametrize("text,want", [
    ("about an hour and a half", 1.5), ("7h30", 7.5), ("7 hours and 15 minutes", 7.25), ("twenty four hours", 24), ("a couple of hours", 2)])
def test_lengths_of_time_in_words(text, want):
    assert checks.check(Q["sleep_hours"], r("sleep_hours", want, text), text) == want


@pytest.mark.parametrize("text", ["nope, I meant my stomach", "I meant my stomach"])
def test_other_ways_to_say_no_i_meant(text):
    chat, _ = typo_chat()

    def down(*a):
        raise ai.AIError("down")
    chat.reader = down
    assert "trouble" in chat.reply(text)[0]  # an outage must not lose our place
    chat.reader = lambda *a: form(r("symptoms", quote="my stomach"))
    chat.reply(text)
    assert chat.record()["symptoms"] == "my stomach"


def test_a_new_symptom_inside_an_old_word_is_added():
    chat = at("symptoms", lambda *a: form(r("symptoms", quote="heart racing")))
    chat.reply("heart racing")
    to_summary(chat)
    chat.reader = lambda *a: form(r("symptoms", quote="ear", adds=True))
    chat.reply("also my ear")
    assert chat.record()["symptoms"] == "heart racing; ear"
    chat.reader = lambda *a: form(r("symptoms", status="none", adds=True))
    chat.reply("nothing to add")
    assert chat.record()["symptoms"] == "heart racing; ear"


def test_a_very_long_number_does_not_break_the_check_in():
    chat = at("pain", lambda *a: form(r("pain", None, "9")))
    chat.reply("9" * 400)
    json.dumps(chat.state(), allow_nan=False)
    assert chat.current == "pain"


def test_more_swear_word_spellings():
    for text in ("f*ck", "fck", "f**king", "shitload"):
        assert wording.clean(text) != text
    for text in ("skin prick test", "I prick my finger"):
        assert wording.clean(text) == text


def test_look_first_line():
    chat = at("pain", lambda *a: form(r("symptoms", quote="a rash"), question="Is it the cream?"))
    chat.reply("7")
    chat.reply("3")
    chat.reply("a rash. Is it the cream?")
    assert chat.report()["look_first"] == ["Pain: 7 out of 10", "Sleep: 3 hours", "1 question for the care team"]
    calm = at("pain")
    calm.reply("6")
    assert calm.report()["look_first"] == []


def test_the_second_look_cannot_undo_the_first():
    looks = [form(r("symptoms", quote="sour throat")), form()]
    looks[0]["typos"] = [{"typed": "sour", "meant": "sore"}]
    looks[1]["typos"] = [{"typed": "sore", "meant": "sour"}]
    chat = at("symptoms", lambda *a: looks.pop(0))
    assert "did you mean “sore throat”" in chat.reply("sour throat")[0]


# ---- other languages --------------------------------------------------------
LANGS = sorted(languages.PACKS)


def test_every_sentence_is_translated():
    engine = (ROOT / "checkin" / "engine.py").read_text(encoding="utf-8")
    page = "".join((ROOT / "static" / f).read_text(encoding="utf-8") for f in ("index.html", "chat.js"))
    need = {eval(s) for s in re.findall(r"self\._t\((\"(?:[^\"\\\\])*\")", engine)}
    from checkin import engine as e
    need |= {e.HELLO, e.CONTINUE, e.CARE_TEAM, *e.OFF_TOPIC, e.FRUSTRATED, e.SUMMARY, e.DID_YOU_MEAN, e.DONE, e.OFF_SCALE, e.KEEP_WORDS}
    server = (ROOT / "app.py").read_text(encoding="utf-8")
    need |= set(re.findall(r'^GO_BACK = "(.+)"$', server, re.M)) | set(re.findall(r'c\._t\("([^"]+)"\)', server))
    need |= set(re.findall(r"\[\d+, '(\w+)'\]", page))  # the text sizes
    need |= set(safety.MESSAGES.values())
    for start in re.finditer(r"\bT\(", page):  # every sentence inside T(...), whichever one gets picked
        depth, end = 1, start.end()
        while depth:
            depth += {"(": 1, ")": -1}.get(page[end], 0)
            end += 1
        need |= {a or b for a, b in re.findall(r"""'([A-Z−][^']*)'|"([A-Z−][^"]*)\"""", page[start.end():end])}
    need |= set(re.findall(r"data-t>([^<]+)<", page)) | set(re.findall(r'data-ta="([^"]+)"', page)) | set(re.findall(r"^  '[\w-]+': '(.+)',$", page, re.M))
    for q in load_questions():
        need |= {q[k] for k in ("label", "ask", "ask_again", "ask_more", "follow_up", "help", "none", "unit") if q.get(k)}
        need |= set(q.get("words", {}).values()) | {v for v in q.get("slider", {}).values() if isinstance(v, str)}
    assert len(need) > 90
    for lang in LANGS:
        text = languages.PACKS[lang]["text"]
        assert need - set(text) == set(), lang
        for english, own in text.items():
            assert set(re.findall(r"{\w+}", english)) == set(re.findall(r"{\w+}", own)), own
            for number in ("911", "988"):
                assert (number in english) == (number in own), own


def test_a_new_question_shows_in_english_until_translated():
    q = {"key": "appetite", "label": "Appetite", "type": "text", "guide": "How they eat.", "ask": "How is your appetite?", "ask_again": "Again?"}
    chat = CheckIn(questions=[q], reader=stand_in, lang="hi")
    assert chat.start()[1] == "How is your appetite?"


@pytest.mark.parametrize("lang,replies", [
    ("hi", ["अच्छा", "सात", "७ घंटे", "नहीं", "नहीं, और कुछ नहीं", "हाँ"]),
    ("es", ["Bien", "siete", "7 horas", "ninguno", "No, nada más", "Sí"]),
    ("fr", ["Très bien", "sept", "7 heures", "Aucun symptôme", "Non, rien d’autre", "Oui"])])
def test_a_whole_check_in_in_another_language(lang, replies):
    chat = CheckIn(reader=lambda *a: pytest.fail("the AI was called"), lang=lang)
    said = chat.start()
    for reply in replies:
        said += chat.reply(reply)
    assert chat.stage == "done"
    assert chat.record() == {"mood": 5 if lang == "fr" else 4, "pain": 7, "sleep_hours": 7, "symptoms": "", "confirmed": "Yes"}
    assert not re.search(r"\b(the|you|your|thank|please)\b", " ".join(said).lower())


@pytest.mark.parametrize("text,lang,kind", [
    ("सीने में दर्द हो रहा है", "hi", "medical"), ("साँस नहीं आ रही", "hi", "medical"), ("मैं बेहोश हो गई थी", "hi", "medical"),
    ("छाती में जकड़न है", "hi", "medical"), ("Seene mein dard hai", "hi", "medical"), ("मैं मरना चाहता हूँ", "hi", "crisis"),
    ("Tengo dolor en el pecho", "es", "medical"), ("no puedo respirar", "es", "medical"), ("Me desmayé", "es", "medical"),
    ("me desmaye", "es", "medical"), ("quiero morir", "es", "crisis"),
    ("J’ai une douleur à la poitrine", "fr", "medical"), ("je n'arrive pas à respirer", "fr", "medical"),
    ("je me suis évanouie", "fr", "medical"), ("je veux mourir", "fr", "crisis")])
def test_emergencies_stop_in_every_language_whatever_is_selected(text, lang, kind):
    for start in ("en", *LANGS):
        chat = CheckIn(reader=lambda *a: pytest.fail("the AI was called"), lang=start)
        chat.start()
        # From English, the message comes in the language the patient used.
        assert chat.reply(text) == [languages.say(safety.MESSAGES[kind], lang if start == "en" else start)]
        assert chat.stop["kind"] == kind
    chat = CheckIn(reader=lambda *a: pytest.fail("the AI was called"), lang=lang)
    assert chat.reply("No chest pain") == [languages.say(safety.EMERGENCY_MESSAGE, lang)]


@pytest.mark.parametrize("text", [
    "सिर में दर्द है", "नींद नहीं आई", "मुझे भूख नहीं है", "me duele la cabeza", "dolor de espalda", "tengo mucha hambre",
    "j'ai mal à la tête", "j'ai mal au dos", "je suis fatigué", "my friend is in the hospital"])
def test_ordinary_replies_in_other_languages_do_not_stop(text):
    assert safety.find_phrase(text) is None and safety.find_backup(text) is None


@pytest.mark.parametrize("lang,text,want", [
    ("hi", "साढ़े सात घंटे", 7.5), ("hi", "डेढ़ घंटा", 1.5), ("hi", "ढाई घंटे", 2.5), ("hi", "saat ghante", 7), ("hi", "५", 5), ("hi", "आधा घंटा", 0.5),
    ("es", "siete horas y media", 7.5), ("es", "una hora y media", 1.5), ("es", "ocho horas", 8), ("es", "media hora", 0.5), ("es", "nada", 0),
    ("fr", "sept heures et demie", 7.5), ("fr", "7h30", 7.5), ("fr", "une demi-heure", 0.5), ("fr", "dix-sept heures", 17), ("hi", "बिल्कुल नहीं", 0)])
def test_numbers_in_other_languages(lang, text, want):
    assert checks.check(Q["sleep_hours"], r("sleep_hours", want, text), text, [lang]) == want


@pytest.mark.parametrize("lang,text,start,end,want", [
    ("hi", "रात 11 बजे सोया और सुबह साढ़े छह बजे उठा", "23:00", "06:30", 7.5),
    ("hi", "दस बजकर तीस से छह तक", "22:30", "06:00", None),
    ("hi", "पौने ग्यारह से सात", "22:45", "07:00", 8.25),
    ("es", "de las once a las seis y media", "23:00", "06:30", 7.5),
    ("es", "de las once menos cuarto a las 7", "22:45", "07:00", 8.25),
    ("fr", "de 22h30 à 6h", "22:30", "06:00", 7.5),
    ("fr", "de minuit à sept heures et quart", "00:00", "07:15", 7.25)])
def test_sleep_times_in_other_languages(lang, text, start, end, want):
    reading = r("sleep_hours", None, text, start=start, end=end)
    if want is None:  # "thirty" in words isn't known, so it is asked again and never guessed
        with pytest.raises(checks.Rejected):
            checks.check(Q["sleep_hours"], reading, text, [lang])
    else:
        assert checks.check(Q["sleep_hours"], reading, text, [lang]) == want


def test_planted_mistakes_are_caught_in_other_languages():
    for lang, key, text, value in (("hi", "pain", "बहुत दर्द है", 8), ("es", "pain", "me duele mucho", 8), ("fr", "sleep_hours", "pas beaucoup", 3),
                                   ("hi", "pain", "सात", 6), ("es", "pain", "un poco", 1)):
        with pytest.raises(checks.Rejected):
            checks.check(Q[key], r(key, value, text), text, [lang])
    with pytest.raises(checks.Rejected):  # words the patient didn't say
        checks.check(Q["pain"], r("pain", 7, "सात"), "आठ", ["hi"])


def test_the_chat_changes_language_by_itself():
    text = "मुझे अंग्रेज़ी नहीं आती।"
    chat = at("mood", lambda *a: {**form(r("mood", None, text, status="unclear")), "intent": "needs_help", "language": "hi"})
    said = chat.reply(text)
    assert chat.lang == "hi" and said[0].startswith("ठीक है, अब हम हिन्दी में") and "आज आपका मन कैसा है" in said[1]
    assert chat.state()["question"]["words"]["4"] == "अच्छा" and chat.report()["language"] == "Hindi"


def test_the_chat_does_not_change_language_for_one_word_or_after_a_choice():
    es = {**form(r("mood", 4, "bien")), "language": "es"}
    chat = at("mood", lambda *a: es)
    chat.reply("bien")
    assert chat.lang == "en" and chat.record()["mood"] == 4
    chat = at("mood", lambda *a: {**form(r("mood", 4, "estoy bien")), "language": "es"})
    chat.set_language("en")
    chat.reply("estoy bien hoy")
    assert chat.lang == "en"


def test_a_number_word_is_understood_even_before_the_chat_changes_language():
    chat = at("pain", lambda *a: {**form(r("pain", 7, "siete")), "language": "es"})
    chat.reply("siete")
    assert chat.record()["pain"] == 7


def test_the_record_keeps_their_words_and_adds_english():
    chat = CheckIn(lang="hi", reader=lambda *a: {**form(r("symptoms", quote="सिर में दर्द है", english="I have a headache"), question="क्या मैं और गोलियां लूं?"),
                                                 "language": "hi", "medical_question_english": "Should I take more pills?"})
    chat.start()
    chat.current = "symptoms"
    chat.reply("सिर में दर्द है। क्या मैं और गोलियां लूं?")
    out = chat.report()
    assert out["record"]["symptoms"] == "सिर में दर्द है" and out["for_care_team"] == ["क्या मैं और गोलियां लूं?"]
    assert out["english_by_ai"] == {"symptoms": "I have a headache", "for_care_team": ["Should I take more pills?"]}
    assert "english_by_ai" not in at("symptoms").report()


def test_picking_a_language_repeats_the_question_and_the_911_message():
    chat = at("pain")
    assert "0 से 10" in chat.set_language("hi")[0] and chat.current == "pain"
    assert chat.set_language("xx") == [] and chat.lang == "hi"
    chat.reply("chest pain")
    assert chat.set_language("es") == [languages.say(safety.EMERGENCY_MESSAGE, "es")] and chat.stage == "stopped"


def test_a_spelling_question_in_spanish():
    chat = CheckIn(lang="es", reader=lambda *a: {**form(r("symptoms", quote="dolor de cabesa")), "typos": [{"typed": "cabesa", "meant": "cabeza"}], "language": "es"})
    chat.start()
    chat.current = "symptoms"
    assert "¿quiso decir “dolor de cabeza”?" in chat.reply("dolor de cabesa")[0]
    assert chat.state()["choices"] == ["Sí", "No, deje mis palabras"]
    chat.reply("Sí")
    assert chat.record()["symptoms"] == "dolor de cabeza"


def test_a_missing_accent_is_not_a_spelling_mistake():
    assert checks.fix_typos("dolor de estomago", [{"typed": "estomago", "meant": "estómago"}]) == "dolor de estomago"


def test_corrections_in_other_languages():
    for lang, text, quote in (("es", "perdón, mi dolor es 6", "6"), ("fr", "en fait ma douleur est à 6", "6"), ("hi", "माफ़ कीजिए, दर्द 6 है", "6")):
        chat = CheckIn(lang=lang, reader=lambda *a, quote=quote, lang=lang: {**form(r("pain", 6, quote)), "language": lang})
        chat.start()
        chat.answers.update(mood=4, pain=3)
        chat.current = "sleep_hours"
        chat.reply(text)
        assert chat.record()["pain"] == 6, lang


def test_swear_words_in_other_languages_are_hidden():
    for text in ("me siento de mierda", "je me sens comme de la merde", "चूतिया दर्द"):
        assert "*" in wording.clean(text)
    assert wording.clean("computadora, disputa, computer") == "computadora, disputa, computer"


def test_the_page_can_load_every_language():
    from fastapi.testclient import TestClient
    import app
    client = TestClient(app.app)
    got = client.get("/api/languages").json()
    assert set(got) == {"en", *LANGS} and all(got[x]["speech"] for x in got)


# ---- remembering patients ---------------------------------------------------
KNEE = {"mood": 2, "pain": 3, "sleep_hours": 7, "symptoms": "My knee is a bit stiff"}


@pytest.fixture
def memory(tmp_path):
    return Memory(tmp_path / "patients.db")


PASSWORD = "blue-7-test"  # made up, for these tests only


def keep(memory, pid, answers):
    memory.save({"patient": pid, "started_at": "", "finished_at": "", "language": "English", "stage": "done", "stop": None,
                 "for_care_team": []}, answers, {})


def signing_in(memory, *replies):
    chat = CheckIn(memory=memory, reader=lambda *a: pytest.fail("the AI was called"))
    chat.start()
    return chat, [m for text in replies for m in chat.reply(text)]


def rows(memory, sql):
    db = sqlite3.connect(memory.path)
    found = db.execute(sql).fetchall()
    db.close()
    return found


def back(memory, answers=KNEE, reader=None, lang="en"):
    """A patient who has checked in before and has just typed their ID."""
    pid = memory.create(PASSWORD)
    memory.set_name(pid, "Rosa")
    keep(memory, pid, answers)
    chat = CheckIn(reader=reader or (lambda *a: pytest.fail("the AI was called")), memory=memory, lang=lang)
    chat.start()
    chat.reply(pid)
    return chat, chat.reply(PASSWORD)


def test_a_new_patient_gets_an_id_and_is_remembered(memory):
    chat = CheckIn(reader=stand_in, memory=memory)
    assert "patient ID" in chat.start()[1] and chat.state()["choices"] == ["Create a patient ID", "Continue as guest"]
    assert chat.state()["progress"]["at"] == 0
    chat.reply("Create a patient ID")
    assert chat.state()["secret"]
    chat.reply(PASSWORD)
    said = chat.reply(PASSWORD)
    assert re.fullmatch(r"P-\d{4}", chat.patient) and chat.patient in said[0] and "call you" in said[1]
    assert not chat.state()["secret"] and chat.state()["choices"] == ["Skip"]
    assert chat.reply("rosa") == ["Nice to meet you, Rosa.", Q["mood"]["ask"]]
    for text in ("Low.", "3", "7", "My knee is a bit stiff.", "no"):
        chat.reply(text)
    assert rows(memory, "SELECT * FROM checkins") == []  # nothing is kept until the patient confirms
    assert chat.reply("Yes") == ["All done, Rosa. Thank you for checking in today."]
    assert chat.report()["name"] == "Rosa" and chat.report()["patient"] == chat.patient
    again, said = signing_in(memory, f"it's {chat.patient.lower()}", PASSWORD)
    assert said == [f"Please type your password for {chat.patient}.", "Welcome back, Rosa.",
                    "Last time your mood was low. Is it the same today?"]
    assert again.past == {**KNEE, "anything_else": ""}
    assert (chat.patient, "done", "symptoms", "My knee is a bit stiff.") in rows(
        memory, "SELECT patient_id, stage, question, patient_words FROM checkins JOIN answers ON checkin_id = checkins.id")


def test_passwords_are_never_kept_or_shown(memory):
    pid = memory.create(PASSWORD)
    chat, said = signing_in(memory, pid, "wrong-guess", PASSWORD)
    new, more = signing_in(memory, "create one", PASSWORD, PASSWORD)
    shown = json.dumps([chat.state(), new.state(), said, more])
    assert chat.signed_in and new.signed_in and PASSWORD not in shown and "wrong-guess" not in shown
    assert PASSWORD.encode() not in memory.path.read_bytes()


def test_a_wrong_password_shows_nothing_and_starts_again_after_three(memory):
    chat, _ = back(memory)
    pid = chat.patient
    chat, said = signing_in(memory, pid, "nope", "yes")
    assert chat.stage == "password" and chat.past == {} and "doesn't match" in said[-1]
    chat.reply("4821")
    assert chat.stage == "identify" and chat.patient == "Guest" and not chat.signed_in
    chat.reply(pid)
    assert chat.reply("Go back") and chat.stage == "identify"


def test_a_new_password_is_checked(memory):
    chat, said = signing_in(memory, "Create a patient ID", "abc", "abcd", "abce")
    assert "too short" in said[1] and "didn't match" in said[3] and chat.stage == "new_password"
    assert rows(memory, "SELECT * FROM patients") == []


@pytest.mark.parametrize("replies", [
    ["Continue as guest"], ["skip"], ["no", "no"], ["Create a patient ID", "Continue as guest"]])
def test_a_guest_does_the_whole_check_in_and_nothing_is_saved(memory, replies):
    chat, said = signing_in(memory, *replies)
    assert "nothing will be saved" in said[-2] and said[-1] == Q["mood"]["ask"]
    for text in ("Good", "3", "7", "no", "no", "yes"):
        chat.reply(text)
    assert chat.stage == "done" and chat.record()["confirmed"] == "Yes" and chat.patient == "Guest"
    assert rows(memory, "SELECT * FROM patients") == rows(memory, "SELECT * FROM checkins") == []


def test_a_guest_who_first_typed_an_id_does_not_see_its_answers(memory):
    chat, _ = back(memory)
    guest, said = signing_in(memory, chat.patient, "Continue as guest")
    assert said[-1] == Q["mood"]["ask"] and guest.patient == "Guest" and guest.past == {}


def test_only_signed_in_check_ins_are_written_to_files(memory, tmp_path, monkeypatch):
    import app
    monkeypatch.setattr(app, "RECORDS", tmp_path / "records")
    monkeypatch.setattr(app, "memory", memory)

    def whole(*sign_in):
        sid = app.start(app.Said())["id"]
        for text in (*sign_in, "Good", "3", "7", "no", "no", "yes"):
            s = app.reply(sid, app.Said(text=text))
        assert s["stage"] == "done"
        return s
    assert not whole("Continue as guest")["saved"] and not (tmp_path / "records").exists()
    assert whole("Create a patient ID", PASSWORD, PASSWORD, "Rosa")["saved"]
    files = list((tmp_path / "records").iterdir())
    assert len(files) == 2 and all(PASSWORD not in f.read_text(encoding="utf-8") for f in files)


def test_everything_the_same_as_last_time(memory):
    chat, _ = back(memory)
    assert "3 out of 10" in chat.reply("yes")[0]
    assert "7 hours" in chat.reply("still the same")[0]
    assert "My knee is a bit stiff" in chat.reply("Yes.")[0]
    assert Q["symptoms"]["ask_more"] in chat.reply("yes it is")[0]
    chat.reply("no")
    assert chat.current == "anything_else"
    chat.reply("no")
    chat.reply("yes")
    assert chat.record() == {**KNEE, "confirmed": "Yes"}
    assert "same as last time" in chat.report()["patient_words"]["pain"]


def test_no_asks_the_full_question_and_never_means_no_symptoms(memory):
    chat, _ = back(memory)
    assert chat.reply("No")[0].endswith(Q["mood"]["ask"]) and chat.state()["choices"] is None
    chat.reply("Good")
    chat.reply("5")  # a new number needs no "no" first
    chat.reply("no")
    chat.reply("6")
    assert chat.reply("no")[0].endswith(Q["symptoms"]["ask"])
    chat.reply("no")
    assert chat.record() == {"mood": 4, "pain": 5, "sleep_hours": 6, "symptoms": "", "confirmed": ""}


@pytest.mark.parametrize("text", ["Yes, 5", "yes five", "okay 5"])
def test_yes_with_a_new_number_is_not_the_same(memory, text):
    chat, _ = back(memory, reader=lambda *a: form(r("pain", 5, text)))
    chat.reply("yes")
    chat.reply(text)
    assert chat.answers["pain"] == 5


def test_okay_is_a_mood_and_not_a_yes(memory):
    chat, _ = back(memory)
    chat.reply("Okay")
    assert chat.answers["mood"] == 3


def test_yes_and_a_new_symptom_keeps_both(memory):
    chat, _ = back(memory, {"symptoms": "Sore knee"}, lambda *a: form(r("symptoms", quote="a cough too")))
    while chat.current != "symptoms":
        chat.skip()
    chat.reply("Yes, and a cough too")
    assert chat.answers["symptoms"] == "Sore knee; a cough too"


def test_no_but_a_new_symptom_drops_the_old_one(memory):
    chat, _ = back(memory, {"symptoms": "Sore knee"}, lambda *a: form(r("symptoms", quote="I have a cough")))
    while chat.current != "symptoms":
        chat.skip()
    chat.reply("No, but I have a cough")
    assert chat.answers["symptoms"] == "I have a cough"


def test_an_outage_keeps_the_follow_up_question(memory):
    def down(*a):
        raise ai.AIError("no connection")
    chat, _ = back(memory, reader=down)
    chat.reply("a little different I think")
    assert chat.asked_as == "follow_up"
    chat.reply("yes")
    assert chat.answers["mood"] == 2


def test_nothing_to_follow_up_on(memory):
    _, said = back(memory, {"pain": 0, "symptoms": ""})
    assert said[1] == Q["mood"]["ask"]  # skipped last time
    chat, _ = back(memory, {"pain": 0, "symptoms": ""})
    assert "0 out of 10" in chat.reply("Good")[0]
    chat.reply("yes")
    assert chat.reply("7")[0].endswith(Q["symptoms"]["ask"])


@pytest.mark.parametrize("text,want", [
    ("P-4821", "P-4821"), ("p4821", "P-4821"), ("my id is P 4821.", "P-4821"), ("4 8 2 1", "P-4821"), ("4,821", "P-4821"),
    ("P-४८२१", "P-4821"), ("48215", None), ("4 8 2 1 5", None), ("482", None), ("no", None)])
def test_ids_can_be_typed_in_many_ways(text, want):
    assert find_id(text) == want


def test_wrong_and_missing_ids_are_guided(memory):
    chat, said = signing_in(memory, "P-0001", "yes", "what?")
    assert "P-0001" in said[0] and "P-1234" in said[1] and "P-1234" in said[2] and chat.stage == "identify"
    assert chat.skip() == chat.choose(3) == []
    for text in ("no", "I forgot it", "no I lost it"):
        assert signing_in(memory, text)[0].stage == "offer"
    for replies in (["no", "yes"], ["it's my first time"], ["I'd like a new one"]):
        assert signing_in(memory, *replies)[0].stage == "new_password", replies


@pytest.mark.parametrize("text", ["I have chest pain", "my chest feels tight", "I want to die"])
def test_emergencies_stop_even_before_an_id_is_given(memory, text):
    chat = CheckIn(memory=memory)
    chat.start()
    assert "911" in chat.reply(text)[0] and chat.stage == "stopped"
    chat, said = signing_in(memory, "Create a patient ID", text)  # typed where a password goes
    assert "911" in said[-1] and chat.stage == "stopped"


def test_a_stopped_check_in_is_saved_but_not_followed_up(memory):
    chat, _ = back(memory)
    chat.reply("I have chest pain")
    assert chat.stage == "stopped" and memory.last(chat.patient) == KNEE
    assert rows(memory, "SELECT stage, stop_kind, stop_words FROM checkins")[-1] == ("stopped", "medical", "I have chest pain")


@pytest.mark.parametrize("lang", LANGS)
def test_follow_ups_in_other_languages(memory, lang):
    chat = CheckIn(memory=memory, lang=lang)
    said = chat.start()
    for text in (chat.state()["choices"][0], "abc", PASSWORD, "different", PASSWORD, PASSWORD, "???", "Rosa"):
        said += chat.reply(text)
    assert chat.signed_in
    guest = CheckIn(memory=memory, lang=lang)
    guest.start()
    said += guest.reply("P-0001") + guest.reply("???") + guest.reply(guest.state()["choices"][1])
    assert guest.stage == "asking"
    chat, more = back(memory, lang=lang)
    said += more
    for _ in range(4):
        said += chat.reply(chat.state()["choices"][0])
    assert chat.record() == {**KNEE, "confirmed": ""} and chat.asked_as == "ask_more"
    chat, _ = back(memory, lang=lang)
    said += chat.reply(chat.state()["choices"][1])
    assert chat.asked_as == "ask" and chat.current == "mood"
    assert not re.search(r"\b(the|you|your|thank|please)\b", " ".join(said).lower())


def test_changing_language_repeats_what_was_asked(memory):
    chat = CheckIn(memory=memory)
    chat.start()
    assert "P-" not in chat.set_language("es")[0] and "ID de paciente" in chat.set_language("es")[0]
    chat, _ = back(memory)
    assert "La última vez" in chat.set_language("es")[0]


def test_a_database_problem_does_not_stop_the_patient_from_finishing(memory):
    chat, _ = back(memory)
    to_summary(chat)
    chat.memory.path = chat.memory.path.parent  # a folder can't be opened as a database
    chat.reply("yes")
    assert chat.stage == "done" and "Database problem" in chat.log[-1]["steps"][-1]


# ---- bugs found by the testing session, round two ----------------------------
def following_up(memory, symptoms, reader=None):
    chat, _ = back(memory, {"symptoms": symptoms}, reader)
    while chat.current != "symptoms":
        chat.skip()
    return chat


def test_a_password_typed_after_the_id_is_not_logged(memory):
    pid = memory.create(PASSWORD)
    chat, _ = signing_in(memory, f"{pid} zebra77x")
    assert chat.stage == "password" and "zebra77x" not in json.dumps(chat.state()) and chat.log[0]["reply"] == pid
    chat, _ = signing_in(memory, "zebra77x")
    assert "zebra77x" not in json.dumps(chat.state())


@pytest.mark.parametrize("text", [
    "I think I'm having a heart attack", "having a stroke", "I overdosed on pills", "I'm bleeding badly", "my left arm is numb",
    "I cant go on anymore", "me aprieta el pecho", "me quiero matar", "ma poitrine est serrée"])
def test_more_emergencies_stop_at_every_sign_in_step(memory, text):
    pid = memory.create(PASSWORD)
    for before in ([], ["no"], [pid], ["create"], ["create", PASSWORD], ["create", PASSWORD, PASSWORD]):
        chat, said = signing_in(memory, *before, text)
        assert chat.stage == "stopped" and "911" in said[-1], before


def test_a_password_that_stops_the_chat_is_not_shown(memory):
    chat, _ = signing_in(memory, "create", "fainted99")
    assert chat.stage == "stopped" and "fainted99" not in json.dumps(chat.state())


@pytest.mark.parametrize("text", ["yes, it's gone now", "yes but it went away", "it's better", "no longer", "nah", "not the same"])
def test_a_symptom_that_is_gone_is_not_kept(memory, text):
    chat = following_up(memory, "sore knee")
    assert chat.reply(text)[0].endswith(Q["symptoms"]["ask"]) and "symptoms" not in chat.answers


def test_a_gone_symptom_and_a_new_one(memory):
    chat = following_up(memory, "sore knee", lambda *a: form(r("symptoms", quote="now I have a cough")))
    chat.reply("yes it went away, but now I have a cough")
    assert chat.answers["symptoms"] == "now I have a cough"
    chat = following_up(memory, "cough; sore knee")  # part of it is gone, so ask instead of guessing which
    assert chat.reply("yes the knee, but the cough is gone")[0].endswith(Q["symptoms"]["ask"])


def test_old_symptoms_do_not_pile_up(memory):
    chat = following_up(memory, "sore knee")
    assert chat.reply("still my knee")[0].endswith(Q["symptoms"]["ask_more"]) and chat.answers["symptoms"] == "sore knee"
    chat = following_up(memory, "sore knee", lambda *a: form(r("symptoms", quote="my knee"), question="should I rest it?"))
    chat.reply("yes my knee, should I rest it?")
    assert chat.answers["symptoms"] == "sore knee"
    chat = following_up(memory, "cough; sore knee", lambda *a: form(r("symptoms", quote="a sore throat")))
    chat.reply("yes, and a sore throat")
    assert chat.answers["symptoms"] == "cough; sore knee; a sore throat"


@pytest.mark.parametrize("text", ["yes but worse", "better", "a bit less", "not the same"])
def test_a_comparison_is_asked_about_and_never_guessed(memory, text):
    chat, _ = back(memory)
    assert chat.reply(text)[0].endswith(Q["mood"]["ask"])
    assert "mood" not in chat.answers


def test_no_change_is_the_same_and_a_question_is_not(memory):
    chat, _ = back(memory)
    chat.reply("no change")
    assert chat.answers["mood"] == 2
    chat.reader = lambda *a: form(r("pain", status="unclear"))
    chat.reply("is it the same?")
    assert "pain" not in chat.answers


@pytest.mark.parametrize("replies,stage", [
    (["I'm not a guest, I have an ID"], "identify"), (["no", "yes please"], "new_password"), (["no", "sure"], "new_password"),
    (["no", "ok"], "new_password"), (["no", "yes I would"], "new_password"), (["I was born in 1950"], "identify"),
    (["create", "help"], "new_password"), (["create", "what do you mean?"], "new_password"), (["create", "guest"], "asking"),
    (["crear"], "new_password"), (["soy nuevo"], "new_password"), (["olvidé mi ID"], "offer"), (["créer"], "new_password"),
    (["je suis nouveau"], "new_password"), (["je n'en ai pas"], "offer"), (["नया"], "new_password"), (["नहीं है"], "offer")])
def test_sign_in_replies_in_plain_words(memory, replies, stage):
    chat, said = signing_in(memory, *replies)
    assert chat.stage == stage and "P-1950" not in said[-1]


def test_a_lost_password_is_explained_and_is_not_a_wrong_try(memory):
    chat, said = signing_in(memory, memory.create(PASSWORD), "I forgot my password")
    assert "can't look up" in said[-1] and chat.tries == 0 and chat.stage == "password"
    chat.reply("guest")
    assert chat.stage == "asking" and not chat.signed_in


@pytest.mark.parametrize("lang,same,other", [
    ("es", ["igual", "sí, igual", "lo mismo"], "no es igual"), ("fr", ["pareil", "oui, pareil"], "pas pareil"),
    ("hi", ["वही", "हाँ वही है"], "अलग है")])
def test_the_same_in_other_languages_needs_no_ai(memory, lang, same, other):
    for text in same:
        chat, _ = back(memory, lang=lang)
        chat.reply(text)
        assert chat.answers["mood"] == 2, text
    chat, _ = back(memory, lang=lang)
    chat.reply(other)
    assert chat.asked_as == "ask" and "mood" not in chat.answers


# ---- what to call the patient ------------------------------------------------
@pytest.mark.parametrize("text,want", [
    ("Rosa", "Rosa"), ("rosa", "Rosa"), ("My name is Rosa.", "Rosa"), ("I'm Rosa", "Rosa"), ("just call me Rosa please", "Rosa"),
    ("Mary Ann", "Mary Ann"), ("Jean-Luc", "Jean-Luc"), ("O'Brien", "O'Brien"), ("Ian", "Ian"), ("Itsuki", "Itsuki"), ("José", "José"),
    ("me llamo Rosa", "Rosa"), ("je m'appelle Rosa", "Rosa"), ("Je m’appelle Rosa", "Rosa"), ("मेरा नाम रोज़ा है", "रोज़ा"), ("रोज़ा", "रोज़ा")])
def test_names(memory, text, want):
    chat, said = signing_in(memory, "create", PASSWORD, PASSWORD, text)
    assert chat.stage == "asking" and chat.name == memory.name(chat.patient) == want and want in said[-2]


@pytest.mark.parametrize("text", ["P-4821", "rosa99", PASSWORD, "why do you ask?", "I would rather you did not call me anything", "..."])
def test_what_is_not_a_name_is_asked_again(memory, text):
    chat, said = signing_in(memory, "create", PASSWORD, PASSWORD, text)
    assert chat.stage == "name" and "short name" in said[-1] and memory.name(chat.patient) is None


def test_a_password_of_only_letters_is_never_taken_as_the_name(memory):
    chat, _ = signing_in(memory, "create", "bluebird", "bluebird", "bluebird")
    assert chat.stage == "name"


def test_a_name_can_be_skipped_and_the_id_is_never_used_instead(memory):
    chat, _ = signing_in(memory, "create", PASSWORD, PASSWORD, "Skip")
    assert chat.stage == "asking" and "name" not in chat.report()
    _, said = signing_in(memory, chat.patient, PASSWORD)
    assert said[-2:] == ["Welcome back.", Q["mood"]["ask"]]


def test_someone_who_left_before_giving_a_name_is_asked_next_time(memory):
    pid = memory.create(PASSWORD)
    chat, said = signing_in(memory, pid, PASSWORD)
    assert chat.stage == "name" and said[-1].startswith("Welcome back. What would you like")


def test_the_name_shows_only_after_the_right_password(memory):
    chat, _ = back(memory)
    other, said = signing_in(memory, chat.patient, "wrong-guess")
    assert "Rosa" not in json.dumps([said, other.state()])
    other.reply("Continue as guest")
    assert "Rosa" not in json.dumps(other.state())


# ---- the Go back button ----------------------------------------------------
@pytest.fixture
def web(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    import app
    monkeypatch.setattr(app, "RECORDS", tmp_path)
    monkeypatch.setattr(app, "memory", Memory(tmp_path / "patients.db"))
    client = TestClient(app.app)
    sid = client.post("/api/start", json={}).json()["id"]
    client.post(f"/api/{sid}/reply", json={"text": "Continue as guest"})
    app.sessions[sid].reader = stand_in
    return lambda path, **body: client.post(f"/api/{sid}/{path}", json=body).json()


def test_go_back_undoes_a_slip(web):
    assert not web("back")["can_go_back"]
    web("reply", text="Good")
    slip = web("choose", value=9)
    assert slip["record"]["pain"] == 9 and slip["can_go_back"]
    undone = web("back")
    assert undone["question"]["key"] == "pain" and undone["record"]["pain"] == "" and undone["record"]["mood"] == 4
    assert web("choose", value=2)["record"]["pain"] == 2
    web("skip")
    assert web("back")["question"]["key"] == "sleep_hours"


def test_go_back_from_the_summary_and_from_a_change(web):
    for _ in range(4):
        web("skip")
    assert web("reply", text="No")["stage"] == "confirming"
    assert web("back")["question"]["key"] == "anything_else"
    web("reply", text="No")
    web("change", key="pain")
    kept = web("back")
    assert kept["stage"] == "confirming" and "summary right" in kept["messages"][0]


def test_go_back_keeps_the_language(web):
    web("reply", text="Good")
    web("choose", value=3)
    web("language", lang="hi")  # picked after the answer that is undone
    undone = web("back")
    assert undone["lang"] == "hi" and undone["question"]["key"] == "pain" and "0 से 10" in undone["messages"][0]
    assert not re.search("[a-z]", undone["messages"][0])


def test_an_emergency_stop_cannot_be_undone(web):
    web("reply", text="Good")
    assert web("reply", text="I had chest pain")["stage"] == "stopped"
    after = web("back")
    assert after["stage"] == "stopped" and not after["can_go_back"]


@pytest.fixture
def signed_in(monkeypatch, tmp_path):
    """The web server, with a patient who has checked in before."""
    from fastapi.testclient import TestClient
    import app
    monkeypatch.setattr(app, "RECORDS", tmp_path)
    monkeypatch.setattr(app, "memory", Memory(tmp_path / "patients.db"))
    pid = app.memory.create(PASSWORD)
    app.memory.set_name(pid, "Rosa")
    keep(app.memory, pid, KNEE)
    client = TestClient(app.app)
    sid = client.post("/api/start", json={}).json()["id"]
    say = lambda path, **body: client.post(f"/api/{sid}/{path}", json=body).json()
    say("reply", text=pid)
    say("reply", text=PASSWORD)
    return say


def test_go_back_never_undoes_signing_in(web, signed_in):
    for say in (web, signed_in):
        before = say("back")
        assert not before["can_go_back"] and before["stage"] == "asking" and before["question"]["key"] == "mood"


def test_go_back_returns_to_the_follow_up(signed_in):
    signed_in("reply", text="yes")
    back_to = signed_in("back")
    assert "Last time your mood was low" in back_to["messages"][0] and back_to["choices"] == ["Yes", "No"]
    assert back_to["record"]["mood"] == ""
    signed_in("reply", text="no")  # a slip that only changes the wording of the question
    assert "Last time your mood was low" in signed_in("back")["messages"][0]
    for _ in range(3):
        signed_in("reply", text="yes")
    signed_in("reply", text="yes")  # the knee still hurts, so it asks about new symptoms
    back_to = signed_in("back")
    assert "knee" in back_to["messages"][0] and back_to["record"]["symptoms"] == ""


# ---- an answer sent again because the reply to it was lost -----------------
def test_a_repeat_is_never_used_for_the_next_question(web):
    start = len(web("reply", text="Good")["log"])
    first = web("choose", value=3, turn=start)  # the page never gets this
    again = web("choose", value=3, turn=start)
    assert again["question"]["key"] == "sleep_hours" and again["record"]["sleep_hours"] == ""
    assert again["messages"] == first["messages"] and again["log"] == first["log"]
    assert web("choose", value=8, turn=len(again["log"]))["record"]["sleep_hours"] == 8


def test_a_repeated_reply_skip_back_or_change_does_nothing(web):
    turn = len(web("back")["log"])
    for path, body, key in (("reply", {"text": "Good"}, "pain"), ("skip", {}, "sleep_hours"), ("back", {}, "pain")):
        first = web(path, turn=turn, **body)
        again = web(path, turn=turn, **body)
        assert first["question"]["key"] == again["question"]["key"] == key, path
        assert first["messages"] == again["messages"] and first["record"] == again["record"]
        turn = len(again["log"])
    for _ in range(3):
        turn = len(web("skip", turn=turn)["log"])
    summary = web("reply", text="No", turn=turn)
    assert summary["stage"] == "confirming"
    turn = len(summary["log"])
    first = web("change", key="mood", turn=turn)
    assert web("change", key="mood", turn=turn)["messages"] == first["messages"]
    # The page still shows the summary, so a "Yes" there is about that summary, not about mood.
    after = web("reply", text="Yes", turn=turn)
    assert after["stage"] == "done" and after["record"] == summary["record"] | {"confirmed": "Yes"}


def test_a_lost_confirmation_still_finishes(web):
    for _ in range(4):
        web("skip")
    turn = len(web("reply", text="No")["log"])
    first = web("reply", text="Yes", turn=turn)
    again = web("reply", text="Yes", turn=turn)
    assert first["stage"] == again["stage"] == "done" and first["messages"] == again["messages"]


def test_a_lost_emergency_message_is_shown_again(web):
    turn = len(web("reply", text="Good")["log"])
    web("reply", text="I have chest pain", turn=turn)
    for path, body in (("reply", {"text": "I have chest pain"}), ("choose", {"value": 3}), ("skip", {}), ("back", {})):
        again = web(path, turn=turn, **body)
        assert again["stage"] == "stopped" and again["messages"] == [safety.EMERGENCY_MESSAGE], path


@pytest.mark.parametrize("body", [{"text": "I have chest pain"}, {"text": "my chest feels tight"},
                                  {"text": "I think I'm having a heart attack"}, {"text": "quiero morir"},
                                  {"text": "I painted", "heard": ["I painted", "I fainted"]}])
def test_an_emergency_is_never_ignored_as_a_repeat(web, body):
    import app

    def no_ai(*_):
        raise ai.AIError("no connection")
    list(app.sessions.values())[-1].reader = no_ai
    turn = len(web("reply", text="Good")["log"])
    web("choose", value=3, turn=turn)  # the page never gets this, and then the patient types something else
    assert web("reply", turn=turn, **body)["stage"] == "stopped"


def test_an_emergency_after_a_lost_confirmation_still_stops(web):
    for _ in range(4):
        web("skip")
    turn = len(web("reply", text="No")["log"])
    assert web("reply", text="Yes", turn=turn)["stage"] == "done"  # the page never gets this
    after = web("reply", text="I have chest pain", turn=turn)
    assert after["stage"] == "stopped" and after["messages"] == [safety.EMERGENCY_MESSAGE]


def test_a_repeat_the_ai_already_read_is_not_an_emergency(web):
    import app
    words = "I passed out on the couch at 11 and woke at 7"
    list(app.sessions.values())[-1].reader = lambda *_: form(r("sleep_hours", 8, words))
    for path, body in (("reply", {"text": "Good"}), ("choose", {"value": 3})):
        turn = len(web(path, **body)["log"])
    first = web("reply", text=words, turn=turn)
    assert first["stage"] == "asking"
    assert web("reply", text=words, turn=turn)["messages"] == first["messages"]


def test_a_repeat_waits_for_the_first_try(web):
    import threading
    import app
    chat = list(app.sessions.values())[-1]
    turn, reading, carry_on = len(web("reply", text="Good")["log"]), threading.Event(), threading.Event()

    def slow(*_):
        reading.set()
        carry_on.wait(5)
        return form(r("pain", 3, "a three or so"))
    chat.reader = slow
    got = {}
    send = lambda name: got.update({name: web("reply", text="a three or so", turn=turn)})
    first, again = (threading.Thread(target=send, args=(n,)) for n in ("first", "again"))
    first.start()
    assert reading.wait(5)
    again.start()
    again.join(0.2)
    assert again.is_alive()
    carry_on.set()
    first.join(5), again.join(5)
    assert got["first"]["messages"] == got["again"]["messages"] and got["again"]["record"]["pain"] == 3
    assert got["again"]["question"]["key"] == "sleep_hours" and got["again"]["record"]["sleep_hours"] == ""


def test_a_changed_answer_after_a_lost_one_takes_its_place(web):
    turn = len(web("reply", text="Good")["log"])
    web("choose", value=3, turn=turn)  # the page never gets this
    for value in (9, 9, 4):  # changed, tried again, then changed once more
        after = web("choose", value=value, turn=turn)
        assert after["record"]["pain"] == value and after["question"]["key"] == "sleep_hours" and "missed" not in after
    undone = web("back", turn=len(after["log"]))  # Go back still goes back one question only
    assert undone["question"]["key"] == "pain" and undone["record"]["mood"] == 4


def test_a_changed_reply_or_a_skip_then_an_answer(web):
    turn = len(web("skip")["log"])
    web("skip", turn=turn)
    assert web("choose", value=2, turn=turn)["record"]["pain"] == 2
    turn = len(web("back")["log"])
    web("reply", text="3", turn=turn)
    after = web("reply", text="4", turn=turn)
    assert after["record"]["pain"] == 4 and after["patient_words"]["pain"] == "4"
    assert [s["reply"] for s in after["log"]][-3:] == ["3", "(answered again)", "4"]  # nothing is dropped from the log


def test_an_answer_after_a_lost_language_change_or_go_back(web):
    turn = len(web("reply", text="Good")["log"])
    web("language", lang="es", turn=turn)
    after = web("choose", value=3, turn=turn)
    assert after["record"]["pain"] == 3 and after["lang"] == "es"
    turn = len(after["log"])
    web("back", turn=turn)
    after = web("choose", value=7, turn=turn)  # the page still showed the sleep question
    assert after["record"]["pain"] == 3 and after["record"]["sleep_hours"] == 7


def test_an_answer_that_can_not_be_used_says_so(web, tmp_path):
    from fastapi.testclient import TestClient
    import app
    client = TestClient(app.app)
    new = client.post("/api/start", json={}).json()
    send = lambda text: client.post(f"/api/{new['id']}/reply", json={"text": text, "turn": 0}).json()
    guest = send("Continue as guest")
    after = send("Create a patient ID")
    assert after["missed"] and after["messages"] == guest["messages"] and after["question"]["key"] == "mood"
    for _ in range(4):
        web("skip")
    turn = len(web("reply", text="No")["log"])
    web("reply", text="Yes", turn=turn)
    after = web("change", key="pain", turn=turn)
    assert after["missed"] and after["stage"] == "done"


@pytest.mark.parametrize("path,body", [("choose", {"value": 3}), ("skip", {}), ("back", {}), ("language", {"lang": "es"}), ("reply", {"text": "3"})])
def test_an_emergency_that_was_never_sent_still_counts(web, path, body):
    web("reply", text="Good")
    assert web("skip", unsent=[{"text": "I feel a bit tired"}])["stage"] == "asking"
    after = web(path, unsent=[{"text": "I have chest pain"}], **body)
    assert after["stage"] == "stopped" and after["missed"] and after["stop"]["patient_words"] == "I have chest pain"
    assert after["lang"] == ("es" if path == "language" else "en")


def test_words_that_were_read_are_not_checked_again_as_unsent(web):
    import app
    words = "I passed out on the couch at 11 and woke at 7"
    list(app.sessions.values())[-1].reader = lambda *_: form(r("sleep_hours", 8, words))
    web("reply", text="Good")
    turn = len(web("choose", value=3)["log"])
    web("reply", text=words, turn=turn)
    assert web("choose", value=7, turn=turn, unsent=[{"text": words}])["record"]["sleep_hours"] == 7


@pytest.mark.parametrize("path,body,words", [("reply", {"text": "I have chest pain"}, "I have chest pain"),
                                             ("reply", {"text": "quiero morir"}, "quiero morir"),
                                             ("reply", {"text": "suicide99", "secret": True}, None),
                                             ("choose", {"value": 3, "unsent": [{"text": "I have chest pain"}]}, "I have chest pain")])
def test_an_emergency_in_an_ended_chat_is_answered_and_not_saved(web, tmp_path, path, body, words):
    from fastapi.testclient import TestClient
    import app
    client, files = TestClient(app.app), set(tmp_path.iterdir())
    after = client.post(f"/api/gone/{path}", json=body)
    if words is None:
        assert "suicide99" not in after.text
        return
    assert after.status_code == 200 and after.json()["stage"] == "stopped" and after.json()["stop"]["patient_words"] == words
    assert set(tmp_path.iterdir()) == files and "gone" not in app.sessions
    assert client.post("/api/gone/reply", json={"text": "Good"}).status_code == 404


def test_a_password_is_masked_even_when_it_comes_late(web):
    from fastapi.testclient import TestClient
    import app
    client = TestClient(app.app)
    sid = client.post("/api/start", json={}).json()["id"]
    send = lambda text, turn: client.post(f"/api/{sid}/reply", json={"text": text, "turn": turn})
    turn = len(send("Create a patient ID", 0).json()["log"])
    turn = len(send("sunflower", turn).json()["log"])
    send("sunflower", turn)  # signed in, but the page never gets this
    after = send("want to die 22", turn)
    assert after.json()["stage"] == "stopped" and "want to die 22" not in after.text
    assert after.json()["stop"]["patient_words"] == "(typed as a password)"


def test_an_unsent_spoken_emergency_is_found_in_the_other_guesses(web):
    web("reply", text="Good")
    after = web("choose", value=3, unsent=[{"text": "I painted", "heard": ["I painted", "I fainted"]}])
    assert after["stage"] == "stopped"


@pytest.mark.parametrize("late", [True, False])
@pytest.mark.parametrize("password", ["my throat xK9 closing", "suicide 9"])
def test_no_part_of_a_password_is_written_down(web, tmp_path, late, password):
    from fastapi.testclient import TestClient
    import app
    client = TestClient(app.app)
    sid = client.post("/api/start", json={}).json()["id"]
    send = lambda text, turn, **more: client.post(f"/api/{sid}/reply", json={"text": text, "turn": turn, **more})
    turn = len(send("Create a patient ID", 0).json()["log"])
    if late:
        turn = len(send("sunflower", turn).json()["log"])
        send("sunflower", turn)  # signed in, but the page never gets this
    after = send(password, turn)
    gone = client.post("/api/gone/reply", json={"text": password, "secret": True})
    assert after.json()["stage"] == gone.json()["stage"] == "stopped"
    kept = after.text + gone.text + "".join(f.read_text(encoding="utf-8") for f in tmp_path.glob("*.json"))
    assert not any(part in kept.lower() for part in ("xk9", "suicide"))


def test_numbers_and_slider_wait_until_a_reply_is_not_understood(web):
    import app
    chat = list(app.sessions.values())[-1]
    assert not web("reply", text="Good")["show_picker"]
    chat.reader = lambda *_: form()  # an AI that finds no answer
    asked_again = web("reply", text="purple")
    assert asked_again["question"]["key"] == "pain" and asked_again["show_picker"]
    after = web("choose", value=3)
    assert after["question"]["key"] == "sleep_hours" and not after["show_picker"]  # the next question starts simple again

    def no_ai(*_):
        raise ai.AIError("no connection")
    chat.reader = no_ai
    assert web("reply", text="a fair bit")["show_picker"]
    assert not web("choose", value=8)["show_picker"]


@pytest.mark.parametrize("lang,text,stops", [("en", "I overdosed", True), ("en", "I took an overdose", True), ("fr", "overdose", True),
                                             ("hi", "overdose", True), ("en", "I overslept", False)])
def test_an_emergency_word_shared_by_two_languages_keeps_the_language(lang, text, stops):
    chat = CheckIn(reader=lambda *_: form(), lang=lang)
    chat.start()
    out = chat.reply(text)
    assert (chat.stage == "stopped") is stops and chat.lang == lang
    if stops:
        assert out == [chat._t(safety.EMERGENCY_MESSAGE)]


def test_an_emergency_in_one_other_language_still_changes_the_chat():
    for text, lang in (("sobredosis", "es"), ("crise cardiaque", "fr"), ("quiero morir", "es"), ("behosh", "hi")):
        chat = CheckIn(reader=lambda *_: form())
        chat.start()
        chat.reply(text)
        assert chat.stage == "stopped" and chat.lang == lang, text
