"""Bestie Voice Intelligence Engine (BVIE) — Audio-Synchronized Phoneme-to-Viseme Aligner (WP5).

Replaces the legacy first-letter-per-word heuristic with two truthful alignment tiers:
1. `provider_timestamps`: Maps exact neural TTS character/audio timestamps (e.g. ElevenLabs
   `/with-timestamps`) directly onto the 15 Oculus/ARKit-compatible visemes.
2. `g2p_phoneme_aligned`: Decomposes every word into phoneme-level digraphs, diphthongs,
   consonants, and punctuation pauses so the frontend can time-lock the full phoneme sequence
   against actual decoded audio duration + live Web Audio RMS amplitude.
"""
from __future__ import annotations

import re
from typing import Any

# Standard 15 visemes supported by DigitalHumanController (GLB morph targets + procedural rig)
VALID_VISEMES = frozenset({
    "sil", "PP", "FF", "TH", "DD", "kk", "CH", "SS", "nn", "RR", "aa", "E", "I", "O", "U"
})

_STAGE_DIRECTION_RE = re.compile(r"\*[^*]+\*")

# Multi-character English/clinical digraph & diphthong rules -> (phoneme_label, viseme, weight, rel_dur)
_DIGRAPH_RULES: list[tuple[str, str, str, float, float]] = [
    ("tion", "SH_N", "CH", 0.72, 1.4),
    ("sion", "ZH_N", "CH", 0.72, 1.4),
    ("ough", "AO", "O", 0.90, 1.3),
    ("igh", "AY", "aa", 0.92, 1.2),
    ("sch", "SH", "CH", 0.68, 1.1),
    ("th", "TH", "TH", 0.65, 0.9),
    ("ch", "CH", "CH", 0.72, 0.95),
    ("sh", "SH", "CH", 0.70, 0.95),
    ("ph", "F", "FF", 0.68, 0.85),
    ("wh", "W", "U", 0.78, 0.85),
    ("ng", "NG", "nn", 0.58, 0.85),
    ("ck", "K", "kk", 0.64, 0.75),
    ("qu", "KW", "U", 0.76, 0.95),
    ("ee", "IY", "I", 0.88, 1.25),
    ("ea", "IY", "I", 0.88, 1.2),
    ("oo", "UW", "U", 0.90, 1.25),
    ("ou", "AW", "O", 0.92, 1.25),
    ("ow", "OW", "O", 0.90, 1.2),
    ("oi", "OY", "O", 0.88, 1.2),
    ("oy", "OY", "O", 0.88, 1.2),
    ("ai", "EY", "E", 0.88, 1.2),
    ("ay", "EY", "E", 0.88, 1.2),
    ("ae", "IY", "E", 0.86, 1.15),  # dyspnoea / haemoptysis / hypoxaemia
    ("oe", "IY", "E", 0.86, 1.15),  # dyspnoea / tachypnoea
    ("au", "AO", "O", 0.90, 1.2),
    ("aw", "AO", "O", 0.90, 1.2),
]

_SINGLE_CHAR_MAP: dict[str, tuple[str, str, float, float]] = {
    "a": ("AA", "aa", 0.95, 1.15),
    "e": ("EH", "E", 0.85, 1.05),
    "i": ("IH", "I", 0.82, 1.0),
    "o": ("AO", "O", 0.92, 1.15),
    "u": ("UW", "U", 0.86, 1.05),
    "y": ("IY", "I", 0.80, 0.95),
    "p": ("P", "PP", 0.72, 0.75),
    "b": ("B", "PP", 0.74, 0.75),
    "m": ("M", "PP", 0.70, 0.85),
    "f": ("F", "FF", 0.68, 0.85),
    "v": ("V", "FF", 0.68, 0.85),
    "t": ("T", "DD", 0.64, 0.70),
    "d": ("D", "DD", 0.64, 0.72),
    "l": ("L", "DD", 0.66, 0.80),
    "n": ("N", "nn", 0.62, 0.80),
    "s": ("S", "SS", 0.64, 0.85),
    "z": ("Z", "SS", 0.64, 0.85),
    "c": ("K", "kk", 0.66, 0.75),
    "k": ("K", "kk", 0.66, 0.75),
    "g": ("G", "kk", 0.66, 0.75),
    "q": ("K", "kk", 0.66, 0.75),
    "x": ("KS", "SS", 0.68, 0.90),
    "j": ("JH", "CH", 0.70, 0.85),
    "r": ("R", "RR", 0.74, 0.85),
    "w": ("W", "U", 0.78, 0.85),
    "h": ("HH", "aa", 0.55, 0.65),
}

