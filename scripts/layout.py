"""Wrapping, fitting and placement for figure labels.

Pure functions; measurement is injected as a callable so the unit tests can run
without Pillow. Import works both as ``import layout`` (flat scripts dir on
sys.path) and as ``scripts.layout``.
"""

from __future__ import annotations

try:  # flat import when run as a script
    from common import is_cjk
except ImportError:  # pragma: no cover - package import
    from .common import is_cjk

# A line may not begin with these (Chinese 禁则 / no-line-start set).
NO_LINE_START = set(
    "\u3002\uff0c\u3001\uff1b\uff1a\uff01\uff1f\uff09\u300b\u300d\u300f\u3011"
    "\uff3d\uff5d\u3015\u3009\u3017\u2026\u2014\uff63\uff60"
    ".,;:!?)]}%\u2030\u2033\u2032\u00b7"
)

# A line may not end with these (opening brackets / dashes).
NO_LINE_END = set(
    "\uff08\u300a\u300c\u300e\u3010\uff3b\uff5b\u3014\u3008([{"
    "\u2014-"
)

SPACE_CHARS = set(" \t\u00a0\u3000")


def tokenize(text):
    """Split into wrap tokens: CJK per character, Latin per word, spaces kept."""
    tokens = []
    buffer = []

    def flush():
        if buffer:
            tokens.append("".join(buffer))
            buffer.clear()

    for char in text:
        if char in SPACE_CHARS:
            flush()
            tokens.append(char)
        elif is_cjk(char):
            flush()
            tokens.append(char)
        else:
            buffer.append(char)
    flush()
    return tokens


def _apply_kinsoku(lines):
    """Repair line breaks that violate the no-start / no-end rules."""
    if len(lines) < 2:
        return lines
    result = list(lines)
    index = 0
    while index < len(result) - 1:
        current = result[index]
        following = result[index + 1]
        # A following line must not start with a closing punctuation mark.
        while following and following[0] in NO_LINE_START:
            current += following[0]
            following = following[1:]
        # A finished line must not end with an opening bracket.
        while current and current[-1] in NO_LINE_END and len(current) > 1:
            following = current[-1] + following
            current = current[:-1]
        result[index] = current
        result[index + 1] = following
        index += 1
    return [line for line in result if line != ""]


def wrap_text(text, measure, max_width, break_long_words=True):
    """Greedy wrap with CJK-safe tokenisation and kinsoku repair.

    ``measure(candidate)`` returns the width in pixels of a candidate line.
    """
    if not text:
        return [""]
    manual = text.split("\n")
    if len(manual) > 1:
        lines = []
        for part in manual:
            lines.extend(wrap_text(part, measure, max_width, break_long_words))
        return lines

    tokens = tokenize(text)
    lines = []
    current = ""
    for token in tokens:
        candidate = current + token
        if current and measure(candidate) > max_width:
            lines.append(current.rstrip(" "))
            current = token.lstrip(" ") if token in SPACE_CHARS else token
            if break_long_words and measure(current) > max_width:
                piece = ""
                for char in current:
                    if piece and measure(piece + char) > max_width:
                        lines.append(piece)
                        piece = char
                    else:
                        piece += char
                current = piece
        else:
            current = candidate
    if current.strip():
        lines.append(current.rstrip(" "))
    lines = _apply_kinsoku([line for line in lines if line.strip()])
    return lines or [text]


def fit_text(text, measure, max_width, max_height, start_size, min_size=8,
             line_height=1.18):
    """Shrink the font until the wrapped block fits; returns a plan dict."""
    start_size = max(int(round(start_size)), 1)
    min_size = max(int(round(min_size)), 1)
    size = start_size
    while size >= min_size:
        lines = wrap_text(text, lambda candidate, s=size: measure(candidate, s), max_width)
        block_width = max([measure(line, size) for line in lines] or [0])
        block_height = len(lines) * size * line_height
        if block_width <= max_width and block_height <= max_height:
            return {
                "lines": lines,
                "size": size,
                "width": block_width,
                "height": block_height,
                "line_height": line_height,
                "fits": True,
                "shrunk": size < start_size,
                "min_size_floor_hit": False,
            }
        size -= 1

    lines = wrap_text(text, lambda candidate: measure(candidate, min_size), max_width)
    block_width = max([measure(line, min_size) for line in lines] or [0])
    block_height = len(lines) * min_size * line_height
    return {
        "lines": lines,
        "size": min_size,
        "width": block_width,
        "height": block_height,
        "line_height": line_height,
        "fits": False,
        "shrunk": True,
        "min_size_floor_hit": True,
    }


def plan_bilingual(primary, secondary, measure, max_width, max_height,
                   start_size, min_size=8, line_height=1.18,
                   secondary_scale=0.88, gap_ratio=0.14):
    """Stack a primary line above a secondary line and fit both together."""
    start_size = max(int(round(start_size)), 1)
    min_size = max(int(round(min_size)), 1)
    size = start_size
    while size >= min_size:
        secondary_size = max(int(round(size * secondary_scale)), min_size)
        primary_fit = fit_text(
            primary, measure, max_width, max_height * 0.62,
            size, min_size=min_size, line_height=line_height,
        )
        secondary_fit = fit_text(
            secondary, measure, max_width, max_height * 0.38,
            secondary_size, min_size=min_size, line_height=line_height,
        )
        gap = max(int(round(size * gap_ratio)), 2)
        total = primary_fit["height"] + gap + secondary_fit["height"]
        widest = max(primary_fit["width"], secondary_fit["width"])
        if total <= max_height and widest <= max_width:
            return {
                "size": size,
                "gap": gap,
                "width": widest,
                "height": total,
                "fits": True,
                "blocks": [
                    {"role": "primary", **primary_fit},
                    {"role": "secondary", **secondary_fit},
                ],
            }
        size -= 1

    return {
        "size": min_size,
        "gap": 2,
        "width": max_width,
        "height": max_height,
        "fits": False,
        "blocks": [
            {"role": "primary", **fit_text(primary, measure, max_width, max_height * 0.62,
                                           min_size, min_size=min_size, line_height=line_height)},
            {"role": "secondary", **fit_text(secondary, measure, max_width, max_height * 0.38,
                                             min_size, min_size=min_size, line_height=line_height)},
        ],
    }


def place(bbox, block_width, block_height, align="center", valign="center"):
    """Return the top-left corner of a block placed inside ``bbox``."""
    x0, y0, x1, y1 = bbox
    width = max(x1 - x0, 1)
    height = max(y1 - y0, 1)
    if align == "left":
        x = x0
    elif align == "right":
        x = x1 - block_width
    else:
        x = x0 + (width - block_width) / 2.0
    if valign == "top":
        y = y0
    elif valign == "bottom":
        y = y1 - block_height
    else:
        y = y0 + (height - block_height) / 2.0
    return int(round(x)), int(round(y))


def boxes_overlap(first, second, padding=0):
    ax0, ay0, ax1, ay1 = first
    bx0, by0, bx1, by1 = second
    return not (
        ax1 + padding <= bx0
        or bx1 + padding <= ax0
        or ay1 + padding <= by0
        or by1 + padding <= ay0
    )
