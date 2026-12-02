---
name: buct-01-translation
description: Translate scientific documents in source order with a locked glossary, protected numerical and mathematical expressions, and auditable bilingual alignment.
---

# 科研文献双语对照

在 Harbor 读取 /input/case.json、task.md 和原文件，按实际 output_contract 确认必填字段、语言及交付路径。以下示例在 /app/work 中运行，先设置 S=/skills/weekly-skill/scripts，将示例文件名替换为当前案例文件。

按任务指定的全文、章节或段落翻译。先检查原页的起止位置，把标题、正文、题注、脚注、表格和参考文献分别编号。保存首段和末段的行号，逐段覆盖范围；术语第一次出现时确定译法、对象和适用条件。跨行断词先对照页面再恢复，保留原文行证据。

用 parse_pdf.py 读取 PDF，source_index.py 将页码和区块转成段落。仅翻译一节时，在工作目录复制索引并保留该节全部行和原 ID，核对结尾是否接到下一节标题。纯文本可直接使用 source_index.py --format text。先译段意，再逐句恢复公式、数字和引用。把两次读数的对象各自对回原句，检查限定词、否定和上下界位置。通读译文，修正断句和指代。

~~~
python3 "$S/parse_pdf.py" paper.pdf --out layout --preview
python3 "$S/source_index.py" layout --format layout --out index.json
python3 "$S/translate_segments.py" prepare index.json --target-language zh --sentences --out prep
python3 "$S/translate_segments.py" merge prep/manifest.json target-*.json --out merged.json --tsv bilingual.tsv
~~~

两步之间，为每个批次原 ID 写含 id 和 masked_target 的 JSON 数组到 target-*.json。标记按原样放回正确对象处。示例输入句 “Spacing was at least 6 mm.” 可译为“间距至少为 6 mm”，输出行同时保留原句和定位。checked 表示通过程序检查；译词前后一致和复杂否定还须逐句核对。

## 交付

纯文本用 Python 3.10+；PDF 可用 PyMuPDF 或 Poppler，可选 Tesseract OCR。 将核对过的实际结果按原 contract 写入 draft.json，保留 case_id、证据定位和当前状态。把用户要求的文件复制到 /app/output，先保存可用部分。最终调用：

~~~
python3 "$S/deliver.py" /input/case.json draft.json
~~~

逐项打开实际产物核对。遇到缺页、冲突、不可读区域或依赖缺失时，注明受影响的页、字段及仍能交付的部分。完整输入格式、命令选项、依赖安装与示例见 [操作参考](references/workflow.md)。
