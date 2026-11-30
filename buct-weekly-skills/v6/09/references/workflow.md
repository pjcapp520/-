# Evidence-bound nanopublications

## Separate observations, conditions and counterevidence

Before encoding a measurement, answer two questions from the supplied text: which passage reports the outcome and which passage gives its conditions? An observed outcome in the object needs a direct or attributed excerpt. A number in discussion/context alone can establish an explicitly identified condition, not the focal outcome. Keep contrary evidence as a distinct link in the provenance graph, preserving its original paper, quote and location. In the TriG output supporting derivation uses prov:wasDerivedFrom, context uses local:hasContext, and counterevidence uses local:hasCounterevidence. Reopen the rendered ledger and confirm that opposing findings remain distinguishable.

## Run a case

1. Read the supplied `/input/case.json` and `task.md`, then identify which papers and sections the task actually covers. Preserve the original `case_id`, input identifiers and every field and type specified by `output_contract`. Use files under `/input` as the evidence base, even if the material label suggests a different topic. Work in `/app/work` and save deliverables under `/app/output`.
2. Inventory each paper with a short `id`, its actual relative `file`, and `title`. Preserve reported `authors`, `year`, `doi`, and `version` when available. Keep a missing value null or absent. Distinguish preprint from version of record. Extract complete, independently locatable snippets into a passage ledger. For PDFs try `pdftotext -layout`, then inspect pages visually where layout or OCR is ambiguous. Use 1-based PDF page plus printed label if available, section and paragraph or table/figure with row/cell or panel. For text, use line range and section. Mark visual transcriptions and OCR uncertainty in the case record. Save a valid preliminary `result.json` early.
   - When the input contains paper JSON with native paragraph IDs, independently index those actual input files before drafting claims. Substitute real paper ID(s) and file(s). Repeat `--paper` for multiple originals and optionally pass `--manifest` with their metadata. Use explicit source-ID/paragraph-ID anchors in claim evidence:

   ```sh
   python3 /skills/weekly-skill/scripts/index_sources.py --paper paper-id=/input/material.json --out /app/work/sources.json
   ```

   Review warnings and keep any conflicting native IDs unresolved. Use index_sources.py for searchable PDFs or UTF-8 text. For image-only pages, transcribe from the image with a physical-page locator and disclose OCR uncertainty.
3. Work in pairs of candidate and countercheck. For each candidate identify the measured or asserted subject, one directed predicate, one object, polarity, modality, and condition. Split coordinated conclusions only when each clause stays meaningful and supported by itself. Carry over comparator, units, sample/population and run conditions. Separate observations from author interpretations and hypotheses. Prefer the original result or relevant table to a discussion paraphrase; retain the source of an attributed assertion when working from a review. A nonsignificant test is not evidence that two populations are equal. An observation under one condition is not a general result. Evidence through an explicit inferential step requires that rationale and a boundary.
4. Record the smallest quote(s) that jointly allow a reviewer to verify the assertion. Keep one quote for a result and another for its scope if the scope is elsewhere. Keep meaningful contradictory evidence and explain material differences. Use `direct`, `inference`, `context`, and `counterevidence` to distinguish roles. Treat fuzzy alignments, missing papers, unclear figures, untrusted OCR, and unsupported candidates as unresolved, with location and reason. Keep unresolved candidates in the case's uncertainty record.
5. Write the ledger JSON described below, then run:

   ```sh
   python3 /skills/weekly-skill/scripts/nanopub.py /app/work/ledger.json --source-index /app/work/sources.json --out /app/work/exports
   ```

   Omit `--source-index` for the transcribed-passage route. Exit 0 means all candidates passed the structural checks. Exit 1 means partial or unable, with valid candidates and row-level issues. Exit 2 means invalid input or I/O failure. The index takes exact text and location from the original paragraph and disallows ledger overrides. For direct observed claims the script checks a practical fixed vocabulary of number+unit tokens against same-paper direct and contextual quotes. Preserve source units to make this check useful. Record a scientifically warranted conversion as a separate inferential statement with the calculation and uncertainty if the task asks for it. This check finds substitutions and mixed-paper quantities. It cannot certify scientific entailment, comparison direction or atomization. Check those against at least one accepted claim per source and every inference, disagreement and evidence correction.
6. Populate `/app/output/result.json` using the case schema and actual identifiers, retaining claim structure, locators, uncertainty, status and change records. Reference JSON or TriG paths only after copying generated files the case needs into `/app/output`. Report partial status for unmet contract fields or unresolved requested claims, and distinguish missing source from unreadable material and ambiguous interpretation. Validate final JSON with `python3 -m json.tool /app/output/result.json`.

## Runtime tools for source review and delivery

