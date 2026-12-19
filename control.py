"""Spoken control phrases ("stop listening", "live mode", "heavy mode" ...).

A phrase only counts when it is the whole sentence, so a real task such as
"open notepad and write about live mode" is never mistaken for a control.
"""

from __future__ import annotations

import re

_FILLER = {
    "please", "switch", "to", "go", "change", "turn", "on", "into", "start", "enable", "use",
    "the", "set", "now", "hey", "hi", "ok", "okay", "hello", "krishna", "krishn", "krish", "it",
}

_PHRASES: dict[str, str] = {
    # stop listening (go back to waiting for the wake name)
    "stop listening": "stop",
    "sleep": "stop",
    "sleep mode": "stop",
    "goodbye": "stop",
    "good bye": "stop",
    "vinadam aapu": "stop",
    "vinadam apu": "stop",
    "వినడం ఆపు": "stop",
    "వినడం ఆపండి": "stop",
    # live conversation mode (camera + screen questions)
    "live mode": "live",
    "లైవ్ మోడ్": "live",
    # computer control mode
    "action mode": "action",
    "control mode": "action",
    "యాక్షన్ మోడ్": "action",
    # heavy projects: gemini-3.5-flash straight away
    "heavy mode": "heavy",
    "heavy project": "heavy",
    "big project": "heavy",
    "pro mode": "heavy",
    "హెవీ మోడ్": "heavy",
    # normal work: gemini-3.1-flash-lite
    "normal mode": "normal",
    "light mode": "normal",
    "fast mode": "normal",
    "default mode": "normal",
    "నార్మల్ మోడ్": "normal",
}


def match_control(text: str | None) -> str | None:
    """Return 'stop', 'live', 'action', 'heavy' or 'normal' when TEXT is only a control phrase."""
    if not text:
        return None
    t = re.sub(r"[.,!?;:\"'()\[\]\u0964]", " ", text.lower())
    words = [w for w in t.split() if w not in _FILLER]
    if not words or len(words) > 3:
        return None
    return _PHRASES.get(" ".join(words))
