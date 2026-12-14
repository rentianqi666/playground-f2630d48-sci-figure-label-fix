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
    # The well-known paths above miss distributions that ship a differently
    # named CJK face (SourceHanSans, DroidSansFallback, a distro-specific
    # Noto build...). Scan the font roots once and keep a font only when it
    # actually draws ``中`` differently from a private-use code point, so a
    # Latin-only face is never mistaken for a CJK one.
    scanned = _scan_for_font(kind)
    if scanned:
        try:
            return ImageFont.truetype(scanned, size, index=0), scanned
        except Exception:
            pass
    return ImageFont.load_default(), "<pillow-default>"


FONT_ROOTS = [
    "/usr/share/fonts",
    "/usr/local/share/fonts",
    os.path.expanduser("~/.fonts"),
    os.path.expanduser("~/.local/share/fonts"),
    "C:/Windows/Fonts",
    "/System/Library/Fonts",
    "/Library/Fonts",
]

CJK_NAME_HINTS = ("cjk", "han", "hei", "song", "sung", "kai", "ming", "wqy",
                  "droid", "source", "pingfang", "yahei", "simsun", "simhei",
                  "uming", "ukai", "arphic", "noto", "sc", "tc", "jp", "kr")

_FONT_SCAN_CACHE = {}


def _glyph_signature(font, text):
    """A cheap fingerprint of how ``font`` draws ``text`` (None when blank)."""
    try:
        mask = font.getmask(text, mode="L")
    except Exception:
        return None
    if not mask.size or mask.size[0] == 0:
        return None
    return (tuple(mask.size), bytes(mask))


def _draws_cjk(path, size=24):
    """True only when the face has a real CJK glyph, not a .notdef box."""
    _, _, ImageFont = require_pillow()
    try:
        font = ImageFont.truetype(path, size, index=0)
    except Exception:
        return False
    probe = _glyph_signature(font, "\u4e2d")
    missing = _glyph_signature(font, "\ue000")  # almost never has a glyph
    if probe is None:
        return False
    if missing is not None and probe == missing:
        return False
    return True


def _draws_latin(path, size=24):
    """True when the face has a real Latin ``A`` (a usable text face at all)."""
    _, _, ImageFont = require_pillow()
    try:
        font = ImageFont.truetype(path, size, index=0)
    except Exception:
        return False
    probe = _glyph_signature(font, "A")
    missing = _glyph_signature(font, "\ue000")
    if probe is None:
        return False
    if missing is not None and probe == missing:
        return False
    return True


def _iter_font_files():
    for root in FONT_ROOTS:
        if not os.path.isdir(root):
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            if dirpath[len(root):].count(os.sep) >= 4:
                dirnames[:] = []
            dirnames.sort()
            for name in sorted(filenames):
                if name.lower().endswith((".ttf", ".otf", ".ttc")):
                    yield os.path.join(dirpath, name)


def _scan_for_font(kind):
    """First installed font that can draw the requested script, or None."""
    kind = (kind or "auto").lower()
    if kind in _FONT_SCAN_CACHE:
        return _FONT_SCAN_CACHE[kind]
    wanted_cjk = kind == "cjk"
    found = None
    for path in _iter_font_files():
        lowered = os.path.basename(path).lower()
        if wanted_cjk:
            if not any(hint in lowered for hint in CJK_NAME_HINTS):
                continue
            if _draws_cjk(path):
                found = path
                break
        else:
            if any(hint in lowered for hint in ("cjk", "han", "hei", "song")):
                continue
            if _draws_latin(path):
                found = path
                break
    _FONT_SCAN_CACHE[kind] = found
    return found


def save_png(image, path):
    target = Path(path)
    if str(target.parent):
        target.parent.mkdir(parents=True, exist_ok=True)
    image.save(str(target))
    return str(target)
