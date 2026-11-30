---
name: latex-build-repair
description: Create or repair editable LaTeX from manuscripts, source materials and supplied templates. Build and verify real PDFs, equations, tables, references and template requirements.
---

# LaTeX 写作、模板集成与实际编译

在 Harbor 读取 /input/case.json、task.md 和原文件，按实际 output_contract 确认必填字段、语言及交付路径。以下示例在 /app/work 中运行，先设置 S=/skills/weekly-skill/scripts，将示例文件名替换为当前案例文件。

先在实际工作目录运行 `python3 "$S/case_materials.py" /input/case.json --out intake`。intake/intake.json 保留原合同、材料清单和内嵌字段名。处理原生 PDF、TeX 或文献库请直接走下方命令。对内嵌原文或 Word、表格、日志，需要转录时在新目录重跑并附 --pointer /materials/0/text 或 --file relative/file.docx；示例路径以实际输入为准。输出 blocks.json 有逐字原文、来源、定位和工作转录行号；只选择真正的原材料。依原 contract 写出每个所问项目，保留未报告或未能读取的具体项。

先列出源工程入口、作者要求修改的位置、参考文献后端与编译引擎。修改已有工程时在副本上先编译一次，保留基线错误；有原模板沿用 class、样式、作者信息和已有章节。需要自动生成段落、表格、方程时，从定位的来源填写 plan.json；涉及自由改写和复杂宏时直接编辑副本的 TeX，然后走相同编译和复查步骤。

~~~
python3 "$S/author_tex.py" plan.json --materials materials --template template --main main.tex --out authored
python3 "$S/compile_tex.py" --project authored/project --main main.tex --engine auto --out build
python3 "$S/review_tex.py" --project authored/project --build build --checks checks.json --preview-pages 1 --out review
~~~

示例：模板内已有 sections/，在授权的正文位置使用单行 % INSERT VERIFIED BODY HERE；生成器申请空的新目录存放新章，原 sections/abc.tex 保留。也可用 --main manuscript/main.tex；允许直接追加到正文末尾时使用 --append-before-end。有多个入口或文末位置有歧义时先选定实际入口。无模板时省略 --template 和 --main。

原文直接给出公式时精确转录。题目要求定义一个派生量时，用 equation 块的 calculation 指定 operation（difference/sum/product/ratio）、lhs、以及两个有序 operands。各 operand 含 symbol、source、quote、locator 和 text 字段，text 为摘自引文的量名。输出记录标为 author_defined。检查分子/分母、减数、单位、符号方向和同一行内各量。用原 PDF、编译日志及辅助文件确认引用实际指向的编号、表格各格和参考文献；包或字体缺失时保留源码、首个有效报错和准确位置。

## 成品与复核

已有 TeX 工程先运行 `python3 "$S/project_profile.py" project --out /app/work/profile.json`。报告列出真实入口、静态嵌套文件、可用引擎、显式 % !TeX program、字体依赖线索和文献后端；多个独立主文件时按任务选 --main。编译入口可用 `python3 "$S/compile_tex.py" --project project --main auto --engine auto --out build`。fontspec、ctex、xeCJK、Lua 命令和 Biber 会影响引擎选择。工程缺失本地文件时，查对应源行和真实编译日志；动态宏给出候选再由编译确认。确认所有交叉引用的实际编号后，检查 PDF 里的浮动表和公式是否打断正文、非 ASCII 字形是否齐全，按需改动排版并在新目录复编。

## 交付

Python 3.10+，按模板选择 TeX Live、MiKTeX 或 Tectonic 及相应字体。检查和渲染依赖按参考中的预检执行。将核对过的实际结果按原 contract 写入 draft.json，保留 case_id、证据定位和当前状态。把用户要求的文件复制到 /app/output，先保存可用部分。最终调用：

~~~
python3 "$S/deliver.py" /input/case.json draft.json
~~~

逐项打开实际产物核对。遇到缺页、冲突、不可读区域或依赖缺失时，注明受影响的页、字段及仍能交付的部分。完整输入格式、命令选项、依赖安装与示例见 [操作参考](references/workflow.md)。
