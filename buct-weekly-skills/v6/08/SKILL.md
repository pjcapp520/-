---
name: academic-pdf-layout
description: Parse scientific PDFs with indexed reading order, section and paragraph anchors, ruled and caption-led borderless tables, equation labels, and OCR provenance.
---

# 论文版面解析与可编辑学术演示

在 Harbor 读取 /input/case.json、task.md 和原文件，按实际 output_contract 确认必填字段、语言及交付路径。以下示例在 /app/work 中运行，先设置 S=/skills/weekly-skill/scripts，将示例文件名替换为当前案例文件。

先在实际工作目录运行 `python3 "$S/case_materials.py" /input/case.json --out intake`。intake/intake.json 保留原合同、材料清单和内嵌字段名。处理原生 PDF、TeX 或文献库请直接走下方命令。对内嵌原文或 Word、表格、日志，需要转录时在新目录重跑并附 --pointer /materials/0/text 或 --file relative/file.docx；示例路径以实际输入为准。输出 blocks.json 有逐字原文、来源、定位和工作转录行号；只选择真正的原材料。依原 contract 写出每个所问项目，保留未报告或未能读取的具体项。

先逐项列出请求提取的内容，依据原 PDF 的物理页与坐标回查。区分题名、作者单位、摘要边界、多栏正文、图注、边栏、页眉和页脚；任何移出的行仍可定位。扫描页使用 OCR 后与原页逐行核对，数字、负号、上下标及表格单元格优先。章节摘要从标题一直读到下一节前，连同末句和跨页内容。

~~~
python3 "$S/parse_pdf.py" paper.pdf --preview --out layout
python3 "$S/reading_view.py" layout --out extract.json --markdown extract.md
python3 "$S/make_deck.py" paper.pdf layout slides.json --out slides --render
~~~

前两个命令生成按页结构、原始行、图注、表格与阅读文本。核查跨页续表的题号、页相邻性和列网格。续页有重复表头时保留一份；没有表头时仅在列的类型与几何都相容且有明确续表题注时续接，第一条数据行要保留。模糊拼接记录在 continuations_to_review；物理页的原始行一直保留。核对每行首末格和合并格的归属。

若任务要求 PPT，为每页写 title、notes 和 1–4 条 points；每条含 text 及 evidence，每个证据含 page、lines、原文 quote。真实源图可在该页加 figure，例如 {"page":2,"id":"p0002-i002","caption_line":"p0002-l0005"}，实际 ID 从解析结果读取。矢量图可用真实预览中核对过的 bbox_pt 及 verified_in_page_preview=true 替代 id。表格用 table.page、table.id 插入可编辑表格。每页讲稿解释论点与限制。检查 paper.pptx、slide-evidence.json 以及从 PPTX 渲染的 PDF/PNG；打开每一页读文字、看有无裁切与遮挡。

## 成品与复核

从阅读版中提取一个完整章节时，用 `python3 "$S/section_window.py" layout --heading Summary --out scope`。重名标题用 --page 确认，指定页内两点可换成 --start-line p0001-l0005 --end-line p0002-l0002（示意 ID）。导出范围内逐段原始行、物理页、坐标、断词风险与未观察到的页；同时核对文档原始表格、脚注、边栏和公式。拟定 slide 论点前先回答实际解析问题，交付原图用原 PDF 或分布在不同解释器时用已核验的页面 PNG 裁剪。

## 交付

Python 3.10+。PyMuPDF 或 Poppler 用于读取，Tesseract 用于 OCR。PPT 需要 python-pptx 1.x。源图裁剪可用 PyMuPDF，也可用 Pillow 从解析时生成且通过 SHA-256 核验的页面 PNG 裁剪。渲染使用 LibreOffice 或 PowerPoint 加 pdftoppm。将核对过的实际结果按原 contract 写入 draft.json，保留 case_id、证据定位和当前状态。把用户要求的文件复制到 /app/output，先保存可用部分。最终调用：

~~~
python3 "$S/deliver.py" /input/case.json draft.json
~~~

逐项打开实际产物核对。遇到缺页、冲突、不可读区域或依赖缺失时，注明受影响的页、字段及仍能交付的部分。完整输入格式、命令选项、依赖安装与示例见 [操作参考](references/workflow.md)。
