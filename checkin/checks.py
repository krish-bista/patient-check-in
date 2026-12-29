"""Checks on what the AI read. Plain code, no AI.

The AI must copy the words it relied on. An answer is kept only if:
  1. those words really are in the patient's reply,
  2. a number the AI gives is a number the patient said,
  3. the value fits the question (whole number, inside the range).
Sleep given as times ("11 to 6:30") is worked out here, not by the AI.
"""
import re

from .safety import plain

WORDS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen twenty".split())}
NONE_WORDS = re.compile(r"\b(none|no pain|not any|nothing|no|pain free|painless|didnt sleep|not at all)\b")


class Rejected(Exception):
    """The AI's reading failed a check. The message says which one."""


def squash(text):
    return re.sub(r"[^a-z0-9:.½ ]+", " ", plain(text)).replace(". ", " ").strip(" .")


def was_said(quote, reply):
    q = re.sub(r"\s+", " ", squash(quote or ""))
    return bool(q) and q in re.sub(r"\s+", " ", squash(reply))


def numbers_in(text):
    """Every number the words could mean, such as 'seven and a half' -> 7, 7.5."""
    t = plain(text).replace("½", " and a half")
    found = set()
    for h, m in re.findall(r"\b(\d{1,2}):(\d{2})\b", t):
        found |= {float(h), int(h) + int(m) / 60}
    t = re.sub(r"\b\d{1,2}:\d{2}\b", " ", t)
    t = re.sub(r"\b(" + "|".join(WORDS) + r")\b", lambda m: str(WORDS[m.group()]), t)
    found |= {float(n) for n in re.findall(r"\d+(?:\.\d+)?", t)}
    found |= {float(n) + 0.5 for n in re.findall(r"(\d+)(?: hours?)? and (?:a )?half", t)}
    found |= {float(n) + 0.5 for n in re.findall(r"half past (\d+)", t)}
    found |= {round(float(n) / 60, 2) for n in re.findall(r"(\d+) ?min", t)}
    if re.search(r"half an hour", t):
        found.add(0.5)
    if re.search(r"(?<!half )\ban? hour", t):
        found.add(1.0)
    if re.search(r"\b(midnight|noon|midday)\b", t):
        found |= {0.0, 12.0}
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
    return round(hours, 2)


def check(question, reading, reply):
    """Return the value to store, or raise Rejected."""
    quote = reading.get("quote")
    if question["type"] == "text":
        # Symptoms must be the patient's own words. If the AI reworded them, keep the whole reply.
        return quote.strip(" .,") if was_said(quote, reply) else reply.strip()

    if not was_said(quote, reply):
        raise Rejected("the AI quoted words the patient didn't say")
    said = numbers_in(quote)

    if question["type"] == "hours" and reading.get("start") and reading.get("end"):
        awake = reading.get("awake_hours") or 0
        for clock in (reading["start"], reading["end"]):
            if not any(abs(_clock(clock) % 12 - n % 12) < 0.02 for n in said):
                raise Rejected("the AI gave a time the patient didn't say")
        if awake and not any(abs(awake - n) < 0.02 for n in said):
            raise Rejected("the AI gave a time awake the patient didn't say")
        value = hours_between(reading["start"], reading["end"], awake)
    else:
        value = reading.get("value")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise Rejected("the AI gave no number")
        # Mood is the one question where words become a number, so there is no number to look for.
        if question["type"] != "scale":
            zero = value == 0 and NONE_WORDS.search(plain(quote))
            if not zero and not any(abs(value - n) < 0.02 for n in said):
                raise Rejected("the AI gave a number the patient didn't say")

    if not question["min"] <= value <= question["max"]:
        raise Rejected(f"{value:g} is outside {question['min']} to {question['max']}")
    if question.get("whole") or question["type"] == "scale":
        if value != int(value):
            raise Rejected(f"{value:g} isn't a whole number")
    return int(value) if value == int(value) else value
