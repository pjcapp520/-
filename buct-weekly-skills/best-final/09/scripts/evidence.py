"""Validate excerpt provenance using the Python standard library."""

import hashlib
import json
import re
import unicodedata


def require(condition, message):
    if not condition:
        raise ValueError(message)


def object_value(value, label):
    require(isinstance(value, dict), f"{label} must be an object")
    return value


def text(value, label):
    require(isinstance(value, str) and bool(value.strip()), f"{label} must be nonempty text")
    return value.strip()


def entries(value, label):
    require(isinstance(value, list), f"{label} must be an array")
    return value


def normalized(value):
    return " ".join(unicodedata.normalize("NFC", value).split())


def digest(value):
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                         allow_nan=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def index(rows, label):
    result = {}
    for row in entries(rows, label):
        row = object_value(row, f"{label} item")
        key = text(row.get("id"), f"{label} id")
        require(key not in result, f"duplicate {label} id {key!r}")
        result[key] = row
    return result


def corpus(data):
    sources = index(data.get("sources"), "source")
    for key, source in sources.items():
        if source.get("title") is not None or source.get("title_status") != "unreported":
            text(source.get("title"), f"source {key} title")
        text(source.get("file"), f"source {key} file")
        for value in entries(source.get("authors", []), f"source {key} authors"):
            text(value, "author")
        for field in ("doi", "version"):
            if source.get(field) is not None:
                text(source[field], f"source {key} {field}")
        if source.get("year") is not None:
            require(type(source["year"]) is int and 1000 <= source["year"] <= 2999,
                    f"source {key} year must be a four-digit integer")
    passages = index(data.get("passages"), "passage")
    for key, passage in passages.items():
        source = text(passage.get("source_id"), f"passage {key} source_id")
        require(source in sources, f"passage {key} references unknown source {source}")
        text(passage.get("locator"), f"passage {key} locator")
        text(passage.get("text"), f"passage {key} text")
    return sources, passages


def lock_to_index(data, source_index):
    """Resolve candidate mentions against original paragraphs, not ledger prose."""
    source_index = object_value(source_index, "source index")
    require(source_index.get("schema") == "buct-native-source-index/v1",
            "unsupported source index schema")
    sources, passages = corpus(source_index)
    native = {}
    for anchor, passage in passages.items():
        pid = text(passage.get("paragraph_id"), f"native paragraph ID for {anchor}")
        sid = text(passage.get("source_id"), f"paper ID for {anchor}")
        require(anchor == f"{sid}::{pid}", f"noncanonical source index key {anchor!r}")
        native[anchor] = passage
    aliases = {}
    warnings = list(source_index.get("warnings", []))
    for key, item in index(data.get("passages", []), "ledger anchor alias").items():
        sid = item.get("source_id")
        pid = item.get("paragraph_id")
        anchor = f"{sid}::{pid}" if sid and pid else key
        if anchor not in native or (key in native and key != anchor):
            warnings.append({"alias": key, "reason": "alias could not be resolved to original paragraph"})
            continue
        if key not in native:
            aliases[key] = {**native[anchor], "id": key}
    return {**data, "sources": list(sources.values()),
            "passages": [*native.values(), *aliases.values()], "source_warnings": warnings,
            "provenance_mode": "original_paragraph_index"}


def source_span(raw, start, end):
    """Map normalized token boundaries back to the decoded source when unambiguous."""
    if normalized(raw) == raw:
        return start, end
    cursor = 0
    left = right = None
    for token in re.finditer(r"\S+", raw):
        value = token.group()
        nfc = unicodedata.normalize("NFC", value)
        limit = cursor + len(nfc)

        def raw_at(delta):
            if value == nfc:
                return token.start() + delta
            for i in range(len(value) + 1):
                if unicodedata.normalize("NFC", value[:i]) == nfc[:delta]:
                    return token.start() + i
            return None

        if cursor <= start < limit:
            left = raw_at(start - cursor)
        if cursor < end <= limit:
            right = raw_at(end - cursor)
            break
        cursor = limit + 1
    if left is not None and right is not None:
        return left, right
    return None


def resolve(ref, passages, roles):
    ref = object_value(ref, "evidence item")
    key = ref.get("passage_id")
    if key is None:
        key = (text(ref.get("source_id"), "evidence source ID") + "::"
               + text(ref.get("paragraph_id"), "evidence native paragraph ID"))
    key = text(key, "evidence passage_id")
    require(key in passages, f"unknown passage {key!r}")
    quote = normalized(text(ref.get("quote"), "evidence quote"))
    role = text(ref.get("role"), "evidence role")
    require(role in roles, f"unsupported evidence role {role!r}")
    passage = passages[key]
    searchable = normalized(passage["text"])
    matches = []
    start = searchable.find(quote)
    while start != -1:
        matches.append(start)
        start = searchable.find(quote, start + 1)
    require(bool(matches), f"quote does not match passage {key!r}")
    supplied = ref.get("offset")
    require(supplied is None or (type(supplied) is int and supplied in matches),
            f"offset does not match passage {key!r}")
    require(len(matches) == 1 or supplied is not None,
            f"quote repeats in passage {key!r}; supply offset")
    offset = matches[0] if supplied is None else supplied
    result = {"passage_id": key, "source_id": passage["source_id"].strip(),
              "locator": passage["locator"], "quote": quote,
              "role": role, "offset": offset, "end": offset + len(quote)}
    for field in ("locator_kind","physical_page","bbox_pt","first_line","last_line"):
        if field in passage:
            result[field]=passage[field]
    span = source_span(passage["text"], offset, offset + len(quote))
    if span is not None:
        left, right = span
        raw_quote = passage["text"][left:right]
        if normalized(raw_quote) == quote:
            result.update(raw_quote=raw_quote, raw_offset=left, raw_end=right)
    if passage.get("paragraph_id") is not None:
        result["paragraph_id"] = passage["paragraph_id"]
    if ref.get("source_id") is not None:
        require(ref["source_id"] == result["source_id"], f"paper differs from passage {key!r}")
    if ref.get("paragraph_id") is not None:
        require(ref["paragraph_id"] == result.get("paragraph_id"),
                f"native paragraph ID differs from passage {key!r}")
    if ref.get("note") is not None:
        result["note"] = text(ref["note"], "evidence note")
    return result