The indexer accepts a single original per `--paper`, either structured JSON or a publisher JATS `.xml` / `.nxml` article. XML mode extracts named paragraphs from the body and abstract, resolves their section paths, and reads article metadata. A paragraph without a native ID is counted as omitted. JSON or XML can be primary material; use the organizer's paragraph index when its IDs differ from the publisher XML. Read the underlying XML separately to resolve math and formatting. Record missing or ambiguous renderings as limitations. Skip a duplicate representation of the same DOI/version when counting independent sources.

Retrieve potential evidence using the question's actual terms, then read the surrounding source. The search returns original paragraphs ranked within each independent paper, including a separate empty list when the terms have no hits. A paper's discussion of another study uses `attributed` evidence with a note and uncertainty. For directly reported measurements, preserve the exact comparator in p-values and the reported sample size. The checker covers common units and explicit n, p, r, F1, RMSE, AUC, accuracy, precision or recall with comparison operators. It cannot adjudicate every reporting convention. One claim has one reporting source. Two papers making the same assertion yield separate IDs. Opposing evidence can be cited from another paper with a rationale. For native text, `raw_offset:raw_end` identifies the original Unicode substring before whitespace/NFC normalization when it can be reconstructed; verify `raw_quote` against that paragraph.

```sh
S=/skills/weekly-skill/scripts
python3 "$S/find_passages.py" /app/work/sources.json "actual comparator outcome metric" --per-paper 3
python3 "$S/finish_case.py" --case /input/case.json --bundle /app/work/exports/nanopublications.json --fields /app/work/reviewed.json --out /app/output/result.json
```

The finalizer fills exact-name fields from the computed bundle, including `claims`, `assertions`, or `nanopublications` for publication arrays. For a different field name use e.g. `--bind units=/bundle/publications` only if that is its actual meaning. Put case-specific interpretation, missing evidence, change records and requested artifact paths in `reviewed.json` as an object with the contract's field names. Omit `--fields` when no additional fields are needed. Validate required keys, basic nested types, lengths and enums before replacing the output. For prose contracts or constraints outside these checks, inspect the contract and verify those requirements directly. Generated artifacts are local drafts; copy requested files into the output directory.

## Ledger interface

- With a source index, omit `sources` and `passages` in the ledger. The index supplies original text, bibliographic facts, `source_id` and native `paragraph_id`; an evidence row may give that pair directly instead of `passage_id`. For manually transcribed materials, supply `sources` with unique `id`, `file`, `title` and optional bibliographic facts above, plus `passages` with unique `id`, `source_id`, `locator` and actual `text`. Keep transcriptions short enough for unambiguous review.
- `claims`: objects with `subject`, `predicate`, `object`, `condition`, `polarity`, `modality`, `statement`, `evidence` and optional `uncertainty` array. For `condition`, explicitly mark an unreported condition as such. Use `affirmed` or `negated` polarity and `observed`, `author_interpretation` or `hypothesis` modality. Predicate vocabulary lives in the script, with `other` plus `relation_label` for a faithful fallback. Keep repeated evidence for the same scoped proposition on the same claim.
- Each evidence row has `passage_id`, `quote`, `role`, optional `offset` and optional `note`. `inference` and `counterevidence` require a note. For repeated quote strings, select the correct occurrence using a zero-based offset into the NFC-normalized passage with whitespace collapsed to single spaces. Output offsets are Unicode character indices in that same normalized string, end exclusive. Match source text case-sensitively.
- Export JSON preserves structured claims, source metadata, exact normalized evidence, `assessment`, and bibliographic version provenance. TriG represents each claim with separate head, assertion, provenance and publication-info graphs. The assertion node preserves qualifiers and epistemic status so downstream consumers do not infer an unconditional triple. IDs are deterministic local identifiers. The bundle creates local draft nanopublications and sends nothing to public servers.

## Minimal synthetic example

Illustrative input `ledger.json`:

```json
{
  "sources": [{"id":"p1","file":"fixture.txt","title":"Synthetic timing example"}],
  "passages": [{"id":"s1","source_id":"p1","locator":"Results, line 2","text":"At 24 °C, timer A recorded 11 ms for setup B."}],
  "claims": [{
    "subject":"timer A","predicate":"measures","object":"11 ms for setup B",
    "condition":"24 °C","polarity":"affirmed","modality":"observed",
    "statement":"Timer A recorded 11 ms for setup B at 24 °C.",
    "evidence":[{"passage_id":"s1","quote":"At 24 °C, timer A recorded 11 ms for setup B.","role":"direct"}]
  }]
}
```

Run `python3 scripts/nanopub.py ledger.json --out exports` from this Skill directory. Illustrative outcome is one `directly_grounded` scoped claim tied to `p1`, Results line 2, in `exports/nanopublications.json` and `exports/nanopublications.trig`.

Dependencies are Python 3.10+ standard library and the case runtime's source readers. The formats follow [Nanopublication Guidelines](https://nanopub.net/guidelines/working_draft/) and [RDF 1.1 TriG](https://www.w3.org/TR/trig/).

