---
name: buct-05-methods
description: Draft reproducible methods and experiments by reconciling run logs, configuration, parameter units, data splits and controls with precise evidence.
---

# 可复核的方法与实验写作

在 Harbor 读取 /input/case.json、task.md 和原文件，按实际 output_contract 确认必填字段、语言及交付路径。以下示例在 /app/work 中运行，先设置 S=/skills/weekly-skill/scripts，将示例文件名替换为当前案例文件。

先在实际工作目录运行 `python3 "$S/case_materials.py" /input/case.json --out intake`。intake/intake.json 保留原合同、材料清单和内嵌字段名。处理原生 PDF、TeX 或文献库请直接走下方命令。对内嵌原文或 Word、表格、日志，需要转录时在新目录重跑并附 --pointer /materials/0/text 或 --file relative/file.docx；示例路径以实际输入为准。输出 blocks.json 有逐字原文、来源、定位和工作转录行号；只选择真正的原材料。依原 contract 写出每个所问项目，保留未报告或未能读取的具体项。

从设计文件、仪器日志、操作笔记和结果表开始，为每条参数标出运行 ID、阶段、取值、单位及原文行。按运行编号对照计划与执行，分别陈述。拿不准属于哪次运行的操作，可归入通用步骤并说明来源；据原文保留先后约束、重复次数、缺失信息和冲突。

~~~
python3 "$S/reconcile.py" inventory materials --out candidates.json
python3 "$S/reconcile.py" assemble plan.json --out methods
~~~

计划中把检出的来源及参数映射为原文行引用，在 draft 里用 {{value:参数ID}} 写随审核结果展开的值。示例：方案写“20 s”，执行日志写“30 s”，二者同属一运行时，在方法正文报告实际 30 s，在偏差说明保留计划 20 s。用输出的 methods.md、parameters.md 和 reconciliation.json 复查每个步骤、实验组及排除项。遇到同一运行存在两个互斥的实测值时，列出两条出处并暂停采用该值，给出其余可复现步骤和待确认位置。

## 成品与复核

对运行日志和 CSV/XLSX，可用 case_materials.py 按原始文件、单元格或记录建立索引。记录工作簿公式与已存结果的区别，区分记录日期和实验运行编号。先核实重复次数、单位、计划偏差和执行次序，再读成文。用 review_prose.py 可审计最终中文或英文正文：annotations.json 根字段 manuscript_sha256、claims，每条填 line、逐字 text、kind 和 evidence（anchor、quote）。reported 核对出处，范围或解释用 interpretation 等种类并填 reason。运行 `python3 "$S/review_prose.py" methods.md intake/blocks.json annotations.json --out final-audit.json`。需要 Word 时运行 `python3 "$S/word_artifact.py" markdown methods.md --out /app/output/methods --render`。引用推论所需的运算过程与假设须单列。

## 交付

Python 3.10+ 标准库；工作副本使用 UTF-8，表格转录保留行、列及页码。将核对过的实际结果按原 contract 写入 draft.json，保留 case_id、证据定位和当前状态。把用户要求的文件复制到 /app/output，先保存可用部分。最终调用：

~~~
python3 "$S/publish.py" /input/case.json draft.json --out /app/output/result.json
~~~

逐项打开实际产物核对。遇到缺页、冲突、不可读区域或依赖缺失时，注明受影响的页、字段及仍能交付的部分。完整输入格式、命令选项、依赖安装与示例见 [操作参考](references/workflow.md)。
