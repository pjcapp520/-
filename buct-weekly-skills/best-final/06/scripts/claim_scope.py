"""Find explicit contradictions between a proposition and the relevant evidence clause."""
import re
import unicodedata

SPLIT = re.compile(r"(?<=[.!?。！？])\s+(?=[A-Z\u3400-\u9fff])|[;；。！？]|\b(?:but|whereas|however|although)\b|但是|然而",re.I)
NEG = re.compile(r"\b(?:no|not|never|neither|without|cannot|unable to|failed to|didn['’]t|isn['’]t|wasn['’]t|weren['’]t)\b|并未|没有|未曾|未能|未经|并非|未测|未验证|未使用|不使用|不稳定",re.I)
QUALIFIED = re.compile(r"\b(?:may|might|hypothesi[sz]\w*|propos\w*|speculat\w*|planned|intended|possibly|could)\b|可能|假设|拟议|计划",re.I)
IGNORE_NEG = re.compile(r"\b(?:not only|no (?:less|more) than|not (?:less|greater) than|without loss of generality)\b|不仅|不但",re.I)
QUALIFIER_TAIL = re.compile(r"\s+(?:without\b|despite\b|even if\b|except\b)|，(?:但|而|尽管)",re.I)
MISSING = re.compile(r"\b(?:no evidence|not (?:measured|reported|tested|assessed|evaluated|available))\b|未测量|未报告|未评估",re.I)
STOP = set("a an the was were be been is are did does do not no never of for at to in on by that which and its with from as it their this these those we they has have had possible may might".split())

def clauses(text):
    return [x.strip() for x in SPLIT.split(unicodedata.normalize("NFKC", str(text))) if x.strip()]

def words(text):
    result=set()
    for w in re.findall(r"[A-Za-z][A-Za-z0-9_-]*|[\u3400-\u9fff]{2,}",text.casefold()):
        if w in STOP:continue
        if re.fullmatch(r"[\u3400-\u9fff]+",w):
            result.update(w[i:i+2] for i in range(len(w)-1))
            continue
        # Match simple inflections without equating different scientific terms.
        if len(w)>4 and w.endswith("ies"):w=w[:-3]+"y"
        elif len(w)>4 and w.endswith("ed"):w=w[:-2]
        elif len(w)>4 and w.endswith("s"):w=w[:-1]
        if len(w)>4 and w.endswith("e"):w=w[:-1]
        result.add(w)
    return result

def negative(text):
    return bool(NEG.search(IGNORE_NEG.sub("",text)))

def predicate_negative(text):
    return negative(QUALIFIER_TAIL.split(text,maxsplit=1)[0])

def check_scope(statement, quotes, polarity=None, modality=None):
    """Return inspectable findings for explicit contradictions. Unmatched paraphrases need editorial review."""
    originals=[s for quote in quotes for s in clauses(quote)]
    if not originals:return []
    issues=[]
    for part in clauses(statement):
        key=words(part)
        overlaps=[len(key & words(s)) for s in originals]
        best=max(overlaps,default=0)
        if best < min(2,len(key)) or best==0:
            if polarity=="negated" and not any(negative(s) for s in originals):
                issues.append("negated relation lacks a scoped negative excerpt")
            continue
        relevant=[s for s,score in zip(originals,overlaps) if score==best]
        expected=predicate_negative(part) if polarity is None else polarity=="negated"
        if not any(predicate_negative(s)==expected for s in relevant):
            issues.append("polarity of the proposition differs from its most closely matching source clause")
        if modality=="observed" and all(QUALIFIED.search(s) for s in relevant) and not QUALIFIED.search(part):
            issues.append("a proposed or uncertain source clause cannot establish an observed result")
        if expected and not MISSING.search(part) and all(MISSING.search(s) for s in relevant) and polarity is not None:
            issues.append("unreported evidence does not establish a negative empirical result")
    return list(dict.fromkeys(issues))
