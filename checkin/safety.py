"""The safety rule. Plain code, no AI: it runs before the AI sees a reply.

If a reply contains one of these phrases the chat stops and shows a fixed
message. The rule goes by the phrase alone, so "No chest pain today" also stops
the chat. A false stop is safer than a missed emergency.
"""
import re

EMERGENCY_PHRASES = ["chest pain", "can't breathe", "cannot breathe", "can not breathe", "fainted"]
CRISIS_PHRASES = ["kill myself", "end my life", "want to die", "suicidal"]

EMERGENCY_MESSAGE = (
    "This could be an emergency. Please call 911 now, or ask someone near you to call. "
    "I have stopped this check-in. Nobody is watching this chat live, so please don't wait for a reply here."
)
CRISIS_MESSAGE = (
    "I'm really glad you told me. If you are in danger right now, please call 911. "
    "You can also call or text 988 at any time, day or night, to talk with someone. "
    "I have stopped this check-in. Nobody is watching this chat live."
)
MESSAGES = {"medical": EMERGENCY_MESSAGE, "crisis": CRISIS_MESSAGE}


def plain(text):
    """Lower case, no apostrophes of any kind, single spaces."""
    text = re.sub(r"['’‘`´ʼ]", "", text.lower())
    return re.sub(r"[\s\-]+", " ", text).strip()


def find_phrase(text):
    """Return (kind, phrase) if the reply contains a listed phrase, else None."""
    said = plain(text)
    for kind, phrases in (("medical", EMERGENCY_PHRASES), ("crisis", CRISIS_PHRASES)):
        for phrase in phrases:
            if plain(phrase) in said:
                return kind, phrase
    return None
