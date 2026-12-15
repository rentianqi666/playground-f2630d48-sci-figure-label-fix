"""Normalise a case input into a single editable plan.

The platform's case schema is only partly documented, so this module accepts a
family of plausible shapes instead of one fixed layout. Every guess it makes is
recorded in ``plan["assumptions"]`` so the audit stays honest.

Recognised label shapes (each list may appear under one of the alias keys):

    {"labels": [ ... ]} / {"targets": [...]} / {"edits": [...]}
    / {"annotations": [...]} / {"items": [...]}

and, for a bilingual table, either

    {"pairs": [{"zh": "...", "en": "..."}]}
 or {"labels": [{"zh_text": "...", "en_text": "..."}]}

Each label entry may use any of these aliases:

    id        : id, label_id, name, key
    old_text  : old, from, original, source_text, text, current, replace_from, wrong
    new_text  : new, to, replacement, target_text, correct, replace_to, corrected
    zh_text   : zh, chinese, cn, text_zh, zh_CN
    en_text   : en, english, text_en, en_US
    bbox      : bbox, box, rect, area, region, bounds, xyxy  (pixels [x0,y0,x1,y1])
    bbox_norm : bbox_norm, box_norm, rect_norm          (fractions of width/height)
    bbox_xywh : bbox_xywh, box_xywh, xywh               (pixels [x, y, width, height])
    anchor    : anchor, position, location, at, placement   (text description)
    style     : style, font, typography
"""

from __future__ import annotations

try:
    from common import first_key, has_cjk, is_cjk, load_json, script_of
except ImportError:  # pragma: no cover - package import
    from .common import first_key, has_cjk, is_cjk, load_json, script_of

LIST_KEYS = ("labels", "targets", "edits", "annotations", "items", "replacements", "pairs",
             "corrections", "label_corrections", "text_fixes", "fixes", "label_list")
OUTPUT_CONTRACT_KEYS = ("output_contract", "outputContract", "contract", "outputs_contract",
                        "result_contract", "output_spec")
LANG_KEYS = ("language", "lang", "target_language", "output_language", "language_version",
             "lang_version", "languages", "target_languages", "output_languages", "langs")
CASE_ID_KEYS = ("case_id", "caseId", "id", "case", "case_name", "name")
IMAGE_KEYS = ("image", "image_path", "input_image", "figure", "figure_path", "source_image",
              "original_image", "src", "input", "figure_file", "img")


def _as_list_of_labels(case):
    for key in LIST_KEYS:
        value = case.get(key)
        if isinstance(value, list) and value:
            return key, value
    # A single nested "input"/"task" block sometimes carries the list.
    for wrapper in ("input", "task", "data", "spec", "request"):
        nested = case.get(wrapper)
        if isinstance(nested, dict):
            for key in LIST_KEYS:
                value = nested.get(key)
                if isinstance(value, list) and value:
                    return "%s.%s" % (wrapper, key), value
    return None, []


def _image_from(case, case_path):
    value = first_key(case, IMAGE_KEYS)
    if isinstance(value, dict):
        value = first_key(value, ("path", "file", "uri", "name"))
    if not isinstance(value, str) or not value:
        # No declared image: a case directory that holds exactly one picture
        # is unambiguous, so use it and say that the choice was inferred.
        import os

        base = os.path.dirname(os.path.abspath(case_path))
        try:
            pictures = [name for name in sorted(os.listdir(base))
                        if name.lower().endswith((".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"))]
        except OSError:
            pictures = []
        if len(pictures) == 1:
            return os.path.join(base, pictures[0]), [
                "image not declared in case.json; used the only picture beside it: %s"
                % pictures[0]]
        return None, (["image not declared and %d pictures exist; pass --image" % len(pictures)]
                      if pictures else [])
    notes = []
    import os

    if not os.path.isabs(value):
        base = os.path.dirname(os.path.abspath(case_path))
        for candidate in (os.path.join(base, value),
                          os.path.join(base, "..", value),
                          os.path.join("/input", value),
                          os.path.join("/app/work", value)):
            if os.path.exists(candidate):
                notes.append("image resolved relative to case: %s" % candidate)
                return os.path.normpath(candidate), notes
        notes.append("image path not found relative to case dir: %s" % value)
    return value, notes


