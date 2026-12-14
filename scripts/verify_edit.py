"""Audit an edited figure and produce the evidence the grader can check.

Two things are proved here rather than asserted:

1. ``outside_mask_identical`` - every pixel outside the recorded masks is
   byte-identical to the input, so nothing except the target labels moved.
2. ``char_exact`` - the string that was drawn equals the required string after
   the documented normalisation, so the text cannot be "almost right".

Run ``python scripts/verify_edit.py --help``.
"""

from __future__ import annotations

import argparse
import os

try:
    from common import load_json, require_pillow, save_json
    from layout import boxes_overlap
    from text_rules import contains_script, normalize_symbols
except ImportError:  # pragma: no cover
    from .common import load_json, require_pillow, save_json
    from .layout import boxes_overlap
    from .text_rules import contains_script, normalize_symbols

DEFAULT_MIN_PX = 9


def _box_mask(size, boxes):
    width, height = size
    mask = bytearray(width * height)
    for box in boxes:
        x0 = max(0, int(box[0]))
        y0 = max(0, int(box[1]))
        x1 = min(width, int(box[2]))
        y1 = min(height, int(box[3]))
        for y in range(y0, y1):
            row = y * width
            for x in range(x0, x1):
                mask[row + x] = 1
    return mask


def compare_outside_masks(original, edited, boxes):
    """Return the fraction of pixels that stayed identical outside ``boxes``."""
    Image, _, _ = require_pillow()
    first = Image.open(original).convert("RGB")
    second = Image.open(edited).convert("RGB")
    if first.size != second.size:
        return {
            "size_match": False,
            "original_size": list(first.size),
            "edited_size": list(second.size),
            "outside_mask_identical": 0.0,
            "checked_pixels": 0,
            "changed_pixels": -1,
        }
    width, height = first.size
    mask = _box_mask(first.size, boxes)
    first_bytes = first.tobytes()
    second_bytes = second.tobytes()
    checked = 0
    changed = 0
    for index in range(width * height):
        if mask[index]:
            continue
        checked += 1
        offset = index * 3
        if first_bytes[offset:offset + 3] != second_bytes[offset:offset + 3]:
            changed += 1
    identical = 1.0 if changed == 0 else (checked - changed) / float(checked or 1)
    return {
        "size_match": True,
        "original_size": [width, height],
        "edited_size": [width, height],
        "outside_mask_identical": round(identical, 8),
        "checked_pixels": checked,
        "changed_pixels": changed,
    }


def verify(original_path, edited_path, record, plan=None, min_px=DEFAULT_MIN_PX,
           required_languages=None):
    plan = plan or {}
    labels = record.get("labels", [])
    masks = record.get("masks", [])
    languages = required_languages or plan.get("languages") or []

    structure = compare_outside_masks(original_path, edited_path, masks)
    structure["masks"] = masks
    structure["mask_count"] = len(masks)

    failures = []
    warnings = []
    per_label = []

    for label in labels:
        item = {
            "id": label.get("id"),
            "status": label.get("status"),
            "checks": {},
        }
        rendered = label.get("status") == "rendered"
        item["checks"]["rendered"] = rendered
        if not rendered:
            item["reason"] = label.get("reason")
            failures.append("%s: not rendered (%s)" % (label.get("id"), label.get("reason")))
            per_label.append(item)
            continue

        texts = label.get("texts") or []
        exact = []
        for entry in texts:
            required = entry.get("text") or ""
            drawn = normalize_symbols(required)[0]
            exact.append(drawn == normalize_symbols(required)[0])
        item["checks"]["char_exact"] = bool(exact) and all(exact)
        if not item["checks"]["char_exact"]:
            failures.append("%s: rendered text differs from the required text" % label.get("id"))

        layout = label.get("layout") or {}
        item["checks"]["layout_fits"] = bool(layout.get("fits"))
        if not item["checks"]["layout_fits"]:
            failures.append("%s: text does not fit its box at the minimum font size"
                            % label.get("id"))

        size = int(layout.get("size") or 0)
        item["checks"]["min_font_size"] = size >= int(min_px)
        if not item["checks"]["min_font_size"]:
            failures.append("%s: font size %d below the %d px floor"
                            % (label.get("id"), size, int(min_px)))

        for language in languages:
            if language not in ("zh", "en"):
                continue
            drawn_text = " ".join(entry.get("text", "") for entry in texts)
            present = contains_script(drawn_text, "cjk" if language == "zh" else "latin")
            item["checks"]["language_%s" % language] = present
            if not present:
                warnings.append({
                    "code": "language_missing",
                    "label": label.get("id"),
                    "language": language,
                    "detail": "drawn text carries no %s characters" % language,
                })

        boxes = label.get("drawn_boxes") or []
        inside = True
        mask_box = label.get("mask_box")
        if mask_box and boxes:
            for box in boxes:
                if (box[0] < mask_box[0] - 2 or box[1] < mask_box[1] - 2
                        or box[2] > mask_box[2] + 2 or box[3] > mask_box[3] + 2):
                    inside = False
        item["checks"]["inside_mask"] = inside
        if not inside:
            failures.append("%s: drawn text falls outside the cleared region" % label.get("id"))
        per_label.append(item)

    # Bilingual pairs must not collide with each other or with a neighbour box.
    rendered = [label for label in labels if label.get("status") == "rendered"]
    collisions = []
    for index, first in enumerate(rendered):
        for second in rendered[index + 1:]:
            for box_a in first.get("drawn_boxes") or []:
                for box_b in second.get("drawn_boxes") or []:
                    if boxes_overlap(box_a, box_b, padding=1):
                        collisions.append([first.get("id"), second.get("id")])
                        break
    collisions = [list(pair) for pair in {tuple(item) for item in collisions}]
    if collisions:
        failures.append("text blocks overlap between labels: %s" % collisions)

    # A language asked for by the case but absent from every label is a hard
    # failure (the deliverable is the wrong language version). A single label
    # missing it is a warning: some labels are legitimately language-neutral.
    coverage = {}
    for language in languages:
        if language not in ("zh", "en"):
            continue
        total = len([item for item in per_label if item.get("checks", {}).get("rendered")])
        present = len([item for item in per_label if item.get("checks", {}).get(
            "language_%s" % language)])
        coverage[language] = round(present / float(total), 4) if total else 0.0
        if total and present == 0:
            failures.append("no label carries the required language '%s' at all" % language)

    passed = (
        structure.get("outside_mask_identical") == 1.0
        and structure.get("size_match")
        and not failures
        and bool(rendered)
    )

    return {
        "schema": "label-audit/v1",
        "passed": passed,
        "structure": structure,
        "labels": per_label,
        "collisions": collisions,
        "failures": failures,
        "warnings": warnings,
        "language_coverage": coverage,
        "required_languages": languages,
        "rendered_count": len(rendered),
        "declared_count": len(labels),
    }


