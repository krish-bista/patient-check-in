"""The languages the chat can use. Plain code, no AI.

Each file in languages/ holds one language: every sentence, its emergency phrases, and its words for
yes, no and numbers. English lives in the code and in questions.json. A sentence with no translation
is shown in English, so a new question works right away.
"""
import json
import re
import unicodedata
from pathlib import Path

FOLDER = Path(__file__).resolve().parent.parent / "languages"
LETTERS = "\u0900-\u0963\u0966-\u097f"  # Hindi letters and vowel signs, which \w doesn't fully cover
# Where a word starts or ends. The usual \b splits Hindi words at their vowel signs.
EDGE = rf"(?:(?<![\w{LETTERS}])(?=[\w{LETTERS}])|(?<=[\w{LETTERS}])(?![\w{LETTERS}]))"


def plain(text):
    """Lower case, no accents or apostrophes, ordinary digits, single spaces. The same for every language."""
    text = re.sub(r"['’‘`´ʼ]", "", text.lower())
    text = re.sub("[\u0300-\u036f\u093c\u200c\u200d]", "", unicodedata.normalize("NFD", text)).replace("\u0901", "\u0902")
    text = "".join(str(int(c)) if c.isdecimal() else c for c in text)
    return re.sub(r"[\s\-]+", " ", text).strip()


def letters(text):
    """Only letters and spaces, for comparing whole short replies such as "Yes!"."""
    return re.sub(rf"[^a-z {LETTERS}]", "", plain(text)).strip()


def _load(path):
    d = json.loads(path.read_text(encoding="utf-8"))
    for key in ("emergency", "crisis"):
        d[key] = [plain(p) for p in d[key]]
    for key in ("yes", "no", "nothing"):
        d[key] = {letters(w) for w in d[key]}
    d["numbers"] = {plain(w): n for w, n in d["numbers"].items()}
    d["about"] = {k: [plain(w) for w in words] for k, words in d["about"].items()}
    d["filler"] = set(letters(d["filler"]).split())
    for key in ("same", "not_same", "create", "guest", "no_id"):
        d[key] = {letters(w) for w in d[key]}
    for key in ("zero", "corrects", "awake"):
        d[key] = re.compile(d[key].replace(r"\b", EDGE))
    d["rewrite"] = [(re.compile(a.replace(r"\b", EDGE)), b) for a, b in d["rewrite"]]
    # The longest first, so that "dix-sept" is 17 and not 10 and 7.
    words = "|".join(sorted(map(re.escape, d["numbers"]), key=len, reverse=True))
    d["number_words"] = re.compile(EDGE + "(" + words + ")" + EDGE)
    return d


PACKS = {f.stem: _load(f) for f in sorted(FOLDER.glob("*.json"))}
NAMES = {"en": "English", **{code: p["english_name"] for code, p in PACKS.items()}}


def say(text, lang, **values):
    """The fixed sentence in this language, or in English if it has no translation."""
    if lang in PACKS:
        text = PACKS[lang]["text"].get(text, text)
    return text.format(**values) if values else text


def translate(question, lang):
    """A question from questions.json with everything the patient sees in this language."""
    out = dict(question)
    for key in ("label", "ask", "ask_again", "ask_more", "follow_up", "help", "none", "unit"):
        if out.get(key):
            out[key] = say(out[key], lang)
    if out.get("words"):
        out["words"] = {n: say(w, lang) for n, w in out["words"].items()}
    if out.get("slider"):
        out["slider"] = {k: say(v, lang) if isinstance(v, str) else v for k, v in out["slider"].items()}
    return out


def in_english(text, lang):
    """Turn number and time words into the English forms that checks.py knows: "siete y media" -> "7 and a half"."""
    pack, t = PACKS[lang], plain(text)
    t = pack["number_words"].sub(lambda m: str(pack["numbers"][m.group()]), t)
    for pattern, swap in pack["rewrite"]:
        t = pattern.sub(swap, t)
    return t


def versions(text, langs=()):
    """The reply as it is, and with the number words of these languages read."""
    return [plain(text)] + [in_english(text, lang) for lang in langs if lang in PACKS]


def of_script(text):
    """The language, if the alphabet alone gives it away. Hindi is the only one with its own."""
    hindi, all_letters = len(re.findall(f"[{LETTERS}]", text)), len(re.findall(rf"[^\W\d_]|[{LETTERS}]", text))
    return "hi" if "hi" in PACKS and hindi and hindi * 2 > all_letters else None


def of_phrase(phrase, english=()):
    """The one language whose emergency list has this phrase. None for English, or if it is said in more than one."""
    found = [code for code, p in PACKS.items() if phrase in p["emergency"] + p["crisis"]]
    return found[0] if len(found) == 1 and phrase not in english else None
