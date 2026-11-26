"""Narration rules for the silent-avatar + voice-over mode (standard library only).

Shared by tools/validate.py and tools/silent_avatar.py:

- speech timing estimates (same rates as prompts/scriptwriter.md: ID ≈ 2.0, EN ≈ 2.3 words/s);
- `speech_leaks()`: finds anything in a *visual* prompt that would make the video model render
  speech: quoted lines, speaking/lip-sync/narration/music/subtitle requests, or narration text;
- `risky_phrases()`: discounts, scarcity, testimonials and superlatives in narration that no
  verified claim backs up.

These are best-effort text checks. They catch the common mistakes; they do not prove a render
will be silent. A person still watches every render before delivery.
"""

from __future__ import annotations

import re
from typing import Iterable, List, Optional, Sequence

SILENT_MODE = "silent_avatar_voiceover"
DEFAULT_PERFORMANCE_MODE = SILENT_MODE

DEFAULT_AUDIO_STRATEGY = {
    "avatar_speaks": False,
    "lip_sync_required": False,
    "voiceover_mode": "external_postproduction",
    "generation_audio": "none",
    "narration_source": "undecided",
}

WORDS_PER_SECOND = {"en": 2.3, "id": 2.0}
SUPPORTED_DURATION = (30.0, 50.0)  # recommended total length for this mode, seconds
HOOK_SECONDS = 3.0


def rate_for(language: str) -> float:
    return WORDS_PER_SECOND.get((language or "")[:2].lower(), 2.1)


def count_words(text: str) -> int:
    return len((text or "").split())


def sentences(text: str) -> List[str]:
    """Split narration into sentences, keeping punctuation. Never splits inside a sentence."""
    parts = re.findall(r"[^.!?…]+[.!?…]+[\"”')\]]*|[^.!?…]+$", " ".join((text or "").split()))
    return [s.strip() for s in parts if s.strip()]


def estimate_seconds(text: str, language: str) -> float:
    """Rough speaking time. The rate already includes ordinary breathing pauses."""
    return round(count_words(text) / rate_for(language), 2)


def normalize(text: str) -> str:
    """Lowercase, punctuation-free, single-spaced: used to compare narration and prompt text."""
    t = re.sub(r"[^\w\s]", " ", (text or "").lower())
    return " ".join(t.split())


def timecode(seconds: float) -> str:
    ms = int(round(max(0.0, seconds) * 1000))
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"


# --------------------------------------------------------------------------- dialogue leaks

# Requests that make a video model render speech, sound or text. A match is ignored when a negation
# comes just before it in the same clause ("she does not speak", "no music", "without talking"),
# so positive silent direction stays allowed but "no props, she talks" is still caught.
_SPEECH_TERMS = [
    ("speech", r"\b(says?|said|saying|speaks?|speaking|spoke|talks?|talking|tells?|telling|asks?|asking|explains?|explaining|announces?|narrates?|narrating|whispers?|shouts?|sings?|singing|chats?|chatting)\b"),
    ("mouthing words", r"\bmouth(s|ing)?\s+(the\s+)?words?\b"),
    ("lip-sync", r"\blip[\s-]?sync\w*\b"),
    ("dialogue", r"\bdialog(ue)?s?\b"),
    ("voice-over", r"\bvoice[\s-]?overs?\b|\bnarrat(ion|or)\b|\bvoice\b"),
    ("music", r"\bmusic(al)?\b|\bsong\b|\bsoundtrack\b|\bjingle\b"),
    ("subtitles", r"\bsubtitles?\b|\bcaptions?\b|\bon[\s-]screen text\b|\btext overlay\b"),
]
_NEGATION = re.compile(r"\b(no|not|never|without|don't|doesn't|avoid|avoids|avoiding|instead of|nor)\b", re.I)
_NEGATION_WINDOW = 4  # words before the term that may negate it
_CLAUSE = re.compile(r"[.;:!?\n,()—–]|\s-\s")
_QUOTED = re.compile(r"[\"“”]([^\"“”]+)[\"“”]")