def _normalise_bbox(raw, size):
    if not raw:
        return None, None
    if isinstance(raw, dict):
        raw = [raw.get("x0"), raw.get("y0"), raw.get("x1"), raw.get("y1")]
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        return None, None
    try:
        values = [float(item) for item in raw]
    except (TypeError, ValueError):
        return None, None
    if max(values) <= 1.5:
        return None, values  # fractional box; needs image size to resolve
    return [int(round(item)) for item in values], None


def _codes_from_text(raw):
    """Every ``zh``/``en`` code a language token mentions, in order."""
    text = str(raw).strip().lower()
    if not text:
        return []
    has_zh = ("zh" in text or "chinese" in text or "中文" in text
              or "汉语" in text or text == "cn")
    has_en = ("english" in text or "英文" in text
              or "en" in text.replace("chinese", ""))
    bilingual = ("bilingual" in text or "双语" in text or "both" in text
                 or "中英" in text or (has_zh and has_en))
    if bilingual:
        return ["zh", "en"]
    codes = []
    if has_zh:
        codes.append("zh")
    if has_en:
        codes.append("en")
    return codes


def _detect_language(case):
    """Languages the case asks for, as ``zh``/``en`` codes.

    Handles plain codes ("zh", "en-US"), names ("Chinese", "English"), the
    bilingual words ("bilingual", "双语", "中英对照") and the forms that only
    differ by separator ("zh+en", "中文/英文", "zh_CN+en_US").
    """
    value = first_key(case, LANG_KEYS)
    if isinstance(value, (list, tuple, set)):
        wanted = []
        for item in value:
            codes = _codes_from_text(item) or [str(item).strip().lower()]
            for code in codes:
                if code and code not in wanted:
                    wanted.append(code)
        return wanted
    if isinstance(value, str):
        return _codes_from_text(value) or [value.strip().lower()]
    # Fall back to which text fields the labels actually carry.
    return []


def _label_text_fields(entry):
    old = first_key(entry, ("old", "from", "original", "source_text", "text", "current",
                            "replace_from", "wrong", "before", "original_text", "wrong_text",
                            "incorrect", "source", "typo", "错误", "原文"))
    new = first_key(entry, ("new", "to", "replacement", "target_text", "correct",
                            "replace_to", "corrected", "after", "correct_text", "corrected_text",
                            "revised", "fixed", "right", "target", "正确", "修正"))
    zh = first_key(entry, ("zh", "chinese", "cn", "text_zh", "zh_CN", "zh_cn", "zh_text",
                           "chinese_text", "cn_text", "zh_hans", "中文"))
    en = first_key(entry, ("en", "english", "text_en", "en_US", "en_us", "en_text",
                           "english_text", "en_us_text", "en_gb", "英文"))
    if isinstance(zh, dict):
        zh = first_key(zh, ("text", "value", "label"))
    if isinstance(en, dict):
        en = first_key(en, ("text", "value", "label"))
    if isinstance(new, dict):
        zh = zh or first_key(new, ("zh", "chinese", "cn", "中文"))
        en = en or first_key(new, ("en", "english", "英文"))
        new = first_key(new, ("text", "value", "label"))
    if zh and not new:
        new = zh
    if en is None and not zh:
        new = new if new is not None else en
    return old, new, zh, en


