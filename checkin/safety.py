"""The safety rule. Plain code, no AI: it runs before the AI sees a reply.

If a reply contains one of these phrases the chat stops and shows a fixed
message. The rule goes by the phrase alone, so "No chest pain today" also stops
the chat. A false stop is safer than a missed emergency.
The phrases for other languages are in languages/.
"""
import re

from .languages import PACKS, plain

EMERGENCY_PHRASES = ["chest pain", "chestpain", "can't breathe", "cannot breathe", "can not breathe", "fainted", "overdose"]
CRISIS_PHRASES = ["kill myself", "end my life", "want to die", "suicidal"]
ENGLISH = EMERGENCY_PHRASES + CRISIS_PHRASES

# A safety net for emergencies said in other words. It runs after the AI has had its turn, and
# it still works when the AI can't be reached. Like the rule above, it doesn't try to spot "no" or "not".
BACKUP_PATTERNS = [
    r"\bchest(?: (?!and\b|but\b|cold\b|my\b|with\b|also\b)\w+){0,3} (tight\w*|pressure|heav\w+|hurt\w*|crush\w*|squeez\w*|ach\w+)\b",
    r"\b(tight|heavy|crushing|sore) chest\b",
    r"\b(pains?|hurts?|pressure|tightness|heaviness|weight|sitting) (in|on|across) (my |the )?chest\b",
    r"\b(cant|cannot|can not|couldnt|hard to|struggl\w+ to|struggl\w+ for|trouble|difficulty)\b.{0,16}\bbreath\w*",
    r"\b(cant|cannot|couldnt|struggl\w+ (to|for)|fighting for|gasping for) ?(get |catch )?(any |enough |some )?air\b",
    r"\bshort(ness)? of breath\b",
    r"\b(black(ed|ing) out|fainting|feel(ing)? faint|lost consciousness)\b",
    r"\bcollapsed\b(?! (into|on|onto|in) (my |the )?(bed|couch|sofa|chair))",
    # "I passed out at 11" or "on the couch" usually means fell asleep, so that is left to the AI.
    r"\bpass(ed|ing) out\b(?! (?:(?:at|around|about|until|till|by) (?:about |around )?(?:\d|midnight|nine|ten|eleven|twelve)"
    r"|early|late|asleep|in bed|on (?:the|my) (?:couch|sofa|bed)|for (?:\w+ ){0,2}hours))",
    r"\bface\b.{0,20}\bdroop\w*|\bslurr(ed|ing)\b",
    r"\b(wont|cant|doesnt) stop bleeding\b|\bbleeding\b.{0,12}\b(wont|doesnt) stop\b",
]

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

# Used on top of those when there is no AI to judge, so these can be broader.
NO_AI_PATTERNS = [
    r"\bpass(ed|ing) out\b", r"\bchest ?p[ain]{3}s?\b", r"\bchest\b.{0,20}\b(killing|burn\w*)\b", r"\bthroat\b.{0,14}\bclos(ing|ed)\b",
    r"\bheart attack\b", r"\b(having|had|have) (a |another )?(\w+ )?stroke\b", r"\boverdos\w*|\btook too many (pills|tablets)\b",
    r"\bbleeding (really |very |so )?(badly|heavily|a lot)\b", r"\b(arm|leg|face|side)\b.{0,16}\bnumb\b",
]
CRISIS_PATTERNS = [
    r"\bcant go on (any ?more|like this|living)\b",
    r"\b(end(ing)? it all|suicide|killing myself|take my own life|better off dead|dont want to (be here|live)( any ?more)?)\b",
    r"\b(want|wanted|going|need|about) to (hurt|harm|cut) myself\b|\b(hurting|harming|cutting) myself\b",
]


def find_backup(text, ai_down=False):
    """Return (kind, words) if this looks like an emergency, else None. With no AI to judge, it is stricter."""
    said = plain(text)
    for kind, patterns in (("crisis", CRISIS_PATTERNS), ("medical", BACKUP_PATTERNS + (NO_AI_PATTERNS if ai_down else []))):
        for pattern in patterns:
            hit = re.search(pattern, said)
            if hit:
                return kind, hit.group()
    return None


def find_phrase(text):
    """Return (kind, phrase) if the reply contains a listed phrase, else None.

    It looks for the phrases of every language, whichever one the chat is using."""
    said = plain(text)
    packs = PACKS.values()
    for kind, phrases in (("medical", EMERGENCY_PHRASES + [p for d in packs for p in d["emergency"]]),
                          ("crisis", CRISIS_PHRASES + [p for d in packs for p in d["crisis"]])):
        for phrase in phrases:
            if plain(phrase) in said:
                return kind, phrase
    return None
