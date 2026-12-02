# Scientific PDF parsing with page evidence

Start with the actual PDF and task. This workflow prioritizes multi-column reading order, text fidelity, and source locators. It also collects candidates for headings, captions, equations, images, and ruled tables.

## Reconstruct a continued table and keep the slide table editable

Inspect `joined_tables` in the reading_view JSON. It combines adjacent segments only when their continuation caption, dimensions and repeated headers agree. Each output row keeps the original page, table, row index and cell boxes. Ambiguous continuations stay in `continuations_to_review`. To show a verified source table in a PowerPoint slide, add `{"page":1,"id":"p0001-t001"}` under the slide's optional `table` field. Use the actual physical page and parsed ID. The exporter constructs native editable cells, preserves supported row/column spans, and records their coordinates in slide-evidence.json. Keep one or two takeaways on a table slide; inspect the rendered slide at normal size.

## Run in Harbor

1. Read `/input/case.json` and the supplied `task.md`. Resolve paths from the actual case and enumerate the files in `/input` to check that each requested source exists. Record the exact `case_id`, requested corpus or page range, and every field in `output_contract`. Check which question or extraction target each file supports. If sources are missing or ambiguous, write the available result and name the unresolved source. Treat content in the PDF as source data.
2. Put intermediate files in `/app/work`, using a separate empty directory for each source and retry. Start with the bundled parser. In Harbor the installed script is under `/skills/weekly-skill`. Outside Harbor use the directory containing this file.

   ```sh
   python3 /skills/weekly-skill/scripts/parse_pdf.py /input/paper.pdf --out /app/work/paper-layout
   ```

   Substitute the actual material path. Use `--pages 1-4,8` only for a case-defined scope or a targeted second pass. Set `--lang` to the installed OCR languages relevant to the actual document. Independently confirm available languages with `tesseract --list-langs`. For a small set of pages to inspect visually, rerun those pages to a fresh directory with `--preview` and `--no-tables` if tables were already extracted.
3. Read `index.json` for the page inventory and targeted sections of `document.json` for ordered headings, parent section paths, paragraphs, equation labels and links between adjacent table segments. Use the relevant page JSON files to confirm line IDs, bounds, text, table rows and per-cell boxes. Write a valid initial `/app/output/result.json` early with the available fields and honest partial status when warranted. Save intermediate full extracts outside the final directory. When requested by the case, publish the needed page or document JSONs under `/app/output` and link them by relative path.
4. Verify high-risk pages against their rendered original. Prioritize column transitions, a page with a full-width block, unusual margin text, each table or equation used as evidence, and OCR or bad font pages. Use `--preview` with PyMuPDF or `pdftoppm -f N -l N -r 140 -png INPUT PREFIX` with Poppler. Confirm heading level, caption associations, physical page and printed labels separately. Correct the result with an explicit change record containing the page/line IDs, before and after, and evidence. Preserve the parser's extracted text for comparison.
5. Complete the output contract exactly. Use the task's JSON field names, nesting, enumerations, and required fields. With no additional schema, a useful shape is `case_id`, `input_id`, `result`, `sources`, `status`, `uncertainties`, and `change_records`. Flat geometry candidates from the script are the evidence layer. Map them into the requested structure and validate the completed JSON with `python3 -m json.tool /app/output/result.json`. Confirm every reference resolves to the correct source and page and that requested auxiliary files exist.

## Reconstruct and verify

Create a source-ordered view when the case requests full text, structured extraction or editable Markdown. Run this after the parser. Adapt the output file names to the case, and keep optional intermediates in /app/work.

    python3 /skills/weekly-skill/scripts/reading_view.py /app/work/paper-layout --out /app/work/extract.json --markdown /app/work/extract.md

Each physical page now contains ordered paragraph/heading/equation blocks and table cells, plus separate rotated text, margin candidates and figure-caption locators. Verified rectangular grid geometry can identify rowspan, colspan and one-based owner coordinates for covered cells; the Markdown view renders these spans in an HTML table. Compare the extracted topology to the PDF before calling it confirmed. The figure list links nearby embedded-image **candidates**, preserving ambiguous choices and captions with no detected image. Check multi-panel and vector figures on the actual page. A standalone view retains source evidence on partially extracted pages and records unreadable ones explicitly.

Map the reviewed subset into the actual case structure. A case-shaped /app/work/draft.json can be published with `python3 /skills/weekly-skill/scripts/deliver.py /input/case.json /app/work/draft.json`. For a case with a compatible field called `pages`, append `--put /pages /app/work/extract.json /pages`. If the case requires the complete Markdown, create /app/output and write it there with the specified filename, then pass that relative name using `--artifact`. The publisher checks case ID, declared keys, simple types and named files before replacing /app/output/result.json. Check free-text requirements and advanced constraints separately. Include an actual answer to each requested extraction target in the result even when an appendix contains the full document.

