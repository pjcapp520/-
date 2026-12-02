# LaTeX writing and compile verification

Keep the original template, bibliography style, scientific notation, data and document semantics. Focus each edit on a reported requirement or an evidenced build failure. The bundled driver provides a repeatable baseline, bounded compilation, and evidence for comparing revisions.

## Verify the actual cross-reference number

For a requested equation, table or section number, add a rule such as `{"kind":"compiled_label","key":"eq:mass","number":"1","printed_page":"1"}` to the existing checks file. The compiler records hashes of the generated auxiliary files; the reviewer reads their resolved label values and records the file and line. A label may exist in the source and resolve to a different number after the floats are reordered. Reopen the cited PDF page to check its target and layout. A build with no supported auxiliary evidence reports an unverified check.

## Start the case

First distinguish a source-writing case from a project-repair case. For existing TeX, repair a copy in place as described below. When the input provides only prose, values, equations or a JSON fact sheet, deliver a complete editable source tree. Inventory material fields by file and JSON Pointer or page/table/row. Use the actual input values and the requested language. Record each intended change (template requirement, source locator, planned output, acceptance check). Save a partial case result early; replace it after inspecting the real build.

**Source-writing route.** Python 3.10+ and the standard library assemble a manuscript; actual PDF and preview creation also need the template's TeX engine and a renderer. In `plan.json`, `sources` maps IDs to UTF-8 text files under the material root. Extract exact source text from case JSON or PDF into working transcripts when needed. For each transcript retain its original file, page or JSON field path, and verify its contents against the original. Each content anchor has `source`, `quote`, `locator`, optional zero-based `start` for repeated passages, and optional `text` for an exact subspan. Title, section headings and captions are editable authorial labels; verify any scientific assertion in them separately. Example input when `material.txt` contains `A marker measured 12 mm.`:

```json
{"title":"Marker measurement","sources":{"m":"material.txt"},"sections":[{"heading":"Measurement","blocks":[{"type":"paragraph","source":"m","quote":"A marker measured 12 mm.","locator":"material.txt, line 1"}]}]}
```

```sh
S=/skills/weekly-skill/scripts
python3 "$S/author_tex.py" plan.json --materials /app/work/material --out /app/work/authored
python3 "$S/compile_tex.py" --project /app/work/authored/project --main main.tex --engine auto --out /app/work/build
python3 "$S/review_tex.py" --project /app/work/authored/project --build /app/work/build --checks /app/work/checks.json --preview-pages 1 --out /app/work/review
```

Illustrative source output is `project/main.tex`, `project/sections/s01.tex`, and `authorship.json` with original excerpt offsets and generated line numbers. Use `--template /app/work/template-copy --main actual.tex` for a supplied template. In the **copy**, put the single literal line `% INSERT VERIFIED BODY HERE` in the authorized body position. Preserve class, author block, packages and stylesheet. Give nonstandard project layouts, class-specific macros and full-width/long tables native TeX edits. A paragraph block may include `cite:["r1"]` with a matching source-backed record under `bibliography.r1`. Equation blocks use anchored source TeX plus optional `label`; supported math macros are checked. For a table, set `caption`, optional `label`, `headers` (one anchor per column) and `rows` (one anchored cell per column). Add a `reference` block with `prefix`, `target`, and `suffix` to generate a live cross-reference. Section titles, references and coherent discussion can then be edited directly into the tree. When the requested text is a paraphrase or a formula is embedded in an image, transcribe or compose it from the original, record the transformation and verify semantic equivalence in the compiled artifact.

Generate checks from the actual requested changes: at least one exact PDF or TeX check for each protected numeric unit pair, symbol, row assignment or reference when expressible. Put structural or visual requirements (alignment, clipping, label target, Chinese font coverage) into a manual ledger with the PDF page inspected. Copy the verified editable tree, PDF, genuine page previews, source-to-output ledger and build diagnostics to the requested paths. A missing engine/package/font yields an editable partial and exact error; report which requested check could not run.

