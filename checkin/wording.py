"""Hides swear words. The AI still reads the real reply, so "I feel like s***" counts
as an answer. Everything shown on screen or saved goes through clean().
"""
import re

# The web page uses this same pattern, so keep to parts that JavaScript also understands.
SWEARS = (
    r"\b(?:(?:mother|mutha)?f+(?:u+c*|c|[*@#u]+c?)k+(?:s|ed|er|ers|in|ing|face|wit)?|(?:bull|horse|dip)?sh+i+t+(?:s|e|ty|ting|head|hole|show|load|loads)?|"
    r"b+i+t+c+h+(?:es|y|ing)?|(?:ass|arse)(?:es|hole|holes)?|(?:dumb|jack|bad|smart)ass|bastards?|cunts?|dick(?:s|head|heads)?|"
    r"piss(?:ed|ing|es)?|crap(?:s|py)?|(?:god)?damn(?:ed|it)?|wank(?:er|ers)?|bollocks|twats?|slut(?:s|ty)?|whores?|wtf|"
    # Spanish, French, and Hindi in English letters
    r"mierdas?|put[ao]s?|joder|jodid[ao]s?|cabr[oó]n(?:es)?|pendej[ao]s?|merde|putain|conn(?:ard|asse)s?|salopes?|bordel|"
    r"chutiy[ae]|(?:mada|bhen|behen|bahen)r?ch?od|gaandu?|gandu|harami|bakchod)\b|"
    r"(?:चूतिय[ाे]|मादरचोद|भेनचोद|बहनचोद|भोसड़ी|गांडू|गाँडू|हरामी|हरामज़ादा|हरामजादा)"
)
_swear = re.compile(SWEARS, re.IGNORECASE)


def swears(text):
    return bool(_swear.search(text))


def clean(thing):
    """Keep the first letter and star out the rest. Works on text, lists and dictionaries."""
    if isinstance(thing, str):
        return _swear.sub(lambda m: m.group()[0] + "*" * (len(m.group()) - 1), thing)
    if isinstance(thing, dict):
        return {k: clean(v) for k, v in thing.items()}
    if isinstance(thing, list):
        return [clean(v) for v in thing]
    return thing
