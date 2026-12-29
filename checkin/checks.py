"""Checks on what the AI read. Plain code, no AI.

The AI must copy the words it relied on. An answer is kept only if:
  1. those words really are in the patient's reply,
  2. a number the AI gives is a number the patient said,
  3. the value fits the question (whole number, inside the range).
Sleep given as times ("11 to 6:30") is worked out here, not by the AI.
"""
import re
from difflib import SequenceMatcher

from .languages import EDGE, LETTERS, PACKS, letters, plain, translate, versions

WORDS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen twenty".split())}
MOST_SLEEP = 16  # more than this from two clock times is nearly always am and pm mixed up
NONE_WORDS = re.compile(r"\b(none|no pain|not any|nothing|no|pain free|painless|didnt sleep|not at all|nil|nought)\b|^o\W*$")


class Rejected(Exception):
    """The AI's reading failed a check. The message says which one."""


class Outside(Rejected):
    """The patient gave a real number, but it isn't on the scale."""


def squash(text):
    return re.sub(rf"[^a-z0-9:.½ {LETTERS}]+", " ", plain(text)).replace(". ", " ").strip(" .")


def was_said(quote, reply):
    q = re.sub(r"\s+", " ", squash(quote or ""))
    return bool(q) and q in re.sub(r"\s+", " ", squash(reply))


def fix_typos(text, typos):
    """Put right the typos the AI pointed out, but only where the two words are nearly the same.

    So the AI can suggest "sore" for "sour", but can't turn "sore throat" into the name of an illness.
    """
    for t in typos or []:
        typed, meant = t["typed"].strip(), t["meant"].strip()
        a, b = plain(typed).replace(" ", ""), plain(meant).replace(" ", "")
        if len(a) < 3 or a == b or not re.fullmatch(rf"[^\W\d_]+(?:[' {LETTERS}-]|[^\W\d_])*", meant):
            continue
        if SequenceMatcher(None, a, b).ratio() < 0.6 or abs(len(a) - len(b)) > 3:
            continue
        text = re.sub(rf"{EDGE}{re.escape(typed)}{EDGE}", lambda m: meant, text, flags=re.IGNORECASE)
    return text


def numbers_in(text, langs=()):
    """Every number the words could mean, such as 'seven and a half' -> 7, 7.5."""
    return set().union(*(_numbers(t) for t in versions(text, langs)))


def clocks_in(text, langs=()):
    """Every time of day the words could mean, however it is written: 3:30, 3.30 am, 330am, 3 30, ten thirty."""
    return set().union(*(_clocks(t) for t in versions(text, langs)))


def _numbers(text):
    t = text.replace("½", " and a half").replace("a couple of hours", "2 hours")
    t = re.sub(r"\btwenty (one|two|three|four)\b", lambda m: str(20 + WORDS[m[1]]), t)
    found = set()
    for h, m in re.findall(r"\b(\d{1,2}):(\d{2})\b", t):
        found |= {float(h), int(h) + int(m) / 60}
    t = re.sub(r"\b\d{1,2}:\d{2}\b", " ", t)
    t = re.sub(r"\b(" + "|".join(WORDS) + r")\b", lambda m: str(WORDS[m.group()]), t)
    found |= {float(n) for n in re.findall(r"\d+(?:\.\d+)?", t)}
    found |= {float(n) + 0.5 for n in re.findall(r"(\d+)(?: hours?)? and (?:a )?half", t)}
    found |= {float(n) + 0.5 for n in re.findall(r"half past (\d+)", t)}
    found |= {round(float(n) / 60, 2) for n in re.findall(r"(\d+) ?min", t)}
    found |= {int(h) + round(int(m) / 60, 2) for h, m in re.findall(r"(\d+) ?(?:hours?|hrs?|h)(?: and)? (\d+) ?m", t)}
    found |= {int(h) + int(m) / 60 for h, m in re.findall(r"\b(\d{1,2})h([0-5]\d)\b", t)}
    if re.search(r"\ban? hour and (?:a )?half\b", t):
        found.add(1.5)
    if re.search(r"half an hour", t):
        found.add(0.5)
    if re.search(r"(?<!half )\ban? hour", t):
        found.add(1.0)
    if re.search(r"\b(midnight|noon|midday)\b", t):
        found |= {0.0, 12.0}
    return found


def _clocks(text):
    t = text.replace("quarter past", "15 past").replace("quarter to", "15 to")
    t = re.sub(r"\b(" + "|".join(WORDS) + r")\b", lambda m: str(WORDS[m.group()]), t)
    t = re.sub(r"\bforty five\b", "45", re.sub(r"\bthirty\b", "30", t))
    found = _numbers(text)
    for h, m in re.findall(r"\b(\d{1,2})[:. h]?([0-5]\d)(?=\D|$)", t):
        if int(h) <= 24:
            found.add(int(h) + int(m) / 60)
    found |= {int(h) + int(m) / 60 for m, h in re.findall(r"\b(\d{1,2}) past (\d{1,2})\b", t)}
    found |= {int(h) + 0.5 for h in re.findall(r"\bhalf (\d{1,2})\b", t)}
    found |= {int(h) - int(m) / 60 for m, h in re.findall(r"\b(\d{1,2}) to (\d{1,2})\b", t)}
    return found


