"""Materialize case-specific result fields from actual exports and reviewed case notes."""

import argparse
import json
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile


TYPES = {"array": list, "object": dict, "string": str, "number": (int, float),
         "integer": int, "boolean": bool, "null": type(None)}


def read(path):
    return json.loads(path.read_bytes())


def layout(contract):
    if isinstance(contract, dict):
        if "properties" in contract or "required" in contract and isinstance(contract["required"], list):
            properties = contract.get("properties", {})
            return properties, contract.get("required", []), contract
        for key in ("required_fields", "fields"):
            if key in contract and isinstance(contract[key], (dict, list)):
                return layout(contract[key])
        properties = {k: (v if isinstance(v, dict) else {"type": v} if isinstance(v, str) and v in TYPES else {})
                      for k, v in contract.items()}
        return properties, list(properties), {"type": "object", "properties": properties}
    if isinstance(contract, list):
        properties, required = {}, []
        for item in contract:
            key = item if isinstance(item, str) else item.get("name", item.get("field", item.get("key")))
            if not isinstance(key, str) or not key:
                raise ValueError("unrecognized contract field descriptor")
            properties[key] = {k: v for k, v in item.items() if k not in {"name", "field", "required"}} if isinstance(item, dict) else {}
            if not isinstance(item, dict) or item.get("required", True):
                required.append(key)
        return properties, required, {"type": "object", "properties": properties}
    raise ValueError("expected an object schema, field map, or field list; inspect contract manually")


def validate(value, schema, name):
    if not isinstance(schema, dict):
        return
    kind = schema.get("type")
    if kind is not None:
        kinds = [kind] if isinstance(kind, str) else kind
        recognized = [k for k in kinds if k in TYPES]
        if recognized and not any(isinstance(value, TYPES[k]) and
                                  (type(value) is not bool or k == "boolean") for k in recognized):
            raise ValueError(f"{name} must have type {kind}")
    if "enum" in schema and value not in schema["enum"]:
        raise ValueError(f"{name} value outside contract enum")
    if isinstance(value, dict):
        missing = set(schema.get("required", [])) - value.keys()
        if missing:
            raise ValueError(f"{name} missing {sorted(missing)}")
        props = schema.get("properties", {})
        if schema.get("additionalProperties") is False and value.keys() - props.keys():
            raise ValueError(f"{name} has undeclared fields {sorted(value.keys() - props.keys())}")
        for key in value.keys() & props.keys():
            validate(value[key], props[key], f"{name}.{key}")
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0) or len(value) > schema.get("maxItems", len(value)):
            raise ValueError(f"{name} length outside contract limits")
        for i, item in enumerate(value):
            validate(item, schema.get("items"), f"{name}[{i}]")


def pointer(root, path):
    if path == "":
        return root
    if not path.startswith("/"):
        raise ValueError(f"{path} must be a JSON pointer")
    value = root
    for key in path[1:].split("/"):
        key = key.replace("~1", "/").replace("~0", "~")
        value = value[int(key)] if isinstance(value, list) and key.isdigit() else value[key]
    return value


def finish(case, bundle, queries, fields, bindings):
    properties, required, schema = layout(case["output_contract"])
    canonical = dict(bundle)
    if "publications" in bundle:
        canonical.update(claims=bundle["publications"], assertions=bundle["publications"],
                         nanopublications=bundle["publications"])
    if queries is not None:
        canonical.update(queries=queries["queries"], query_results=queries["queries"])
    canonical["uncertainty"] = [*bundle.get("rejected", []), *bundle.get("source_warnings", []),
                                *bundle.get("coverage_gaps", [])]
    canonical["uncertainty"].extend({"claim_id": row["claim_id"], "reason": reason}
                                    for row in bundle.get("publications", [])
                                    for reason in row.get("uncertainty", []))
    canonical["uncertainty"].extend({"edge_id": row["edge_id"], "reason": "conflicting evidence"}
                                    for row in bundle.get("edges", [])
                                    if row.get("evidence_status") == "conflicted")
    # An empty automatic list cannot fill an optional field whose contract requires text.
    if (not canonical["uncertainty"] and "uncertainty" in properties and "uncertainty" not in required
            and "uncertainty" not in fields and not any(b.partition("=")[0] == "uncertainty" for b in bindings)):
        try:
            validate([], properties["uncertainty"], "result.uncertainty")
        except ValueError:
            del canonical["uncertainty"]
    sources = {"bundle": bundle, "queries": queries, "case": case, "fields": fields}
    result = {k: canonical[k] for k in set(properties).union(required) if k in canonical}
    for binding in bindings:
        key, sep, ptr = binding.partition("=")
        if not key or not sep:
            raise ValueError("--bind requires FIELD=/bundle/path or another named input pointer")
        result[key] = pointer(sources, ptr)
    for key, value in fields.items():
        if key in result and result[key] != value and key not in {"status", "uncertainty"}:
            raise ValueError(f"reviewed field {key} conflicts with bound evidence; use --bind explicitly")
        result[key] = value
    if result.get("status") == "success" and bundle.get("status") in {"partial", "unable"}:
        raise ValueError("success would mask a partial or unable bundle; reconcile rejected rows or coverage")
    if "case_id" in result and result["case_id"] != case["case_id"]:
        raise ValueError("case_id differs from input")
    result["case_id"] = case["case_id"]
    missing = set(required) - result.keys()
    if missing:
        raise ValueError(f"missing contract fields {sorted(missing)}; supply reviewed notes or bindings")
    validate(result, schema, "result")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("case", "bundle", "queries", "fields", "out"):
        parser.add_argument("--" + key, type=Path, required=key in {"case", "bundle", "out"})
    parser.add_argument("--bind", action="append", default=[])
    args = parser.parse_args()
    temp = None
    try:
        result = finish(read(args.case), read(args.bundle), read(args.queries) if args.queries else None,
                        read(args.fields) if args.fields else {}, args.bind)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=args.out.parent, delete=False) as stream:
            temp = Path(stream.name)
            json.dump(result, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
        os.replace(temp, args.out)
    except (OSError, ValueError, IndexError, KeyError, AttributeError, TypeError) as exc:
        print(f"Cannot finalize case: {exc}", file=sys.stderr)
        return 2
    finally:
        if temp:
            temp.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