def _ngrams(words: Sequence[str], n: int) -> Iterable[str]:
    for i in range(len(words) - n + 1):
        yield " ".join(words[i:i + n])


def brief_phrases(brief: Optional[dict]) -> List[str]:
    """Names and descriptions both the narration and the visuals may legitimately repeat."""
    if not brief:
        return []
    prod = brief.get("product", {})
    items = [brief.get("brand", {}).get("name", ""), prod.get("name", "")]
    items += prod.get("variants", []) + prod.get("visual_identity", []) + prod.get("key_features", [])
    return [re.sub(r"\([^)]*\)", " ", x) for x in items if x]


def speech_leaks(text: str, narration: Sequence[str] = (), allowed: Sequence[str] = ()) -> List[str]:
    """Reasons this visual prompt could make the avatar speak (empty list = clean).

    `allowed` phrases (product name, brand, visual identity) are removed before the narration
    overlap check, so describing the product in both places is not reported as a leak.
    """
    if not text:
        return []
    found: List[str] = []
    for q in _QUOTED.findall(text):
        if count_words(q) >= 3:
            found.append(f"quoted line “{q.strip()[:40]}” (reads as spoken dialogue)")
    for clause in _CLAUSE.split(text):
        if not clause.strip():
            continue
        for label, pattern in _SPEECH_TERMS:
            for m in re.finditer(pattern, clause, re.I):
                before = " ".join(clause[: m.start()].split()[-_NEGATION_WINDOW:])
                if _NEGATION.search(before):
                    continue
                found.append(f"asks for {label} (“{m.group(0)}” in “{clause.strip()[:60]}”)")
                break
    norm = f" {normalize(text)} "
    for phrase in sorted((normalize(a) for a in allowed), key=len, reverse=True):
        for part in re.split(r"\b(?:and|dan|or|atau)\b", phrase):
            if count_words(part) >= 2:
                norm = norm.replace(f" {part.strip()} ", " | ")
    for line in narration:
        words = normalize(line).split()
        if not words:
            continue
        if len(words) < 4:
            if len(words) >= 2 and f" {' '.join(words)} " in norm:
                found.append(f"contains narration text “{line.strip()[:40]}”")
            continue
        hit = next((g for g in _ngrams(words, 4) if f" {g} " in norm), None)
        if hit:
            found.append(f"contains narration text (“{hit}…”) — narration is a separate audio track")
    return sorted(set(found))


# --------------------------------------------------------------------------- invented claims

RISKY_PHRASES = {
    "discount or price": ["diskon", "potongan harga", "promo", "gratis ongkir", "free ongkir", "cashback", "harga spesial",
                          "murah", "discount", "on sale", "free shipping", "half price"],
    "scarcity or urgency": ["stok terbatas", "terbatas", "cuma hari ini", "hari ini aja", "hari ini saja", "buruan", "segera habis",
                            "kehabisan", "flash sale", "limited stock", "limited time", "selling out", "sold out", "last chance"],
    "personal testimonial": ["udah pakai", "sudah pakai", "udah aku pakai", "sudah saya pakai", "setelah pakai", "setelah memakai",
                             "sebulan pakai", "seminggu pakai", "berbulan-bulan", "i've been using", "i have been using", "after using"],
    "superlative or comparison": ["terbaik", "paling", "nomor satu", "nomor 1", "best", "number one", "better than"],
    "durability or protection": ["anti air", "tahan air", "waterproof", "anti gores", "tahan lama", "awet", "durable"],
    "authenticity": ["kulit asli", "genuine leather", "real leather", "100% asli", "original 100%"],
}


def risky_phrases(text: str, verified_claims: Sequence[str]) -> List[str]:
    """'<category>: <phrase>' for each risky phrase in the narration that no verified claim contains."""
    low = f" {normalize(text)} "
    backed = f" {normalize(' '.join(verified_claims))} "
    out = []
    for category, phrases in RISKY_PHRASES.items():
        for ph in phrases:
            key = f" {normalize(ph)} "
            if key.strip() and key in low and key not in backed:
                out.append(f"{category}: “{ph}”")
    return out
