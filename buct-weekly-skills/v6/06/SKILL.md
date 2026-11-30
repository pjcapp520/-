---
name: buct-06-paper-notes
description: Produce searchable scientific reading notes in the paper's section order with claim-level source anchors, quantitative checks and explicit limitations.
---

# 带证据的阅读笔记与计算

在 Harbor 读取 /input/case.json、task.md 和原文件，按实际 output_contract 确认必填字段、语言及交付路径。以下示例在 /app/work 中运行，先设置 S=/skills/weekly-skill/scripts，将示例文件名替换为当前案例文件。

先在实际工作目录运行 `python3 "$S/case_materials.py" /input/case.json --out intake`。intake/intake.json 保留原合同、材料清单和内嵌字段名。处理原生 PDF、TeX 或文献库请直接走下方命令。对内嵌原文或 Word、表格、日志，需要转录时在新目录重跑并附 --pointer /materials/0/text 或 --file relative/file.docx；示例路径以实际输入为准。输出 blocks.json 有逐字原文、来源、定位和工作转录行号；只选择真正的原材料。依原 contract 写出每个所问项目，保留未报告或未能读取的具体项。

每篇论文独立成卡，记录读者问题、作者的主张、证据、条件和限制。按原有章节组织关键段落、图表与引文。把显式结论、作者解释、笔记者推断和文中未报告的信息分别标清。每条实测量都给数值和单位，表格要给行列；若列标题提供单位，也保留原列头。

~~~
python3 "$S/parse_pdf.py" paper.pdf --out layout --preview
python3 "$S/source_index.py" layout --format layout --out index.json
python3 "$S/paper_notes.py" check index.json notes.json --out audit.json --markdown notes.md --tsv notes.tsv
~~~

先在 notes.json 按参考中的结构填写各条 claim 和引文。例：初始 5 mm、残余 3 mm，若题目要求“残余减初始”，两格各自锚定，派生数值为 −2 mm，明确标为笔记者计算。通读审计的 valid、errors 和实际表格。正文中“未测量”需保留对象，引用中的数字不可换单位或移到不同指标。多个来源的计算表与论文卡分开呈现。

## 成品与复核

阅读同一章节时，`python3 "$S/section_window.py" layout --heading Summary --out scope` 导出该节完整证据，含物理页与区块顺序。对 DOCX、工作簿或内嵌段落，case_materials.py 的 blocks.json 可以直接送入 source_index.py。若题目要求可编辑 Word，写好 notes.md 后执行 `python3 "$S/word_artifact.py" markdown notes.md --out /app/output/notebook --render`。逐张卡检查研究问题、证据性质、主要发现和局限；数字推导写出操作数、符号及单位。跨论文比较另列可比与不可比条件。

## 交付

Python 3.10+。解析 PDF 可用 PyMuPDF 或 Poppler，可选 Tesseract。将核对过的实际结果按原 contract 写入 draft.json，保留 case_id、证据定位和当前状态。把用户要求的文件复制到 /app/output，先保存可用部分。最终调用：

~~~
python3 "$S/deliver.py" /input/case.json draft.json
~~~

逐项打开实际产物核对。遇到缺页、冲突、不可读区域或依赖缺失时，注明受影响的页、字段及仍能交付的部分。完整输入格式、命令选项、依赖安装与示例见 [操作参考](references/workflow.md)。
