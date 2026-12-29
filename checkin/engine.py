"""The conversation. Every sentence the patient sees is written here, in
questions.json or in safety.py, with translations in languages/. None of it is written by AI.

For each reply:  1. safety phrases  ->  2. AI reads it  ->  3. code checks it
                 ->  4. store it, or guide the patient back and ask again  ->  5. the patient confirms
Answers that need no AI, such as "0", "zero" or the slider, skip step 2.
"""
import json
import re
from datetime import datetime
from pathlib import Path

from . import ai, languages, safety
from .checks import Outside, Rejected, check, fix_typos, plain_answer, was_said
from .wording import clean, swears

ROOT = Path(__file__).resolve().parent.parent
MAX_ASK_AGAIN = 2  # after this many, leave the answer empty and move on
LONGEST = 600  # characters of a reply that are read

CONTINUE = "Okay, let's continue in English."  # each language file names its own language here
HELLO = "Hello! This is your daily check-in. I have a few short questions, and it takes about a minute."
CARE_TEAM = "I can't give medical advice, so please ask your care team about that. I've noted your question for them."
OFF_TOPIC = ["I can only help with your daily check-in, so let's come back to it.",
             "Let's finish your check-in first. It's nearly done, and you can skip any question."]
FRUSTRATED = "I hear you, and I'm sorry this is frustrating. You can skip any question."
PLAIN_NO = {"no", "nope", "no its not", "no thats wrong", "thats wrong", "wrong"}
KEEP_WORDS = "No, keep my words"
KEEP = {"no", "nope", "no thanks", "no thank you", "no thats right", "no thats what i meant", "no its right", "no keep my words"}
# A yes to "did you mean ...?" is only a yes if it says nothing else.
YES_WORDS = set("yes yep yeah yup correct right sorry exactly please ok okay i did do meant mean that thats it its is what was the".split())
CORRECTS = re.compile(r"\b(actually|sorry|i meant|correction|change|wait|instead|should be|supposed to be|not \d+)\b")
# Words that carry no news of their own, for telling whether a reply says more than one thing.
FILLER = set("i im ive a an the my me is are was it its this that and also but so no not yes oh just too have has had got to of in on "
             "for with actually sorry wait mention forgot say tell add should be meant really thanks thank you please if helps now".split())
SUMMARY = "Here is what I wrote down. Is this summary right?"
DID_YOU_MEAN = "Just checking: did you mean “{meant}”?"
DONE = "All done. Thank you for checking in today."
OFF_SCALE = "{n} isn't on the scale, which goes from {min} to {max}."
PLAIN_YES = {"yes", "yep", "yeah", "yes thats right", "thats right", "correct", "yes its right", "yes it is", "looks right"}


def load_questions():
    return json.loads((ROOT / "questions.json").read_text(encoding="utf-8"))