_DIGIT_WORDS: dict[str, str] = {
    "0": "zero", "1": "one", "2": "two", "3": "three", "4": "four",
    "5": "five", "6": "six", "7": "seven", "8": "eight", "9": "nine",
}


def _expand_word_for_g2p(word: str) -> str:
    lower = word.lower()
    if lower in ("spo2", "spo₂"):
        return "es pee oh two"
    if lower == "bp":
        return "bee pee"
    if lower == "hr":
        return "aitch are"
    if lower == "rr":
        return "are are"
    if lower == "iv":
        return "eye vee"
    if lower == "sbar":
        return "es bar"
    if lower == "abcde":
        return "ay bee see dee ee"
    if any(ch.isdigit() for ch in lower):
        parts = []
        for ch in lower:
            if ch in _DIGIT_WORDS:
                parts.append(_DIGIT_WORDS[ch])
            elif ch == "%":
                parts.append("percent")
            elif ch.isalpha():
                parts.append(ch)
        return " ".join(parts)
    return lower


def word_to_phoneme_visemes(word: str) -> list[tuple[str, str, float, float]]:
    """Decompose an English/medical word into a sequence of (phoneme, viseme, weight, rel_dur)."""
    clean = re.sub(r"[^a-z]", "", word.lower())
    if not clean:
        return []
    # Handle silent initial 'p' in pneumonia / pneumothorax
    if clean.startswith("pn"):
        clean = clean[1:]
    # Handle silent trailing 'e' in multi-letter words (e.g. 'breathe', 'pulse')
    if len(clean) >= 4 and clean.endswith("e") and clean[-2] not in "aeiou":
        clean = clean[:-1]

    seq: list[tuple[str, str, float, float]] = []
    i = 0
    n = len(clean)
    while i < n:
        matched = False
        for token, phoneme, viseme, weight, rel_dur in _DIGRAPH_RULES:
            if clean.startswith(token, i):
                seq.append((phoneme, viseme, weight, rel_dur))
                i += len(token)
                matched = True
                break
        if matched:
            continue
        ch = clean[i]
        # Soft 'c' before e/i/y -> SS
        if ch == "c" and i + 1 < n and clean[i + 1] in ("e", "i", "y"):
            seq.append(("S", "SS", 0.64, 0.80))
        elif ch in _SINGLE_CHAR_MAP:
            seq.append(_SINGLE_CHAR_MAP[ch])
        i += 1

    # Coarticulation dedupe: merge immediate duplicate visemes within the same word
    merged: list[tuple[str, str, float, float]] = []
    for item in seq:
        if merged and merged[-1][1] == item[1]:
            p, v, w, d = merged[-1]
            merged[-1] = (p, v, max(w, item[2]), min(1.8, d + item[3] * 0.45))
        else:
            merged.append(item)
    return merged


