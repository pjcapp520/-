# Structured reading notes with verified sources

Read /input/case.json, the task and actual documents. List the case-defined output fields first and preserve exact case_id, field types and filenames in /app/output/result.json. Begin with an honest partial result, then fill each requested section or question. Keep transcripts, extracted pages and audit files in /app/work.

## Distinguish an author's result from an arithmetic inference

Mark a calculation from reported measurements as `inferred`, supply its reason and attach its original excerpts. Optional `derivation` accepts operation `difference` (second minus first) or `percent_change` (relative to first), `first` and `second` operands, claimed `value`, `unit` and optional rounding `places`. Each operand has anchor, value, unit and either a unique scoped quote or a column_header plus row_label. For a change from 8 mm to 13 mm, the claim may report a 5 mm difference; the report records both source locations. Explain why the measurements are comparable. Zero denominators, incompatible units and mismatched results leave a reviewable finding.

## Map evidence in the paper's order

1. Read section headings, methods, result tables, figure captions and supplementary file references. Extract or transcribe source blocks in visual reading order. For scanned or encrypted material, use available pinned extraction tools and report inaccessible regions separately. A printed page number and PDF page index are distinct.
2. Create an ordered blocks.json array. Each record needs source, locator and text, with optional page, section, kind and bbox_pt. Use a location precise enough to distinguish repeated text, such as physical p. 4, §3.2, Table 2 row A. Preserve short literal excerpts, original units and direction signs. Group tables by meaningful rows or blocks so another reader can check the metric and population alongside the number.
3. Write atomic notes in the requested roles. Common roles are question, data, method, result, conclusion and limitation. Tie conclusions to result evidence and keep author assertions separate from your inference. For each main result preserve the scope, comparator, effect, units and uncertainty as reported. Distinguish a paper's stated limitation from a limit inferred from design. Keep discordant readings or sources as a conflict with both locations.

## Validate and make notes reusable

Run the following commands from the Skill folder. In Harbor it is /skills/weekly-skill. Python 3.10+ standard library is sufficient.

    python3 scripts/source_index.py /app/work/blocks.json --out /app/work/index.json
    python3 scripts/paper_notes.py check /app/work/index.json /app/work/notes.json --out /app/work/audit.json --markdown /app/work/notes.md --tsv /app/work/notes.tsv

For PDF input, a layout-assisted workflow builds the anchor inventory without retyping the source.

    python3 scripts/parse_pdf.py /input/paper.pdf --out /app/work/layout --preview
    python3 scripts/source_index.py /app/work/layout --format layout --out /app/work/index.json

Use `--format markdown` with a Markdown manuscript to retain its section paths. For mixed inputs, assemble one ordered blocks array with distinct source filenames. Read `section_map` in the audit. Each source and full section path lists its grounded note IDs. Re-open uncovered substantive sections and fill or explain gaps within the case scope. Keep Methods/Calibration and Results/Calibration distinct when both exist.

The optional layout reader uses installed PyMuPDF 1.24+ or Poppler pdftotext and optional offline Tesseract. Review candidate table cells and OCR against the resulting page PNGs. Use the blocks input for hand-corrected evidence, non-PDF artifacts or mixed sources. For PDF table rows, the inventory includes actual cell texts and locations. Separators in the row text are for navigation.

notes.json is an object with a notes array. Each note contains id, role, claim, status and evidence entries with anchor and quote. Values of status are supported, inferred, not_reported, uncertain, and conflict. Supply a reason for every status besides supported. An evidence anchor is the ID from index.json. Its quote must occur within that block. A source may repeat a phrase elsewhere, so examine whether this occurrence supports the claim. Optional scope and keywords retain conditions and search terms. For key numbers, set measurements to an array of objects with value, unit and the relevant anchor. Use the reported units verbatim. If computing a result, identify it as inferred and record its operands, method and source locations instead of presenting it as directly verified.

Add optional links between your note IDs with type and target. For example, write {"type":"qualifies","target":"r2"} in a limitation note. Other relationship types are supports, contrasts and derived_from. Check ambiguous comparators and any causal or statistical interpretation yourself. Use --roles with a comma-separated list if the case explicitly requires a different schema. Record absent information as a noted boundary rather than filling the missing field from general knowledge.

The checker verifies anchors, detects missing required roles and numeric or unit mismatches, and exports as editable Markdown/TSV in source order. It keeps invalid items in the JSON audit while omitting them from the clean exports. Review each flagged quantity and confirm that the cited passage supports the same variables, conditions and statistic. Choose the artifacts the case requires, preserving sources, uncertainty and change records. Use a real renderer when delivering editable Office artifacts, and audit all final JSON keys and artifact paths.

Example search using two terms that must both occur in the reviewed claims, scope or keywords.

    python3 scripts/paper_notes.py search /app/work/audit.json drift calibration --role result --out /app/work/search.json

## Minimal example

For comparisons in a results table use `measurements` with `anchor`, `value`, `unit`, `row_label` and `column_header`. Quote the row including the target cell. The checker resolves the named column under its exact header and records its box. For example a row “Panel A | 8 | 13” under “Initial (mm)” and “Residual (mm)” supports 13 mm residual. Interchanging the columns fails even though both numbers occur in one quote. A unit printed in parentheses or brackets in the header can support a bare cell. For multi-level headers or merged cells transcribe the verified composite header in the evidence block and retain its page and column provenance. For prose evidence omit these two table-specific fields.

Set `--markdown` or `--tsv` to actual requested filenames under /app/output after creating the directory. Markdown includes quotes, anchored locations and relationships. Search the audit by terms in the original quotes, sections, locators, claims, scope or keywords. Deliver the notes in the original section order and include any case-specific paper card, terminology or questions in the draft. To publish a reviewed case-shaped draft use `python3 scripts/deliver.py /input/case.json /app/work/draft.json`. If a case field called `notes` accepts the audit's exact row structure, add `--put /notes /app/work/reviewed.json /notes` using only the reviewed rows. Add `--artifact notes.md` only when actually required. The publisher checks identity, declared keys and simple types, and atomically writes /app/output/result.json. Verify free-text or advanced schema requirements by reading the actual contract.

For an illustrative block “Median drift was 2 mm under calibration protocol A.” at p. 2, Table 1, create a result note “Median drift was 2 mm”, scope “calibration protocol A”, and include the complete quote with its verified anchor. Add {"value":2,"unit":"mm","anchor":"copy the source anchor ID"} to measurements. A note reporting 20 mm fails a check if 20 mm is absent at that evidence location. If humidity conditions are absent, add a not_reported limitation with the reason.

