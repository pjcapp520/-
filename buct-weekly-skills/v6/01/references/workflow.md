# Source-aligned scientific translation

Read the original file and requested target language, scope and output schema. In Harbor read /input/case.json and the supplied task. Build result.json under /app/output with the exact case_id and output_contract fields. Write verified early work as a partial result, then update after review. Keep staging files under /app/work.

## Check numeric limits in both languages

Read the opening or closing bound together with the number it governs. The merge checks inclusive and exclusive upper and lower limits in common English, Chinese and mathematical forms. A source phrase such as `at least 8 mm` can become `至少 8 mm`. A target saying `至多 8 mm` is marked for review even when the numeric placeholder survives. Inspect rearranged clauses, implicit thresholds and each protected value's referent before accepting the reviewed translation.

## 1. Freeze the scope

- Inventory every in-scope heading, paragraph, caption, table row, note and displayed formula before translating. Inspect two-column PDF pages in reading order. For scans use available OCR and compare difficult characters against a real render. Retain printed page labels separately from 1-based physical pages.
- Enter the ordered source inventory as a JSON array. Each block has source, locator, text and optional page, section and kind. Make locator unique within the source, for example physical p. 4, right column, paragraph 2 or Table 3, row B, yield. An across-page paragraph keeps both locations. Mark unreadable regions with explicit boundaries and retain their IDs for partial delivery.
- Use original-language text and preserve formulas in verbatim TeX or verified Unicode. Build a short glossary from the requested terminology plus repeated domain terms. Use entries with source and target, optional accepted alternatives, and a case note for senses that require manual resolution. Freeze the glossary before editing target segments.

## 2. Translate and restore

From the Skill folder run these commands with the real filenames. In Harbor the Skill folder is /skills/weekly-skill.

    python3 scripts/source_index.py /app/work/blocks.json --out /app/work/index.json
    python3 scripts/translate_segments.py prepare /app/work/index.json --glossary /app/work/glossary.json --sentences --lock-terms --target-language zh --out /app/work/prepare

Use the requested target language. For Markdown use `--format markdown` on the indexer to preserve heading paths. With `--sentences`, sibling IDs share a parent paragraph and retain character ranges and locators. Read the entire parent before resolving a pronoun or translating a contrast. Join sibling translations in order if the requested result is paragraph-aligned, or omit this switch to translate whole paragraphs directly.

Use `--lock-terms` with a glossary reviewed in context. Every occurrence of an unambiguous term gets a placeholder that restores its target-language rendering. Read both the glossary and placeholder definitions while translating. Literal equations and references take priority over intersecting terms. Give a polysemous term `"lock":false` or alternatives in `accepted`. Resolve each sense and record its rationale in the optional target row's `translation_note`. For example, two occurrences of “phase lag” with target “相位滞后” restore to two target occurrences. Review omitted actors and implicit predicates yourself.

For plain UTF-8 documents source_index.py also accepts --format text and separates paragraphs by blank lines with original line locations. No Python packages or network calls are required. The prepared manifest and batches preserve source order and exact protected spans for common values, references and explicit TeX. Read each batch with read-only neighboring context. Return one JSON array per batch with entries shaped like {"id":"copied ID","masked_target":"translation with original placeholders"}. Record a reason instead of masked_target for text that cannot be read or translated. Keep formulas and citations intact. Tokens can reappear in another segment because they are only meaningful within the current ID.

For a PDF, the bundled layout reader and source index can prepare the inventory directly.

    python3 scripts/parse_pdf.py /input/paper.pdf --out /app/work/layout --preview
    python3 scripts/source_index.py /app/work/layout --format layout --out /app/work/index.json

The layout reader uses installed PyMuPDF 1.24+ or Poppler pdftotext, with optional offline Tesseract for scans. Review the page index, any candidate table cells, and reading order before translating. Use --pages to limit an explicitly requested page range. Use the structured blocks input for a narrower section, a case-specific table layout or a manually repaired region. The automatic path retains source line IDs and renders page PNGs for actual verification. Equation blocks are protected in full.

    python3 scripts/translate_segments.py merge /app/work/prepare/manifest.json /app/work/target-*.json --out /app/work/merged.json --tsv /app/work/bilingual.tsv

The merger restores exact source strings and emits a row for every source ID. It isolates missing or duplicated placeholders and conflicting retries without guessing values. It also flags changed anchor order, new numeric expressions, missing locked terms and common English/Chinese cue changes. Batch files can be translated and checked incrementally. An identical repeated result is safe. Remove obsolete conflicting copies before retrying and preserve material corrections in the change record.

## 3. Review and deliver

Write the bilingual table to the requested final filename (for a TSV, create /app/output and use merge's `--tsv /app/output/bilingual.tsv`). Include input, location, source, translation and adjudication. Deliver the glossary and its source occurrences if required. Record actual corrections and reasons.

Build the case-shaped `/app/work/draft.json` with results, evidence, current status and gaps. Publish it with `python3 scripts/deliver.py /input/case.json /app/work/draft.json` and repeat after corrections. If the actual contract has an `alignment` array that accepts merged rows, add `--put /alignment /app/work/merged.json /items`. Otherwise project reviewed rows into the required structure in the draft. Add `--artifact bilingual.tsv` when that file is required. The publisher checks case ID, declared required keys, simple schema types and specified files before replacing result.json. Check prose-defined requirements and advanced schema constraints yourself.

- Review individual clauses for negation, causal strength, modifiers, denominators, comparison direction and antecedents. Inspect which value, confidence interval and reference belongs to which claim, especially after moving clauses. Chinese and English cues are hints. Other languages and implied relationships need direct review. Numeral-noun word order can legitimately change, so adjudicate each reorder by comparing the source claim.
- Check Greek glyphs, mathematical subscripts and any display formula not carried as a protected TeX span. For a genuinely unreadable image equation, preserve its source location and report the unresolved content.
- Compare scope against the source inventory and inspect every merged status. A successful merge certifies represented anchors, not translation quality. Publish the required original/translation alignment and glossary with evidence and outstanding issues. If the case requires editable Office output, generate it from the reviewed rows using the available pinned tools and render a real preview. Check all output file paths and case output fields before finalizing.

## Minimal example

A synthetic source block {"source":"example.pdf","locator":"p. 2 para. 1","page":2,"text":"The drift was 2.5 mm [3]."} produces masked text “The drift was @@A0001@@ @@A0002@@.”. Use the manifest ID and target “漂移为 @@A0001@@ @@A0002@@。” The merge restores “2.5 mm [3]” and keeps the physical location. If a placeholder disappears, the row remains partial and no replacement number is invented.

