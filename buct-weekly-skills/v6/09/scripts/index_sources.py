"""Index native paragraph identifiers and bibliographic metadata from paper JSON or JATS XML."""

import argparse
import hashlib
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET
from page_sources import source_blocks


ID_FIELDS = ("paragraph_id", "paragraphId", "para_id", "jats_id", "xml_id", "xml:id", "id", "pid")
TEXT_FIELDS = ("paragraph_text", "text", "plain_text", "content", "paragraph")
SECTION_FIELDS = ("section_path", "section", "section_title", "heading")


def first(row, fields):
    return next((row[k] for k in fields if k in row and row[k] not in (None, "", [], {})), None)


def heading(value):
    if isinstance(value, list):
        return " / ".join(item for item in value if isinstance(item, str) and item.strip())
    return value.strip() if isinstance(value, str) else ""


def collect_paragraphs(value, section="", source_id=None, excluded=None):
    if isinstance(value, list):
        for child in value:
            yield from collect_paragraphs(child, section, source_id, excluded)
    elif isinstance(value, dict):
        owner = first(value, ("source_id", "paper_id", "document_id"))
        if source_id and isinstance(owner, str) and owner != source_id:
            if excluded is not None:
                excluded.add(owner)
            return
        own_section = heading(first(value, SECTION_FIELDS)) or section
        pid, content = first(value, ID_FIELDS), first(value, TEXT_FIELDS)
        # An explicit native paragraph ID is authoritative. A generic ID is useful
        # only for a text leaf, not for a section containing further paragraphs.
        explicit = any(isinstance(value.get(key), str) and value[key].strip()
                       for key in ID_FIELDS[:-2])
        children = [(key, child) for key, child in value.items()
                    if isinstance(child, (dict, list)) and key not in {
                        *SECTION_FIELDS, "metadata", "authors", "affiliations", "references",
                        "citations", "annotations", "xrefs", "identifiers"}]
        has_children = any(child for _, child in children)
        if (explicit or not has_children) and isinstance(pid, (str, int)) and not isinstance(pid, bool):
            if isinstance(content, str) and content.strip():
                identifier = str(pid).strip()
                if identifier:
                    yield identifier, own_section, content
        for key, child in children:
            if key in {"paragraphs_by_id", "paragraph_map", "paragraphs"} and isinstance(child, dict):
                for child_id, item in child.items():
                    if isinstance(item, str):
                        yield child_id, own_section, item
                    elif isinstance(item, dict):
                        yield from collect_paragraphs({"paragraph_id": child_id, **item}, own_section,
                                                      source_id, excluded)
                continue
            yield from collect_paragraphs(child, own_section, source_id, excluded)


def jats(raw):
    root = ET.fromstring(raw)
    # Strip namespace prefixes from tags. xml:id remains a qualified attribute.
    for element in root.iter():
        element.tag = element.tag.rsplit("}", 1)[-1]
    if root.tag != "article":
        raise ValueError("expected one JATS article; pass each original separately")

    def content(element):
        return "" if element is None else "".join(element.itertext()).strip()

    metadata = {}
    meta = root.find("./front/article-meta")
    if meta is not None:
        metadata["title"] = content(meta.find("./title-group/article-title"))
        metadata["doi"] = content(meta.find("./article-id[@pub-id-type='doi']"))
        metadata["version"] = content(meta.find("./article-version"))
        years = [content(date.find("year")) for date in meta.findall("./pub-date")]
        metadata["year"] = next((int(y) for y in years if len(y) == 4 and y.isdigit()), None)
        metadata["authors"] = []
        for person in meta.findall("./contrib-group/contrib"):
            if person.get("contrib-type", "author") == "author":
                name = " ".join(filter(None, (content(person.find("./name/given-names")),
                                              content(person.find("./name/surname")))))
                name = name or content(person.find("collab")) or content(person.find("string-name"))
                if name:
                    metadata["authors"].append(name)
        license_node = meta.find("./permissions/license")
        if license_node is not None:
            metadata["license"] = license_node.get("{http://www.w3.org/1999/xlink}href") or content(license_node)
    rows, issues = [], []
    unanchored = 0

    def walk(element, path):
        nonlocal unanchored
        if element.tag in {"ref-list", "sub-article", "supplementary-material", "back"}:
            return
        if element.tag in {"sec", "fig", "table-wrap", "abstract"}:
            name = (content(element.find("title")) or content(element.find("label"))
                    or element.get("sec-type") or element.tag)
            path = [*path, name]
        if element.tag == "p":
            pid = element.get("id") or element.get("{http://www.w3.org/XML/1998/namespace}id")
            value = content(element)
            if pid and value:
                rows.append((pid, " / ".join(path), value))
            elif value:
                unanchored += 1
            return
        for child in element:
            walk(child, path)

    for section in [*root.findall("./front/article-meta/abstract"), *root.findall("./body")]:
        walk(section, [])
    if unanchored:
        issues.append(f"{unanchored} JATS paragraph(s) without native IDs omitted")
    return {k: v for k, v in metadata.items() if v}, rows, issues


def bibliographic(data):
    containers = [data]
    for key in ("paper", "article", "metadata", "source", "bibliographic"):
        if isinstance(data.get(key), dict):
            containers.insert(0, data[key])
    result = {}
    for field, names in {
        "title": ("title", "article_title"),
        "doi": ("doi", "DOI"),
        "year": ("year", "publication_year"),
        "authors": ("authors", "author"),
        "version": ("version", "article_version"),
        "license": ("license", "licence"),
    }.items():
        for row in containers:
            value = first(row, names)
            if field == "year" and isinstance(value, str) and value.isdigit():
                value = int(value)
            if field == "authors" and isinstance(value, list):
                authors = []
                for author in value:
                    if isinstance(author, dict):
                        author = first(author, ("name", "literal", "display_name")) or " ".join(
                            str(author[key]) for key in ("given", "family") if author.get(key)
                        )
                    if isinstance(author, str) and author.strip():
                        authors.append(author.strip())
                value = authors
            if field == "year" and type(value) is int and 1000 <= value <= 2999:
                result[field] = value
                break
            if field == "authors" and value:
                result[field] = [value.strip()] if isinstance(value, str) else value
                break
            if field not in {"year", "authors"} and isinstance(value, str) and value.strip():
                result[field] = value.strip()
                break
    return result


