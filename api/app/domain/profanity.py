import re
import unicodedata

_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "@": "a", "$": "s"})

# Clear Brazilian Portuguese profanity, matched as whole words only so "computador" or "putrefato"
# never trigger. This is a safety net next to the LLM, not a replacement: it only knows these words.
_WORDS = (
    "merda", "bosta", "porra", "caralho", "carai", "foda", "fodido", "fodida", "foder", "fodase",
    "puta", "putaria", "cuzao", "buceta", "arrombado", "arrombada", "vsf", "vtnc", "pqp",
)


def _normalize(text: str) -> str:
    """Lowercase, strip accents, undo common leetspeak and collapse repeated letters ("meeerda" -> "merda")."""
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"([a-z])\1+", r"\1", plain.lower().translate(_LEET))


_PATTERN = re.compile(r"\b(" + "|".join(sorted({_normalize(w) for w in _WORDS}, key=len, reverse=True)) + r")s?\b")


def find_profanity(text: str) -> str | None:
    """The profane word found in the text (normalized), or None."""
    match = _PATTERN.search(_normalize(text))
    return match.group(1) if match else None
