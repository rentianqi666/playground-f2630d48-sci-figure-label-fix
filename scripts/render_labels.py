"""Deterministic label re-drawing.

The whole point of this module is that it does NOT regenerate the figure. It
masks only the pixels of the target label, then draws the corrected text with a
real font, so every pixel outside those masks stays byte-identical to the input.
That is what keeps the non-target structure, colours and arrows intact while
the text itself is exact by construction.

Entry points
    analyse_region(image, box)          -> background / ink colours, risk flags
    render_plan(plan, image, out, ...)  -> writes the figure + a render record

Run ``python scripts/render_labels.py --help`` for the CLI.
"""

from __future__ import annotations

import argparse
import os

try:
    from common import load_json, require_pillow, resolve_font, save_json, script_of, has_cjk
    from layout import fit_text, place, plan_bilingual
    from text_rules import check_pair_integrity, normalize_symbols
except ImportError:  # pragma: no cover - package import
    from .common import load_json, require_pillow, resolve_font, save_json, script_of, has_cjk
    from .layout import fit_text, place, plan_bilingual
    from .text_rules import check_pair_integrity, normalize_symbols

DEFAULTS = {
    "font_family": "auto",
    "font_prefer": "sans",
    "size_ratio": 0.62,            # starting font size relative to box height
    "min_size_ratio": 0.16,        # never go below this fraction of box height
    "min_px": 9,                   # absolute floor in pixels
    "line_height": 1.18,
    "pad_ratio": 0.05,             # padding inside the measured box
    "grow_max": 0.45,              # how much a box may grow for a longer label
    "align": "center",
    "valign": "center",
    "bilingual_secondary_scale": 0.88,
    "bilingual_gap_ratio": 0.18,
    "plate": "auto",               # draw a background plate when contrast is low
    "plate_pad_ratio": 0.10,
    "supersample": 2,
    "min_contrast": 60,            # RGB distance considered readable
    "ink_threshold": 60,           # RGB distance from background considered ink
}


def _merge_typography(overrides):
    typo = dict(DEFAULTS)
    if isinstance(overrides, dict):
        for key, value in overrides.items():
            if key in typo and value is not None:
                typo[key] = value
    return typo


def _pixels(image, box):
    x0, y0, x1, y1 = box
    width, height = image.size
    x0 = max(0, min(int(x0), width - 1))
    y0 = max(0, min(int(y0), height - 1))
    x1 = max(x0 + 1, min(int(x1), width))
    y1 = max(y0 + 1, min(int(y1), height))
    return image.crop((x0, y0, x1, y1)), (x0, y0, x1, y1)


def _rgb_pixels(crop):
    """Pixels as RGB tuples, without the deprecated Image.getdata path."""
    raw = crop.tobytes()
    return [tuple(raw[index:index + 3]) for index in range(0, len(raw), 3)]


def _median_color(pixels):
    if not pixels:
        return (255, 255, 255)
    channels = ([p[0] for p in pixels], [p[1] for p in pixels], [p[2] for p in pixels])
    ordered = [sorted(channel) for channel in channels]
    middle = len(pixels) // 2
    return tuple(channel[middle] for channel in ordered)


def _distance(first, second):
    return ((first[0] - second[0]) ** 2 + (first[1] - second[1]) ** 2
            + (first[2] - second[2]) ** 2) ** 0.5