1. Read `/input/case.json`, the supplied `task.md`, and the actual file tree. Record the exact `case_id` and all fields in `output_contract`. Identify the root `.tex` by its document class and the case or template instructions. Inventory custom classes/styles, chapter includes, graphics, bibliography, fonts, and the declared engine. Resolve ambiguous roots using the requested artifact rather than switching templates.
2. Copy the project into `/app/work/project` so input files stay intact. Preserve the relative layout, filename case, citation keys, section labels, and template-required fields. Inspect any external-command or shell-escape requirement before compiling. Use the platform's pinned tools and environment restrictions.
3. For a repair, run a baseline before editing when the input is compilable enough to diagnose. For writing, create the smallest complete source tree that satisfies the supplied template and content constraints and use that as the first build. In Harbor the Skill is under `/skills/weekly-skill`.

```sh
python3 /skills/weekly-skill/scripts/compile_tex.py \
  --project /app/work/project --main main.tex --engine pdflatex \
  --out /app/work/build-baseline
```

Use the actual engine, project path and entry point. Pick XeLaTeX for a supplied XeLaTeX template, or LuaLaTeX when required. `--engine auto` chooses the first installed engine and is appropriate only when the template permits that choice. Each build gets a fresh output directory.

## Repair and check

After copying actual source and build artifacts under `/app/output`, assemble a draft JSON containing every field requested in the original contract, including honest uncertainty and the evidence for each change. Run `python3 /skills/weekly-skill/scripts/deliver.py /input/case.json /app/work/result-draft.json --artifact project/main.tex --artifact main.pdf`, substituting actual requested relative paths. On a partial build only declare the files that exist. The helper checks IDs, required keys, types and file existence and replaces result.json atomically.

- Open `build-report.json`, the indexed phase log and the final TeX log. Fix the first independent error before following cascaded messages. Confirm the local context at the reported file and line. When a log reports a line without identifying its file, use the TeX file stack to establish which included source was active.
- For missing class, package, graphic or font, check that the exact file exists, the declared engine is correct, relative paths and filename case match, and the pinned distribution provides the dependency. Record which component is unavailable and what would unblock it. Keep a supplied journal class intact. If a task permits a temporary standalone diagnostic, label its result separately from the required build.
- Compare formulas against the actual source by symbol, sign, grouping, units, scripts, alignment and label. Preserve mathematical meaning even when changing display environments. Check references to the correct equation, table or section, including duplicate labels and reordered floats.
- Check column headers, row-to-value alignment, uncertainty notation, units and significant figures before and after table edits. Use the template's permitted wrapping or column types to address width. Inspect the rendered table and figure captions for read-through and clipping.
- For citations, verify the in-text keys, supplied `.bib` fields, selected style, and repeated bibliography runs. Use `--bibliography biber` or `--bibliography bibtex` if explicitly declared. Auto-detection uses the generated Biber control file or BibTeX auxiliary data. Preserve unavailable bibliographic data as an unresolved input.
- Record the smallest meaningful changes with original and new file and line or label, relevant source locator, effect, and verification. Rebuild from a fresh directory. The driver reports `compiled` (exit 0), `review_required` (exit 3, PDF present with findings), and failure states (exit 2). Inspect every unresolved citation/reference, missing glyph, overfull box and nonconverged build before claiming success. For an overfull box, examine its actual location instead of changing a global font size. TeX may successfully emit a PDF with wrong content.
- Open the freshly compiled PDF to inspect title block, page breaks, target changes, float order, tables, symbols and bibliography. Use the platform PDF viewer or render relevant pages with `pdftoppm -f N -l N -r 130 -png main.pdf preview`. Check unsupported fonts and non-Latin text in the real rendering.

## Verify the edited source and the PDF together