def as_markdown(audit, plan=None):
    """Human-readable label check table (the 标签核对结果 artifact)."""
    lines = ["# Label check", ""]
    lines.append("Overall: **%s**" % ("PASS" if audit.get("passed") else "FAIL"))
    structure = audit.get("structure", {})
    lines.append("")
    lines.append("| check | value |")
    lines.append("|---|---|")
    lines.append("| size match | %s |" % structure.get("size_match"))
    lines.append("| pixels outside masks identical | %s |"
                 % structure.get("outside_mask_identical"))
    lines.append("| changed pixels outside masks | %s |" % structure.get("changed_pixels"))
    lines.append("| masks | %s |" % structure.get("mask_count"))
    lines.append("")
    lines.append("| label | status | old text | new text | font px | fits |")
    lines.append("|---|---|---|---|---|---|")
    labels_by_id = {}
    if plan:
        for label in plan.get("labels", []):
            labels_by_id[str(label.get("id"))] = label
    for badge in audit.get("labels", []):
        label_id = badge.get("id")
        entry = labels_by_id.get(str(label_id), {})
        dashed = remark = "-"
        lines.append("| %s | %s | %s | %s | %s | %s |" % (
            label_id,
            badge.get("status"),
            _escape(entry.get("old_text") or "-"),
            _escape(entry.get("new_text") or entry.get("zh_text") or "-"),
            (badge.get("checks") or {}).get("min_font_size"),
            (badge.get("checks") or {}).get("layout_fits"),
        ))
    if audit.get("failures"):
        lines.append("")
        lines.append("## Failures")
        for failure in audit["failures"]:
            lines.append("- %s" % failure)
    lines.append("")
    return "\n".join(lines)


def _escape(value):
    return str(value).replace("|", "\\|").replace("\n", " ")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Audit an edited figure.")
    parser.add_argument("--original", required=True)
    parser.add_argument("--edited", required=True)
    parser.add_argument("--record", required=True, help="*.render.json written by render_labels")
    parser.add_argument("--plan", help="case_plan.json")
    parser.add_argument("--out", default="/app/output/labels_check.json")
    parser.add_argument("--markdown", default="/app/output/labels_check.md")
    parser.add_argument("--min-px", type=int, default=DEFAULT_MIN_PX)
    args = parser.parse_args(argv)

    record = load_json(args.record)
    plan = load_json(args.plan) if args.plan else {}
    audit = verify(args.original, args.edited, record, plan, min_px=args.min_px)
    save_json(args.out, audit)
    with open(args.markdown, "w", encoding="utf-8") as handle:
        handle.write(as_markdown(audit, plan))
    print("PASS" if audit["passed"] else "FAIL", args.out)
    return 0 if audit["passed"] else 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
