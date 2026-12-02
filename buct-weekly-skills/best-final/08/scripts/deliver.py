"""Assemble actual reviewed values into a case-shaped result and publish it atomically."""

import argparse
import json
from pathlib import Path
import tempfile


TYPES = {"array": list, "object": dict, "string": str, "integer": int,
         "boolean": bool, "number": (int, float), "null": type(None)}


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def tokens(pointer):
    if pointer and not pointer.startswith("/"):
        raise ValueError(f"expected a JSON pointer, received {pointer!r}")
    return [name.replace("~1", "/").replace("~0", "~") for name in pointer.split("/")[1:]]


def step(obj, key):
    return obj[int(key)] if isinstance(obj, list) and key.isdecimal() else obj[key]


def lookup(obj, keys):
    for key in keys:
        obj = step(obj, key)
    return obj


def fields(obj, *, required_only=False):
    if isinstance(obj, list):
        return [v if isinstance(v, str) else v.get("name", v.get("field"))
                for v in obj if isinstance(v, (dict, str))
                and not (required_only and isinstance(v, dict) and v.get("required") is False)]
    return []


def check_schema(value, spec, path):
    if not isinstance(spec, dict):
        return
    allowed = spec.get("type", [])
    types = [allowed] if isinstance(allowed, str) else allowed
    if isinstance(types, list) and types and all(t in TYPES for t in types):
        if not any(isinstance(value, TYPES[t]) and not (t in {"integer", "number"} and
                   isinstance(value, bool)) for t in types):
            raise ValueError(f"{path}: expected {types}")
    if isinstance(spec.get("enum"), list) and value not in spec["enum"]:
        raise ValueError(f"{path}: value outside declared choices")
    if isinstance(value, dict):
        for key in fields(spec.get("required")):
            if key and key not in value:
                raise ValueError(f"{path}: missing required field {key}")
        properties = spec.get("properties")
        if isinstance(properties, dict):
            if spec.get("additionalProperties") is False and set(value) - properties.keys():
                raise ValueError(f"{path}: unexpected properties {set(value) - properties.keys()}")
            for key in value.keys() & properties.keys():
                check_schema(value[key], properties[key], path + "/" + key)
    if isinstance(value, list) and isinstance(spec.get("items"), dict):
        for i, item in enumerate(value):
            check_schema(item, spec["items"], f"{path}/{i}")


def assemble(args):
    case, result = read(args.case), read(args.draft)
    if not isinstance(result, dict) or "case_id" not in case or case["case_id"] is None:
        raise ValueError("need an object draft and an original case_id")
    if "case_id" in result and result["case_id"] != case["case_id"]:
        raise ValueError("draft case_id differs from original case")
    result["case_id"] = case["case_id"]
    for target, file, source in args.put:
        parts = tokens(target)
        if not parts or parts[0] == "case_id":
            raise ValueError("destination must be a result field other than case_id")
        parent = lookup(result, parts[:-1])
        key = int(parts[-1]) if isinstance(parent, list) else parts[-1]
        parent[key] = lookup(read(file), tokens(source))

    contract = case.get("output_contract", {})
    required = list(args.field)
    if isinstance(contract, list):
        required += fields(contract, required_only=True)
    elif isinstance(contract, dict):
        required += fields(contract.get("required_fields"))
        check_schema(result, contract.get("schema", contract), "/")
        if not set(contract) & {"schema", "type", "properties", "required", "required_fields",
                                "fields", "format", "description", "artifacts", "files"}:
            required += list(contract)
        if isinstance(contract.get("fields"), list):
            required += fields(contract["fields"], required_only=True)
        elif isinstance(contract.get("fields"), dict):
            required += list(contract["fields"])
    for name in required:
        if name and name not in result:
            raise ValueError(f"missing case field {name}")
    root = args.out.parent.resolve()
    for name in args.artifact:
        file = (root / name).resolve()
        if not file.is_relative_to(root) or not file.is_file() or file.stat().st_size == 0:
            raise ValueError(f"missing or empty output artifact {name}")
    data = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=root, delete=False, suffix=".tmp") as tmp:
        tmp.write(data.encode("utf-8"))
        tmp_path = Path(tmp.name)
    try:
        tmp_path.replace(args.out)
    finally:
        tmp_path.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", type=Path)
    parser.add_argument("draft", type=Path)
    parser.add_argument("--out", type=Path, default=Path("/app/output/result.json"))
    parser.add_argument("--put", nargs=3, action="append", default=[],
                        metavar=("DEST_POINTER", "JSON_FILE", "SOURCE_POINTER"))
    parser.add_argument("--field", action="append", default=[], help="Required top-level field")
    parser.add_argument("--artifact", action="append", default=[], help="Required relative artifact path")
    args = parser.parse_args()
    try:
        assemble(args)
    except (OSError, ValueError, TypeError, KeyError, IndexError) as exc:
        parser.exit(2, f"deliver: {exc}\n")
    print(str(args.out))


if __name__ == "__main__":
    main()
