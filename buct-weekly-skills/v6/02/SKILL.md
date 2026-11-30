---
name: buct-02-language-polish
description: Polish academic manuscripts with reversible exact-text edits, scoped claims, protected measurements, citations, equations, and an editable revision.
---

# 学术稿件语言修改

在 Harbor 读取 /input/case.json、task.md 和原文件，按实际 output_contract 确认必填字段、语言及交付路径。以下示例在 /app/work 中运行，先设置 S=/skills/weekly-skill/scripts，将示例文件名替换为当前案例文件。

先在实际工作目录运行 `python3 "$S/case_materials.py" /input/case.json --out intake`。intake/intake.json 保留原合同、材料清单和内嵌字段名。处理原生 PDF、TeX 或文献库请直接走下方命令。对内嵌原文或 Word、表格、日志，需要转录时在新目录重跑并附 --pointer /materials/0/text 或 --file relative/file.docx；示例路径以实际输入为准。输出 blocks.json 有逐字原文、来源、定位和工作转录行号；只选择真正的原材料。依原 contract 写出每个所问项目，保留未报告或未能读取的具体项。

先读整篇稿件，列出用户要求的语言、期刊口径和编辑深度。在副本中修正文法、指代、段落衔接和可读性。对每一改动写明原句、改后、理由。固定数值与单位、方程、大小写敏感的引用键和方法名。并列句要核对哪一组执行了动作、哪一组没有执行，以及各自引用的来源。

~~~
python3 "$S/revise.py" inventory draft.md --out inventory.json
python3 "$S/revise.py" apply draft.md edits.json --out revised
~~~

编辑计划使用库存中的源 SHA、原段 ID 及精确 before/after。例如将 “The samples was dry.” 改为 “The samples were dry.”，type 取 copyedit，reason 写主谓一致。读回 revised/revised.txt，与全篇原文逐段对照，同时交付 changes.diff 或 review.tsv。对 DOCX 用 word_revision.py 的 inventory 和 apply 写入原文档副本，保留图表、段落样式和字段；如题目要求修订模式，按格式说明交付并验证实际修订标记、预览。

## 成品与复核

Word 需要原生修订时，先用 word_revision.py inventory 获取完整文档及转录 SHA，按原段 ID 准备修改。运行 `python3 "$S/word_revision.py" apply manuscript.docx edits.json --out /app/output/clean.docx --tracked-out /app/output/redline.docx --audit applied.json --review /app/output/changes.tsv`。红线副本为实际 w:ins/w:del，程序逐段验证接受修订可还原清稿、拒绝可还原原稿。复核表格、图形、公式域与交叉引用；内部有复杂字段的段落保留结构并列出待编辑位置。文本格式或纯净稿依原要求选用。

## 交付

Python 3.10+。Word 编辑及预览的格式要求和命令见参考。将核对过的实际结果按原 contract 写入 draft.json，保留 case_id、证据定位和当前状态。把用户要求的文件复制到 /app/output，先保存可用部分。最终调用：

~~~
python3 "$S/publish.py" /input/case.json draft.json --out /app/output/result.json
~~~

逐项打开实际产物核对。遇到缺页、冲突、不可读区域或依赖缺失时，注明受影响的页、字段及仍能交付的部分。完整输入格式、命令选项、依赖安装与示例见 [操作参考](references/workflow.md)。
