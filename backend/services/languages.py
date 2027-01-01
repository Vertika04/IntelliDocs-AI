"""The 20 supported languages, honest support tiers, script detection and output sanity checks.

Tiers describe how much support a typical small open-source multilingual model has for the language.
They are NOT benchmark results; they are a conservative guide. See README → Translation quality.
"""
from __future__ import annotations

from dataclasses import dataclass

SCRIPTS: dict[str, list[tuple[int, int]]] = {
    "Latin": [(0x41, 0x5A), (0x61, 0x7A), (0xC0, 0x24F)],
    "Devanagari": [(0x900, 0x97F), (0xA8E0, 0xA8FF)],
    "Bengali": [(0x980, 0x9FF)],
    "Gurmukhi": [(0xA00, 0xA7F)],
    "Gujarati": [(0xA80, 0xAFF)],
    "Odia": [(0xB00, 0xB7F)],
    "Tamil": [(0xB80, 0xBFF)],
    "Telugu": [(0xC00, 0xC7F)],
    "Kannada": [(0xC80, 0xCFF)],
    "Malayalam": [(0xD00, 0xD7F)],
    "Arabic": [(0x600, 0x6FF), (0x750, 0x77F), (0xFB50, 0xFDFF), (0xFE70, 0xFEFF)],
    "Ol Chiki": [(0x1C50, 0x1C7F)],
    "Meitei Mayek": [(0xABC0, 0xABFF), (0xAAE0, 0xAAFF)],
}

SUPPORTED, LIMITED, EXPERIMENTAL = "supported", "limited", "experimental"

TIER_TEXT = {
    SUPPORTED: "Widely covered by multilingual open models. Quality still depends on model size - review important text.",
    LIMITED: "Weaker support in small models. Expect mistakes and review carefully.",
    EXPERIMENTAL: ("Little or no reliable support in small open models. Output is likely to be inaccurate, "
                   "partly untranslated or in the wrong script. You must acknowledge this to continue."),
}


@dataclass(frozen=True)
class Language:
    code: str
    name: str
    native: str
    scripts: tuple[str, ...]
    tier: str

    def as_dict(self) -> dict:
        return {"code": self.code, "name": self.name, "native": self.native,
                "scripts": list(self.scripts), "tier": self.tier, "note": TIER_TEXT[self.tier]}


LANGUAGES: list[Language] = [
    Language("hi", "Hindi", "हिन्दी", ("Devanagari",), SUPPORTED),
    Language("en", "English", "English", ("Latin",), SUPPORTED),
    Language("bn", "Bengali", "বাংলা", ("Bengali",), SUPPORTED),
    Language("te", "Telugu", "తెలుగు", ("Telugu",), SUPPORTED),
    Language("mr", "Marathi", "मराठी", ("Devanagari",), SUPPORTED),
    Language("ta", "Tamil", "தமிழ்", ("Tamil",), SUPPORTED),
    Language("ur", "Urdu", "اردو", ("Arabic",), SUPPORTED),
    Language("gu", "Gujarati", "ગુજરાતી", ("Gujarati",), SUPPORTED),
    Language("kn", "Kannada", "ಕನ್ನಡ", ("Kannada",), SUPPORTED),
    Language("ml", "Malayalam", "മലയാളം", ("Malayalam",), SUPPORTED),
    Language("or", "Odia", "ଓଡ଼ିଆ", ("Odia",), LIMITED),
    Language("pa", "Punjabi", "ਪੰਜਾਬੀ", ("Gurmukhi",), SUPPORTED),
    Language("as", "Assamese", "অসমীয়া", ("Bengali",), LIMITED),
    Language("sa", "Sanskrit", "संस्कृतम्", ("Devanagari",), LIMITED),
    Language("ks", "Kashmiri", "کٲشُر", ("Arabic", "Devanagari"), EXPERIMENTAL),
    Language("kok", "Konkani", "कोंकणी", ("Devanagari",), EXPERIMENTAL),
    Language("mni", "Manipuri (Meitei)", "ꯃꯦꯇꯦꯏ", ("Meitei Mayek", "Bengali"), EXPERIMENTAL),
    Language("brx", "Bodo", "बर'", ("Devanagari",), EXPERIMENTAL),
    Language("doi", "Dogri", "डोगरी", ("Devanagari",), EXPERIMENTAL),
    Language("sat", "Santali", "ᱥᱟᱱᱛᱟᱲᱤ", ("Ol Chiki",), EXPERIMENTAL),
]
BY_CODE = {l.code: l for l in LANGUAGES}

_SCRIPT_DEFAULT_LANG = {
    "Latin": "en", "Devanagari": "hi", "Bengali": "bn", "Gurmukhi": "pa", "Gujarati": "gu", "Odia": "or",
    "Tamil": "ta", "Telugu": "te", "Kannada": "kn", "Malayalam": "ml", "Arabic": "ur",
    "Ol Chiki": "sat", "Meitei Mayek": "mni",
}


def get(code: str) -> Language | None:
    return BY_CODE.get(code)


def script_of(ch: str) -> str | None:
    cp = ord(ch)
    for name, ranges in SCRIPTS.items():
        for lo, hi in ranges:
            if lo <= cp <= hi:
                return name
    return None


def script_counts(text: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for ch in text:
        if ch.isalpha():
            s = script_of(ch)
            if s:
                counts[s] = counts.get(s, 0) + 1
    return counts


def detect_language(text: str) -> tuple[str, str]:
    """Script-based guess -> (language code, human explanation). Approximate: several languages share a script."""
    counts = script_counts(text[:20000])
    if not counts:
        return "en", "No letters found - assuming English."
    script = max(counts, key=counts.get)
    code = _SCRIPT_DEFAULT_LANG[script]
    shared = [l.name for l in LANGUAGES if script in l.scripts]
    note = f"Detected {script} script."
    if len(shared) > 1:
        note += f" This script is shared by {', '.join(shared)}; assumed {BY_CODE[code].name}. Choose the source language manually if wrong."
    return code, note


def script_match_ratio(text: str, language: Language) -> float:
    """Fraction of letters in `text` written in one of the language's expected scripts."""
    counts = script_counts(text)
    total = sum(counts.values())
    if not total:
        return 0.0
    return sum(counts.get(s, 0) for s in language.scripts) / total