Before editing, derive explicit checks from the case and its actual values. Protect the fragile items that could disappear in a technically successful build. Examples include a specific uncertainty or unit, the correct sign in a formula, the text of a converted reference, a table heading or a section label. Save a JSON list of rules with `kind` and `text`. A `tex_literal` also names the relative `file`; a `pdf_text` can name a physical `page`. Add `count` when exact occurrence count matters, including 0 for an explicitly forbidden phrase. Form each rule from the case or original and retain its provenance in the change record.

```sh
python3 /skills/weekly-skill/scripts/review_tex.py \
  --project /app/work/project --build /app/work/build-final \
  --baseline /app/work/original-project --checks /app/work/protected.json \
  --out /app/work/verify --preview-pages 1 2
```

Use existing page numbers for previews. The review verifies the build's source snapshot and PDF digest, inventories labels and references by file and line, and records changes against the optional baseline. PDF text is extracted with Poppler or PyMuPDF. PNG preview requires `pdftoppm`. The report includes locations for matched rules and file hashes for rendered previews. If the text layer is missing, inspect the actual PNG or PDF and describe that check. The script's plain-text candidates cannot establish math equivalence or determine whether a table fits visually, so reopen the source and preview for every high-risk change. Review status uses exit 0 for verified, 3 for findings that need review, and 2 for blocked. Rebuild if the output came from a different project snapshot.

## Deliver at runtime

- Write a valid partial `/app/output/result.json` early, then update it after verification. Keep the exact case-defined output keys, field shapes and `case_id`. Report status, sources, uncertainties and changes using the original contract.
- Put the editable project in the requested relative location under `/app/output`, with the source files and necessary class, bibliography, figure and other resources that the case permits redistributing. Include the real compiled PDF and any case-required rendered previews. Link relative paths from the result. Keep intermediate `.aux` and caches under `/app/work`.
- Associate important claims, equations, numbers, citations and tables with source file sections, rows or operative labels. Track which cells or assertions had insufficient evidence. Preserve scientific values, data units and author-provided qualifiers.
- Include the build command, engine version and pass status. Include log filename and line for failures, and the exact missing dependencies or reasons a preview could not be made. If a revision cannot compile, provide its editable source and actual diagnostic artifacts as a partial result. Only link PDF output generated by the intended successful revision. Run `python3 -m json.tool /app/output/result.json` and check artifact existence, readability and that the reported build corresponds to the delivered version.

## Dependencies and minimal example

The driver uses Python 3.10+ and an installed TeX Live or compatible `pdflatex`, `xelatex`, or `lualatex`. Install TeX packages, permitted template dependencies, BibTeX/Biber and Poppler through the environment's package manager when allowed. The driver runs bounded TeX commands with shell escape disabled, parses diagnostics, and detects stable auxiliary file hashes. TeX Live logs and the recorder `.fls` show opened dependencies. The driver does not evaluate `.latexmkrc`, custom build scripts, or font licensing. For Tectonic, use an installed cache or supply a local `--bundle` path. Tectonic runs with `--untrusted --only-cached` and manages its own TeX/BibTeX reruns. Use the declared TeX Live engine for Biber or for templates that depend on engine-specific primitives.

Illustrative input, unrelated to the formal cases:

```tex
\documentclass{article}
\begin{document}
See Section~\ref{sec:setup}.
\section{Setup}\label{sec:setup}
The marker is 12~mm.
\end{document}
```

Save the example as `fixture/main.tex`. From the Skill directory use `python3 scripts/compile_tex.py --project fixture --main main.tex --engine pdflatex --out work/example-build`. An illustrative successful invocation reports a compiled `main.pdf` and `build-report.json`. Removing `\label{sec:setup}` leaves the reference unresolved and should yield a review finding even when a PDF was emitted.

Illustrative protected-content rule list for the same input:

```json
[
  {"kind":"tex_literal","file":"main.tex","text":"12~mm","count":1},
  {"kind":"pdf_text","page":1,"text":"12 mm","count":1}
]
```