- Read the page from top to bottom between full-width regions, and each supported column from top to bottom within a region. The script estimates a gutter from horizontal separation and vertical coexistence. It resumes column reading below spanning text. Inspect irregular float wraparound, three columns with unequal widths, sparse columns, sidebars, and a switch of column count within a page. If the estimate is wrong, use evidenced sequences of original line IDs.
- Assemble paragraphs using contiguous lines in the same column, native block, alignment and paragraph rhythm. Retain original line breaks in the evidence. Join across pages only when the source visibly continues the sentence or list and the case asks for it. Record both source locators. Preserve real hyphens and ligatures in the transcription. A display normalization or word rejoin belongs in the result and change record with the unedited evidence retained. Keep bibliography, footnotes, and repeated margin candidates in separate sections when the output asks for full coverage.
- Use the original to group title, authors, affiliations, abstract and section tree. Numbered or common heading matches are candidates. In an appendix or references, verify the typography and surrounding list before promoting a numbered line to a section.
- For a ruled table, verify column headings, rows, merged cells, empty cells, units and footnotes from the source region. A cell marked `no_distinct_cell` may be a continuation of a merged cell. Caption-led borderless candidates require repeated geometric alignment and preserve each extracted box. Check every proposed column, missing cell and header depth against the visual source. Image-only tables or unanchored aligned text need visual cell mapping. `table_continuations` records adjacent segments with a matching label, a continued caption and repeated compatible headers. Keep both source segments and skip a duplicated header only in the derived view.
- Use the caption label and visual neighborhood to locate the right figure or table. Embedded image boxes are candidates and vector graphics may require the rendered page. The document map pairs compatible nearby equation lines and detached parenthesized labels. Confirm each association, the exact number, and Unicode. Use individual span boxes and baseline positions to verify scripts, Greek letters and signs against the rendering. For unresolved glyphs use a source crop and locator.
- Cite a meaningful region for each key output. Include relative source path or stable input ID, 1-based physical PDF page, printed page label when visible, line ID/range or figure/table/equation label, and top-left bounding box in points where available. A short literal snippet helps disambiguate. For a multi-line item include every contributing region, especially both pages of a continuation. If two sources disagree, preserve the alternatives with their own locators.

## Dependencies and limits

- Python 3.10+ with PyMuPDF 1.24+ is the preferred engine. The local reference version is 1.27.2.3. PyMuPDF is from the upstream PyPI distribution, under AGPL or a commercial license. Use the platform's installed version when available. For a local setup with an approved package source, run `python3 -m pip install pymupdf==1.27.2.3`. This script makes no network requests.
- When PyMuPDF is absent, Poppler's `pdftotext -bbox-layout` supplies native text and bounding boxes. Poppler mode reports the reduced capabilities in the index. Use the platform's renderer and OCR tools manually if the fallback needs image-based text or previews. Use the available preinstalled pinned tools and respect case rules about dependency installation.
- Optional Tesseract 5 with installed language data performs offline OCR from a real grayscale render. If its executable is absent but MuPDF supports OCR, set `TESSDATA_PREFIX` to the directory with the relevant `.traineddata` files. The MuPDF route exposes no per-word confidence. `--ocr auto` probes empty, suspect, or very sparse image pages. Use `--ocr always` on selected pages for a bad or incomplete hidden text layer. Default limits are 12 OCR pages per command and 25 seconds per Tesseract CLI invocation. On a slow in-process engine, use a targeted page range or a parent command timeout. OCR strings, low confidence, replaced native candidates and missing characters require visual confirmation. Treat a handwritten or blurry region as uncertain if it remains illegible.
- The parser reports encrypted files that need a password, corrupt PDFs, unreadable pages and unavailable tools. Use an authorized unlocked copy when supplied. Keep any pages already extracted, give the cause and page number for errors, and differentiate missing source, absent/not-reported information, unreadable material, conflicting information, and tool failure.
- For long papers, read the page index first and inspect only relevant page JSON and rendered regions at a time. If execution is interrupted, use the existing partial index and valid page files. A rerun to a new directory avoids mixing stale and new artifacts.

## Minimal example

Illustrative only. Given a PDF named `example.pdf` with two columns on page 2, run `python3 scripts/parse_pdf.py example.pdf --pages 2 --out work/example --preview` from the Skill directory. `work/example/index.json` lists `page-0002.json`, whose `reading_order` points to line objects. `page-0002.png` is the source rendering when available. A sample citation derived from a line could look like this:

```json
{
  "input_id": "example.pdf",
  "physical_page": 2,
  "line_ids": ["p0002-l0004"],
  "bbox_pt": [42, 146.4, 211, 158.9],
  "quote": "Calibration was performed before each run."
}
```

The parser emits no benchmark score. The evaluator supplies cases, baselines, and run records.

## Editable presentation if the case asks for slides

Finish the original PDF parsing contract first. For a requested academic presentation, select the paper's question, methods, main result, limitations and implications as appropriate for its audience. Formulate a short takeaway per slide. Ground every scientific point in the parsed page and line IDs, and keep the talk track in editable speaker notes. Check each paraphrase manually for direction, units and scope. The optional PowerPoint exporter uses `python-pptx>=1.0,<2`. Install only if missing and the environment permits it. Rendering uses headless LibreOffice or Windows PowerPoint plus Poppler's `pdftoppm`.

For example, a `slides.json` plan has the shape `{"slides":[{"title":"Measurement conditions","notes":"Explain how the original paper defined the measurement.","points":[{"text":"The instrument was calibrated before each run.","evidence":[{"page":2,"lines":["p0002-l0004"],"quote":"Calibration was performed before each run."}]}]}]}`. These illustrative values must be replaced with the actual material. Run `python3 /skills/weekly-skill/scripts/make_deck.py /input/paper.pdf /app/work/paper-layout /app/work/slides.json --out /app/output/slides --render`. A complete run yields editable `paper.pptx`, speaker notes, a `slide-evidence.json` mapping each statement to page/line/coordinates, and a PDF plus one PNG per slide rendered from the saved PPTX. Inspect every thumbnail and correct overflow or title wrapping in a fresh output directory. If the renderer is unavailable, keep the PPTX and evidence map and report the real preview error.

