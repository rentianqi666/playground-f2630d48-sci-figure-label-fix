"""Emit ``result.json`` that satisfies the case's ``output_contract``.

The contract is read from the case at run time because the platform defines it
per case. Three shapes are understood:

    {"fields": {...}}        mapping of field name -> description
    {"required": [...]}      list of field names, or of required output paths
    ["field_a", ...]         bare list of field names

Any field this module cannot fill is reported as ``null`` with an explicit
reason in ``unfilled_fields`` instead of being invented.
"""

from __future__ import annotations

import argparse
import datetime
import os

try:
    from common import first_key, load_json, save_json
except ImportError:  # pragma: no cover
    from .common import first_key, load_json, save_json

FIELD_ALIASES = {
    "case_id": ("case_id", "caseid", "case", "case_name", "id", "task_id"),
    "image": ("image", "figure", "output_image", "result_image", "edited_image",
              "image_path", "figure_path", "output", "png", "file", "artifact"),
    "labels": ("labels", "label_check", "labels_check", "check", "checks",
               "verification", "audit", "label_audit", "label_verification"),
    "language": ("language", "lang", "languages", "language_version", "lang_version"),
    "status": ("status", "result", "outcome", "state"),
    "notes": ("notes", "note", "comments", "remarks", "limitations"),
    "summary": ("summary", "description", "message"),
    "artifacts": ("artifacts", "files", "outputs", "deliverables", "produced"),
}

CANONICAL_DEFAULTS = ("case_id", "status", "image", "labels", "language", "artifacts")


def _contract_blocks(contract):
    """Yield the sub-collections that may carry field names."""
    blocks = []
    if isinstance(contract, dict):
        for key in ("fields", "required", "required_fields", "output", "outputs",
                    "artifacts", "files", "keys", "schema"):
            value = contract.get(key)
            if isinstance(value, (list, dict)):
                blocks.append(value)
        blocks.append(contract)
    elif isinstance(contract, list):
        blocks.append(contract)
    return blocks


def _names_from(block):
    names = []
    if isinstance(block, dict):
        for key, value in block.items():
            if isinstance(value, (dict, list)):
                continue
            if isinstance(value, str) and value.lower() in ("required", "optional", "true", "false"):
                names.append(key)
            elif value is None:
                names.append(key)
            elif isinstance(key, str) and len(key) < 40 and " " not in key.strip():
                names.append(key)
    elif isinstance(block, list):
        for entry in block:
            if isinstance(entry, str):
                names.append(entry)
            elif isinstance(entry, dict):
                name = first_key(entry, ("name", "field", "key", "id", "path", "file"))
                if isinstance(name, str):
                    names.append(name)
    return names


def contract_fields(contract):
    """All field names the contract asks for, in first-seen order."""
    seen = []
    for block in _contract_blocks(contract):
        for name in _names_from(block):
            if name not in seen:
                seen.append(name)
    return seen


def contract_paths(contract):
    """Output paths the contract names literally (e.g. 'figure.png')."""
    paths = []
    for name in contract_fields(contract):
        lowered = name.lower()
        if "." in lowered and not lowered.endswith("."):
            if any(lowered.endswith(ext) for ext in
                   (".png", ".jpg", ".jpeg", ".svg", ".pdf", ".json", ".md", ".txt", ".csv")):
                paths.append(name)
    return paths


def _canonical_for(field_name):
    lowered = field_name.lower()
    for canonical, aliases in FIELD_ALIASES.items():
        if lowered in aliases:
            return canonical
    for canonical, aliases in FIELD_ALIASES.items():
        if any(alias in lowered for alias in aliases):
            return canonical
    return None