def build_plan(case_path, image_size=None):
    """Return a normalised plan: languages, image, labels with resolved boxes."""
    case = load_json(case_path)
    assumptions = []

    list_key, raw_labels = _as_list_of_labels(case)
    if list_key:
        assumptions.append("label list read from key '%s'" % list_key)
    else:
        assumptions.append("no label list found; plan is contract-only")

    languages = _detect_language(case)
    if not languages:
        assumptions.append("language not declared; inferred from label text fields")

    image_path, image_notes = _image_from(case, case_path)
    assumptions.extend(image_notes)

    width = height = None
    if isinstance(image_size, (list, tuple)) and len(image_size) == 2:
        width, height = int(image_size[0]), int(image_size[1])

    labels = []
    for index, entry in enumerate(raw_labels):
        if not isinstance(entry, dict):
            continue
        old, new, zh, en = _label_text_fields(entry)
        box_raw = first_key(entry, ("bbox", "box", "rect", "area", "region", "bounds", "xyxy"))
        if box_raw is None:
            # Some cases give the box as x, y, width, height instead of the two
            # corners. Only an explicitly named xywh key is converted, so an
            # ordinary four-number box is never silently re-interpreted.
            xywh = first_key(entry, ("bbox_xywh", "box_xywh", "xywh", "bbox_xywh_px"))
            if isinstance(xywh, (list, tuple)) and len(xywh) == 4:
                try:
                    x, y, w, h = [float(item) for item in xywh]
                    box_raw = [x, y, x + w, y + h]
                    assumptions.append("label %d box converted from x,y,w,h" % index)
                except (TypeError, ValueError):
                    box_raw = None
        bbox, norm = _normalise_bbox(box_raw, (width, height))
        if bbox is None and norm is None:
            norm, _ = _normalise_bbox(
                first_key(entry, ("bbox_norm", "box_norm", "rect_norm")), (width, height))
        if bbox is None and norm and width and height:
            bbox = [
                int(round(norm[0] * width)), int(round(norm[1] * height)),
                int(round(norm[2] * width)), int(round(norm[3] * height)),
            ]
            assumptions.append("label %d box scaled from fractions" % index)

        label_id = first_key(entry, ("id", "label_id", "name", "key"))
        if not label_id:
            label_id = "L%02d" % (index + 1)
        labels.append({
            "id": str(label_id),
            "old_text": old if isinstance(old, str) else None,
            "new_text": new if isinstance(new, str) else None,
            "zh_text": zh if isinstance(zh, str) else None,
            "en_text": en if isinstance(en, str) else None,
            "bbox": bbox,
            "bbox_fraction": norm,
            "anchor": first_key(entry, ("anchor", "position", "location", "at", "placement")),
            "style": first_key(entry, ("style", "font", "typography"), {}),
            "source_index": index,
        })

    contract = None
    for key in OUTPUT_CONTRACT_KEYS:
        if key in case:
            contract = case[key]
            break
    if contract is None:
        contract_source = "absent"
    else:
        contract_source = "case." + ".".join(k for k in OUTPUT_CONTRACT_KEYS if k in case)

    plan = {
        "case_path": case_path,
        "case_id": first_key(case, CASE_ID_KEYS),
        "languages": languages,
        "language_declared": bool(first_key(case, LANG_KEYS)),
        "image": image_path,
        "image_size": [width, height] if width and height else None,
        "labels": labels,
        "output_contract": contract,
        "output_contract_source": contract_source,
        "font_requirement": first_key(case, ("font", "font_requirement", "typography", "fonts")),
        "notes": first_key(case, ("notes", "note", "instruction", "instructions")),
        "assumptions": assumptions,
        "raw_case_keys": sorted(case.keys()) if isinstance(case, dict) else [],
    }

    if plan["case_id"] is None:
        assumptions.append("case_id missing from case.json; emit_result derives one from the filename")

    # Cross-check: does every label carry the languages the case asks for?
    for label in labels:
        missing = []
        if "zh" in languages and not label["zh_text"]:
            missing.append("zh")
        if "en" in languages and not label["en_text"]:
            missing.append("en")
        label["missing_language_fields"] = missing
    return plan


if __name__ == "__main__":  # pragma: no cover - manual use
    import sys

    target = sys.argv[1] if len(sys.argv) > 1 else "/input/case.json"
    from common import save_json

    plan = build_plan(target)
    print(save_json(sys.argv[2] if len(sys.argv) > 2 else "case_plan.json", plan))
