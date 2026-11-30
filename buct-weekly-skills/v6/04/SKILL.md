---
name: buct-04-introduction
description: Draft an introduction and related work from supplied studies using sentence-level citations, comparable evidence, scoped gaps, and verified contributions.
---

# 引言与相关工作

在 Harbor 读取 /input/case.json、task.md 和原文件，按实际 output_contract 确认必填字段、语言及交付路径。以下示例在 /app/work 中运行，先设置 S=/skills/weekly-skill/scripts，将示例文件名替换为当前案例文件。

先在实际工作目录运行 `python3 "$S/case_materials.py" /input/case.json --out intake`。intake/intake.json 保留原合同、材料清单和内嵌字段名。处理原生 PDF、TeX 或文献库请直接走下方命令。对内嵌原文或 Word、表格、日志，需要转录时在新目录重跑并附 --pointer /materials/0/text 或 --file relative/file.docx；示例路径以实际输入为准。输出 blocks.json 有逐字原文、来源、定位和工作转录行号；只选择真正的原材料。依原 contract 写出每个所问项目，保留未报告或未能读取的具体项。

先确定读者、研究问题、体裁和交付语言。逐篇阅读相关段落，写出“来源在什么条件下报告什么”，再按所讨论的问题组织小节。把支撑研究和局限放在对应分句旁边。定量比较要有相同对象、指标、单位及设置；只有不同论文各自描述时可写功能差异，并说明共同实测的证据范围。

把原材料摘录为带原物理页、段号的 UTF-8 文件，按下方参考中的结构写 plan.json。先在工作文件夹运行：

~~~
python3 "$S/assemble.py" plan.json --out introduction
~~~

用 draft.md 完成一篇连贯成文的引言。把段落内部句间关系、引用顺序和用户的篇幅要求读一遍，逐个检查 claim-map.json 的原句。例：材料只说“试验限于室温”，可将温度覆盖范围写作这项研究的限制。拟议的工作用计划时态，结果用原文对应时态。未获支持的肯定句、误移的否定、越界比较进入 unresolved；把其影响和可定位的证据缺口写入结果。另附题目要求的文献对照表。

## 成品与复核

可先在原稿上写成两三个连贯段落，再核对每句话。case_materials.py 的 blocks.json 提供原文 ID 与出处。对每个有内容的正文分句，在 annotations.json 登记 line、text、kind、evidence；每条证据有 anchor、quote。根字段 manuscript_sha256 绑定实际稿件字节。kind 可为 reported、interpretation、proposed、unreported、transition，后四类写 reason 说明判断或范围。运行 `python3 "$S/review_prose.py" introduction.md intake/blocks.json annotations.json --out claim-audit.json`。同一句的两篇论文须给各自分句归属。对获准的学术 Word 成稿，运行 `python3 "$S/word_artifact.py" markdown introduction.md --out /app/output/introduction --render`。按稿件需求把证据矩阵作为附录，避免打断正文。

## 交付

Python 3.10+ 标准库；输入为 UTF-8 原文或保留页、段映射的文字转录。将核对过的实际结果按原 contract 写入 draft.json，保留 case_id、证据定位和当前状态。把用户要求的文件复制到 /app/output，先保存可用部分。最终调用：

~~~
python3 "$S/publish.py" /input/case.json draft.json --out /app/output/result.json
~~~

逐项打开实际产物核对。遇到缺页、冲突、不可读区域或依赖缺失时，注明受影响的页、字段及仍能交付的部分。完整输入格式、命令选项、依赖安装与示例见 [操作参考](references/workflow.md)。
