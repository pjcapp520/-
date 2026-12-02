"""Generate editable LaTeX from located passages, cells and formulas in supplied materials."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys


ESCAPES = {"\\":r"\textbackslash{}", "{":r"\{","}":r"\}","%":r"\%","#":r"\#",
           "&":r"\&","$":r"\$","_":r"\_","^":r"\textasciicircum{}","~":r"\textasciitilde{}"}
MATH = set(("frac sqrt sum prod int lim sin cos tan log ln exp left right cdot times div pm mp "
            "approx equiv neq le leq ge geq propto infty partial nabla mathrm mathbf mathit "
            "alpha beta gamma delta epsilon theta lambda mu nu pi rho sigma tau phi omega "
            "Gamma Delta Theta Lambda Pi Sigma Phi Omega textstyle overline hat bar vec").split())


def esc(text):
    return "".join(ESCAPES.get(c,c) for c in text)


def key(text):
    if not isinstance(text,str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9:._-]*",text):
        raise ValueError(f"invalid label or citation key {text!r}")
    return text


def inside(folder, path):
    path = (folder/path).resolve()
    if not path.is_relative_to(folder.resolve()):
        raise ValueError("material path escapes the specified root")
    return path


def math_content(value):
    macros = set(re.findall(r"\\([a-zA-Z]+)",value))
    if not macros <= MATH or re.search(r"[%#&$~]|\\[^a-zA-Z,;! :{}]|[\x00-\x1f]",value):
        raise ValueError("formula requires manual source transcription or template-specific math commands")
    depth = 0
    for char in value:
        depth += (char=="{")-(char=="}")
        if depth<0:
            raise ValueError("unbalanced formula braces")
    if depth or not value.strip():
        raise ValueError("empty formula or unbalanced braces")
    return value


def assemble(args, report):
    spec = json.loads(args.plan.read_text(encoding="utf-8-sig"))
    docs = {}
    for name, filename in spec["sources"].items():
        source = inside(args.materials,filename)
        raw = source.read_bytes()
        docs[name] = raw.decode("utf-8-sig")
        report["sources"][name] = {"path":filename,"sha256":hashlib.sha256(raw).hexdigest()}

    def grounded(item):
        src,quote,loc = item["source"],item["quote"],item["locator"]
        text = docs[src]
        pos = item.get("start",text.find(quote))
        if (not quote.strip() or not str(loc).strip() or type(pos) is not int or pos<0
                or not text.startswith(quote,pos) or ("start" not in item and text.count(quote)!=1)):
            raise ValueError(f"quote absent, ambiguous or locator missing in {src} at {loc}")
        return {"source":src,"locator":loc,"quote":quote,"start":pos}

    def cited(item):
        citations = [key(k) for k in item.get("cite",[])]
        if set(citations)-bib.keys():
            raise ValueError("citation missing from source-backed bibliography")
        return " "+r"\cite{"+",".join(citations)+"}" if citations else ""

    def content(item,anchor):
        value = item.get("text",anchor["quote"])
        if not isinstance(value,str) or not value.strip():
            raise ValueError("empty text")
        if value not in anchor["quote"]:
            raise ValueError("extractive text must occur in the supplied passage; write paraphrases in the editable source and log/review them")
        return value

    bib = spec.get("bibliography",{})
    main_parent = Path(args.main).parent
    section_dir = "sections"
    if args.template:
        template_parent = inside(args.template,main_parent)
        index = 1
        while (template_parent/section_dir).exists():
            section_dir = "weekly-sections" if index == 1 else f"weekly-sections-{index}"
            index += 1
    section_path = main_parent/section_dir
    labels, mentions, sections = set(),set(),[]
    for index, section in enumerate(spec["sections"],1):
        lines = [r"\section{"+esc(section["heading"])+"}"]
        for block in section["blocks"]:
            typ = block["type"]
            first = len(lines)+1
            anchors = []
            label = block.get("label")
            if label:
                if key(label) in labels:
                    raise ValueError("duplicate label " + label)
                if typ not in {"equation","table"}:
                    raise ValueError("labels in the plan attach to tables and equations")
                labels.add(label)
            texlabel = r"\label{"+label+"}" if label else ""
            if typ == "reference":
                target = key(block["target"])
                mentions.add(target)
                lines.append(esc(block["prefix"])+r"~\ref{"+target+"}"+esc(block.get("suffix",".")))
            elif typ=="equation" and "calculation" in block:
                definition=block["calculation"]
                operator={"difference":"-","sum":"+","product":r"\times ","ratio":"/"}.get(definition["operation"])
                operands=definition["operands"]
                if not operator or len(operands)!=2:
                    raise ValueError("a calculated definition requires a supported operator and two ordered operands")
                symbols=[definition["lhs"],*[v["symbol"] for v in operands]]
                if len(set(symbols))!=3 or any(not re.fullmatch(r"[A-Za-z](?:_\{[A-Za-z0-9]{1,8}\})?",s) for s in symbols):
                    raise ValueError("assign distinct simple math symbols to the result and operands")
                meanings=[]
                for operand in operands:
                    anchor=grounded(operand)
                    anchors.append(anchor)
                    meanings.append(content(operand,anchor))
                lines.extend([r"\begin{equation}",symbols[0]+"="+symbols[1]+operator+symbols[2]+texlabel,r"\end{equation}",
                              "$"+symbols[1]+"$ = "+esc(meanings[0])+", $"+symbols[2]+"$ = "+esc(meanings[1])+"."])
                report.setdefault("definitions",[]).append({"file":(section_path/f"s{index:02}.tex").as_posix(),
                    "first_line":first,"origin":"author_defined","operation":definition["operation"],"operands":meanings})
            elif typ in {"paragraph","equation"}:
                anchor = grounded(block)
                anchors.append(anchor)
                val = content(block,anchor)
                if typ=="paragraph":
                    lines.extend([esc(val)+cited(block),""])
                else:
                    lines.extend([r"\begin{equation}",math_content(val)+texlabel,r"\end{equation}"])
            elif typ=="table":
                headers = block["headers"]
                if not headers or not block["rows"]:
                    raise ValueError("empty table")
                lines.extend([r"\begin{table}[htbp]",r"\centering",r"\caption{"+esc(block["caption"])+"}"+texlabel,
                              r"\begin{tabular}{"+("l"*len(headers))+"}",r"\hline"])
                for idx,row in enumerate([headers,*block["rows"]]):
                    if len(row)!=len(headers):
                        raise ValueError("ragged table; map each source cell to its correct column")
                    cells = []
                    for cell in row:
                        anchor = grounded(cell)
                        anchors.append(anchor)
                        cells.append(esc(content(cell,anchor)))
                    lines.append(" & ".join(cells)+r" \\")
                    if idx==0:
                        lines.append(r"\hline")
                lines.extend([r"\hline",r"\end{tabular}",r"\end{table}"])
            else:
                raise ValueError("unknown block type " + typ)
            report["changes"].append({"file":(section_path/f"s{index:02}.tex").as_posix(),"first_line":first,"last_line":len(lines),
                                      "type":typ,"label":label,"evidence":anchors})
        sections.append("\n".join(lines)+"\n")
    if not sections or mentions-labels:
        raise ValueError("empty document or unresolved label: "+str(sorted(mentions-labels)))
    blocks = []
    for n in range(1,len(sections)+1):
        local = f"{section_dir}/s{n:02}.tex"
        rooted = (main_parent/local).as_posix()
        blocks.append(r"\input{"+local+"}" if rooted==local else
                      r"\IfFileExists{"+rooted+r"}{\input{"+rooted+r"}}{\input{"+local+"}}")
    if bib:
        blocks.append(r"\begin{thebibliography}{"+str(len(bib))+"}")
        for k,v in bib.items():
            anchor = grounded(v)
            blocks.append(r"\bibitem{"+key(k)+"} "+esc(content(v,anchor)))
            report["bibliography"][k] = anchor
        blocks.append(r"\end{thebibliography}")
    project = args.out/"project"
    if args.template:
        template = args.template.resolve()
        if args.out.resolve().is_relative_to(template) or any(p.is_symlink() for p in template.rglob("*")):
            raise ValueError("output must be outside the template; symlinked resources require review")
        main = inside(template,args.main)
        original = main.read_text(encoding="utf-8-sig")
        marker = "% INSERT VERIFIED BODY HERE"
        if marker not in original and args.append_before_end:
            ends = list(re.finditer(r"(?m)^[ \t]*\\end\{document\}[ \t]*(?:%[^\n]*)?$",original))
            if len(ends)!=1:
                raise ValueError("template has no unique standalone document end for insertion")
            pos = ends[0].start()
            original = original[:pos]+marker+"\n"+original[pos:]
        if original.splitlines().count(marker)!=1:
            raise ValueError("use one standalone template marker '% INSERT VERIFIED BODY HERE' in a working copy")
        if "\\begin{document}" not in original.partition(marker)[0] or "\\end{document}" not in original.partition(marker)[2]:
            raise ValueError("template marker must be inside document")
        shutil.copytree(template,project)
        source = re.sub(r"(?m)^% INSERT VERIFIED BODY HERE$",lambda m:"\n".join(blocks),original)
    else:
        if args.main!="main.tex":
            raise ValueError("--main is for a supplied template")
        project.mkdir()
        cjk = re.search(r"[\u3400-\u9fff]",spec["title"]+"".join(sections))
        cls = "ctexart" if cjk else "article"
        source = "\n".join([r"\documentclass{"+cls+"}",r"\title{"+esc(spec["title"])+"}",
                            r"\author{"+esc(spec.get("author",""))+"}",r"\date{}",r"\begin{document}",
                            r"\maketitle",*blocks,r"\end{document}",""])
    (project/section_path).mkdir()
    for n,text in enumerate(sections,1):
        (project/section_path/f"s{n:02}.tex").write_text(text,encoding="utf-8")
    inside(project,args.main).write_text(source,encoding="utf-8")
    report.update(status="source_created",main=args.main,template_supplied=bool(args.template))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan",type=Path)
    parser.add_argument("--materials",required=True,type=Path)
    parser.add_argument("--out",required=True,type=Path)
    parser.add_argument("--template",type=Path)
    parser.add_argument("--main",default="main.tex")
    parser.add_argument("--append-before-end", action="store_true",
                        help="Allow insertion immediately before the unique document end in an unmarked template")
    args = parser.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    if any(args.out.iterdir()):
        parser.error("--out must be empty")
    report = {"status":"blocked","sources":{},"changes":[],"bibliography":{}}
    try:
        assemble(args,report)
    except (OSError,ValueError,TypeError,KeyError,AttributeError) as err:
        report["error"] = str(err)
    (args.out/"authorship.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(report["status"])
    return 0 if report["status"]=="source_created" else 2


if __name__=="__main__":
    sys.exit(main())
