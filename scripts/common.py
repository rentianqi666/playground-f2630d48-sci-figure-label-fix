"""Shared helpers for the figure-label editing skill.

Only the standard library is mandatory. Pillow is imported lazily so the
contract / audit helpers still work on a machine without an imaging library.
"""

from __future__ import annotations

import json
import os
import unicodedata
from pathlib import Path

# --------------------------------------------------------------------------
# JSON helpers
# --------------------------------------------------------------------------


def load_json(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def save_json(path, obj):
    target = Path(path)
    if str(target.parent):
        target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "w", encoding="utf-8") as handle:
        json.dump(obj, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def first_key(mapping, names, default=None):
    """Return the first present, non-empty value among ``names``."""
    if not isinstance(mapping, dict):
        return default
    for name in names:
        if name in mapping:
            value = mapping[name]
            if value is not None and value != "" and value != [] and value != {}:
                return value
    return default


# --------------------------------------------------------------------------
# Text classification
# --------------------------------------------------------------------------


def is_cjk(char):
    if not char:
        return False
    code = ord(char)
    if 0x4E00 <= code <= 0x9FFF:      # CJK unified ideographs
        return True
    if 0x3400 <= code <= 0x4DBF:      # extension A
        return True
    if 0xF900 <= code <= 0xFAFF:      # compatibility ideographs
        return True
    if 0x3000 <= code <= 0x303F:      # CJK punctuation
        return True
    if 0xFF00 <= code <= 0xFF60:      # fullwidth forms
        return True
    return False


def has_cjk(text):
    return any(is_cjk(ch) for ch in text)


def script_of(text):
    """Classify the dominant script of ``text``: cjk, latin or mixed."""
    cjk = has_cjk(text)
    latin = any("a" <= ch.lower() <= "z" for ch in text)
    if cjk and latin:
        return "mixed"
    if cjk:
        return "cjk"
    return "latin"


def display_width(text):
    total = 0
    for char in text:
        total += 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1
    return total


# --------------------------------------------------------------------------
# Pillow plumbing
# --------------------------------------------------------------------------


def require_pillow():
    try:
        from PIL import Image, ImageDraw, ImageFont  # noqa: F401
    except Exception as exc:  # pragma: no cover - environment dependent
        raise SystemExit(
            "Pillow is required for the deterministic render path.\n"
            "Install it with:  python3 -m pip install --quiet pillow\n"
            "If the runtime is offline, use the model-edit fallback in\n"
            "SKILL.md (S3-B) instead and report render_path='model_edit'.\n"
            "original import error: %s" % (exc,)
        )
    from PIL import Image, ImageDraw, ImageFont

    return Image, ImageDraw, ImageFont


# Collections (.ttc) need an explicit face index; plain files do not.
CJK_FONTS = [
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 0),
    ("/usr/share/fonts/opentype/noto/NotoSansCJKsc-Regular.otf", 0),
    ("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc", 0),
    ("/usr/share/fonts/truetype/wqy/wqy-microhei.ttc", 0),
    ("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", 0),
    ("/usr/share/fonts/truetype/arphic/uming.ttc", 0),
    ("C:/Windows/Fonts/msyh.ttc", 0),
    ("C:/Windows/Fonts/msyhl.ttc", 0),
    ("C:/Windows/Fonts/simhei.ttf", 0),
    ("C:/Windows/Fonts/simsun.ttc", 0),
    ("/System/Library/Fonts/PingFang.ttc", 0),
]

LATIN_FONTS = [
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 0),
    ("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf", 0),
    ("/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf", 0),
    ("C:/Windows/Fonts/arial.ttf", 0),
    ("C:/Windows/Fonts/times.ttf", 0),
    ("/System/Library/Fonts/Supplemental/Arial.ttf", 0),
]

MONO_FONTS = [
    ("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", 0),
    ("C:/Windows/Fonts/consola.ttf", 0),
]


def _candidate_list(kind, prefer):
    kind = (kind or "auto").lower()
    prefer = (prefer or "").lower()
    if kind == "cjk":
        ordered = list(CJK_FONTS)
    elif kind == "mono":
        ordered = list(MONO_FONTS)
    else:
        ordered = list(LATIN_FONTS) + list(CJK_FONTS)
    if prefer == "serif":
        serif = [
            item for item in ordered
            if "serif" in item[0].lower() or "times" in item[0].lower() or "song" in item[0].lower()
        ]
        rest = [item for item in ordered if item not in serif]
        ordered = serif + rest
    return ordered


def resolve_font(kind="auto", size=24, prefer=""):
    """Return ``(font, path)`` for the requested script family.

    Falls back to Pillow's bundled bitmap font, which cannot be scaled; the
    caller records that fallback in the audit so the limitation stays visible.
    """
    _, _, ImageFont = require_pillow()
    for path, index in _candidate_list(kind, prefer):
        if not os.path.exists(path):
            continue
        try:
            return ImageFont.truetype(path, size, index=index), path
        except Exception:
            continue
    return ImageFont.load_default(), "<pillow-default>"


def save_png(image, path):
    target = Path(path)
    if str(target.parent):
        target.parent.mkdir(parents=True, exist_ok=True)
    image.save(str(target))
    return str(target)