def build_result(plan, audit, artifacts, case_id, status, notes,
                 render_path="deterministic_composite", extra=None, out_dir=None):
    """Assemble result.json honouring the contract field names exactly."""
    contract = plan.get("output_contract")
    fields = contract_fields(contract) if contract is not None else []
    required_paths = contract_paths(contract) if contract is not None else []

    values = {
        "case_id": case_id,
        "status": status,
        "image": artifacts.get("image"),
        "labels": audit.get("labels", []) if isinstance(audit, dict) else [],
        "language": plan.get("languages") or [],
        "artifacts": artifacts,
        "notes": notes,
        "summary": _summary_line(status, audit, artifacts),
    }

    result = {
        "case_id": case_id,
        "status": status,
        "render_path": render_path,
    }

    unfilled = []
    for field_name in fields:
        # A contract may name output files beside its field names; those are
        # paths, not fields, and must never be filled with a status value.
        if field_name in result or field_name in required_paths:
            continue
        canonical = _canonical_for(field_name)
        if canonical is None:
            result[field_name] = None
            unfilled.append({"field": field_name,
                             "reason": "no rule maps this field to an artifact"})
            continue
        result[field_name] = values.get(canonical)

    for canonical in CANONICAL_DEFAULTS:
        if canonical not in result:
            result[canonical] = values.get(canonical)

    # Short aliases used by the platform's own examples.
    if "image" in result and "figure" not in result:
        result["figure"] = result["image"]

    result["languages"] = plan.get("languages") or []
    result["verification"] = {
        "passed": bool(audit.get("passed")) if isinstance(audit, dict) else False,
        "outside_mask_identical": (audit.get("structure") or {}).get("outside_mask_identical"),
        "failures": audit.get("failures", []) if isinstance(audit, dict) else [],
    }
    result["artifact_paths"] = artifacts
    result["contract_source"] = plan.get("output_contract_source")
    result["contract_fields_required"] = [name for name in fields
                                          if name not in required_paths]
    result["required_output_paths"] = required_paths
    result["missing_required_paths"] = [
        path for path in required_paths if not _path_exists(path, out_dir)
    ]
    result["assay_notes"] = []
    result["limitations"] = notes
    result["unfilled_fields"] = unfilled
    result["generated_at"] = _timestamp()
    result["skill"] = "sci-figure-label-fix"
    if extra:
        result.update(extra)
    return result


def _path_exists(path, out_dir=None):
    """A contract path may be absolute, CWD-relative, or relative to the output dir."""
    candidates = [path, os.path.basename(path)]
    if out_dir:
        candidates.extend([
            os.path.join(out_dir, path),
            os.path.join(out_dir, os.path.basename(path)),
        ])
    return any(os.path.exists(candidate) for candidate in candidates)


def path_exists(path, out_dir=None):
    """Public alias for the contract-path existence check."""
    return _path_exists(path, out_dir)


def _timestamp():
    """UTC timestamp; reproducible when SOURCE_DATE_EPOCH is exported.

    Two runs of the same case should produce byte-identical artifacts, so a
    caller that needs determinism fixes the clock through the conventional
    ``SOURCE_DATE_EPOCH`` variable instead of stripping the field.
    """
    fixed = os.environ.get("SOURCE_DATE_EPOCH") or os.environ.get("SKILL_RESULT_TIME")
    if fixed:
        try:
            moment = datetime.datetime.fromtimestamp(int(fixed), datetime.timezone.utc)
            return moment.isoformat(timespec="seconds").replace("+00:00", "Z")
        except (TypeError, ValueError, OverflowError, OSError):
            pass
    return datetime.datetime.now(datetime.timezone.utc).isoformat(
        timespec="seconds").replace("+00:00", "Z")


def _summary_line(status, audit, artifacts):
    rendered = len([item for item in (audit.get("labels") or [])
                    if item.get("status") == "rendered"]) if isinstance(audit, dict) else 0
    return "%s: %d label(s) rendered, image=%s" % (
        status, rendered, artifacts.get("image"))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Write result.json for the case.")
    parser.add_argument("--plan", required=True)
    parser.add_argument("--audit", required=True)
    parser.add_argument("--out", default="/app/output/result.json")
    parser.add_argument("--image", required=True)
    parser.add_argument("--case-id")
    parser.add_argument("--render-path", default="deterministic_composite")
    parser.add_argument("--note", action="append", default=[])
    args = parser.parse_args(argv)

    plan = load_json(args.plan)
    audit = load_json(args.audit)
    case_id = args.case_id or plan.get("case_id")
    if not case_id:
        base = os.path.basename(plan.get("case_path") or "case")
        case_id = os.path.splitext(base)[0]

    status = "success" if audit.get("passed") else "partial"
    rendered = len([item for item in audit.get("labels", [])
                    if item.get("status") == "rendered"])
    if rendered == 0:
        status = "failed"
    notes = list(args.note)
    if plan.get("assumptions"):
        notes.extend("assumption: %s" % item for item in plan["assumptions"])

    artifacts = {"image": args.image}
    result = build_result(plan, audit, artifacts, case_id, status, notes,
                          render_path=args.render_path,
                          out_dir=os.path.dirname(os.path.abspath(args.out)))
    save_json(args.out, result)
    print(args.out)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