def analyse_region(image, box, typo=None):
    """Sample background and ink colours of a label box and flag risky masks."""
    typo = _merge_typography(typo)
    crop, clipped = _pixels(image, box)
    width, height = crop.size
    pixels = _rgb_pixels(crop)

    ring = []
    band = max(1, min(width, height) // 12)
    for y in range(height):
        for x in range(width):
            if x < band or y < band or x >= width - band or y >= height - band:
                ring.append(pixels[y * width + x])
    background = _median_color(ring or pixels)

    ink = [p for p in pixels if _distance(p, background) > typo["ink_threshold"]]
    ink_ratio = len(ink) / float(max(len(pixels), 1))
    ink_color = _median_color(ink) if ink else (
        (0, 0, 0) if sum(background) > 384 else (255, 255, 255)
    )
    contrast = _distance(ink_color, background)

    spread = 0.0
    if ring:
        spread = sum(_distance(p, background) for p in ring) / float(len(ring))

    return {
        "box": list(clipped),
        "background": list(background),
        "ink": list(ink_color),
        "ink_ratio": round(ink_ratio, 4),
        "contrast": round(contrast, 1),
        "ring_spread": round(spread, 1),
        "mask_risk": "high" if spread > 42 else ("medium" if spread > 22 else "low"),
        "has_ink": ink_ratio > 0.02,
    }


def _shrink(box, ratio):
    x0, y0, x1, y1 = box
    dx = (x1 - x0) * ratio
    dy = (y1 - y0) * ratio
    return [x0 + dx, y0 + dy, x1 - dx, y1 - dy]


def _grow(box, factor):
    x0, y0, x1, y1 = box
    dx = (x1 - x0) * factor
    dy = (y1 - y0) * factor
    return [x0 - dx, y0 - dy, x1 + dx, y1 + dy]


def _clamp(box, size):
    width, height = size
    x0 = max(0, min(int(round(box[0])), width - 1))
    y0 = max(0, min(int(round(box[1])), height - 1))
    x1 = max(x0 + 1, min(int(round(box[2])), width))
    y1 = max(y0 + 1, min(int(round(box[3])), height))
    return [x0, y0, x1, y1]


def _measure_factory(font_loader):
    def measure(text, size):
        font = font_loader(size, text)
        try:
            box = font.getbbox(text)
            return int(box[2] - box[0])
        except Exception:
            return int(len(text) * size * 0.6)

    return measure


def _line_metrics(font, size, line_height):
    try:
        ascent, descent = font.getmetrics()
    except Exception:
        ascent, descent = int(size * 0.8), int(size * 0.2)
    return ascent, descent, int(round(size * line_height))


def _draw_block(canvas, drawer, block, origin_x, origin_y, font_loader, fill,
                line_height, align="center", block_width=None):
    """Draw a fitted text block; returns the list of line boxes it touched."""
    ascent, descent, line_advance = _line_metrics(
        font_loader(block["size"], ""), block["size"], line_height)
    boxes = []
    y = origin_y
    for line in block["lines"]:
        # Font follows the line's own script, so a Chinese line never lands in a
        # Latin face that would draw tofu boxes.
        font = font_loader(block["size"], line)
        try:
            font_box = font.getbbox(line)
            line_width = font_box[2] - font_box[0]
        except Exception:
            line_width = len(line) * block["size"] * 0.6
        if align == "left":
            x = origin_x
        elif align == "right":
            x = origin_x + (block_width or block["width"]) - line_width
        else:
            x = origin_x + ((block_width or block["width"]) - line_width) / 2.0
        drawer.text((int(round(x)), int(y)), line, font=font, fill=fill)
        boxes.append([int(round(x)), int(y), int(round(x + line_width)), int(y + ascent + descent)])
        y += line_advance
    return boxes


def _plate(drawer, box, colour, radius):
    try:
        drawer.rounded_rectangle(box, radius=radius, fill=colour)
    except AttributeError:  # very old Pillow
        drawer.rectangle(box, fill=colour)


def _target_texts(label, languages):
    """Pick the text(s) to draw for one label, honouring the required version."""
    zh = label.get("zh_text")
    en = label.get("en_text")
    new = label.get("new_text")
    if not languages:
        languages = ["zh"] if zh else (["en"] if en else ["zh"])
    picked = []
    for language in languages:
        if language == "zh":
            value = zh or new
        elif language == "en":
            value = en or new
        else:
            value = new or zh or en
        if value:
            picked.append((language, value))
    if not picked and (zh or en or new):
        picked = [("auto", zh or en or new)]
    # Two identical strings are one line of text, not a bilingual pair: drawing
    # them twice would duplicate the label on the figure.
    distinct = []
    seen = set()
    for language, value in picked:
        if value in seen:
            continue
        seen.add(value)
        distinct.append((language, value))
    if len(distinct) == 1 and len(picked) > 1:
        return [("neutral", distinct[0][1])]
    return distinct


def _ink_ratio_outside(image, outer, inner, background, typo):
    """Fraction of pixels in ``outer``\\``inner`` that already carry ink."""
    crop, clipped = _pixels(image, outer)
    pixels = _rgb_pixels(crop)
    width = max(clipped[2] - clipped[0], 1)
    x0, y0, x1, y1 = inner
    total = 0
    ink = 0
    for index, pixel in enumerate(pixels):
        point_x = clipped[0] + (index % width)
        point_y = clipped[1] + (index // width)
        if x0 <= point_x < x1 and y0 <= point_y < y1:
            continue
        total += 1
        if _distance(pixel, background) > typo["ink_threshold"]:
            ink += 1
    return ink / float(total) if total else 0.0


def _layout_for(texts, measure, padded, start_size, min_size, typo, align, valign):
    """Lay the label out inside one candidate area; returns (record, obj, origin)."""
    max_width = max(padded[2] - padded[0], 4)
    max_height = max(padded[3] - padded[1], 4)
    if len(texts) >= 2:
        obj = plan_bilingual(
            texts[0]["text"], texts[1]["text"], measure, max_width, max_height,
            start_size, min_size=min_size, line_height=typo["line_height"],
            secondary_scale=float(typo["bilingual_secondary_scale"]),
            gap_ratio=float(typo["bilingual_gap_ratio"]),
        )
        record = {
            "mode": "bilingual",
            "fits": bool(obj.get("fits")),
            "size": obj["size"],
            "blocks": [{"role": block["role"], "lines": block["lines"],
                        "size": block["size"]} for block in obj["blocks"]],
        }
        origin = place(padded, obj["width"], obj["height"], align=align, valign=valign)
        return record, obj, origin

    obj = fit_text(texts[0]["text"], measure, max_width, max_height, start_size,
                   min_size=min_size, line_height=typo["line_height"])
    record = {
        "mode": "single",
        "fits": bool(obj.get("fits")),
        "size": obj["size"],
        "lines": obj["lines"],
        "min_size_floor_hit": bool(obj.get("min_size_floor_hit")),
    }
    origin = place(padded, obj["width"], obj["height"], align=align, valign=valign)
    return record, obj, origin


def render_plan(plan, image_path, out_path, overrides=None, typo_override=None):
    Image, ImageDraw, ImageFont = require_pillow()
    typo = _merge_typography(typo_override)

    overrides = overrides or {}
    override_labels = {}
    for entry in overrides.get("labels", []) if isinstance(overrides, dict) else []:
        if isinstance(entry, dict) and entry.get("id"):
            override_labels[str(entry["id"])] = entry
    global_overrides = overrides.get("global", {}) if isinstance(overrides, dict) else {}
    for key, value in global_overrides.items():
        if key in typo:
            typo[key] = value

    image = Image.open(image_path).convert("RGB")
    original = image.copy()
    canvas = image.copy()
    drawer = ImageDraw.Draw(canvas)

    languages = plan.get("languages") or []
    records = []
    masks = []

    font_cache = {}

    for label in plan.get("labels", []):
        override = override_labels.get(label["id"], {})
        box = override.get("bbox") or label.get("bbox")
        record = {
            "id": label["id"],
            "old_text": label.get("old_text"),
            "new_text": label.get("new_text"),
            "zh_text": label.get("zh_text"),
            "en_text": label.get("en_text"),
        }
        if not box:
            record.update({
                "status": "unresolved_box",
                "reason": "no bounding box given and no override supplied; "
                          "locate the label visually and write it to overrides.json",
            })
            records.append(record)
            continue

        box = _clamp(box, canvas.size)
        analysis = analyse_region(original, box, typo)
        record["region"] = analysis
        record["mask_box"] = analysis["box"]

        texts = _target_texts(label, languages)
        if not texts:
            record.update({"status": "unresolved_text",
                           "reason": "no target text found for the required language"})
            records.append(record)
            continue

        normalised = []
        for language, value in texts:
            fixed, notes = normalize_symbols(value)
            normalised.append({"language": language, "text": fixed,
                               "source_text": value, "rule_notes": notes})
        record["texts"] = normalised

        for item in normalised:
            if label.get("old_text"):
                integrity = check_pair_integrity(label["old_text"], item["text"])
                if not integrity["ok"]:
                    record["integrity_warning"] = integrity

        style = dict(label.get("style") or {})
        style.update({k: v for k, v in override.items() if k in
                      ("font_family", "font_prefer", "align", "valign", "plate",
                       "size_ratio", "grow_max")})
        for key in ("font_family", "font_prefer", "align", "valign", "plate"):
            if override.get(key) is not None:
                style[key] = override[key]

        family = style.get("font_family") or typo["font_family"]
        prefer = style.get("font_prefer") or typo["font_prefer"]
        align = style.get("align") or typo["align"]
        valign = style.get("valign") or typo["valign"]

        ink = tuple(analysis["ink"])
        fill = tuple(style["fill"]) if isinstance(style.get("fill"), (list, tuple)) else ink
        background = tuple(analysis["background"])

        # Two candidate areas: the label's own box first (minimal edit), and a
        # modestly grown one only when the text cannot fit the original box.
        tight = _clamp(_shrink(box, typo["pad_ratio"]), canvas.size)
        grow = float(style.get("grow_max", typo["grow_max"]))
        roomy = tight
        if grow > 0:
            roomy = _clamp(_shrink(_grow(box, grow * 0.5), typo["pad_ratio"]), canvas.size)

        start_size = max(int(round((box[3] - box[1]) * float(
            style.get("size_ratio", typo["size_ratio"])))), typo["min_px"])
        min_size = max(int(round((box[3] - box[1]) * typo["min_size_ratio"])), typo["min_px"])

        used_fonts = {}

        def loader(size, text=""):
            # Pick the face from the text's own script: Chinese must never be
            # drawn with a Latin-only face (that renders as empty boxes).
            if has_cjk(text):
                kind = "cjk"
            elif family in (None, "", "auto"):
                kind = "auto"
            else:
                kind = family
            key = (kind, prefer, size)
            if key not in font_cache:
                font_cache[key] = resolve_font(kind, size, prefer)
            used_fonts[kind] = font_cache[key][1]
            return font_cache[key][0]

        measure = _measure_factory(loader)

        candidates = [tight]
        if roomy != tight:
            candidates.append(roomy)
        chosen = None
        for candidate in candidates:
            layout_record, plan_obj, origin = _layout_for(
                normalised, measure, candidate, start_size, min_size, typo, align, valign)
            chosen = (candidate, layout_record, plan_obj, origin)
            if layout_record.get("fits"):
                break
        padded, layout_record, plan_obj, origin = chosen
        record["layout"] = layout_record
        record["grew_for_fit"] = padded is not tight

        # Draw onto a transparent overlay first: the ink bbox it yields is the
        # real footprint of the new text, so the mask can be sized from fact
        # rather than from a guess made before layout.
        overlay = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        odraw = ImageDraw.Draw(overlay)
        fill_rgba = tuple(fill) + (255,)

        drawn_boxes = []
        origin_x, origin_y = origin
        if layout_record["mode"] == "bilingual":
            cursor_y = origin_y
            for block in plan_obj["blocks"]:
                boxes = _draw_block(overlay, odraw, block, origin_x, cursor_y,
                                    loader, fill_rgba, typo["line_height"],
                                    align=align, block_width=plan_obj["width"])
                drawn_boxes.extend(boxes)
                cursor_y += block["height"] + plan_obj["gap"]
        else:
            drawn_boxes = _draw_block(overlay, odraw, plan_obj, origin_x, origin_y,
                                      loader, fill_rgba, typo["line_height"], align=align,
                                      block_width=plan_obj["width"])

        # The cleared region always covers the original label and every pixel the
        # new text touches, so the outside-mask guarantee holds by construction.
        # How much unrelated ink that region swallowed is reported, not hidden.
        ink_box = overlay.getbbox()
        mask_box = list(analysis["box"])
        if ink_box:
            grown = _clamp([
                min(mask_box[0], ink_box[0]), min(mask_box[1], ink_box[1]),
                max(mask_box[2], ink_box[2]), max(mask_box[3], ink_box[3]),
            ], canvas.size)
            area_grown = ((grown[2] - grown[0]) * (grown[3] - grown[1])
                          - (mask_box[2] - mask_box[0]) * (mask_box[3] - mask_box[1]))
            if area_grown > 0:
                extra_ink = _ink_ratio_outside(original, grown, mask_box, background, typo)
                record["extra_cleared_ink"] = round(extra_ink, 4)
                record["extra_mask"] = list(grown)
                if extra_ink > 0.04:
                    record["mask_note"] = (
                        "longer label needed extra space; %.1f%% of that margin carried ink"
                        % (extra_ink * 100.0))
                mask_box = grown

        _plate(drawer, tuple(mask_box), background, 0)
        canvas.paste(overlay, (0, 0), overlay)
        masks.append(list(mask_box))
        record["mask_box"] = list(mask_box)

        record["drawn_boxes"] = drawn_boxes
        record["rendered_text"] = " ".join(item["text"] for item in normalised)
        record["fonts"] = dict(used_fonts)
        record["status"] = "rendered"
        records.append(record)

    # Keep the outside-mask pixels untouched: composite canvas onto original and
    # assert equality in the verification step rather than trusting this code.
    canvas.save(out_path)
    record_path = os.path.splitext(out_path)[0] + ".render.json"
    save_json(record_path, {
        "image_in": image_path,
        "image_out": out_path,
        "typography": typo,
        "languages": languages,
        "masks": masks,
        "labels": records,
        "font_warning": None if any(r.get("status") == "rendered" for r in records) else
                        "no label was rendered",
    })
    return canvas, {"masks": masks, "labels": records, "record_path": record_path}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Re-draw figure labels deterministically.")
    parser.add_argument("--case", default="/input/case.json", help="case.json path")
    parser.add_argument("--plan", help="pre-built case_plan.json (skips case parsing)")
    parser.add_argument("--image", help="override input image path")
    parser.add_argument("--out", default="/app/output/figure.png", help="output image path")
    parser.add_argument("--overrides", help="overrides.json with located boxes/styles")
    parser.add_argument("--typography", help="typography.json overrides")
    args = parser.parse_args(argv)

    plan = load_json(args.plan) if args.plan else None
    if plan is None:
        try:
            from prepare_case import build_plan
        except ImportError:  # pragma: no cover
            from .prepare_case import build_plan

        plan = build_plan(args.case)
    image_path = args.image or plan.get("image")
    if not image_path or not os.path.exists(image_path):
        raise SystemExit("input image not found: %r (pass --image)" % (image_path,))

    overrides = load_json(args.overrides) if args.overrides else {}
    typo = load_json(args.typography) if args.typography else None
    _, record = render_plan(plan, image_path, args.out, overrides, typo)
    print(save_json(os.path.splitext(args.out)[0] + ".summary.json", {
        "out": args.out,
        "rendered": sum(1 for r in record["labels"] if r.get("status") == "rendered"),
        "unresolved": [r["id"] for r in record["labels"] if r.get("status") != "rendered"],
        "masks": record["masks"],
    }) or args.out)


if __name__ == "__main__":  # pragma: no cover
    main()