class CheckIn:
    def __init__(self, questions=None, reader=None, patient="", lang="en"):
        # "Anything else" always comes last, wherever a new question is added.
        self.questions = sorted(questions or load_questions(), key=lambda q: bool(q.get("extra")))
        self.patient = patient or "Demo"
        self.lang = lang if lang in languages.NAMES else "en"
        self.picked = self.lang != "en"  # the patient chose the language, so the chat never changes it by itself
        self.reads = []        # languages other than English that the latest reply may be in
        self.english = {}      # key -> the AI's English translation of the patient's words, for the care team
        self.asked_english = []  # the same for the patient's own questions
        self.started, self.finished = self._now(), None
        self.by_key = {q["key"]: q for q in self.questions}
        self.reader = reader or ai.read
        self.answers = {}      # key -> value, or None if skipped or not readable
        self.words = {}        # key -> what the patient said or did to give that answer
        self.outside = None    # a number the patient gave that isn't on the scale
        self.current = None    # key of the question we are waiting on
        self.asked_again = 0
        self.stage = "asking"  # asking, confirming, done, stopped
        self.confirmed = False
        self.typo = None       # a symptom to check with the patient: {"field", "typed", "meant"}
        self.typos = []        # likely typos in the symptoms that the patient hasn't settled yet
        self.typos_asked = set()  # so the chat never asks about the same word twice
        self.stop = None       # why the chat stopped
        self.for_care_team = []  # the patient's own questions, word for word
        self.log = []          # how each reply was read, for the "How it works" panel

    @staticmethod
    def _now():
        return datetime.now().astimezone().isoformat(timespec="seconds")

    # ---- what the chat says -------------------------------------------------
    def _t(self, text, **values):
        return languages.say(text, self.lang, **values)

    def _q(self, key):
        """A question as this patient sees it, in their language."""
        return languages.translate(self.by_key[key], self.lang)

    def start(self):
        return [self._t(HELLO), self._next_question()]

    def set_language(self, lang):
        """The patient picked a language, so say the last thing again in it."""
        if lang not in languages.NAMES:
            return []
        self.lang, self.picked = lang, True
        self.log.append({"reply": f"({languages.NAMES[lang]})", "question": self.current or "summary",
                         "steps": ["The patient picked this language."]})
        if self.stage == "stopped":
            return [self._t(safety.MESSAGES[self.stop["kind"]])]
        if self.stage == "done":
            return [self._t(DONE)]
        if self.typo:
            again = self._t(DID_YOU_MEAN, meant=clean(self.typo["meant"]))
        else:
            again = self._q(self.current)["ask"] if self.current else self._t(SUMMARY)
        return [self._t(CONTINUE) + " " + again]

    def _follow(self, lang, note):
        """Change to the language the patient is writing in, once, unless they picked one."""
        if self.lang == "en" and not self.picked and lang in languages.PACKS:
            self.lang, self.reads = lang, [lang]
            note(f"The patient is writing in {languages.NAMES[lang]}, so the chat changed to it.")
            return True
        return False

    def _next_question(self):
        self.asked_again = 0
        for q in self.questions:
            if q["key"] not in self.answers or (q["type"] == "text" and not self._asked(q["key"])):
                self.current = q["key"]
                self._mark(q["key"])
                return self._q(q["key"])["ask"]
        self.current, self.stage = None, "confirming"
        return self._t(SUMMARY)

    def _asked(self, key):
        return key in getattr(self, "_seen", set())

    def _mark(self, key):
        self._seen = getattr(self, "_seen", set()) | {key}

    def _thanks(self, key, text=""):
        if key == "mood" and self.answers.get("mood") in (1, 2):
            return self._t("I'm sorry you're having a hard day. Thank you for telling me.")
        if key == "pain" and (self.answers.get("pain") or 0) >= 7:
            return self._t("That sounds hard. Thank you for telling me.")
        return self._t("I hear you. Thank you for telling me.") if swears(text) else self._t("Thank you.")

    def _guide_back(self, text, seen):
        """Ask again in a way that fits what the patient just did."""
        q = self._q(self.current)
        intent = seen.get("intent", "answer")
        if self.outside is not None:
            return self._t(OFF_SCALE, n=f"{self.outside:g}", min=q["min"], max=q["max"]) + " " + q["ask_again"]
        if seen["medical_question"]:
            return q["ask_again"]
        if intent == "needs_help":
            return q.get("help") or q["ask_again"]
        if intent == "off_topic":
            return self._t(OFF_TOPIC[min(self.asked_again, len(OFF_TOPIC)) - 1]) + " " + q["ask_again"]
        if intent == "frustrated":
            return self._t(FRUSTRATED) + " " + q["ask_again"]
        if swears(text):
            return self._t("I hear you. That sounds rough.") + " " + q["ask_again"]
        if seen.get("language") == "other":
            names = ", ".join(["English"] + [p["name"] for p in languages.PACKS.values()])
            return f"I can only chat in {names}. You can change the language at the top. {q['ask_again']}"
        return self._t("I want to get this right.") + " " + q["ask_again"]

    # ---- one reply ----------------------------------------------------------
    def reply(self, text, heard=()):
        """heard: for a spoken reply, everything the browser thinks was said, best guess first."""
        before = self.lang
        out = self._reply(text, heard)
        if self.lang != before and self.stage != "stopped":  # an emergency message must come alone
            out = [self._t(CONTINUE) + " " + self._t("You can change the language at the top.")] + out
        return out

    def _reply(self, text, heard):
        everything = text.strip()
        text = everything[:LONGEST]
        if self.stage in ("done", "stopped") or not text:
            return []
        self.outside = None
        self.reads = [] if self.lang == "en" else [self.lang]
        step = {"reply": text, "question": self.current or "summary", "steps": []}
        self.log.append(step)
        note = step["steps"].append

        hit = safety.find_phrase(everything)
        if heard:
            note("Spoken reply. The browser turned it into text.")
            # "Fainted" can be misheard as "painted", so the safety rule reads the other guesses too.
            hit = hit or next(filter(None, map(safety.find_phrase, heard)), None)
        if hit:
            note(f"Safety rule: found “{hit[1]}”. Stopped before any AI was used.")
            self._follow(languages.of_phrase(hit[1]), note)
            return self._halt(hit[0], text, "phrase")
        note("Safety rule: no emergency phrase.")
        self._follow(languages.of_script(text), note)
        short, own = languages.letters(text), languages.PACKS.get(self.lang)  # own: the patient's words for yes and no

        if self.stage == "confirming" and not self.typo and (
                short in PLAIN_YES or own and short in own["yes"] | {languages.letters(self._t("Yes, that's right"))}):
            note("A plain yes, so no AI was needed.")
            return self._finish()

        replaces = False
        if self.typo:
            plain_text = short
            if plain_text in KEEP or own and plain_text in own["no"] | {languages.letters(self._t(KEEP_WORDS))} or plain_text == safety.plain(self.typo["typed"]):
                note("The patient's own words were kept.")
                self.typos = []
                return self._after_typo()
            meant = safety.plain(self.typo["meant"])
            yes = re.match(r"(yes|yep|yeah|yup|correct|right|exactly|sorry yes)\b", plain_text)
            if plain_text == meant or own and plain_text in own["yes"] or (yes and set(plain_text.split()) <= YES_WORDS | set(meant.split())):
                field = self.typo["field"]
                self.answers[field], self.typos = self.typo["meant"], []
                self.words[field] += f" (meant “{self.typo['meant']}”)"
                note(f"The patient said yes, so it was put down as “{self.typo['meant']}”.")
                return self._after_typo()
            replaces = bool(re.match(r"(no|nope|nah|not|i meant|i mean|sorry i meant)\b", plain_text))  # "no, I meant my stomach"
            replaces = replaces or bool(own and any(plain_text.startswith(w + " ") for w in own["no"]))
            waiting, self.typo = self.typo, None
        else:
            waiting = None

        easy = plain_answer(self.by_key[self.current], text, self.reads) if self.stage == "asking" else None
        if easy:
            note("A plain answer, so no AI was needed.")
            seen = {"readings": [easy], "agrees_with_summary": "unclear", "emergency": "none", "medical_question": None}
        elif self.stage == "confirming" and (short in PLAIN_NO or own and short in own["no"]):
            note("A plain no, so no AI was needed.")
            seen = {"readings": [], "agrees_with_summary": "no", "emergency": "none", "medical_question": None}
        else:
            backup = safety.find_backup(everything)
            try:
                seen = self.reader(self.questions, text, self.stage, self.current, self.answers)
            except ai.AIError as e:
                note(f"AI problem: {e}. Nothing was saved.")
                backup = safety.find_backup(everything, ai_down=True)
                if backup:
                    note(f"Backup phrases, which need no AI: found “{backup[1]}”. Stopped.")
                    return self._halt(backup[0], text, "backup")
                self.typo = waiting
                return [self._t("Sorry, I had trouble reading that. Please send it again in a moment.")]
            # One word, such as "bien", is too little to change the whole chat for, but it can still be read.
            spoken = seen.get("language")
            if len(short.split()) > 1:
                self._follow(spoken, note)
            if spoken in languages.PACKS and spoken not in self.reads:
                self.reads.append(spoken)
            if seen["emergency"] == "none" and backup:
                note(f"Backup phrases: the AI saw no emergency, but found “{backup[1]}”. Stopped.")
                return self._halt(backup[0], text, "backup")
            corrected = fix_typos(text, seen.get("typos"))
            hit = safety.find_phrase(corrected) if corrected != text else None
            if hit and seen["emergency"] == "none":
                note(f"Safety rule: found “{hit[1]}” once a typo was fixed. Stopped.")
                return self._halt(hit[0], text, "phrase")
        if replaces:
            seen["readings"] = [{**r, "replaces": True} for r in seen["readings"]]
        step["ai"] = seen

        if seen["emergency"] != "none":
            note("AI: this may be an emergency said in other words. Stopped.")
            return self._halt(seen["emergency"], text, "ai")

        out = []
        if seen["medical_question"]:
            asked = seen["medical_question"]
            self.for_care_team.append(asked if was_said(asked, text) else text)
            self.asked_english.append(seen.get("medical_question_english") or "")
            note("The patient asked for medical advice. Sent them to their care team.")
            out.append(self._t(CARE_TEAM))
        if self.stage == "asking" and self.by_key[self.current].get("extra"):
            return out + self._anything_else(text, seen, note)
        handle = self._confirming if self.stage == "confirming" else self._asking
        return out + handle(text, seen, note)

    def _asking(self, text, seen, note):
        key = self.current
        settled, fixed = False, self._correct_earlier(text, seen, note)
        self._early_note(text, seen, note)
        for r in seen["readings"]:
            field, label = r["field"], self.by_key[r["field"]]["label"]
            mine = field == key
            if not mine and (self.answers.get(field) is not None or r["status"] != "answered"
                             or self.by_key[field].get("extra")):
                continue
            if mine and settled and self.by_key[field]["type"] != "text":
                continue
            ok, value = self._judge(r, text, note)
            if ok:
                self._store(field, value, text if mine or not was_said(r["quote"], text) else r["quote"],
                            adds=not (mine and r.get("replaces") and not settled), english=r.get("english"))
                if not mine:
                    note(f"{label} was given early, so it won't be asked twice.")
                settled = settled or mine
        if settled:
            return self._check_typo(key, seen, note) or [(fixed or self._thanks(key, text)) + " " + self._next_question()]
        if fixed:
            return [f"{fixed} {self._q(key)['ask']}"]
        return self._ask_again(text, seen, note)

    def _add_typos(self, seen):
        """Keep the typos that can be used. "sore" for "sour" must not be turned back into "sour" by the second look."""
        for t in seen.get("typos") or []:
            undoes = any(t["meant"].lower() == old["typed"].lower() for old in self.typos)
            if not undoes and fix_typos(t["typed"], [t]) != t["typed"]:
                self.typos.append(t)

    def _check_typo(self, field, seen, note):
        """Ask "Did you mean ...?" when there is a new typo. The words are already stored, so nothing is lost."""
        before = self.answers.get(field)
        if self.by_key[field]["type"] != "text" or not before:
            return None
        self._add_typos(seen)
        after = fix_typos(before, self.typos)
        new = {t["typed"].lower() for t in self.typos} - self.typos_asked
        if after == before or not new:
            return None
        # One typo can hide another: "sour" only looks wrong once "throst" is "throat". So look again.
        try:
            again = self.reader(self.questions, after, self.stage, self.current, self.answers)
        except ai.AIError:
            again = {"typos": [], "emergency": "none"}
        if again["emergency"] != "none":
            note("AI: with the typos fixed, this may be an emergency. Stopped.")
            return self._halt(again["emergency"], before, "ai")
        self._add_typos(again)
        after = fix_typos(before, self.typos)
        self.typos_asked |= new | {t["typed"].lower() for t in self.typos}
        self.typo = {"field": field, "typed": before, "meant": after}
        note(f"“{before}” may be a typo, so the chat asked if they meant “{after}”.")
        return [self._t(DID_YOU_MEAN, meant=clean(after))]

    def _after_typo(self):
        self.typo = None
        if self.stage == "confirming":
            return [self._t("Thank you.") + " " + self._t("Is this summary right now?")]
        return [self._t("Thank you.") + " " + self._next_question()]

    def _names(self, q, said):
        """Does the reply name this question, in English or the patient's language?"""
        own = [w for lang in self.reads for w in languages.PACKS[lang]["about"].get(q["key"], [])]
        return q["label"].lower() in said or (q["type"] == "hours" and "slept" in said) or any(w in said for w in own)

    def _corrects(self, said):
        return CORRECTS.search(said) or any(languages.PACKS[lang]["corrects"].search(said) for lang in self.reads)

    def _correct_earlier(self, text, seen, note):
        """ "Actually my pain is 6", said while answering a later question. Returns what to tell the patient."""
        said, changed = safety.plain(text), []
        for r in seen["readings"]:
            q = self.by_key[r["field"]]
            if (r["field"] == self.current or q["type"] == "text" or r["status"] != "answered" or not self._names(q, said)
                    or self.answers.get(r["field"]) is None or not self._corrects(said)):
                continue
            ok, value = self._judge(r, text, note)
            if ok and value != self.answers[r["field"]]:
                self._store(r["field"], value, text)
                shown = next(row["shown"] for row in self.summary() if row["key"] == r["field"])
                changed.append(self._t("{label} to {value}", label=self._q(q["key"])["label"].lower(), value=shown.lower()))
                note(f"{q['label']}: the patient corrected an earlier answer.")
        while len(changed) > 1:
            changed[:2] = [self._t("{one} and {two}", one=changed[0], two=changed[1])]
        return self._t("Thank you, I've changed your {changes}.", changes=changed[0]) if changed else ""

    def _more_than(self, quote, others):
        """How many words in quote are news, not counting filler and words already used by other readings."""
        words = lambda t: set(re.sub(rf"[^a-z0-9 {languages.LETTERS}]", "", safety.plain(t)).split())
        filler = FILLER.union(*(languages.PACKS[lang]["filler"] for lang in self.reads))
        return len(words(quote) - filler - words(" ".join(others)))

    def _early_note(self, text, seen, note):
        """ "Fine, but my wife fell yesterday": keep what the patient wants passed on, even before we ask."""
        others = [r["quote"] for r in seen["readings"] if not self.by_key[r["field"]].get("extra")] + [seen["medical_question"] or ""]
        for r in seen["readings"]:
            if (self.by_key[r["field"]].get("extra") and r["status"] == "answered" and was_said(r["quote"], text)
                    and self._more_than(r["quote"], others) >= 2):
                self._store(r["field"], r["quote"].strip(" .,।"), r["quote"], english=r.get("english"))
                note("Something to pass on was said early, so it was kept for the report.")

    def _ask_again(self, text, seen, note):
        key = self.current
        self.asked_again += 1
        if self.asked_again > MAX_ASK_AGAIN:
            self.answers.setdefault(key, None)
            self.words.setdefault(key, "(no clear answer)")
            note("Still unclear, so it was left empty instead of guessing.")
            return [self._t("That's okay, I'll leave that one empty.") + " " + self._next_question()]
        why = {"off_topic": "The reply was off topic, so the chat guided the patient back.",
               "needs_help": "The patient didn't understand, so the chat explained the question.",
               "frustrated": "The patient sounded frustrated, so the chat said so and offered a skip."}
        note(why.get(seen.get("intent"), "Asked again."))
        return [self._guide_back(text, seen)]

    def _anything_else(self, text, seen, note):
        """The last question. What the patient adds is kept whole, in their own words."""
        key, question = self.current, seen["medical_question"]
        fixed, used, new_symptom = self._correct_earlier(text, seen, note), [], None
        for r in seen["readings"]:
            q = self.by_key[r["field"]]
            if q["type"] == "text" and not q.get("extra") and r["status"] == "answered":
                ok, value = self._judge(r, text, note)
                if ok and value:
                    self._store(r["field"], value, text, english=r.get("english"))
                    note(f"{q['label']}: another one was mentioned here, so it was added.")
                    new_symptom = r["field"]
                    used.append(r["quote"])
        if fixed or new_symptom:
            used += [r["quote"] for r in seen["readings"] if r["field"] != key] + list(self.by_key) + ["pain sleep slept mood hours"]
            used += [w for lang in self.reads for words in languages.PACKS[lang]["about"].values() for w in words]
            extra = [r["quote"] for r in seen["readings"] if r["field"] == key and r["status"] == "answered"]
            if not any(self._more_than(e, used) for e in extra):  # it was all symptoms or corrections
                if not new_symptom:
                    return [f"{fixed} {self._q(key)['ask']}"]
                self.answers.setdefault(key, "")
                said = fixed or self._t("Thank you, I've added that to your symptoms.")
                return self._check_typo(new_symptom, seen, note) or [f"{said} {self._next_question()}"]
        mine = [r["status"] for r in seen["readings"] if r["field"] == key]
        said = text
        if question and was_said(question, text):  # it is already on the list of questions for the care team
            said = re.sub(r"(?:[\s,;]*\b(?:and|also|but|so|or|y|et|pero|mais|और)\b)+[\s,;]*$", "", text.replace(question, "").strip()).strip()
            if not re.search(r"\w", said):
                mine = ["none"]
        if "none" in mine or "skipped" in mine:
            self.answers[key] = self.answers.get(key) or ""  # something may have been passed on earlier
            note("Nothing to add, so it was left out of the report.")
            return [self._t("Thank you.") + " " + self._next_question()]
        if seen.get("intent") in ("off_topic", "needs_help", "frustrated") or not any(
                r["status"] == "answered" for r in seen["readings"]):
            return self._ask_again(text, seen, note)
        english = [r["english"] for r in seen["readings"] if r["field"] == key and r.get("english")]
        self._store(key, said, text, english="; ".join(english))
        note("Added to the report in the patient's own words.")
        return [self._t("Thank you, I'll pass that on.") + " " + self._next_question()]

    def _confirming(self, text, seen, note):
        changed, refused, off_scale = set(), False, None
        for r in seen["readings"]:
            field = r["field"]
            if r["status"] == "unclear" or (r["status"] == "none" and r.get("adds")):
                continue
            ok, value = self._judge(r, text, note)
            refused = refused or not ok
            if not ok and self.outside is not None and self._names(self.by_key[field], safety.plain(text)):
                off_scale = self.by_key[field]
            if not ok or value == self.answers.get(field):
                continue
            # A correction replaces the old words. "I also have a cough" adds to them.
            self._store(field, value, text, adds=r.get("adds") or field in changed, english=r.get("english"))
            changed.add(field)
        for field in changed:
            ask = None if self.by_key[field].get("extra") else self._check_typo(field, seen, note)
            if ask:
                return ask
        if changed:
            return [self._t("Thank you, I've fixed that.") + " " + self._t("Is this summary right now?")]
        if off_scale:  # ask that question again, so a plain "7" is enough
            q, wrong = self._q(off_scale["key"]), self.outside
            self.change(q["key"])
            return [self._t(OFF_SCALE, n=f"{wrong:g}", min=q["min"], max=q["max"]) + " " + q["ask_again"]]
        # "Yes, but my pain is ..." is not a yes if the change couldn't be made.
        if seen["agrees_with_summary"] == "yes" and not refused:
            return self._finish()
        if seen.get("intent") == "off_topic":
            return [self._t(OFF_TOPIC[0]) + " " + self._t("Is the summary right? If not, tell me what to change.")]
        return [self._t("What should I change? You can tell me, or press Change beside the answer.")]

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
            value = check(q, r, text, self.reads)
        except Rejected as e:
            if isinstance(e, Outside) and self.current in (r["field"], None):
                self.outside = r["value"]
            note(f"{q['label']}: check failed, because {e}.")
            return False, None
        note(f"{q['label']}: {value} from “{r['quote']}”. Checks passed.")
        return True, value

    def _store(self, field, value, words, adds=True, english=None):
        """Keep the value and the words it came from. adds: join new symptoms to earlier ones."""
        if self.by_key[field]["type"] == "text":
            kept = [self.english[field]] if adds and self.answers.get(field) and self.english.get(field) else []
            self.english[field] = "; ".join(kept + [e for e in [english] if e and e not in kept])
        before, heard = self.answers.get(field), self.words.get(field)
        if self.by_key[field]["type"] == "text" and before and adds:
            if value and value.lower() not in before.lower().split("; "):
                value = f"{before}; {value}"
            elif value or self.stage == "asking":
                value = before
            if heard and words not in heard:
                words = f"{heard} / {words}"
        self.answers[field], self.words[field] = value, words

    # ---- buttons ------------------------------------------------------------
    def skip(self):
        if self.stage != "asking":
            return []
        self.typo = None
        self.log.append({"reply": "(pressed Skip)", "question": self.current, "steps": ["Left empty."]})
        self.answers.setdefault(self.current, None)
        self.words.setdefault(self.current, "(pressed Skip)")
        return [self._t("No problem, we'll skip that.") + " " + self._next_question()]

    def choose(self, value):
        """An answer from the slider. It is a number already, so no AI is used."""
        q = self.by_key.get(self.current)
        if self.stage != "asking" or not q or not q.get("slider"):
            return []
        steps = (value - q["min"]) / q["slider"]["step"]
        if not q["min"] <= value <= q["max"] or steps != int(steps):
            return [self._q(self.current)["ask_again"]]
        value = int(value) if value == int(value) else value
        shown = f"{value} {q.get('unit', '')}".strip()
        self.log.append({"reply": shown, "question": self.current,
                         "steps": [f"{q['label']}: {value}, chosen on the slider, so no AI was needed."]})
        self._store(self.current, value, f"(chose {shown} on the slider)")
        return [self._thanks(self.current) + " " + self._next_question()]

    def change(self, key):
        if self.stage != "confirming" or key not in self.by_key:
            return []
        self.answers.pop(key, None)
        self.words.pop(key, None)
        self.english.pop(key, None)
        self.typo, self.typos, self.typos_asked = None, [], set()
        self.stage, self.current, self.asked_again = "asking", key, 0
        return [self._t("Sure, let's fix that.") + " " + self._q(key)["ask"]]

    # ---- endings ------------------------------------------------------------
    def _finish(self):
        self.stage, self.confirmed, self.finished = "done", True, self._now()
        return [self._t(DONE)]

    def _halt(self, kind, words, found_by):
        self.stage, self.current, self.finished = "stopped", None, self._now()
        self.stop = {"kind": kind, "patient_words": words, "found_by": found_by}
        return [self._t(safety.MESSAGES[kind])]

    def record(self):
        """The record for the care team, with the fields from the Record tab."""
        rec = {q["key"]: self.answers.get(q["key"]) for q in self.questions if not q.get("extra")}
        rec = {k: ("" if v is None else v) for k, v in rec.items()}
        rec["confirmed"] = "Yes" if self.confirmed else ""
        return clean(rec)

    def extras(self):
        """What the patient chose to add. Empty when they added nothing, so the report leaves it out."""
        return clean({q["key"]: self.answers[q["key"]] for q in self.questions
                      if q.get("extra") and self.answers.get(q["key"])})

    def look_first(self):
        """A few words for the top of the report. Fixed rules from questions.json, not AI and not a diagnosis."""
        out = [{"medical": "Stopped: possible emergency", "crisis": "Stopped: possible crisis"}[self.stop["kind"]]] if self.stop else []
        for q in self.questions:
            flag, v = q.get("flag"), self.answers.get(q["key"])
            if flag and v is not None and (v >= flag.get("from", 99) or v <= flag.get("up_to", -1)):
                shown = q["words"][str(v)] if q["type"] == "scale" else f"{v} {q.get('unit', '')}".strip()
                out.append(f"{q['label']}: {shown.lower()}")
        if self.for_care_team:
            n = len(self.for_care_team)
            out.append(f"{n} question{'s' if n > 1 else ''} for the care team")
        return out

    def report(self):
        """Everything the care team gets: who, when, the record, and the patient's own words."""
        out = {"patient": self.patient, "language": languages.NAMES[self.lang], "started_at": self.started, "finished_at": self.finished, "stage": self.stage,
               "look_first": self.look_first(),
               "record": self.record(), "patient_words": {k: self.words[k] for k in self.record() if k in self.words},
               **self.extras(), "for_care_team": self.for_care_team, "stop": self.stop}
        # The patient's own words stay as they are. This is only a help for the care team, and it says who wrote it.
        english = {k: v for k, v in self.english.items() if v and self.answers.get(k)}
        if any(self.asked_english):
            english["for_care_team"] = self.asked_english
        if english:
            out["english_by_ai"] = english
        return clean(out)

    def summary(self):
        rows = []
        for q in map(self._q, self.by_key):
            v = self.answers.get(q["key"])
            if q.get("extra") and not v:
                continue
            if v is None:
                shown = self._t("Not answered")
            elif q["type"] == "text":
                shown = v or self._t("None")
            elif q["type"] == "scale":
                shown = q["words"][str(v)]
            else:
                shown = f"{v} {q.get('unit', '')}".strip()
            rows.append({"key": q["key"], "label": q["label"], "shown": shown})
        return rows

    def state(self):
        keys = [q["key"] for q in self.questions]
        return clean({
            **self.report(), "summary": self.summary(), "extras": [
                {"key": k, "label": self.by_key[k]["label"], "text": v} for k, v in self.extras().items()],
            "lang": self.lang, "choices": [self._t("Yes"), self._t(KEEP_WORDS)] if self.typo else None,
            "question": self._q(self.current) if self.current else None, "asked_again": self.asked_again, "log": self.log,
            "progress": {"at": keys.index(self.current) if self.current else len(keys), "of": len(keys)},
        })
