---
name: buct-10-knowledge-graph
description: Build a literature knowledge graph from original papers with native paragraph provenance, audited identity decisions, and paper-scoped relations. Use to compare papers, export GraphML, and execute evidence-backed queries.
---

# 可查询、可追溯的文献知识图谱

在 Harbor 读取 /input/case.json、task.md 和原文件，按实际 output_contract 确认必填字段、语言及交付路径。以下示例在 /app/work 中运行，先设置 S=/skills/weekly-skill/scripts，将示例文件名替换为当前案例文件。

先从实际任务写出要回答的查询，再选节点与有向边。逐篇记录别名、实体类型、适用条件和证据；跨文献合并必须有双方指向同一实体的依据。同一术语不同定义时保留分立节点和判断依据。方法使用某工具与工具实现某方法是不同方向；在源句逐项核对主语、谓语、宾语。

~~~
python3 "$S/index_sources.py" --paper A=first.pdf --paper B=second.xml --out sources.json
python3 "$S/literature_graph.py" build ledger.json --source-index sources.json --out graph
python3 "$S/literature_graph.py" query graph/graph.json queries.json --out graph/queries.json
~~~

PDF 保留原文件摘要、物理页和文本框，文本使用行号，JATS/JSON 沿用原段 ID。ledger 及查询格式见参考。例：查询“甲方法使用什么工具”选择方法节点、outgoing 和 uses；回答同时带另一端实体、条件、证据原句及出处。询问两方法是否实测优劣时，加具体谓词、极性、观察类型和语料范围；读回实际查询 JSON 中的匹配。空结果陈述“在已检索的这些论文里未找到该比较”，记录查过哪些证据。交付 GraphML、JSON 和查询实答，核对导出图的有向边与查询方向一致。

## 交付

Python 3.10+ 标准库支持 XML/JSON、GraphML 和查询。可搜索 PDF 使用 PyMuPDF 或 Poppler pdftotext。 将核对过的实际结果按原 contract 写入 draft.json，保留 case_id、证据定位和当前状态。把用户要求的文件复制到 /app/output，先保存可用部分。最终调用：

~~~
python3 "$S/finish_case.py" --case /input/case.json --bundle graph/graph.json --queries graph/queries.json --fields draft.json --out /app/output/result.json
~~~

逐项打开实际产物核对。遇到缺页、冲突、不可读区域或依赖缺失时，注明受影响的页、字段及仍能交付的部分。完整输入格式、命令选项、依赖安装与示例见 [操作参考](references/workflow.md)。