def align_from_provider_timestamps(character_alignment: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Build exact audio-synchronized viseme timeline from provider character timestamps."""
    if not character_alignment:
        return []

    timeline: list[dict[str, Any]] = []
    i = 0
    n = len(character_alignment)
    while i < n:
        row = character_alignment[i]
        ch = str(row.get("char") or "")
        start_ms = int(row.get("start_ms") or 0)
        end_ms = max(start_ms + 20, int(row.get("end_ms") or (start_ms + 40)))

        if ch.isspace() or ch in ",.;:!?-—":
            viseme = "sil"
            phoneme = "SIL"
            weight = 0.0
            i += 1
        else:
            # Look ahead 2 chars for digraph alignment (th/ch/sh/ph/ee/oo/ou/ai)
            pair = (ch + (str(character_alignment[i + 1].get("char") or "") if i + 1 < n else "")).lower()
            matched_pair = None
            for token, ph, vis, w, _ in _DIGRAPH_RULES:
                if len(token) == 2 and pair == token:
                    matched_pair = (ph, vis, w)
                    break
            if matched_pair and i + 1 < n:
                phoneme, viseme, weight = matched_pair
                end_ms = max(end_ms, int(character_alignment[i + 1].get("end_ms") or end_ms))
                i += 2
            else:
                low = ch.lower()
                if low in _SINGLE_CHAR_MAP:
                    phoneme, viseme, weight, _ = _SINGLE_CHAR_MAP[low]
                else:
                    phoneme, viseme, weight = ("SIL", "sil", 0.0)
                i += 1

        duration_ms = max(25, end_ms - start_ms)
        if timeline and timeline[-1]["viseme"] == viseme and start_ms <= timeline[-1]["offset_ms"] + timeline[-1]["duration_ms"] + 25:
            prev = timeline[-1]
            new_end = max(prev["offset_ms"] + prev["duration_ms"], start_ms + duration_ms)
            prev["duration_ms"] = new_end - prev["offset_ms"]
            prev["weight"] = max(prev["weight"], weight)
        else:
            timeline.append({
                "offset_ms": start_ms,
                "duration_ms": duration_ms,
                "viseme": viseme,
                "weight": round(weight, 3),
                "phoneme": phoneme,
                "alignment_source": "provider_timestamps",
            })

    last_end = (timeline[-1]["offset_ms"] + timeline[-1]["duration_ms"]) if timeline else 0
    if not timeline or timeline[-1]["viseme"] != "sil":
        timeline.append({
            "offset_ms": last_end,
            "duration_ms": 60,
            "viseme": "sil",
            "weight": 0.0,
            "phoneme": "SIL",
            "alignment_source": "provider_timestamps",
        })
    return timeline


def align_from_phonemes(
    text: str,
    *,
    speed: float = 1.0,
    target_duration_ms: int | None = None,
) -> list[dict[str, Any]]:
    """Generate a full phoneme-level viseme timeline (never a 1-viseme-per-word heuristic)."""
    spoken = _STAGE_DIRECTION_RE.sub(" ", text or "").strip()
    tokens = [t for t in re.split(r"\s+", spoken) if t]
    if not tokens:
        return [{"offset_ms": 0, "duration_ms": 60, "viseme": "sil", "weight": 0.0, "phoneme": "SIL", "alignment_source": "g2p_phoneme_aligned"}]

    base_unit_ms = 92.0 / max(0.75, min(1.25, float(speed or 1.0)))
    timeline: list[dict[str, Any]] = []
    cursor_ms = 0

    for raw_tok in tokens[:80]:
        trailing_punct = raw_tok[-1] if raw_tok and raw_tok[-1] in ",.;:!?" else ""
        expanded = _expand_word_for_g2p(raw_tok)
        for subword in expanded.split():
            phonemes = word_to_phoneme_visemes(subword)
            for phoneme, viseme, weight, rel_dur in phonemes:
                dur = max(90, int(round(base_unit_ms * rel_dur)))
                timeline.append({
                    "offset_ms": cursor_ms,
                    "duration_ms": dur,
                    "viseme": viseme,
                    "weight": round(weight, 3),
                    "phoneme": phoneme,
                    "alignment_source": "g2p_phoneme_aligned",
                })
                cursor_ms += dur
        # Short inter-word / clause breath pause
        pause_ms = 140 if trailing_punct in ".!?" else (85 if trailing_punct in ",;:" else 28)
        timeline.append({
            "offset_ms": cursor_ms,
            "duration_ms": pause_ms,
            "viseme": "sil",
            "weight": 0.0,
            "phoneme": "SIL",
            "alignment_source": "g2p_phoneme_aligned",
        })
        cursor_ms += pause_ms

    # Optionally time-scale to exact measured audio duration
    if target_duration_ms and target_duration_ms > 0 and cursor_ms > 0:
        scale = float(target_duration_ms) / float(cursor_ms)
        for frame in timeline:
            frame["offset_ms"] = int(round(frame["offset_ms"] * scale))
            frame["duration_ms"] = max(20, int(round(frame["duration_ms"] * scale)))

    return timeline


def build_synchronized_viseme_payload(
    *,
    text: str,
    character_alignment: list[dict[str, Any]] | None = None,
    speed: float = 1.0,
    target_duration_ms: int | None = None,
) -> dict[str, Any]:
    """Return synchronized visemes + truthful metadata describing the active alignment tier."""
    if character_alignment:
        timeline = align_from_provider_timestamps(character_alignment)
        method = "provider_timestamps"
    else:
        timeline = align_from_phonemes(text, speed=speed, target_duration_ms=target_duration_ms)
        method = "g2p_audio_envelope_sync"

    total_ms = (timeline[-1]["offset_ms"] + timeline[-1]["duration_ms"]) if timeline else 0
    return {
        "viseme_timeline": timeline,
        "alignment_method": method,
        "estimated_duration_ms": total_ms,
        "frame_count": len(timeline),
    }
