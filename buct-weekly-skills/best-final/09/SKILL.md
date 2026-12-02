---
name: buct-09-nanopublication
description: Turn sourced findings into atomic, qualified claims with original-paragraph provenance and quantity checks. Use for evidence binding, assertion review, and JSON or TriG nanopublication exports.
---

# 面向证据的纳米出版物

在 Harbor 读取 /input/case.json、task.md 和原文件，按实际 output_contract 确认必填字段、语言及交付路径。以下示例在 /app/work 中运行，先设置 S=/skills/weekly-skill/scripts，将示例文件名替换为当前案例文件。

逐篇从原始论文查找能够独立成立的主张。把主语、关系、宾语、极性、作者的证据性质与适用条件写清楚。为报告的结果和它的条件分别记录来源，结论的正反证据保留各自出处。一个原子主张应能回到同一报告来源的可定位原句。

~~~
python3 "$S/index_sources.py" --paper A=first.pdf --paper B=second.xml --out sources.json
python3 "$S/find_passages.py" sources.json "actual comparison term" --per-paper 3
python3 "$S/nanopub.py" ledger.json --source-index sources.json --out exports
~~~

用真实输入标识、原文引句和角色按参考中 ledger 格式产生候选并复查。原始 JATS/JSON 保留原段 ID；PDF 使用物理页、文本块及坐标；UTF-8 文本使用行区间。PDF 的布局块编号是提取定位。引用页内的完整句子，必要时把相邻原句分设证据项。示例：作者写“方法支持分组采样”，登记为作者对功能的描述，保留解释性质；只有数值比较和相应实验可支持实测优劣。查阅 rejected、冲突和 warning；输出可解析 TriG、JSON 及用户要的答案。

## 交付

Python 3.10+，JSON/XML/TriG 路径仅用标准库。PDF 需 PyMuPDF 或 Poppler pdftotext，扫描页另需 OCR 与目视核对。 将核对过的实际结果按原 contract 写入 draft.json，保留 case_id、证据定位和当前状态。把用户要求的文件复制到 /app/output，先保存可用部分。最终调用：

~~~
python3 "$S/finish_case.py" --case /input/case.json --bundle exports/nanopublications.json --fields draft.json --out /app/output/result.json
~~~

逐项打开实际产物核对。遇到缺页、冲突、不可读区域或依赖缺失时，注明受影响的页、字段及仍能交付的部分。完整输入格式、命令选项、依赖安装与示例见 [操作参考](references/workflow.md)。