def read(path):
    return path.read_bytes()


def manifest_rows(value):
    if isinstance(value, list):
        for item in value:
            yield from manifest_rows(item)
    elif isinstance(value, dict):
        source_id = first(value, ("source_id", "paper_id", "document_id", "id"))
        filename = first(value, ("material_file", "file", "path", "filename"))
        if isinstance(source_id, str) or isinstance(filename, str):
            if first(value, ("title", "doi", "DOI", "authors")):
                yield str(source_id or ""), str(filename or ""), bibliographic(value)
        for child in value.values():
            if isinstance(child, (list, dict)):
                yield from manifest_rows(child)


def make_index(arguments):
    manifest = []
    if arguments.manifest is not None:
        manifest = list(manifest_rows(json.loads(read(arguments.manifest))))
    sources, passages, warnings = [], [], []
    seen_papers = set()
    for spec in arguments.paper:
        source_id, sep, filename = spec.partition("=")
        if not sep or not source_id.strip() or not filename.strip() or "::" in source_id:
            raise ValueError("--paper requires SOURCE_ID=PATH and SOURCE_ID cannot contain '::'")
        source_id = source_id.strip()
        if source_id in seen_papers:
            raise ValueError(f"duplicate paper ID {source_id!r}")
        seen_papers.add(source_id)
        path = Path(filename)
        raw = read(path)
        excluded = set()
        locations = {}
        if path.suffix.lower() in {".pdf",".txt",".md"}:
            metadata,native,locations,issues = source_blocks(path,raw)
            warnings.extend({"source_id":source_id,"reason":msg} for msg in issues)
        elif path.suffix.lower() in {".xml", ".nxml"}:
            metadata, native, issues = jats(raw)
            warnings.extend({"source_id": source_id, "reason": msg} for msg in issues)
        else:
            data = json.loads(raw)
            if not isinstance(data, (dict, list)):
                raise ValueError(f"{source_id}: expected paper JSON or a JATS XML file")
            metadata = bibliographic(data) if isinstance(data, dict) else {}
            native = list(collect_paragraphs(data, source_id=source_id, excluded=excluded))
            if excluded:
                warnings.append({"source_id": source_id, "excluded_sources": sorted(excluded),
                                 "reason": "other paper identifiers in input; confirm by using independent originals"})
                # An aggregate's root metadata can belong to a different article.
                metadata = {}
        candidates = [values for sid, fn, values in manifest if sid == source_id
                      or (fn and Path(fn).name == path.name)]
        if len(candidates) > 1:
            candidates = [values for sid, _, values in manifest if sid == source_id]
        if len(candidates) == 1:
            for key, value in candidates[0].items():
                if key in metadata and metadata[key] != value:
                    warnings.append({"source_id": source_id, "field": key, "reason": "manifest and paper disagree",
                                     "paper_value": metadata[key], "manifest_value": value})
                metadata.setdefault(key, value)
        digest = hashlib.sha256(raw).hexdigest()
        doi = metadata.get("doi", "").casefold().removeprefix("https://doi.org/")
        duplicate = next((s for s in sources if s["input_sha256"] == digest or
                          doi and s.get("doi", "").casefold().removeprefix("https://doi.org/") == doi
                          and s.get("version") == metadata.get("version")), None)
        if duplicate:
            warnings.append({"source_id": source_id, "duplicate_of": duplicate["id"],
                             "reason": "same input bytes or same DOI/version; kept one paper"})
            continue
        source = {"id": source_id, "file": path.name, "title": metadata.pop("title", None),
                  "input_sha256": digest, **metadata}
        if not source["title"]:
            source["title_status"] = "unreported"
        lookup = {}
        conflicts = set()
        for pid, section, content in native:
            row = {"id": f"{source_id}::{pid}", "source_id": source_id, "paragraph_id": pid,
                   "locator": f"{section + ' / ' if section else ''}original paragraph {pid}", "text": content,
                   **locations.get(pid,{})}
            if pid in lookup and lookup[pid]["text"] != row["text"]:
                conflicts.add(pid)
            lookup[pid] = row
        for pid in sorted(conflicts):
            del lookup[pid]
            warnings.append({"source_id": source_id, "paragraph_id": pid,
                             "reason": "duplicate native identifier with differing text"})
        if not lookup:
            warnings.append({"source_id": source_id, "reason": "no usable native paragraph IDs found"})
        sources.append(source)
        passages.extend(lookup.values())
    return {"schema": "buct-native-source-index/v1", "sources": sources,
            "passages": passages, "warnings": warnings}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--paper", action="append", required=True, metavar="SOURCE_ID=PATH")
    p.add_argument("--manifest", type=Path)
    p.add_argument("--out", required=True, type=Path)
    args = p.parse_args()
    try:
        report = make_index(args)
        if not report["passages"]:
            raise ValueError("none of the input papers exposed usable native paragraph IDs")
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8", newline="\n")
        print(f"{len(report['sources'])} source(s), {len(report['passages'])} paragraph(s), "
              f"{len(report['warnings'])} warning(s)")
    except (OSError, ValueError, ET.ParseError, RecursionError) as exc:
        print(f"Cannot index paper: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
