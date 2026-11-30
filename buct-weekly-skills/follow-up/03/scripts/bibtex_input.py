"""Parse local BibTeX records and preserve the source fields for audit."""
import re


class Reader:
    def __init__(self, text):
        self.text = text
        self.pos = 0
        self.macros = {m:m.capitalize() for m in "jan feb mar apr may jun jul aug sep oct nov dec".split()}

    def space(self):
        while self.pos < len(self.text):
            if self.text[self.pos].isspace():
                self.pos += 1
            elif self.text[self.pos] == "%":
                self.pos = self.text.find("\n", self.pos)
                if self.pos < 0:
                    self.pos = len(self.text)
            else:
                break

    def take(self, expected):
        self.space()
        if not self.text.startswith(expected,self.pos):
            raise ValueError(f"expected {expected!r} at BibTeX character {self.pos}")
        self.pos += len(expected)

    def token(self, pattern):
        self.space()
        m = re.compile(pattern).match(self.text,self.pos)
        if not m:
            raise ValueError(f"invalid BibTeX token at character {self.pos}")
        self.pos=m.end()
        return m.group()

    def enclosed(self, opening):
        closing={"{":"}",'"':'"', "(":")"}[opening]
        self.take(opening)
        start=self.pos
        depth=0
        while self.pos<len(self.text):
            ch=self.text[self.pos]
            self.pos+=1
            if ch=="\\":
                self.pos+=1
            elif ch==closing and depth==0:
                return self.text[start:self.pos-1]
            elif ch=="{":
                depth+=1
            elif ch=="}":
                depth-=1
        raise ValueError(f"unterminated BibTeX field at character {start}")

    def value(self):
        chunks=[]
        while True:
            self.space()
            ch=self.text[self.pos:self.pos+1]
            if ch in ('"',"{"):
                chunks.append(self.enclosed(ch))
            else:
                token=self.token(r"[^\s,#})]+")
                if token.isdigit():
                    chunks.append(token)
                elif token.lower() in self.macros:
                    chunks.append(self.macros[token.lower()])
                else:
                    raise ValueError("undefined BibTeX string: "+token)
            self.space()
            if self.text[self.pos:self.pos+1]!="#":
                return re.sub(r"\s+", " ", "".join(chunks))
            self.pos+=1

    def records(self):
        while True:
            self.space()
            if self.pos>=len(self.text):
                return
            self.take("@")
            kind=self.token(r"[\w-]+").lower()
            self.space()
            opening=self.text[self.pos:self.pos+1]
            if opening not in ("{","("):
                raise ValueError("expected entry delimiter")
            end="}" if opening=="{" else ")"
            if kind in {"preamble","comment"}:
                self.enclosed(opening)
                continue
            self.take(opening)
            if kind=="string":
                name=self.token(r"[\w.:-]+").lower()
                self.take("=")
                self.macros[name]=self.value()
                if self.text[self.pos:self.pos+1]==",": self.pos+=1
                self.take(end)
                continue
            key=self.token(r"[^\s,{}()]+")
            self.take(",")
            fields={}
            while True:
                self.space()
                if self.text[self.pos:self.pos+1]==end:
                    self.pos+=1
                    break
                name=self.token(r"[\w-]+").lower()
                if name in fields:raise ValueError(f"{key}: duplicate field {name}")
                self.take("="); fields[name]=self.value().strip()
                self.space()
                if self.text[self.pos:self.pos+1]!=end:
                    self.take(",")
            yield key,kind,fields


def display_text(value):
    """Remove case-protection groups, preserving escaped braces, punctuation and unknown commands."""
    if not value:
        return value
    if re.search(r"\\[a-zA-Z]+|\\['\x22\x60^~=.]|\$", value):
        return value
    return re.sub(r"\\([{}%&#_$])|[{}]", lambda m: m[1] or "", value)


def author_list(value):
    parts=[];current=[];depth=0
    for token in re.split(r"(\s+and\s+|[{}])",value,flags=re.I):
        if token.strip().lower()=="and" and depth==0:
            parts.append("".join(current));current=[]
        else:
            current.append(token)
            depth+=(token=="{")-(token=="}")
    parts.append("".join(current))
    names=[]
    for name in map(str.strip,parts):
        if not name:continue
        if name.startswith("{") and name.endswith("}"):
            names.append({"literal":display_text(name[1:-1])})
        elif name.count(",")==1:
            family,given=name.split(",",1)
            names.append({"family":display_text(family.strip()),"given":display_text(given.strip())})
        else:
            names.append({"literal":display_text(name)})
    return names


def bib_records(text):
    types={"article":"article-journal","book":"book","inproceedings":"paper-conference",
           "incollection":"chapter","techreport":"report","mastersthesis":"thesis","phdthesis":"thesis"}
    for key,kind,f in Reader(text).records():
        record={"id":key,"type":types.get(kind,"document"),"title":display_text(f.get("title")),"author":author_list(f.get("author","")),
                "container-title":display_text(f.get("journal") or f.get("booktitle")),"volume":f.get("volume"),"issue":f.get("number"),
                "page":f.get("pages","").replace("--","–"),"publisher":display_text(f.get("publisher") or f.get("institution")),
                "DOI":f.get("doi"),"URL":f.get("url")}
        if re.fullmatch(r"\d{4}",f.get("year","")):
            record["issued"]={"date-parts":[[int(f["year"])]]}
        yield {k:v for k,v in record.items() if v},{"entry_type":kind,"fields":f}
