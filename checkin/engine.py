"""The conversation. Every sentence the patient sees is written here, in
questions.json or in safety.py. None of it is written by AI.

For each reply:  1. safety phrases  ->  2. AI reads it  ->  3. code checks it
                 ->  4. store it, or ask again  ->  5. the patient confirms
"""
import json
import re
from datetime import date
from pathlib import Path

from . import ai, safety
from .checks import Rejected, check, was_said

ROOT = Path(__file__).resolve().parent.parent
MAX_ASK_AGAIN = 2  # after this many, leave the answer empty and move on

HELLO = "Hello! This is your daily check-in. I have a few short questions, and it takes about a minute."
CARE_TEAM = "I can't give medical advice, so please ask your care team about that. I've noted your question for them."
PLAIN_YES = {"yes", "yep", "yeah", "yes thats right", "thats right", "correct", "yes its right", "yes it is", "looks right"}


def load_questions():
    return json.loads((ROOT / "questions.json").read_text(encoding="utf-8"))


class CheckIn:
    def __init__(self, questions=None, reader=None):
        self.questions = questions or load_questions()
        self.by_key = {q["key"]: q for q in self.questions}
        self.reader = reader or ai.read
        self.answers = {}      # key -> value, or None if skipped or not readable
        self.current = None    # key of the question we are waiting on
        self.asked_again = 0
        self.stage = "asking"  # asking, confirming, done, stopped
        self.confirmed = False
        self.stop = None       # why the chat stopped
        self.for_care_team = []  # the patient's own questions, word for word
        self.log = []          # how each reply was read, for the "How it works" panel

    # ---- what the chat says -------------------------------------------------
    def start(self):
        return [HELLO, self._next_question()]

    def _next_question(self):
        self.asked_again = 0
        for q in self.questions:
            if q["key"] not in self.answers or (q["type"] == "text" and not self._asked(q["key"])):
                self.current = q["key"]
                self._mark(q["key"])
                return q["ask"]
        self.current, self.stage = None, "confirming"
        return "Here is what I wrote down. Is this summary right?"

    def _asked(self, key):
        return key in getattr(self, "_seen", set())

    def _mark(self, key):
        self._seen = getattr(self, "_seen", set()) | {key}

    def _thanks(self, key):
        if key == "mood" and self.answers.get("mood") in (1, 2):
            return "I'm sorry you're having a hard day. Thank you for telling me."
        if key == "pain" and (self.answers.get("pain") or 0) >= 7:
            return "That sounds hard. Thank you for telling me."
        return "Thank you."

    # ---- one reply ----------------------------------------------------------
    def reply(self, text, heard=()):
        """heard: for a spoken reply, everything the browser thinks was said, best guess first."""
        text = text.strip()[:600]
        if self.stage in ("done", "stopped") or not text:
            return []
        step = {"reply": text, "question": self.current or "summary", "steps": []}
        self.log.append(step)
        note = step["steps"].append

        hit = safety.find_phrase(text)
        if heard:
            note("Spoken reply. The browser turned it into text.")
            # "Fainted" can be misheard as "painted", so the safety rule reads the other guesses too.
            hit = hit or next(filter(None, map(safety.find_phrase, heard)), None)
        if hit:
            note(f"Safety rule: found “{hit[1]}”. Stopped before any AI was used.")
            return self._halt(hit[0], text, "phrase")
        note("Safety rule: no emergency phrase.")

        if self.stage == "confirming" and re.sub(r"[^a-z ]", "", safety.plain(text)).strip() in PLAIN_YES:
            note("A plain yes, so no AI was needed.")
            return self._finish()

        try:
            seen = self.reader(self.questions, text, self.stage, self.current, self.answers)
        except ai.AIError as e:
            note(f"AI problem: {e}. Nothing was saved.")
            return ["Sorry, I had trouble reading that. Please send it again in a moment."]
        step["ai"] = seen

        if seen["emergency"] != "none":
            note("AI: this may be an emergency said in other words. Stopped.")
            return self._halt(seen["emergency"], text, "ai")

        out = []
        if seen["medical_question"]:
            asked = seen["medical_question"]
            self.for_care_team.append(asked if was_said(asked, text) else text)
            note("The patient asked for medical advice. Sent them to their care team.")
            out.append(CARE_TEAM)
        handle = self._confirming if self.stage == "confirming" else self._asking
        return out + handle(text, seen, note)

    def _asking(self, text, seen, note):
        key = self.current
        settled = False
        for r in seen["readings"]:
            field, label = r["field"], self.by_key[r["field"]]["label"]
            mine = field == key
            if not mine and (self.answers.get(field) is not None or r["status"] != "answered"):
                continue
            if mine and settled:
                continue
            ok, value = self._judge(r, text, note)
            if ok:
                self._store(field, value)
                if not mine:
                    note(f"{label} was given early, so it won't be asked twice.")
                settled = settled or mine
        if settled:
            return [self._thanks(key) + " " + self._next_question()]
        self.asked_again += 1
        if self.asked_again > MAX_ASK_AGAIN:
            self.answers.setdefault(key, None)
            note("Still unclear, so it was left empty instead of guessing.")
            return ["That's okay, I'll leave that one empty. " + self._next_question()]
        note("Asked again.")
        return [self.by_key[key]["ask_again"]]

    def _confirming(self, text, seen, note):
        changed = False
        for r in seen["readings"]:
            field = r["field"]
            if r["status"] == "unclear":
                continue
            ok, value = self._judge(r, text, note)
            if not ok or value == self.answers.get(field):
                continue
            self._store(field, value)
            changed = True
        if changed:
            return ["Thank you, I've fixed that. Is this summary right now?"]
        if seen["agrees_with_summary"] == "yes":
            return self._finish()
        return ["What should I change? You can tell me, or press Change beside the answer."]

    def _judge(self, r, text, note):
        """Return (accepted, value) for one AI reading."""
        q = self.by_key[r["field"]]
        if r["status"] == "skipped":
            note(f"{q['label']}: the patient chose not to answer. Left empty.")
            return True, None
        if r["status"] == "none" and q["type"] == "text":
            note(f"{q['label']}: nothing to report.")
            return True, ""
        if r["status"] != "answered":
            note(f"{q['label']}: the AI says this is unclear.")
            return False, None
        try:
            value = check(q, r, text)
        except Rejected as e:
            note(f"{q['label']}: check failed, because {e}.")
            return False, None
        note(f"{q['label']}: {value} from “{r['quote']}”. Checks passed.")
        return True, value

    def _store(self, field, value):
        if self.by_key[field]["type"] == "text":
            before = self.answers.get(field)
            if before and value and value not in before:
                value = f"{before}; {value}"
            elif before and not value and self.stage == "asking":
                value = before
        self.answers[field] = value

    # ---- buttons ------------------------------------------------------------
    def skip(self):
        if self.stage != "asking":
            return []
        self.log.append({"reply": "(pressed Skip)", "question": self.current, "steps": ["Left empty."]})
        self.answers.setdefault(self.current, None)
        return ["No problem, we'll skip that. " + self._next_question()]

    def change(self, key):
        if self.stage != "confirming" or key not in self.by_key:
            return []
        self.answers.pop(key, None)
        self.stage, self.current, self.asked_again = "asking", key, 0
        return ["Sure, let's fix that. " + self.by_key[key]["ask"]]

    # ---- endings ------------------------------------------------------------
    def _finish(self):
        self.stage, self.confirmed = "done", True
        return ["All done. Thank you for checking in today."]

    def _halt(self, kind, words, found_by):
        self.stage, self.current = "stopped", None
        self.stop = {"kind": kind, "patient_words": words, "found_by": found_by}
        return [safety.MESSAGES[kind]]

    def record(self):
        """The record for the care team, with the fields from the Record tab."""
        rec = {q["key"]: self.answers.get(q["key"]) for q in self.questions}
        rec = {k: ("" if v is None else v) for k, v in rec.items()}
        rec["confirmed"] = "Yes" if self.confirmed else ""
        return rec

    def summary(self):
        rows = []
        for q in self.questions:
            v = self.answers.get(q["key"])
            if v is None:
                shown = "Not answered"
            elif q["type"] == "text":
                shown = v or "None"
            elif q["type"] == "scale":
                shown = q["words"][str(v)]
            else:
                shown = f"{v} {q.get('unit', '')}".strip()
            rows.append({"key": q["key"], "label": q["label"], "shown": shown})
        return rows

    def state(self):
        return {
            "stage": self.stage, "summary": self.summary(), "record": self.record(),
            "question": self.by_key.get(self.current), "asked_again": self.asked_again,
            "stop": self.stop, "for_care_team": self.for_care_team, "log": self.log,
            "date": date.today().isoformat(),
        }
