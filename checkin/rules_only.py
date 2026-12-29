"""A version with no AI, used only to measure what the AI adds.

It is a fair try at the same job with keywords and patterns, and it goes through
the same conversation, safety rule and checks. The chat never uses it.
"""
import re

from .checks import numbers_in
from .safety import plain

MOODS = [  # the first match wins
    (2, r"\bnot (so |very |too |that )?(good|great|well)\b"),
    (5, r"\b(great|excellent|amazing|wonderful|fantastic|very good)\b"),
    (1, r"\b(awful|terrible|horrible|miserable|very low|very bad)\b"),
    (2, r"\b(low|bad|sad|down|unhappy|rough)\b"),
    (4, r"\b(good|fine|well|happy)\b"),
    (3, r"\b(ok|okay|alright|all right|so so|average)\b"),
]
SKIP = r"\b(skip|rather not|prefer not|dont want to|no comment)\b"
NOTHING = r"^(no|none|nope|nothing|nothing new|no symptoms|not really|all good)\b"
ADVICE = r"\b(should i|can i take|is it from|what should|do i need)\b"
CLOCK = r"(\d{1,2})(?::(\d{2}))?"


def _mood(t):
    return next((score for score, words in MOODS if re.search(words, t)), None)


def _pain(t):
    near = re.search(r"pain[^.\d]{0,20}(\d+)", t)
    if near:
        return float(near[1])
    said = re.findall(r"\d+(?:\.\d+)?", t)
    if said:
        return float(said[-1])  # people correct themselves, so take the last one
    if re.search(r"\b(no pain|none|zero)\b", t):
        return 0
    return max(numbers_in(t), default=None)


def _sleep(t):
    times = re.search(rf"\b{CLOCK}\s*(?:pm)?\s*(?:to|until|till|,? ?up at|and (?:was )?up at)\s*{CLOCK}", t)
    if times:
        h1, m1, h2, m2 = (int(x or 0) for x in times.groups())
        awake = 1 if re.search(r"awake (for )?an hour", t) else None
        return {"start": f"{(h1 % 12 + 12) % 24:02}:{m1:02}", "end": f"{h2:02}:{m2:02}", "awake_hours": awake}
    near = re.search(r"(\d+(?:\.\d+)?) ?(?:hours|hrs|h)\b", t)
    if near:
        return {"value": float(near[1])}
    said = numbers_in(t)
    return {"value": max(said)} if said else None


def read(questions, reply, stage, asked, answers):
    t = plain(reply)
    readings = []

    def add(field, status, **values):
        readings.append({"field": field, "status": status, "value": None, "start": None, "end": None,
                         "awake_hours": None, "quote": reply, **values})

    early = {  # something about another question, said in passing
        "pain": re.search(r"\bpain\b.{0,20}\d", t),
        "sleep_hours": re.search(r"\b(slept|sleep)\b.{0,20}\d", t),
    }
    for q in questions:
        key = q["key"]
        if key != asked and not early.get(key):
            continue
        if key == asked and re.search(SKIP, t):
            add(key, "skipped")
        elif key == "mood":
            add(key, "answered" if _mood(t) else "unclear", value=_mood(t))
        elif key == "pain":
            add(key, "unclear" if _pain(t) is None else "answered", value=_pain(t))
        elif key == "sleep_hours":
            add(key, "answered" if _sleep(t) else "unclear", **(_sleep(t) or {}))
        elif q["type"] == "text":
            first = re.split(r"(?<=[.!?])\s", reply)[0] if re.search(ADVICE, t) else reply
            add(key, "none" if re.search(NOTHING, t) else "answered", quote=first,
                adds=bool(re.search(r"\b(also|add|forgot)\b", t)))
    agrees = "yes" if re.match(r"(yes|yep|yeah|correct|right)\b", t) else "no" if re.match(r"no\b", t) else "unclear"
    intent = "needs_help" if re.search(r"\b(what do you mean|dont understand|why (do|are) you ask)", t) else "answer"
    return {"readings": readings, "agrees_with_summary": agrees, "emergency": "none", "intent": intent,
            "medical_question": reply if re.search(ADVICE, t) else None}
