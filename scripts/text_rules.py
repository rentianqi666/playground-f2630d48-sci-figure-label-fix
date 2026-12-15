"""Scientific typography rules: symbols, units, spacing, and term integrity.

The rules are deliberately conservative. They normalise *representation*
(micro sign, minus sign, degree sign, multiplication sign, spacing between a
number and its unit) and never translate, re-word, or shorten a scientific
statement. Anything a rule cannot decide becomes a warning instead of a
silent rewrite.
"""

from __future__ import annotations

import re
import unicodedata

MICRO_SIGN = "\u00b5"        # MICRO SIGN, the correct glyph in units
MINUS_SIGN = "\u2212"        # MINUS SIGN, correct in numeric ranges
DEGREE_SIGN = "\u00b0"
TIMES_SIGN = "\u00d7"
NBSP = "\u00a0"

# Words that carry scientific meaning. Dropping one changes the claim, so a
# shortening pass must never remove them.
PROTECTED_QUALIFIERS = (
    "approximately", "approx.", "about", "around", "roughly", "nearly",
    "significant", "significantly", "non-significant", "not significant",
    "in vitro", "in vivo", "ex vivo", "in situ",
    "mean", "median", "s.d.", "sd", "s.e.", "sem", "95% ci", "confidence interval",
    "relative", "normalized", "normalised", "absolute", "log10", "log2", "ln",
    "predicted", "observed", "simulated", "measured", "estimated", "fitted",
    "wild-type", "wild type", "knockout", "control", "treated", "untreated",
    "mock", "vehicle", "baseline", "corrected", "uncorrected",
    "\u7ea6", "\u8fd1\u4f3c", "\u663e\u8457", "\u4e0d\u663e\u8457",
    "\u5e73\u5747", "\u4e2d\u4f4d", "\u76f8\u5bf9", "\u7edd\u5bf9",
    "\u5f52\u4e00\u5316", "\u9884\u6d4b", "\u5b9e\u6d4b", "\u6a21\u62df",
    "\u4f30\u8ba1", "\u62df\u5408", "\u5bf9\u7167", "\u5904\u7406",
    "\u672a\u5904\u7406", "\u57fa\u7ebf", "\u4f53\u5916", "\u4f53\u5185",
    "\u91ce\u751f\u578b", "\u6572\u9664",
)

_UNIT_PATTERN = (
    "mg|kg|\u00b5g|ug|ng|pg|g|mol|mmol|\u00b5mol|umol|nmol|"
    "L|mL|ml|\u00b5L|uL|dL|cL|M|mM|\u00b5M|uM|nM|pM|"
    "m|cm|mm|\u00b5m|um|nm|pm|km|"
    "s|ms|\u00b5s|us|ns|min|h|hr|d|"
    "V|mV|kV|A|mA|\u00b5A|uA|W|kW|mW|"
    "Hz|kHz|MHz|GHz|"
    "Pa|kPa|MPa|GPa|bar|mbar|"
    "K|Da|kDa|bp|kb|ppm|ppb|"
    "lux|lx|cd|rad|sr|"
    "cal|kcal|J|kJ|eV|keV|MeV|"
    "N|mN|\u00b5N|uN|"
    "T|mT|\u00b5T|uT|"
    "C|F|S|H|"
    "rpm"
)

_UNIT_AFTER_NUMBER = re.compile(
    r"(?<=\d)[ \t]+(?=(?:" + _UNIT_PATTERN + r")\b)"
)

_BARE_U_MICRO = re.compile(r"(?<![\w\u00b5])u(?=(?:g|L|l|M|m|s|A|T|N)\b)")


