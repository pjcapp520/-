---
name: buct-03-citations
description: Apply source-verified citation edits to exact manuscript passages, synchronize numeric references, and audit ambiguous anchors, bibliographic identities, and claim-level support.
---

# 引文标记、文末书目与来源核验

在 Harbor 读取 /input/case.json、task.md 和原文件，按实际 output_contract 确认必填字段、语言及交付路径。以下示例在 /app/work 中运行，先设置 S=/skills/weekly-skill/scripts，将示例文件名替换为当前案例文件。

先在实际工作目录运行 `python3 "$S/case_materials.py" /input/case.json --out intake`。intake/intake.json 保留原合同、材料清单和内嵌字段名。处理原生 PDF、TeX 或文献库请直接走下方命令。对内嵌原文或 Word、表格、日志，需要转录时在新目录重跑并附 --pointer /materials/0/text 或 --file relative/file.docx；示例路径以实际输入为准。输出 blocks.json 有逐字原文、来源、定位和工作转录行号；只选择真正的原材料。依原 contract 写出每个所问项目，保留未报告或未能读取的具体项。

从整份稿件盘点正文、图注和附录中的标记。引用编号按第一次出现的顺序生成。把公式区间、代码和普通方括号排除在编号以外。保留页码、章节和多文献次序。逐条回到原文，检查相应来源是否支持旁边那一句；引用能对上编号只完成了格式核对。

~~~
python3 "$S/from_library.py" draft.md records.bib --inventory --out inventory
python3 "$S/from_library.py" draft.md records.bib --out reconciled
~~~

例：带页码的 [@optics, p. 7] 如为首条，导出 [1, p. 7]。若出现旧编号、混合编号或正文方括号，检查 inventory.json 的字符偏移和原文，在 --plan 中逐一指定用途。核对 manuscript.md、references.csl.json、audit.json 的编号、条数和重复项；代码块内的标记须逐字保留。

原库缺作者而本地有同 DOI 的原文时，可加 --author-evidence bylines.json。其格式为以原 citation key 为键的对象，各值含 pdf（相对该 JSON）、page（物理页，从 1 起）、byline（逐字署名，含上标数字）和 author（有序 CSL 姓名数组）。从原页核对作者区起止、末位作者与复姓；脚本检查 DOI、名字、顺序，并在审计内记原页、原文及文件 SHA。若原页缺失或条目冲突，保留待核字段。

## 成品与复核

正文里的 `@key` 和括号里的 `[@key]` 都进入引用清单。示例中若 Lee 是该记录的唯一作者，`@trial [p. 7]` 在通用顺序编码稿里显示为 `Lee [1, p. 7]`。缺作者时使用已有题名并记录缺项；复杂前后缀需复核。代码、邮箱、网址与 Markdown 链接保持原样。两种内置 CSL 以 Markdown 中可读的 XML 模板交付，渲染时校验来源摘要并生成临时样式文件。

本次修订的代码与模板见[作品源码](https://github.com/pjcapp520/-/tree/main/buct-weekly-skills/follow-up/03)。

导出 DOCX 时，脚本使用 LibreOffice 或 Windows 桌面 Word 把这份成品渲染成同名 PDF。若已安装 Poppler 的 pdftoppm，还会生成逐页 PNG。打开预览核对作者、文内页码、参考文献悬挂缩进与换页。缺少渲染器时仍保留可编辑稿，style-audit.json 的 preview.detail 记录缺项。

需要指定格式时，从保有真实 citation keys 的稿件接入 citeproc。运行 `python3 "$S/style_manuscript.py" draft.md records.bib --style apa7 --format docx --out /app/output/references`，国标使用 gbt7714-2015，自带期刊格式可传本地 .csl 路径。输出含排版后的稿件、结构化 CSL 文献和 style-audit.json 的引用组与书目 ID。只补缺失作者时两条路线都接受 --author-evidence。该步骤需要带 citeproc 的 Pandoc 3.x；两套样式的版本与授权见 [来源](styles/SOURCES.md)。若原稿是已排版的纯数字，先用 --inventory 核对原条目，将正文可信位置映射回真实键，保留原文对照。顺序、页码、复姓和同年消歧以实际渲染为准。

## 交付

BibTeX、RIS 和 CSL-JSON 只需 Python 3.10+。核对 PDF 署名使用 PyMuPDF 或 Poppler pdftotext。将核对过的实际结果按原 contract 写入 draft.json，保留 case_id、证据定位和当前状态。把用户要求的文件复制到 /app/output，先保存可用部分。最终调用：

~~~
python3 "$S/deliver.py" /input/case.json draft.json
~~~

逐项打开实际产物核对。遇到缺页、冲突、不可读区域或依赖缺失时，注明受影响的页、字段及仍能交付的部分。完整输入格式、命令选项、依赖安装与示例见 [操作参考](references/workflow.md)。
