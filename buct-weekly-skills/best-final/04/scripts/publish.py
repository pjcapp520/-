#!/usr/bin/env python3
"""Assemble case-specific result fields from real working files and check delivered artifacts."""
import argparse
import json
from pathlib import Path
from zipfile import ZipFile, BadZipFile


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def local(root, name):
    root = root.resolve()
    p = (root / name).resolve()
    if not p.is_relative_to(root) or not p.is_file() or p.stat().st_size == 0:
        raise ValueError(f"Missing, empty or out-of-directory file: {name}")
    return p


def resolve(value, root):
    if isinstance(value, list):
        return [resolve(x, root) for x in value]
    if isinstance(value, dict):
        if set(value) in ({"$content"}, {"$json"}):
            key, name = next(iter(value.items()))
            p = local(root, name)
            return load(p) if key == "$json" else p.read_text(encoding="utf-8-sig")
        return {k: resolve(v, root) for k, v in value.items()}
    return value


def keys_of(fields, *, required_only=False):
    if isinstance(fields, dict):
        return list(fields)
    if isinstance(fields, list):
        if required_only:
            fields = [item for item in fields if not (isinstance(item, dict) and item.get("required") is False)]
        names = [v if isinstance(v, str) else v.get("name") or v.get("field") or v.get("key")
                 if isinstance(v, dict) else None for v in fields]
        if all(isinstance(v, str) and v for v in names):
            return names
    raise ValueError("Unrecognized contract field list. Inspect the case contract directly.")


def check_schema(value, schema, location):
    if not isinstance(schema, dict):
        return
    types = {"string":str, "object":dict, "array":list, "boolean":bool, "integer":int,
             "number":(float,int), "null":type(None)}
    kind = schema.get("type")
    if isinstance(kind, str) and kind in types:
        if not isinstance(value, types[kind]) or kind in ("integer","number") and isinstance(value, bool):
            raise ValueError(f"{location} requires {kind}")
    if isinstance(value, dict):
        for key in keys_of(schema.get("required", [])):
            if key not in value:
                raise ValueError(f"Missing contract field {location}.{key}")
        for key, sub in schema.get("properties", {}).items():
            if key in value:
                check_schema(value[key], sub, f"{location}.{key}")
    if isinstance(value, list) and "items" in schema:
        for i, child in enumerate(value):
            check_schema(child, schema["items"], f"{location}[{i}]")


def check_contract(case, answer):
    if not isinstance(answer, dict) or "case_id" not in case or answer.get("case_id") != case["case_id"]:
        raise ValueError("Use the actual case_id")
    spec = case["output_contract"]
    if isinstance(spec, dict) and ("properties" in spec or spec.get("type") == "object"):
        check_schema(answer, spec, "result")
        return
    omit_optional = isinstance(spec, list)
    if isinstance(spec, dict):
        for name in ("required_fields", "fields", "required"):
            if name in spec and isinstance(spec[name], (dict, list)):
                omit_optional = name == "fields"
                spec = spec[name]
                break
    for key in keys_of(spec, required_only=omit_optional):
        if key not in answer:
            raise ValueError(f"Missing contract field {key}")
        if isinstance(spec, dict):
            check_schema(answer[key], spec[key], "result." + key)


def check_file(p):
    if p.suffix.lower() == ".docx":
        with ZipFile(p) as z:
            if not {"[Content_Types].xml", "word/document.xml"}.issubset(z.namelist()) or z.testzip():
                raise ValueError(f"Invalid Word package {p.name}")
    elif p.suffix.lower() == ".pdf":
        raw = p.read_bytes()
        if not raw.startswith(b"%PDF-") or b"%%EOF" not in raw[-2048:]:
            raise ValueError(f"Invalid PDF envelope {p.name}")
    elif p.suffix.lower() == ".png" and not p.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError(f"Invalid PNG signature {p.name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", type=Path)
    parser.add_argument("answer", type=Path, help="Authored field mapping; references resolve beside this file")
    parser.add_argument("--out", type=Path, required=True, help="Target result.json")
    parser.add_argument("--artifact", action="append", default=[], help="Expected file relative to result.json")
    args = parser.parse_args()
    try:
        answer = resolve(load(args.answer), args.answer.resolve().parent)
        check_contract(load(args.case), answer)
        for name in args.artifact:
            check_file(local(args.out.parent, name))
        if args.out.resolve() in {args.case.resolve(), args.answer.resolve()}:
            raise ValueError("Use separate input and output files")
        args.out.parent.mkdir(parents=True, exist_ok=True)
        temp = args.out.with_name(args.out.name + ".tmp")
        temp.write_text(json.dumps(answer, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
        temp.replace(args.out)
    except (OSError, ValueError, TypeError, KeyError, BadZipFile) as exc:
        parser.exit(2, f"{exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