def _clock(value):
    m = re.fullmatch(r"([01]?\d|2[0-4]):([0-5]\d)", value or "")
    if not m:
        raise Rejected("the AI gave a time that isn't a time")
    return int(m[1]) % 24 + int(m[2]) / 60


def hours_between(start, end, awake):
    hours = (_clock(end) - _clock(start)) % 24 - (awake or 0)
    if hours <= 0:
        raise Rejected("the sleep times don't add up")
    if hours > MOST_SLEEP:
        raise Rejected(f"the sleep times come to {hours:g} hours, so am and pm may be mixed up")
    return round(hours, 2)


def plain_answer(question, reply, langs=()):
    """Read an answer that needs no AI, such as "0", "zero", "7 out of 10" or "Good".

    Returns a reading in the same shape the AI gives, which then goes through check(), or None.
    """
    for lang in langs:
        nothing = PACKS[lang]["nothing"] | {letters(translate(question, lang).get("none", "no"))}
        if question["type"] == "text":
            found = letters(reply) in nothing and {"status": "none", "value": None}
        elif question["type"] == "scale":
            found = next(({"value": int(n)} for n, w in translate(question, lang)["words"].items() if letters(w) == letters(reply)), None)
        else:
            found = plain_answer(question, versions(reply, [lang])[1])
        if found:
            return {"status": "answered", **found, "field": question["key"], "quote": reply}
    t = re.sub(r"\s+", " ", reply.lower().replace("’", "'")).strip(" .!।¡")
    found = {"field": question["key"], "status": "answered", "quote": reply}
    if question["type"] == "scale":
        value = next((int(n) for n, word in question["words"].items() if word.lower() == t), None)
        return {**found, "value": value} if value is not None else None
    if question["type"] == "text":
        nothing = {"no", "none", "nope", "nothing", "nothing else", "no thanks", "no thank you", "no symptoms",
                   question.get("none", "no").lower()}
        return {**found, "status": "none", "value": None} if t.replace(",", "") in {n.replace(",", "") for n in nothing} else None
    unit = r"(?: ?hours?| ?hrs?| ?h)?" if question["type"] == "hours" else rf"(?: out of {question['max']}| ?/ ?{question['max']})?"
    m = re.fullmatch(r"(\d+(?:\.\d+)?|[a-z]+)" + unit, t)
    if not m:
        return None
    word = m[1]
    value = 0 if word in ("o", "nil", "nought") else WORDS.get(word) if word.isalpha() else float(word)
    return {**found, "value": value} if value is not None and value < 1000 else None


def check(question, reading, reply, langs=()):
    """Return the value to store, or raise Rejected. langs: languages other than English the reply may be in."""
    quote = reading.get("quote")
    if question["type"] == "text":
        # Symptoms must be the patient's own words. If the AI reworded them, keep the whole reply.
        return quote.strip(" .,") if was_said(quote, reply) else reply.strip()

    if not was_said(quote, reply):
        raise Rejected("the AI quoted words the patient didn't say")
    said = numbers_in(quote, langs)

    if question["type"] == "hours" and reading.get("start") and reading.get("end"):
        awake = reading.get("awake_hours") or 0
        for clock in (reading["start"], reading["end"]):
            if not any(abs(_clock(clock) % 12 - n % 12) < 0.02 for n in clocks_in(quote, langs)):
                raise Rejected("the AI gave a time the patient didn't say")
        if awake and not any(abs(awake - n) < 0.02 for n in said):
            raise Rejected("the AI gave a time awake the patient didn't say")
        if not awake and re.search(r"\b(awake|up) for (about |around |maybe )?(an hour|half an|\d+|one|two|three|four)\b", plain(reply)):
            raise Rejected("the AI left out the time awake")
        if not awake and any(PACKS[lang]["awake"].search(versions(reply, [lang])[1]) for lang in langs):
            raise Rejected("the AI left out the time awake")
        value = hours_between(reading["start"], reading["end"], awake)
    else:
        value = reading.get("value")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise Rejected("the AI gave no number")
        # Mood is the one question where words become a number, so there is no number to look for.
        if question["type"] != "scale":
            zero = value == 0 and (NONE_WORDS.search(plain(quote)) or any(PACKS[lang]["zero"].search(plain(quote)) for lang in langs))
            if not zero and not any(abs(value - n) < 0.02 for n in said):
                raise Rejected("the AI gave a number the patient didn't say")

    if not question["min"] <= value <= question["max"]:
        raise Outside(f"{value:g} is outside {question['min']} to {question['max']}")
    if question.get("whole") or question["type"] == "scale":
        if value != int(value):
            raise Rejected(f"{value:g} isn't a whole number")
    return int(value) if value == int(value) else value
