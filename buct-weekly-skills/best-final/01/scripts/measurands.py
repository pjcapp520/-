"""Bind nearby scientific quantities to bilingual measurands and case-specific glossary terms."""
import re

COMMON = (
    ("gap","clearance","spacing","间隙","空隙","间距"),
    ("length","长度"),("width","宽度"),("height","高度"),("thickness","厚度"),
    ("diameter","直径","口径"),("radius","半径"),("distance","距离"),
    ("temperature","温度"),("pressure","压强","压力"),("mass","质量"),
    ("concentration","浓度"),("volume","体积","容积"),("duration","dwell","时长","持续时间","停留时间"),
    ("speed","velocity","速度"),("frequency","频率"),("voltage","电压"),("current","电流"),
    ("initial offset","initial reading","初始偏移","初始读数"),("residual","residual offset","残差","残余偏移"),
)
BOUNDARY=re.compile(r"[;；。！？!?，,]|\.(?=\s+[A-Z])|\b(?:whereas|while|but)\b",re.I)

def closest(text, pos, groups):
    start=max((m.end() for m in BOUNDARY.finditer(text,0,pos)),default=0)
    following=BOUNDARY.search(text,pos)
    end=following.start() if following else len(text)
    nearby=[]
    for group,forms in enumerate(groups):
        for term in forms:
            if not term:continue
            pattern=re.escape(term)
            if term.isascii() and term[0].isalnum():pattern=r"(?<![a-z0-9_])"+pattern+r"(?![a-z0-9_])"
            for match in re.compile(pattern,re.I).finditer(text,start,end):
                distance=pos-match.end() if match.end()<=pos else match.start()-pos
                nearby.append((max(0,distance),-len(term),group))
    return min(nearby)[2] if nearby else None

def compare(segment,target):
    source=segment.get("masked_source","")
    if not source:
        source=segment["source_text"]
        for a in segment["anchors"]:source=source.replace(a["literal"],a["token"],1)
    groups=[(r["source"],r["target"],*r.get("accepted",[])) for r in segment["glossary"]]+list(COMMON)
    # Expand locked terminology in both contexts, leaving numeric IDs in place.
    for a in segment["anchors"]:
        if a["type"]=="glossary":
            source=source.replace(a["token"],a["literal"])
            target=target.replace(a["token"],a.get("target",a["literal"]))
    findings=[]
    for a in segment["anchors"]:
        if a["type"]!="measurement" or a["token"] not in source or a["token"] not in target:continue
        src=closest(source,source.index(a["token"]),groups)
        dst=closest(target,target.index(a["token"]),groups)
        if src is not None and dst!=src:
            findings.append("verify measured object for "+a["literal"]+" ("+groups[src][0]+")")
    return findings