def normalize_symbols(text):
    """Fix symbol representation without touching wording. Returns (text, notes)."""
    notes = []
    original = text

    # 1. A hyphen used as a minus sign inside a numeric range.
    text_new = re.sub(r"(?<=\d)-(?=\d)", MINUS_SIGN, text)
    if text_new != text:
        notes.append("hyphen_to_minus")
        text = text_new

    # 2. Degree sign typed as a superscript o, an ordinal or the word "deg".
    #    A following "C" is kept and joined ("37 deg C" -> "37°C"), which is
    #    the canonical form the skill documents.
    def _degree(match):
        unit = match.group("unit") or ""
        return DEGREE_SIGN + unit

    text_new = re.sub(r"(?<=\d)[ \t]*(?:deg\b|\u00ba|\u02da)[ \t]*(?P<unit>C\b)?",
                      _degree, text)
    if text_new != text:
        notes.append("degree_sign_normalized")
        text = text_new

    # 3. Multiplication sign typed as a lowercase x between values.
    text_new = re.sub(r"(?<=\d)[ \t]*[x\u00d7][ \t]*(?=\d)", TIMES_SIGN, text)
    if text_new != text:
        notes.append("times_sign_normalized")
        text = text_new

    # 4. Bare "u" where the micro sign belongs (uL -> u with a micro sign),
    #    never inside a longer word.
    text_new = _BARE_U_MICRO.sub(MICRO_SIGN, text)
    if text_new != text:
        notes.append("micro_sign_normalized")
        text = text_new

    # 5. Greek letter spelled out in a unit position.
    text_new = re.sub(
        r"\b(?:micro|mu)[ \t]*(?=(?:g|L|l|M|m|s)\b)",
        MICRO_SIGN, text, flags=re.IGNORECASE,
    )
    if text_new != text:
        notes.append("mu_word_to_micro_sign")
        text = text_new

    # 6. Collapse spaces introduced by the steps above.
    text_new = re.sub(r"[ \t]{2,}", " ", text)
    if text_new != text:
        notes.append("spaces_collapsed")
        text = text_new

    # 7. A non-breaking space keeps "5 mg" together while wrapping. Applied
    #    only where a space already exists, so the pair stays one token.
    text_new = _UNIT_AFTER_NUMBER.sub(NBSP, text)
    if text_new != text:
        notes.append("unit_nbsp")
        text = text_new

    if text != original and not notes:
        notes.append("changed")
    return text, notes


def lint_text(text):
    """Warnings about representation problems still present in ``text``."""
    warnings = []
    if re.search(r"\d[ \t]*-[ \t]*\d", text):
        warnings.append("numeric range uses a hyphen instead of a minus sign")
    if re.search(r"(?<![\w\u00b5])u[ \t]?(?:L|g|M|m)\b", text):
        warnings.append("ASCII 'u' used where the micro sign is expected")
    if re.search(r"\bdeg\b|\u00ba|\u02da", text):
        warnings.append("degree sign written as 'deg' or an ordinal")
    if re.search(r"\d[ \t]*x[ \t]*\d", text):
        warnings.append("lowercase 'x' used as a multiplication sign")
    if re.search(r" {2,}", text):
        warnings.append("repeated spaces")
    for char in text:
        if unicodedata.category(char) == "Cc":
            warnings.append("control character in label")
            break
    if text != text.strip():
        warnings.append("leading or trailing whitespace")
    return warnings


def dropped_qualifiers(before, after):
    """Terms present in ``before`` but missing from ``after`` that must survive."""
    missing = []
    low_before = before.lower()
    low_after = after.lower()
    for term in PROTECTED_QUALIFIERS:
        if term in low_before and term not in low_after:
            missing.append(term)
    return missing


def check_pair_integrity(before, after):
    """Guard the rule: never shorten a label by deleting a scientific qualifier."""
    missing = dropped_qualifiers(before, after)
    number_lost = bool(re.search(r"\d", before)) and not re.search(r"\d", after)
    return {
        "ok": not missing and not number_lost,
        "dropped_qualifiers": missing,
        "number_lost": number_lost,
    }


def contains_script(text, script):
    if script == "cjk":
        return any("\u4e00" <= ch <= "\u9fff" for ch in text)
    if script == "latin":
        return any("a" <= ch.lower() <= "z" for ch in text)
    return False


def count_script_chars(text, script):
    if script == "cjk":
        return sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    if script == "latin":
        return sum(1 for ch in text if "a" <= ch.lower() <= "z")
    return 0
