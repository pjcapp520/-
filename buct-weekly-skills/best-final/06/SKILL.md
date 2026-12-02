---
name: buct-06-paper-notes
description: Produce searchable scientific reading notes in the paper's section order with claim-level source anchors, quantitative checks and explicit limitations.
---

# 带证据的阅读笔记与计算

在 Harbor 读取 /input/case.json、task.md 和原文件，按实际 output_contract 确认必填字段、语言及交付路径。以下示例在 /app/work 中运行，先设置 S=/skills/weekly-skill/scripts，将示例文件名替换为当前案例文件。

每篇论文独立成卡，记录读者问题、作者的主张、证据、条件和限制。按原有章节组织关键段落、图表与引文。把显式结论、作者解释、笔记者推断和文中未报告的信息分别标清。每条实测量都给数值和单位，表格要给行列；若列标题提供单位，也保留原列头。

~~~
python3 "$S/parse_pdf.py" paper.pdf --out layout --preview
python3 "$S/source_index.py" layout --format layout --out index.json
python3 "$S/paper_notes.py" check index.json notes.json --out audit.json --markdown notes.md --tsv notes.tsv
~~~

先在 notes.json 按参考中的结构填写各条 claim 和引文。例：初始 5 mm、残余 3 mm，若题目要求“残余减初始”，两格各自锚定，派生数值为 −2 mm，明确标为笔记者计算。通读审计的 valid、errors 和实际表格。正文中“未测量”需保留对象，引用中的数字不可换单位或移到不同指标。多个来源的计算表与论文卡分开呈现。

## 交付

Python 3.10+。解析 PDF 可用 PyMuPDF 或 Poppler，可选 Tesseract。 将核对过的实际结果按原 contract 写入 draft.json，保留 case_id、证据定位和当前状态。把用户要求的文件复制到 /app/output，先保存可用部分。最终调用：

~~~
python3 "$S/deliver.py" /input/case.json draft.json
~~~

逐项打开实际产物核对。遇到缺页、冲突、不可读区域或依赖缺失时，注明受影响的页、字段及仍能交付的部分。完整输入格式、命令选项、依赖安装与示例见 [操作参考](references/workflow.md)。
